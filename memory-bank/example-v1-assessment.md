# Đánh giá example v1 và quyết định mở rộng

Ngày 2026-11-25. Phạm vi là service riêng cho dataset
`169b69f8-901a-521d-bc14-f6483c8d072c`, trên một máy. Stack memory cũ và
hai dataset khác không được chuyển sang service này.

## Kết quả theo goal

| Tiêu chí | Kết quả và bằng chứng |
| --- | --- |
| F02–F08, không còn write chưa rõ | Bảy fact có receipt `completed`; Reader MCP và hai API đối chiếu count 11, ID, marker và source commit. Batch F09–F25 cũng hoàn tất: count 28, 16 receipt `completed`, F17 `reconciled_completed` theo exact name/ID sau khi backup cắt ngang. Không replay F01 hoặc F17. Manifest và kết quả `verify` nằm trong repo `example-backend-server-v1/docs/memory-ingest/`. |
| Gate image `sdk55-f01` | Ba lượt tải 10 user: 2.822 request, 186 write có receipt, 0 lỗi/unknown/pool timeout. Bốn ca fault sau commit và rollback chậm đạt. Restore backup F01 trên clone, cognify thành công, giữ bốn ID. [Chi tiết gate](./example-v1-sdk55-gate.md). |
| Owner/Editor/Reader qua UI, API, MCP | API hai instance và MCP riêng xác nhận read/write/delete/share đúng role, Reader write 403. UI clone: Editor thêm text, Reader đọc; Reader thêm/xóa và Editor xóa 403; Owner xóa dataset thử 200. UI production sau vá: Reader đăng nhập, thấy 28 item và không còn nút Delete. Adapter quyền UI kiểm bằng ba role với các permission `read,write,delete,share` / `read,write` / `read`. |
| Backup, monitor, API 1 dừng | Backup lạnh count 28 có manifest SHA256; restore vào clone riêng 18300/18302 giữ đủ 28 ID, Reader CHUNKS tìm F01–F25 và graph context tìm F01/F25. Job backup launchd chạy thật, exit 0, tạo bản count 28 mới. Monitor 5 phút chạy thật, nhánh lỗi/hồi phục được kiểm. Dừng API 1 trên production: gateway, UI, Reader MCP vẫn đọc count 28; API 1 lên lại healthy. Clone đã kiểm Editor write qua gateway lúc API 1 dừng và hai API thấy cùng kết quả khi phục hồi. |

## Đánh giá tổng thể

Service **đạt gate cho một dataset trên localhost**. Dữ liệu được viết có
manifest, receipt và đối chiếu; fault và restore được chạy trên bản sao tách
biệt; ACL do backend thực thi; gateway duy trì đọc khi một tiến trình API dừng.
Backup và health check có lịch chạy và log trong thư mục riêng tư. Hai API
production hiện `COMPLETED`, count 28 và cùng danh sách ID.

Quyết định mở rộng thành service memory dùng chung hiện là **NO-GO**:

1. Hai API và gateway cùng host, dùng một PostgreSQL và một storage volume.
   Failover API không bảo vệ khỏi lỗi host, DB hoặc mất cả hai API. Backup mới
   chỉ nằm trên máy này; chưa có bản sao ngoài host và diễn tập phục hồi ngoài
   host theo RPO/RTO.
2. Backend graph vẫn là bản vá `postgres_demo` do project tự duy trì. Gate
   hiện tại đo tối đa 10 user trên staging và phạm vi một dataset production;
   chưa chứng minh cô lập, dung lượng, fault và nâng cấp với nhiều dataset thật
   cùng các nhóm quyền.
3. Frontend UI chính thức không có endpoint quyền local mà nó kỳ vọng. Service
   này vá bundle JavaScript của image pin và ánh xạ đúng ba email production;
   cần chuyển sang sửa source hoặc một adapter UI được duy trì trước khi tăng
   user/dataset. Owner/Editor của image UI vá mới chưa được thao tác lại trên
   production; bằng chứng thao tác UI đầy đủ là trên clone trước bản vá. Nhãn
   `Local User` trong menu còn sai về mặt hiển thị.
4. Stack cũ và MCP HTTP cũ vẫn chạy theo cấu hình một người dùng, chưa cutover
   hoặc giới hạn thành read-only. Không dùng nó như ingress chung có ACL.
5. Backup định kỳ có thể bị từ chối an toàn khi batch ingest giữ khóa; monitor
   sẽ báo backup quá 24 giờ. Write thủ công ngoài `ingest.py` cần cửa sổ yên
   lặng, và write mất receipt qua failover vẫn phải đối chiếu trước khi retry.

Để mở rộng, ưu tiên: backend/UI quyền được duy trì ở source; backup ngoài host
và diễn tập restore với RPO/RTO; kiểm fault và ACL nhiều dataset/người dùng;
đóng đường MCP cũ trước cutover. Giữ image và service một dataset hiện tại
trong khi làm các bước đó.
