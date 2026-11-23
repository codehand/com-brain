# Vòng đời session JWT và retry sau khi mất phản hồi ghi

Ngày 2026-11-23. Kiểm chứng trên hai API staging trong Docker-in-Docker. Bản vá được áp dụng vào source của image Cognee đã pin, sau khi kiểm SHA256 của file upstream. Giữ FastEmbed, Ollama `llama3.2:3b` trên CPU với một lượt xử lý song song và cấu hình pool relational `2 + 2 overflow` như lượt đo gốc. [Bài đo trước bản vá](./phase-1-pggraph-api-load.md) · [Cách chạy](../poc/postgres-graph/README.md#jwt-session-and-timeout-replay)

## Thay đổi

Luồng đọc JWT mở một session SQLAlchemy riêng để tra user. Session đóng ngay sau truy vấn, trước khi route tiếp tục lấy quyền dataset và xử lý memory. Kiểm tra chữ ký, định danh và ràng buộc JWT với mật khẩu vẫn hoạt động. Hai đường bearer và cookie dùng chung strategy này. Bài kiểm tra đổi mật khẩu xác nhận cả hai dạng token cũ trả 401 ở cả hai API, mật khẩu cũ không đăng nhập được và token mới hoạt động từ cả hai API. [Bản vá](../poc/postgres-graph/hardening/patch.py) · [Bài kiểm tra JWT](../poc/postgres-graph/hardening/jwt-session-smoke.py)

## Chạy lại tải 10 người

Image staging là `sha256:c61f34c4f6ed69c1c90d7b3173bc67259d906dca787b3ea029a6709c6ecf1493`. Chạy ba lượt 10 người trên daemon mới, dùng cùng bài tải và ngưỡng từ lần trước. Seed ba memory ban đầu rồi chạy thẳng mốc 10. Số request hoàn thành trong mỗi lượt thay đổi theo thời gian chờ các writer và số lần reader gửi được.

| Lượt 10 người | Thời gian (s) | Request | Lỗi ngoài dự kiến | p95 CHUNKS (s) | p95 graph context (s) | p95 `remember` (s) | Kết nối PG đỉnh | Pool timeout |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Cùng dataset | 106,65 | 453 | 0 | 0,243 | 1,552 | 105,230 | 15 | 0 |
| Hai dataset | 59,73 | 254 | 0 | 0,250 | 0,353 | 58,225 | 17 | 0 |
| Duy trì trên hai dataset | 201,81 | 884 | 0 | 0,259 | 0,336 | 54,719 | 18 | 0 |

Trong lượt cùng dataset, cả ba lần ghi hoàn tất. Lượt này trước bản vá có 6 lỗi trên 10 request và cả ba lần ghi thất bại. Sau bản vá, đỉnh lấy mẫu còn tối đa hai phiên `idle in transaction`, phiên lâu nhất 0,372 giây. Log Ollama có request `/api/generate` mất 70 giây. Ngưỡng `remember` của bài đo vẫn là p95 tối đa 60 giây.

Lượt duy trì trước bản vá có 32 lỗi trên 291 request và 51 lần chờ pool hết hạn. Sau bản vá, lượt này có 19 lần ghi hoàn tất, 112 yêu cầu bị từ chối đúng HTTP 403 và không có lỗi pool. p99 của CHUNKS, graph context và `remember` lần lượt là 0,509 giây, 0,421 giây và 54,719 giây. Thời gian chờ pool lâu nhất ở cả ba lượt là 133 ms. Không thấy phiên đợi lock trong mẫu. Toàn ma trận có 25 lần ghi hợp lệ, cùng đọc được qua hai API. Đối chiếu data item và marker vật lý trong graph/vector đều khớp.

ACL sau tải đạt trên cả hai API. Host còn 85,8 GiB ở các lần kiểm trước và sau tải, trên mức dự trữ 50 GiB. Không có OOM hay container restart.

## Đối chiếu và replay sau timeout

Client giữ nguyên ID thao tác do mình tạo, dataset và nội dung có marker riêng. Khi mất phản hồi, client kiểm trạng thái xử lý và truy vấn đúng marker. Nếu có bằng chứng ghi hoàn tất, dùng bản ghi đã có. Nếu chưa có đủ bằng chứng, giữ trạng thái chưa xác định để tiếp tục đối chiếu. Trạng thái pipeline theo dataset có thể thay đổi khi có nhiều writer, nên cần kiểm marker chính xác bên cạnh trạng thái. [Bài thử timeout](../poc/postgres-graph/hardening/remember-timeout-smoke.py)

Trên dataset mới, editor gửi `remember` tới API 1 với timeout client 0,5 giây. Client mất phản hồi, nhưng API 2 thấy `DATASET_PROCESSING_COMPLETED` và tìm được marker. Cả hai API đọc được marker bằng CHUNKS và graph context. Sau khi đã xác nhận lần ghi đầu hoàn tất, gửi lại đúng nội dung với cùng editor và dataset qua API 2. Replay trả HTTP 200. Trước và sau replay, ID của 1 data item, 2 node, 1 edge và 1 vector chunk đều giữ nguyên.

Bằng chứng áp dụng cho replay sau khi lần ghi đầu đã hoàn tất. Hai request cùng nội dung đến khi lần ghi đầu còn chạy cần cơ chế điều phối riêng nếu muốn bảo đảm chỉ ghi một lần. Luồng đối chiếu giữ lần ghi chưa rõ kết quả ở trạng thái pending cho tới khi có bằng chứng.

**Kết luận.** Đã gỡ điểm nghẽn pool xác thực trong bài tải và kiểm chứng đối chiếu sau timeout. Backend vẫn **NO-GO production** vì p95 `remember` trên cùng dataset là 105,23 giây, vượt ngưỡng 60 giây. Lượt chia hai dataset và lượt duy trì đạt các ngưỡng đã đặt.
