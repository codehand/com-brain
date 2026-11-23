# Kiểm chứng tiếp quản `cognify` khi API 1 gián đoạn

Ngày 2026-11-23. Hai API chạy trong Docker-in-Docker với dữ liệu ACL giả, bản điều phối commit `81df327`, image staging `sha256:3a67ef8c83fd457dbd1d14f998a5a39cc464bd4fd6eae5413dcb523d9c46a41a` và PostgreSQL 17.11. **Cả hai ca phục hồi dữ liệu. Cổng bàn giao khóa graph sau SIGKILL chưa đạt với cấu hình mặc định. Production vẫn NO-GO.** [Hướng dẫn chạy](../poc/postgres-graph/README.md#check-coordinator-handoff-after-an-interrupted-write)

## Cách gây lỗi và xác nhận

- Hai client HTTP chạy bên trong API 2. Owner gửi `remember` đến API 1 trước. Một phiên thử giữ graph advisory lock để chặn giao dịch của API 1 trước khi ghi. Sau đó Editor gửi đến API 2. Script chỉ gây lỗi khi thấy đúng một holder và một waiter trên khóa điều phối của UUID dataset.
- Script ngắt riêng phiên điều phối của API 1 hoặc gửi SIGKILL cho container API 1. PostgreSQL lấy mẫu các phiên chờ trong hơn ba giây sau khi API 2 lấy khóa điều phối. Sau đó script nhả chốt graph. Với SIGKILL, API 1 chỉ được khởi động lại sau khi request của API 2 kết thúc.
- Trigger tạm ghi PID, giao dịch và thao tác trên hai bảng graph và ba bảng vector của dataset. Bản ghi audit cùng transaction với thao tác, nên chỉ còn lại khi giao dịch commit. Script đối chiếu ID data item theo hash của nội dung thực gửi. Chunk trong graph phải tham chiếu đúng data item, có cạnh và trùng ID với chunk trong vector.

## Kết quả với cấu hình mặc định

| Ca | Kết quả từ API 1 | API 2 thấy lấy khóa điều phối sau mốc gây lỗi | API 2 hoàn tất request | Phiên graph cũ |
| --- | --- | ---: | ---: | --- |
| Ngắt đúng phiên giữ khóa PostgreSQL | HTTP 500. API 1 tiếp tục hoạt động. | 0,138 giây | HTTP 200, 35,621 giây | PostgreSQL ghi nhận hủy statement. Mẫu sau khi bàn giao chỉ còn phiên của API 2. |
| SIGKILL API 1 | `RemoteDisconnected`. Container thoát 137. | 0,254 giây | HTTP 200, 22,229 giây | Cả hai phiên vẫn chờ chốt graph trong hơn 3 giây. Khi chốt nhả, phiên cũ lấy được khóa rồi PostgreSQL ghi `unexpected EOF on client connection with an open transaction`. API 2 lấy khóa ngay sau đó. |

Các thời gian trong bảng lấy từ lượt có audit. Lượt thăm dò trước đó có cùng diễn biến hàng chờ. Thời gian hoàn tất request tính từ lúc client gửi, gồm thời gian chờ chốt và xử lý model.

Audit sau mốc lỗi ghi nhận 24 thao tác hàng graph và 6 thao tác hàng vector ở ca ngắt phiên, 45 và 9 ở ca SIGKILL. Không có thao tác graph đã commit nào từ PID đang chờ ghi của API 1. Khi request ổn định, cả hai ca còn 0 phiên điều phối và 0 phiên cũ chờ graph. API 1 khỏe lại sau khi khởi động lại ở ca SIGKILL.

Mỗi ca có đúng hai data item mới. Trước khi gửi lại, cả hai API thấy cùng ID, trạng thái `DATASET_PROCESSING_COMPLETED` và đủ hai marker qua `CHUNKS` lẫn `GRAPH_COMPLETION` ở chế độ chỉ lấy context. Reader đọc được và Outsider nhận 403 ở cả hai kiểu recall. Gửi lại đúng nội dung của request bị gián đoạn sau khi đã đối chiếu trả HTTP 200 và giữ nguyên toàn bộ ID data item, graph node, edge và vector chunk. Không ca nào cần retry để phục hồi mục đã nhập.

## Đối chứng chỉ trên staging

Với `client_connection_check_interval=1s`, ca SIGKILL vẫn có một mẫu hai phiên cùng chờ. PostgreSQL phát hiện kết nối đã mất và loại phiên cũ khoảng **0,31 giây sau khi API 2 lấy khóa điều phối**, trong lúc chốt graph vẫn đang giữ. API 2 hoàn tất trong **10,795 giây**. Dữ liệu, ACL và replay cùng ID đều đạt. Một lần đo có gọi model chỉ xác nhận việc phiên cũ được dọn sớm ở lần này. Đã trả cấu hình PostgreSQL staging về `0` sau phép thử.

Verifier ACL chạy lại sau cả ba ca có audit và đạt trên hai API, gồm user, grant, dữ liệu gốc, graph và truy vấn không chỉ định dataset. Kiểm tra PostgreSQL cuối lượt cho thấy không còn phiên điều phối, phiên giữ chốt hoặc schema audit tạm.

## Quyết định

Giữ cổng bàn giao graph ở trạng thái chưa đạt. Bước tiếp theo là thử nghiệm cơ chế phát hiện và thu hồi phiên graph bị bỏ lại với chốt giữ lâu hơn và với kết nối bị gián đoạn mà tiến trình API còn sống. Cần đo thời gian giải phóng phiên cũ, kiểm tra cả lúc graph/vector đã bắt đầu ghi và thử replay trong các lần trạng thái xử lý báo lỗi. Bài hiện tại đặt lỗi ngay trước thao tác graph đầu tiên đang chờ chốt và lấy mẫu theo chu kỳ. Kết quả chỉ xác nhận các lần chạy đó và các bảng có audit.

Lượt sau khi graph hoặc vector đã commit cho thấy rollback vẫn có thể ghi sau khi API 2 lấy khóa. [Kết quả kiểm chứng sau commit một phần](./phase-1-pggraph-partial-write-faults.md)
