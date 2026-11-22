# Giai đoạn 1: PoC ACL với Neo4j Community

**Ngày thực hiện:** 2026-11-13.
**Trạng thái 2026-11-20:** Bước 1–3 đạt trên staging tách biệt; Bước 3 yêu cầu bản vá vòng đời Neo4j Community trong image PoC. Bước 1–2 đã được kiểm chứng lại sau Bước 3 ở mốc 10 dataset và sau [restore Bước 5](./phase-1-restore.md). [Bước 4](./phase-1-capacity.md) không đạt ngưỡng vận hành; [cổng Bước 6](./phase-1-decision.md) quyết định không chuyển backend PoC hiện tại sang production. Chưa thay đổi production.

## Môi trường thử nghiệm

- Docker-in-Docker tạm, Docker daemon và volume tách khỏi production. Cấu hình và script tại [`poc/rbac`](../poc/rbac/README.md).
- Cognee image đúng digest production, 2 API cùng Postgres/pgvector và cùng JWT secret; `ENABLE_BACKEND_ACCESS_CONTROL=true`, `REQUIRE_AUTHENTICATION=true`.
- `neo4j_community` tạo một container và volume Neo4j Community cho mỗi dataset. Hai API dùng host network trong daemon tạm để kết nối Bolt `localhost:<port>`; API chạy quyền root để dùng Docker socket. Đây là cách dựng PoC, chưa được chấp nhận làm cấu hình production.
- Email mặc định `owner@example.com`; thư viện từ chối `owner@example.test` khi khởi động. Secret PoC trong `.env` riêng, Git bỏ qua.

## Kết quả kiểm thử

| Kiểm tra | Kết quả |
| --- | --- |
| Hai API | `28000` và `28002` healthy, cùng nhận token của Owner/Reader/Editor/Outsider |
| Không token | `GET /api/v1/users/me` trả 401 ở cả hai API |
| Cấp quyền | Owner cấp `read` cho Reader, `read` + `write` cho Editor bằng dataset UUID; HTTP 200 |
| Danh sách dataset | Owner/Reader/Editor thấy dataset chia sẻ; Outsider chỉ thấy dataset của mình, trên cả hai API |
| Đọc dữ liệu | Reader đọc được data item Editor thêm từ API còn lại; Outsider đọc dataset đó bị 403 |
| Ghi/xóa | Editor `POST /api/v1/add` vào dataset chung được 200; Reader và Outsider ghi bị 403; Reader xóa dataset bị 403 |
| Graph | Hai volume và container riêng được tạo. Node thử nghiệm có `__Node__`, UUID, `type` được chèn trực tiếp vào từng graph. Owner/Reader thấy đúng marker của dataset chung qua cả hai API; marker dataset kia không xuất hiện; Outsider GET graph chung bị 403. Cách chèn này chứng minh định tuyến và ACL của đường graph, **không chứng minh pipeline cognify**. |
| Recall chỉ định dataset | Outsider bị 403 trên cả hai API |
| Recall không chỉ định dataset | Outsider chỉ được chọn dataset của mình trong thông báo `NoDataError`; không lộ tên hoặc ID dataset chung. Chưa thể kiểm tra nội dung kết quả recall vì chưa có graph được cognify. |

Lượt thử ban đầu không có `LLM_API_KEY`/`OPENAI_API_KEY`. `add` chỉ lưu data item, không tạo graph/chunk có thể tìm; recall của user có quyền trả 404 `NoDataError`. Phần này được bổ sung bằng model local ở lượt thử ngày 2026-11-15 dưới đây.

## Bổ sung ngày 2026-11-15: model local và memory thật

- Thêm Ollama **chỉ trong Docker-in-Docker staging**, image `ollama/ollama@sha256:910d0d8107b538fb0894e63163eb195de0cc7aefcbc666dc62d3b18f71124592`. Model `llama3.2:3b` (Cognee xếp vào nhóm khuyến nghị cho structured graph extraction); manifest SHA256 `a52a4a87c5affc63e344f4974f75bcc5b478b40e641df57d0f40941dfc406c94`, được kiểm tra bởi [`pull-model.sh`](../poc/rbac/pull-model.sh). Không có plugin/MCP hoặc model cài global.
- Hai API, Ollama, Postgres, Neo4j đều healthy. `LLM_PROVIDER=ollama`, endpoint `127.0.0.1:11434`, key giả chỉ để đáp ứng validation của Cognee; không dùng cloud credential.
- [`llm-smoke.py`](../poc/rbac/llm-smoke.py) tạo dataset giả, gọi `remember` foreground với `self_improvement=false`. Hai lượt chạy đều trả `status=completed`, mỗi lượt có 1 data item, graph **2 node/1 edge**, và `recall(CHUNKS)` từ **cả API 28000 và 28002** trả đúng marker trong trường `text` và đúng dataset UUID. Lượt đầu mất **33,7 giây**, lượt model đã nóng **19,5 giây**.
- Chạy lại Bước 1 trong staging mới: `remember` hoàn tất sau **36,1 giây**, graph có **2 node/1 edge**; `recall(CHUNKS)` trên cả API `28000` và `28002` trả đúng marker và dataset UUID.
- Kết quả này chứng minh pipeline `remember → cognify → graph/chunk → recall` hoạt động với một user và một dataset. Restore của graph/vector mới chưa được kiểm tra.

