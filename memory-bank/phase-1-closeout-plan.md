# Kế hoạch tiếp theo: đóng Giai đoạn 1

**Ngày lập:** 2026-11-13. **Trạng thái:** đề xuất để review; chưa dựng lại staging hoặc đổi production.

## Mục tiêu và giới hạn

Chứng minh `neo4j_community` đáp ứng truy vấn memory có nội dung, phân quyền và khôi phục dữ liệu với **hai API** trước khi chọn backend cho dịch vụ chung. Dùng 2–10 người trong một nhóm, chỉ trên máy này và ưu tiên OSS như đã chốt. Chỉ dùng dữ liệu giả trong Docker daemon tách biệt; không cài MCP/plugin global cho Codex/Claude, không dùng credential production và không đổi stack production.

[PoC trước](./phase-1-poc.md) đã xác nhận ACL trên API, cô lập graph bằng node chèn trực tiếp và cold restore sau khi tái tạo container. Còn thiếu `cognify`/recall với graph và vector do pipeline tạo, thử thu hồi quyền, failover, đo tài nguyên và một runbook restore có kiểm tra port/container metadata. Tài nguyên hiện thấy: Docker daemon được cấp khoảng **20 GiB RAM, 7 CPU**; filesystem host còn khoảng **75 GiB**. Mỗi dataset Neo4j trong PoC dùng khoảng **516 MiB chưa nén** ngay cả khi gần như rỗng.

## Thứ tự thực hiện

| Bước | Việc cần làm | Bằng chứng để hoàn tất |
| --- | --- | --- |
| 1. Model local và staging tái lập | Dựng lại PoC trong Docker-in-Docker; thêm một dịch vụ LLM OSS chỉ ở staging. Thử model nhỏ có khả năng trả cấu trúc mà Cognee cần, ưu tiên cỡ 3B; pin image và ghi tên/digest model. Xác minh Cognee gọi được model bằng cấu hình Ollama/OpenAI-compatible thực tế trước khi chạy bài kiểm thử quyền. Nếu model nhỏ không tạo graph hợp lệ, thử một model lớn hơn trong giới hạn RAM đã đo. | Hai API healthy; một `remember` mẫu hoàn tất `cognify`, sinh node và chunk; không cần khóa cloud hoặc cài gì global. |
| 2. Memory thật và ACL | Tạo Owner, Editor, Reader, Outsider; hai dataset có marker nội dung khác nhau. Owner và Editor ghi bằng **dataset UUID**, đợi pipeline hoàn tất; chạy `recall(CHUNKS)` và graph query trên cả API 1/2, với và không chỉ định dataset. Thử Reader ghi/xóa/chia sẻ, Outsider đọc/ghi, và kiểm tra không sinh dataset trùng tên. | Người có `read` tìm được đúng marker; người không quyền bị 403 khi nhắm UUID; truy vấn không nêu dataset không trả marker ngoài quyền. Không có 5xx/409 bất thường, trạng thái pipeline không lỗi. |
| 3. Thu hồi và failover | Thu hồi `read`/`write` trên dataset thử nghiệm và gọi lại bằng token còn hạn qua cả hai API. Dừng API 1, lặp lại các ca đọc/ghi/403 trên API 2; khởi động API 1 và kiểm tra chính sách vẫn nhất quán. | Grant mới có hiệu lực trên cả hai API; sau revoke request mới bị chặn; API 2 hoạt động đúng khi API 1 dừng. |
| 4. Dung lượng và độ ổn định | Đo cold start, lần truy vấn đầu, RAM và disk khi có 2, 4 rồi 10 dataset; lặp lại truy vấn khi handler dừng/mở container theo giới hạn 4. Kiểm tra Neo4j base trong Compose có thật sự cần. Ghi port Bolt, lỗi port conflict, container OOM/restart và tác động của việc hai API dùng Docker socket quyền root. | Có bảng số liệu và ước tính cho 2–10 người; không OOM, mất data hoặc lỗi quyền khi container được đánh thức lại. Đề xuất giới hạn dataset/concurrency và cấu hình tài nguyên có căn cứ. |
| 5. Backup/restore hoàn chỉnh | Nâng script PoC để lưu manifest các volume **và** thông tin cần tái tạo container, kiểm tra archive/hash, `.env` và port trước khi restore. Restore vào Docker daemon mới; xác minh user, grant, data item, graph, vector/recall, dataset UUID trên cả hai API. Thử một ca port đang bị chiếm: script phải dừng với lỗi rõ, không ghi đè volume hoặc làm sai dữ liệu. | Một lệnh backup và một quy trình restore lặp lại được; cùng marker được recall sau restore; không có secret trong Git/log; sai key, thiếu volume hoặc trùng port bị phát hiện trước khi mở dịch vụ. |
| 6. Cổng quyết định | Tổng hợp kết quả và chi phí vận hành của `neo4j_community`; so sánh với yêu cầu của [kế hoạch tổng](./shared-access-plan.md). | Review chọn **tiếp tục với backend OSS này** hoặc **đổi phương án backend/kiến trúc**. Chỉ sau quyết định mới bắt đầu Giai đoạn 2. |

## Ngưỡng chấp nhận đề xuất

- **Bảo mật:** mọi ca không token/không quyền đúng 401/403; sau revoke không còn đọc/ghi được bằng token cũ; không có marker của dataset khác trong recall không chỉ định dataset hoặc graph.
- **Dữ liệu:** hai API trả cùng dataset ID và kết quả recall; sau restore giữ nguyên owner/grant, data item và marker; toàn bộ archive qua checksum.
- **Vận hành:** không OOM/restart ngoài chủ ý ở mốc 2, 4, 10 dataset. Khi cùng production chạy trên Docker daemon khoảng 20 GiB, tải thử nghiệm không vượt 80% RAM Docker kéo dài; sau tạo dataset và một backup vẫn còn ít nhất 20% dung lượng filesystem host. Đây là ngưỡng review ban đầu, sẽ điều chỉnh theo số đo thực tế.
- **Quyền Docker:** đường cấp Docker socket cho API phải có quyết định vận hành rõ ràng. Nếu không thể chấp nhận API quyền root/Docker socket hoặc không giới hạn được phạm vi, `neo4j_community` không qua cổng production dù bài test ACL đạt.

## Nếu bài thử không đạt

- Model nhỏ tạo graph lỗi: thử model OSS lớn hơn trong staging sau khi đo RAM; ghi rõ model và lỗi. Nếu không có model chạy ổn trong giới hạn máy, báo cổng LLM riêng thay vì kết luận backend graph hỏng.
- `neo4j_community` lỗi ACL, restore hoặc tài nguyên: không chuyển production. Đánh giá backend OSS khác hoặc thay đổi kiến trúc; chỉ bàn lại license Enterprise/Aura nếu phương án OSS không đạt và người dùng muốn xem xét.
- Port cũ bị chiếm khi restore: dừng restore, giữ archive nguyên vẹn; không tự đổi port trong Postgres vì URL và thông tin kết nối phải khớp.

## Sau cổng Giai đoạn 1

Nếu backend được chấp nhận, triển khai [Giai đoạn 2](./shared-access-plan.md) trên staging: user/role thật, UI login, key riêng và kiểm tra thu hồi. Sau đó mới làm MCP theo từng user/dataset UUID (Giai đoạn 3), diễn tập migration và cutover (Giai đoạn 4). Trước cutover cần danh sách người dùng/role theo dataset và xác nhận nguồn của các mục text cũ để chọn export/import hay ingest lại.
