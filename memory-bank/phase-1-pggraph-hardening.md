# PostgreSQL shared-schema graph: vòng hardening staging

**Ngày:** 2026-11-23. **Kết quả:** các bản vá PoC và bài thử dưới đây **đạt trên staging**, nhưng backend vẫn **NO-GO cho production**. Không sửa production, không cài MCP/plugin global. Toàn bộ user, dataset, marker và secret thử nghiệm là giả.

## Thay đổi chỉ trong PoC

- [`Dockerfile.hardening`](../poc/postgres-graph/Dockerfile.hardening) build từ Cognee image digest `84584eade25cd9526ef4fe8dd550be69fb974fb1083bde9e498da451fad0dfc6`. [`patch.py`](../poc/postgres-graph/hardening/patch.py) kiểm SHA256 từng file upstream và từ chối build nếu source thay đổi; build context dùng `.dockerignore` để không gửi `.env`/archive. Image staging sau build có ID `sha256:58fc913f4798f5a4520504ae39181c7d3d392df8d94ea16a650b4445b480b9ba`.
- Migration provenance dùng `to_regclass(:table_name)` theo `search_path` của dataset thay vì cố định `public`; graph write advisory lock dùng `hashtext(current_schema())` để các schema khác nhau không chặn nhau. Đây là bản vá project-local trên source image, chưa upstream.
- Tách pool: relational **2 + 2 overflow**, graph **1 + 1**, vector **1 + 0** cho mỗi engine. Trần cấu hình của hai API × 10 dataset là khoảng **68 kết nối** cho các pool relational/graph/vector đang xét, chưa tính mọi kết nối phụ. Postgres `max_connections=100`, `statement_timeout=30s`. Lần thử `POOL_ARGS=1/0` chung cho cả ba loại đã làm startup timeout sau 20 giây; đã bỏ cấu hình đó và dựng staging sạch.
- `GET /datasets/{id}/graph` kiểm số node/edge trước khi đọc toàn graph; giới hạn PoC **2.000 node / 4.000 edge**, vượt ngưỡng trả HTTP 413. Đây là guard cho endpoint UI, chưa phải pagination/snapshot nhất quán cho mọi đường export hoặc query.

## Bằng chứng runtime

| Bài thử | Kết quả |
| --- | --- |
| Migration trên filler schema `ds_<UUID>` | Drop 8 provenance column ở hai bảng, chạy upgrade, chạy lại idempotent, downgrade và upgrade lần nữa: **đạt**. Bài này gọi migration function trực tiếp trên schema rỗng; staging cũng có `public.graph_node`, nên chưa chứng minh full runner/version stamp trên bản dữ liệu pre-provenance có nội dung. |
| UI guard | Unit path xác nhận không gọi full graph khi vượt cap. Sau đó chèn 2.001 node giả vào filler schema: GET graph trên **cả hai API** trả **413**; graph nhỏ vẫn trả **200**. |
| 10 writer graph giả lập, mỗi transaction giữ lock 0,7 giây | Trước vá lock: mỗi API chạy 5 writer mất tối đa **7,047 giây**, chờ lock tối đa **6,338 giây**, quan sát tối đa **7** waiter advisory. Sau vá: tối đa **1,416 giây**, chờ tối đa **0,711 giây**, không thấy waiter advisory trong các mẫu. Hai writer trùng schema vẫn tuần tự. Max connection quan sát **37 trước / 15 sau** ở hai trạng thái cache khác nhau, không dùng như so sánh trực tiếp pool. Đây là tải graph trực tiếp, chưa phải 10 người gọi `remember` đồng thời. |
| Memory thật và ACL ở 10 dataset | Owner/Editor/Reader/Outsider, `remember/cognify`, `CHUNKS`, graph UI, truy vấn không nêu dataset và 401/403 trên hai API: **đạt**. Hai `remember/cognify` đồng thời trên hai dataset cũng đạt graph/vector recall ở cả hai API. Ảnh chụp mốc 10: **29/100** kết nối Postgres, RSS toàn PoC **4.154,2 MiB**, host còn **86,7 GiB**, không OOM/restart bất thường. |
| Ngắt Postgres giữa graph write | Giữ graph advisory lock, cho một request `remember` thật chờ lock, rồi kill Postgres. Request trả **409**; Postgres và hai API tự healthy lại, không restart API. Retry cùng marker trả **200/completed**. Hai API tìm **1 CHUNKS + 1 GRAPH_COMPLETION** match; dataset có **4 data item** (hai item gốc, một concurrent smoke, một retry), phù hợp với request lỗi không để lại item. ACL/graph verifier sau lỗi đạt. Đây là một điểm lỗi có kiểm soát, chưa bao phủ toàn pipeline. |
| Backup/restore image vá trên daemon mới | Backup lạnh 10 dataset: archive **89.814.937 byte**, SHA256 `403cb0b72eb72210b3b94bbecd07548475e9abbfe8ed0877b2d9b945047d1140`; preflight còn **95,74 GiB**, yêu cầu **50,32 GiB**. Restore hai volume, build lại image vá, kéo model đúng manifest digest, so 10 UUID/schema/vector database: **đạt**. `verify-restore.py --post-restore-write`, graph context và revoke/failover sau restore đều đạt trên hai API. Helper cài fixture ban đầu tạo file rỗng do thiếu `-i` ở lớp Docker ngoài; đã sửa và thêm kiểm SHA256 sau copy rồi verifier đạt. Bài failover tạo dataset thứ 11; ảnh chụp cuối còn **86,4 GiB**, RSS **4.057,9 MiB**, 29/100 kết nối, không OOM/restart bất thường. |