## Bước 2: ACL trên memory thật

[`llm-acl-smoke.py`](../poc/rbac/llm-acl-smoke.py) tạo Owner, Reader, Editor, Outsider và hai dataset có marker riêng. Owner và Editor ghi vào dataset chung bằng UUID; Outsider ghi vào dataset riêng. Cả ba lần `remember` hoàn tất qua Ollama và sinh memory có thể recall. Trên **cả hai API**:

| Kiểm tra | Kết quả |
| --- | --- |
| Không token | `users/me` và recall trả 401 |
| Quyền và danh sách | Owner cấp `read` cho Reader, `read` + `write` cho Editor; danh sách dataset không có tên trùng hoặc dataset ngoài quyền |
| Recall chỉ định UUID | Owner, Reader, Editor đọc được marker chung; Editor đọc được marker do chính mình ghi; Outsider đọc được marker riêng |
| Graph | Người có quyền đọc nhận graph có node; người không quyền nhận 403 |
| Từ chối truy cập | Recall chỉ định UUID ngoài quyền, `remember` của Reader/Outsider vào dataset chung, xóa/chia sẻ của Reader/Editor đều trả 403 |
| Recall không chỉ định dataset | Cả bốn user chỉ nhận chunk thuộc dataset họ thấy; marker riêng của Outsider không lộ cho Owner/Reader/Editor |

Lượt kiểm tra mở rộng với **giới hạn 4 container Neo4j** gặp một HTTP 409 khi recall, lúc handler đang dừng/mở container dataset vì staging đã có hơn bốn dataset. Log ghi nhận kết nối Bolt đã chết; một container cũ thoát mã 137 nhưng `OOMKilled=false`. Retry trả 200. Sau khi đổi **riêng PoC** thành `NEO4J_COMMUNITY_MAX_CONTAINERS=10`, chạy lại toàn bộ script với tổng cộng **7 dataset** và tất cả kiểm tra trên đều đạt, không có 409/5xx hay pipeline lỗi.

Một lượt nữa bổ sung kiểm tra **không trùng tên dataset**; các phép kiểm tra tên, `remember`, ACL, graph và recall chỉ định UUID đã đạt trên API 1. Khi staging tích lũy khoảng **9 dataset**, recall không chỉ định dataset của Owner trên API 1 trả **409**. Log ghi `ServiceUnavailable`: kết nối Bolt tới `localhost:40005` bị từ chối sau khi handler ghi nhận dừng các container idle. Một số container thoát mã 137; chưa chứng minh được do OOM. Lượt này dừng tại lỗi nên các ca còn lại trên API 2 chưa được chạy lại.

Chẩn đoán ngày **2026-11-19** từ mã nguồn trong image Cognee đã pin: `DATABASE_MAX_LRU_CACHE_SIZE` mặc định **6**; graph-engine cache dùng giới hạn này. Khi evict graph engine, `Neo4jCommunityAdapter.close` gọi `stop_container_for_url`, dừng container dataset. Vì vậy chỉ nâng `NEO4J_COMMUNITY_MAX_CONTAINERS` lên 10 vẫn để cache dừng container trong lúc recall quét nhiều dataset; cơ chế này khớp với log của lần lỗi, dù chưa phải kiểm chứng đầy đủ mọi nguyên nhân có thể gây 409.

Đặt **riêng staging** `DATABASE_MAX_LRU_CACHE_SIZE=12`, giữ giới hạn **10** container, dựng lại Docker-in-Docker sạch và chạy lại: Bước 1 `remember` hoàn tất **40,1 giây**, graph **2 node/1 edge**, hai API recall đúng marker. Sau đó [`llm-acl-smoke.py`](../poc/rbac/llm-acl-smoke.py) tạo 7 dataset giả cùng 2 dataset có memory thật, tổng cộng **10 dataset** tính cả dataset Bước 1. Toàn bộ ca trong bảng trên đạt trên **cả API 28000 và 28002**: 401 không token, 403 ngoài quyền, recall/graph có quyền 200, không trùng tên/UUID, Owner và Editor ghi bằng UUID, recall không nêu dataset chỉ trả marker trong quyền. Không có 409/5xx trong lượt này; cả 10 graph container vẫn chạy và log hai API không có thông báo dừng container idle. Đây là một lượt xác nhận ở 10 dataset, chưa thay cho thử nghiệm churn và số đo tài nguyên Bước 4.

## Bước 3: thu hồi quyền và failover

