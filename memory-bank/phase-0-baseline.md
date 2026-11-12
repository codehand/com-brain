# Giai đoạn 0: kiểm kê và diễn tập restore

**Ngày thực hiện:** 2026-11-12.
**Trạng thái:** kiểm kê, backup và diễn tập restore hoàn tất; staging PoC đã bắt đầu. Vẫn cần xác nhận nguồn dữ liệu gốc và ma trận quyền thật trước khi cutover.

## Đầu vào đã chốt

- Dịch vụ phục vụ **2–10 người trong một nhóm**.
- Chỉ truy cập **trên máy này** trong giai đoạn đầu.
- **Ưu tiên mã nguồn mở**; hiện chưa có Neo4j Enterprise/Aura. Vì vậy đề xuất dùng Neo4j Enterprise/Aura trong plan chưa thể là mặc định triển khai. Giai đoạn staging phải đánh giá backend OSS đủ khả năng cô lập theo dataset và giữ hai API instance.
- Chính sách quyền mục tiêu vẫn là Owner/Editor/Reader theo dataset như [concept](./shared-access-concept.md); chưa bật xác thực hoặc ACL trên production.

## Hiện trạng production

| Thành phần | Kết quả |
| --- | --- |
| Service | 2 API, MCP, UI, UI proxy, Postgres và Neo4j đều healthy trước và sau backup |
| Cognee | `1.6.7-local`, image đã pin bằng digest |
| Postgres / pgvector | `17.11` / `0.8.7` |
| Neo4j | `5.26.33 Community`, 46 node |
| Datasets | 2 dataset, cùng một owner |
| Data tại thời điểm backup | 5 mục `.txt`, phân bố 2 và 3; cả 5 đã hoàn tất add/indexing/cognify pipeline |
| Người dùng / nhóm quyền | 1 user, 0 tenant, 0 role; 8 ACL row hiện có nhưng access control đang tắt |
| Volume chưa nén | Postgres 65 MiB; Neo4j 516 MiB; Cognee storage 812 MiB (xấp xỉ) |

Chi tiết dataset ID, tên, owner ID và số mục được lưu riêng trong `backups/20261112T042321Z/dataset-inventory.csv` (Git bỏ qua; quyền file `0600`). Không đưa nội dung memory hoặc credential vào repo.

## Backup và restore đã kiểm chứng

- Chạy đúng `./scripts/backup.sh`; script dừng stack trong lúc chụp ba volume rồi khởi động lại. Backup mới: `backups/20261112T042321Z/` (khoảng 730 MiB, quyền thư mục `0700`). Thư mục này chứa `.env`, cần giữ riêng tư.
- `postgres.tar.gz`, `neo4j.tar.gz`, `storage.tar.gz` đều qua `gzip -t` và `sha256sum -c`; manifest nằm trong `SHA256SUMS` cạnh archive.
- Dựng một Docker daemon tạm tách biệt bằng Docker-in-Docker, copy backup vào đó và chạy **nguyên bản** `scripts/restore.sh .`. Script kết thúc mã 0; cả 7 service của bản restore đều healthy.
- Bản restore có 2 dataset, 5 data item, 1 user và 46 node Neo4j, khớp production. Cả API 1 và API 2 trả `health=healthy`; Cognee MCP `recall(CHUNKS)` tìm lại được quyết định phân quyền đã lưu trong dataset `m-com-brain`.
- Daemon tạm và image Docker-in-Docker đã được dọn sau kiểm tra. Production hiện vẫn healthy. Không đổi cờ `ENABLE_BACKEND_ACCESS_CONTROL` hoặc `REQUIRE_AUTHENTICATION`, không di chuyển dữ liệu.
- Sau backup, phạm vi 2–10 người/một nhóm/local/ưu tiên OSS được ghi thêm vào Cognee và đọc lại thành công. Production hiện có 6 data item; bản backup đã kiểm chứng là snapshot trước ghi chú bổ sung này. Cùng quyết định đã được ghi trong tài liệu concept của repo.

## Việc còn lại để đóng Giai đoạn 0

1. Xác nhận nguồn gốc của 5 mục text có thể ingest lại hay phải bảo toàn bằng export/import. Không xóa hoặc ingest lại trước khi chốt.
2. Lập ma trận ai là Owner/Editor/Reader cho mỗi dataset khi có danh sách người dùng thật. Tránh đưa email hoặc credential vào Git.
3. Chốt hướng PoC OSS ở staging. `neo4j_community` có trong image Cognee hiện tại nhưng vận hành một container và volume cho mỗi dataset. Mã nguồn của handler dùng Docker CLI và lưu Bolt URL dạng `bolt://localhost:<port>` (port được publish trên Docker host), trong khi hai API hiện chạy trong container riêng; vì vậy cấu hình Compose hiện tại không thể dùng nguyên trạng. Các volume mới cũng chưa nằm trong `scripts/backup.sh`. Cần kiểm tra cách cấp quyền Docker, đường mạng, chi phí tài nguyên, hành vi hai API instance và backup/restore trước khi chọn nó.

Sau ba việc trên, bắt đầu Giai đoạn 1 của [kế hoạch](./shared-access-plan.md): dựng staging tách biệt và kiểm thử cô lập với hai user/dataset.
