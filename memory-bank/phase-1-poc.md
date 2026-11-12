# Giai đoạn 1: PoC ACL với Neo4j Community

**Ngày thực hiện:** 2026-11-13.
**Trạng thái:** kiểm thử ACL, cô lập graph và cold restore trên staging đạt; **chưa đạt cổng Giai đoạn 1** vì chưa chạy `cognify`/recall với dữ liệu được lập chỉ mục. Chưa thay đổi production.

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

PoC không có `LLM_API_KEY`/`OPENAI_API_KEY`. `add` chỉ lưu data item, không tạo graph/chunk có thể tìm; recall của user có quyền trả 404 `NoDataError`. Chưa kiểm chứng kết quả recall thực tế, graph traversal từ pipeline, hoặc quyền sau khi thu hồi grant.

## Backup và restore

1. Dừng hai container Neo4j theo dataset và toàn bộ Compose, sau đó chụp **5 volume**: Postgres, Cognee storage, Neo4j base và 2 volume Neo4j theo dataset. Dùng [`backup-volumes.sh`](../poc/rbac/backup-volumes.sh); archive khoảng 71 MiB, có `SHA256SUMS` và `.env` riêng tư.
2. Chép archive ra host rồi trở vào daemon tạm, xóa container/volume PoC, khôi phục 5 volume từ archive. `sha256sum -c` đạt cho cả 5 archive.
3. **Volume chưa đủ:** lần mở graph đầu trả 500 vì Cognee yêu cầu container có đúng tên, port Bolt và password tương ứng với hàng `dataset_database` trong Postgres. Container metadata Docker đã bị mất khi xóa daemon.
4. Chạy [`recreate-containers.py`](../poc/rbac/recreate-containers.py) trong API container để đọc metadata đã restore, giải mã password bằng `NEO4J_ENCRYPTION_KEY`, và `docker create` lại container theo dataset với cùng port, volume, label. Sau đó [`verify-restore.py`](../poc/rbac/verify-restore.py) đạt trên **cả hai API**: dataset, data item, ACL 403 và graph marker đều còn nguyên.

Một volume Neo4j theo dataset dùng khoảng **516 MiB chưa nén** ngay cả với một node. Neo4j base cũng khoảng 516 MiB; Postgres khoảng 79 MiB, Cognee storage khoảng 65 MiB trong PoC này. Giới hạn `NEO4J_COMMUNITY_MAX_CONTAINERS=4` đã làm dừng các container ít dùng khi các lượt thử liên tiếp tạo hơn bốn dataset. Đây là cơ chế giới hạn của handler; cần đo RAM, startup và độ ổn định với 2–10 người cùng số dataset dự kiến.

## Kết luận và bước tiếp theo

Phương án `neo4j_community` **có thể cô lập ACL/graph với hai API** trong staging. Backup có thể phục hồi khi mang theo cả volume, `.env`, metadata Postgres và bước tái tạo container. Quy trình production hiện tại chỉ sao lưu ba volume cố định, nên **chưa bao phủ** graph theo dataset.

Trước khi chọn backend OSS này cho production, cần: (1) có LLM hoặc model local phù hợp để chạy `cognify` và kiểm tra recall có nội dung qua cả hai API; (2) kiểm tra quyền sau thu hồi grant và hành vi khi một API dừng; (3) đo tài nguyên với số dataset dự kiến; (4) hoàn thiện backup/restore có kiểm tra container metadata và port conflict, không phụ thuộc Docker-in-Docker. Nếu các tiêu chí này không đạt, quay lại cổng quyết định backend trong [kế hoạch](./shared-access-plan.md). Chưa triển khai RBAC trên production.
