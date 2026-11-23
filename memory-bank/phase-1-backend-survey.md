# Giai đoạn 1: sàng lọc graph backend OSS thay thế

**Ngày:** 2026-11-22; cập nhật 2026-11-23. **Trạng thái:** sàng lọc mã nguồn của image Cognee production `1.6.7-local` (revision `8853378eae5366addb064e758e560a456146ae1a`); [`postgres_graph_shared` đã qua gate tương thích và failover ngắn](./phase-1-pggraph-compatibility.md) cùng [gate capacity/restore staging](./phase-1-pggraph-capacity-restore.md). [Review production-readiness](./phase-1-pggraph-readiness.md) và [vòng hardening staging](./phase-1-pggraph-hardening.md) kết luận **chưa chọn** backend này cho production vì còn điểm chặn. Chưa thay đổi production. [Cổng trước](./phase-1-decision.md) đã loại cấu hình `neo4j_community` hiện tại.

## Yêu cầu không thay đổi

- Hai Cognee API dùng chung một backend, 2–10 người trong một nhóm, cô lập graph/vector theo dataset UUID và áp dụng cùng ACL trên hai API.
- Không cấp Docker socket hoặc quyền root quản lý container cho API; giữ bí mật ngoài Git, không cài MCP/plugin global.
- `remember → cognify → recall(CHUNKS)` với nội dung thật; Owner/Editor/Reader/Outsider, revoke token còn hạn, truy vấn không nêu dataset, failover và restore trên daemon mới phải đạt.
- Không OOM hoặc 409/500 ngoài chủ ý tại 2/4/10 dataset; RAM PoC không vượt 80% giới hạn Docker kéo dài. **Ngưỡng disk mới cho PoC sau 2026-11-22:** giữ ít nhất **50 GiB trống** trên host sau khi tạo dataset, backup và restore. Trước restore, dung lượng trống phải lớn hơn **50 GiB + dung lượng giải nén dự kiến của các volume + kích thước archive**. Ghi `df` trước/sau mỗi mốc; dừng tạo dữ liệu hoặc restore nếu phép tính không đạt. Đây là reserve tuyệt đối cho máy local, thay cho mốc 20% của lượt PoC cũ.

## Ứng viên có trong image đang chạy

| Handler | Cách cô lập theo mã nguồn image | Sàng lọc ban đầu |
| --- | --- | --- |
| `postgres_graph_shared` | Schema `ds_<dataset_id>` trong Postgres chính; adapter cố định `search_path` theo schema. Hai API có thể cùng kết nối một service; không cần Docker socket. | **Thử tương thích đầu tiên**, nhưng adapter `postgres_demo` ghi rõ *not production-ready*. Kiểm tra tính đúng, query/graph traversal, pool kết nối, tải và mức công việc hardening trước khi xem là ứng viên production. |
| `postgres_graph` | Database Postgres riêng theo dataset, cùng adapter graph demo. | Thử thứ hai nếu schema chung có vấn đề ACL/cô lập; đo thêm số database, kết nối và backup. Vẫn chịu cảnh báo demo. |
| `ladybug`/`kuzu` | File database theo dataset dưới system storage; xóa dataset cần đóng engine và dọn lock/WAL. | Chỉ thử gate khóa file/ghi đồng thời từ hai API trước. Chưa có bằng chứng hai process dùng chung file an toàn. |
| `turso_graph` | File SQLite/Turso local theo dataset với đường dẫn tuyệt đối. | Tương tự: kiểm tra hai API/lock file; handler hiện tại không cấu hình một graph server chung. |
| `neo4j_community` | Container và volume Neo4j theo dataset. | Đã đánh giá và không đạt cổng vận hành; không lặp lại nếu chưa đổi kiến trúc hoặc sửa lỗi vòng đời/quyền Docker. |

`postgres_demo/adapter.py` trong image có cảnh báo demo rõ ràng. Cùng adapter này dùng một advisory lock cho mọi graph write trên mỗi Postgres database và mặc định pool tối đa 22 kết nối **cho mỗi dataset/engine**; cần đo giới hạn Postgres khi có hai API và 10 dataset. Đây là dấu hiệu cần kiểm tra, chưa phải kết quả benchmark. Các nhận định về handler ở bảng là từ source image đang chạy, không phải chứng minh runtime.

## Vòng thử kế tiếp: `postgres_graph_shared`

1. **Chuẩn bị:** đo dung lượng host trước khi dựng staging; hiện còn **87 GiB/460 GiB (~18,9%)**. Với reserve mới 50 GiB, ngân sách tăng trưởng tạm thời ban đầu là tối đa **37 GiB**; kiểm tra lại trước từng bước nặng, nhất là lúc giữ cả daemon cũ, archive và daemon restore. Dựng Docker-in-Docker riêng, dữ liệu và secret giả, pin image/model; hai API không gắn Docker socket.
2. **Gate tương thích ngắn:** hai API healthy; tạo hai dataset UUID từ hai user; Owner và Editor `remember/cognify`, hai API cùng recall được chunk và graph đúng dataset; kiểm tra Reader/Outsider nhận 401/403, truy vấn không nêu dataset không rò marker. Kiểm tra các graph query mà UI/API/MCP thực dùng, không chỉ `GET /graph`.
3. **Gate chia sẻ và lỗi:** ghi đồng thời vào hai dataset qua hai API; dừng/khởi động lại API 1 và Postgres theo bài failover; kiểm tra revoke với token còn hạn, retry sau lỗi, không sinh dataset trùng tên hoặc kết nối stale. Ghi số kết nối Postgres, lock wait và lỗi 5xx.
4. **Gate dữ liệu và vận hành:** backup lạnh, restore vào daemon mới, so UUID/user/grant/data/graph/vector/recall trên hai API; đo cold start, RAM, disk và độ trễ tại 2/4/10 dataset, kể cả khi một API hoặc backend khởi động lại. Kiểm tra lại các bước trước sau mỗi gate.
5. **Cổng production-readiness:** dù các test đạt, chưa tự động chấp nhận adapter demo. Rà chức năng graph bắt buộc, migration, failure/recovery, giới hạn query và chi phí hardening/duy trì upstream. Nếu không có đường hardening khả thi, thử `postgres_graph` để so sánh; nếu cả hai vẫn chỉ phù hợp demo, chuyển sang thiết kế adapter cho graph server OSS khác hoặc review lại ràng buộc kiến trúc.

**Đầu ra cần review:** bảng kết quả từng gate với lệnh, image digest, dataset count, RAM/disk/kết nối, lỗi và kết luận **đạt/không đạt**; đề xuất backend hoặc quyết định dừng. Không bắt đầu Giai đoạn 2 trước khi một phương án qua cổng dữ liệu, bảo mật và vận hành.