## Việc còn thiếu trước quyết định production

1. Adapter upstream vẫn đánh dấu `postgres_demo` là demo. Bản vá project-local tạo nghĩa vụ duy trì fork, pin source và chạy kiểm thử lại ở mỗi lần nâng cấp; chưa có cam kết hỗ trợ upstream.
2. Bài mô phỏng đã kiểm chứng rollback DDL và retry. Bài restore từ image chính thức đã kiểm chứng nâng cấp Cognee `1.2.2` trước provenance và Cognee `1.5.3` có shared schema lên `1.6.7-local`. Hai đường giữ nguyên bố trí lưu trữ của nguồn. [Diễn tập runner](./phase-1-pggraph-migration-runner.md) · [Nâng cấp từ backup thật](./phase-1-pggraph-real-image-upgrade.md)
3. Bản vá JWT đã gỡ lỗi pool và replay sau lần ghi đã hoàn tất giữ nguyên ID. Đo từng pha tái hiện p95 `remember` trên cùng dataset ở 106,12 giây và phát hiện hai API có thể xử lý trùng item. Với điều phối qua PostgreSQL, cả ba lượt 10 người đều đạt, p95 ghi cao nhất 46,77 giây và số lượt gọi model giảm từ 21 xuống 12. Hai ca gián đoạn lúc đang chờ ghi graph đều phục hồi đủ dữ liệu. Ca SIGKILL còn phiên graph cũ trong hàng chờ sau bàn giao khóa điều phối, cần xác nhận cơ chế thu hồi phiên này trước khi đóng cổng. Còn các bài graph lớn, tải dài hơn và race giữa count và full-read ở UI. [Đo từng bước của remember](./phase-1-pggraph-remember-profile.md) · [Điều phối cognify](./phase-1-pggraph-cognify-coordination.md) · [Ca gián đoạn](./phase-1-pggraph-cognify-faults.md)
4. Thử thêm lỗi ở các điểm graph/vector/relational, xóa dataset đồng thời hai API, retry và orphan cleanup. Lượt kill Postgres hiện tại trả 409 rồi retry thành công, không chứng minh mọi lỗi đều tự phục hồi.

**Cổng:** tiếp tục PoC hardening có kiểm soát hoặc so sánh backend OSS khác; chưa chuyển production và chưa bắt đầu Giai đoạn 2.

Sau khi hoàn tất kiểm chứng, daemon DIND staging đã dừng và `.env`, archive chứa fixture/secret giả cùng log tạm được xóa khỏi host. Worktree còn source, script và tài liệu PoC để review; các thay đổi chưa commit.