Lượt đầu của [`revoke-failover-smoke.py`](../poc/rbac/revoke-failover-smoke.py) đạt phần thu hồi `write` và `read`: token cũ vẫn xác thực 200, nhưng thao tác đã bị thu hồi trả 403 trên cả hai API; quyền `read` còn lại vẫn hoạt động sau khi thu hồi `write`. Khi dừng API 1, API 2 recall trả **409** sau 120 giây. Graph container của dataset chuyển `Exited (0)` và log Neo4j ghi nhận shutdown đúng lúc API 1 dừng. Mã nguồn image Cognee gọi `stop_container_for_url` khi graph adapter đóng; mỗi API có cache riêng nhưng dùng cùng graph container, nên một API đóng cache có thể làm gián đoạn API còn lại.

Image staging được vá tại [`patch-community-adapter.py`](../poc/rbac/patch-community-adapter.py): `NEO4J_COMMUNITY_STOP_ON_CLOSE=false` khiến việc đóng adapter chỉ đóng driver, không dừng container dùng chung. Script vá kiểm tra đúng đoạn mã trong image đã pin và làm build thất bại nếu upstream thay đổi. **Image production không được vá.** Với image PoC đã vá, Bước 3 chạy lại đạt: grant có hiệu lực ở cả hai API; sau revoke token còn hạn bị chặn đọc/ghi đúng quyền; khi API 1 dừng, API 2 vẫn recall Owner/Editor, trả 403 cho Reader/Outsider, xử lý `remember → cognify` của Editor và áp dụng revoke `write`; sau khi API 1 khởi động lại, hai API cùng thấy marker mới và cùng chặn quyền đã thu hồi.

Sau Bước 3, chạy lại [`llm-smoke.py`](../poc/rbac/llm-smoke.py) đạt **2 node/1 edge** và recall đúng marker trên hai API; chạy lại bài ACL Bước 2 với 5 dataset giả, cùng 2 dataset Bước 3 và 1 dataset Bước 1, tổng **10 dataset**. Toàn bộ ca 200/401/403, graph, tên/UUID và recall có/không chỉ định dataset đạt trên cả hai API; log lượt này không có 409 hoặc thông báo dừng container idle. Bản vá tắt cơ chế tự dừng theo cache, nên Bước 4 phải thử riêng giới hạn container và chi phí RAM trước khi đề xuất dùng lâu dài.

## Backup và restore

1. Dừng hai container Neo4j theo dataset và toàn bộ Compose, sau đó chụp **5 volume**: Postgres, Cognee storage, Neo4j base và 2 volume Neo4j theo dataset. Dùng [`backup-volumes.sh`](../poc/rbac/backup-volumes.sh); archive khoảng 71 MiB, có `SHA256SUMS` và `.env` riêng tư.
2. Chép archive ra host rồi trở vào daemon tạm, xóa container/volume PoC, khôi phục 5 volume từ archive. `sha256sum -c` đạt cho cả 5 archive.
3. **Volume chưa đủ:** lần mở graph đầu trả 500 vì Cognee yêu cầu container có đúng tên, port Bolt và password tương ứng với hàng `dataset_database` trong Postgres. Container metadata Docker đã bị mất khi xóa daemon.
4. Chạy [`recreate-containers.py`](../poc/rbac/recreate-containers.py) trong API container để đọc metadata đã restore, giải mã password bằng `NEO4J_ENCRYPTION_KEY`, và `docker create` lại container theo dataset với cùng port, volume, label. Sau đó [`verify-restore.py`](../poc/rbac/verify-restore.py) đạt trên **cả hai API**: dataset, data item, ACL 403 và graph marker đều còn nguyên.

Một volume Neo4j theo dataset dùng khoảng **516 MiB chưa nén** ngay cả với một node. Neo4j base cũng khoảng 516 MiB; Postgres khoảng 79 MiB, Cognee storage khoảng 65 MiB trong PoC này. Giới hạn `NEO4J_COMMUNITY_MAX_CONTAINERS=4` đã làm dừng các container ít dùng khi các lượt thử liên tiếp tạo hơn bốn dataset. Đây là cơ chế giới hạn của handler; cần đo RAM, startup và độ ổn định với 2–10 người cùng số dataset dự kiến. Giới hạn 10 hiện chỉ là cấu hình staging để tránh churn trong Bước 2, chưa phải khuyến nghị production.

## Kết luận và bước tiếp theo

Phương án `neo4j_community` **có thể cô lập ACL/graph với hai API** trong staging. Backup có thể phục hồi khi mang theo cả volume, `.env`, metadata Postgres và bước tái tạo container. Quy trình production hiện tại chỉ sao lưu ba volume cố định, nên **chưa bao phủ** graph theo dataset.

Trước khi chọn backend OSS này cho production, cần: (1) đo tài nguyên với số dataset dự kiến và lỗi 409 khi handler chủ động dừng/mở container; (2) hoàn thiện backup/restore có kiểm tra container metadata và port conflict, không phụ thuộc Docker-in-Docker; (3) quyết định có chấp nhận bản vá PoC và quyền Docker socket của API hay cần backend/kiến trúc khác. Nếu các tiêu chí này không đạt, quay lại cổng quyết định backend trong [kế hoạch](./shared-access-plan.md). Chưa triển khai RBAC trên production.
