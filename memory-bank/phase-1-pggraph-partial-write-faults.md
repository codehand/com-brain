# Tiếp quản `cognify` sau khi dữ liệu đã commit một phần

Ngày 2026-11-23. **Cả bốn ca tự phục hồi dữ liệu sau bàn giao. Cổng phục hồi sau gián đoạn vẫn chưa đạt.** Hai API và PostgreSQL 17.11 chạy trên Docker-in-Docker với dữ liệu ACL giả. Mốc kiểm chứng trước là `713caf9`. Image điều phối trong lượt này là `sha256:e628ee84d4ee3cc46b901dde2786612e520bfbfacb1d2dd13d46d5754af617a7`. [Lệnh chạy](../poc/postgres-graph/README.md#check-handoff-after-a-partial-write-commits)

## Điểm gây lỗi

Trong đường indexing được thử, Cognee ghi node graph, ghi vector rồi ghi cạnh graph. Mỗi ca dùng một marker của Owner ghi qua API 1 và một marker của Editor ghi qua API 2 trên cùng dataset. Script xác nhận API 2 đã nhập data item và đang chờ đúng khóa điều phối trước khi gây lỗi.

| Điểm lỗi | PostgreSQL đã thấy commit | Giao dịch API 1 đang chờ |
| --- | --- | --- |
| Sau graph | Node chunk có đúng ID data item. Chưa có vector hoặc cạnh của chunk. | Ghi vector. |
| Sau vector | Node và vector của chunk có cùng ID. Chưa có cạnh của chunk. | Ghi cạnh graph. |

Script ngắt riêng phiên giữ khóa hoặc gửi SIGKILL cho API 1. Nó ghi thời điểm PostgreSQL hoàn thành câu lệnh lấy khóa của API 2 và giữ chốt thêm khoảng hai giây để quan sát phiên cũ. Overlay staging gắn nhãn phiên theo API. Trigger audit ghi thao tác trên hai bảng graph và ba bảng vector. Timestamp commit lấy từ PostgreSQL, gồm cả giao dịch sửa row trước bàn giao nhưng commit sau đó.

## Kết quả với cấu hình mặc định

| Điểm lỗi | Lỗi | API 1 | API 2 lấy khóa sau mốc gây lỗi | API 2 hoàn tất request | Trạng thái phiên chờ cũ |
| --- | --- | --- | ---: | ---: | --- |
| Sau graph | Ngắt phiên giữ khóa | HTTP 500 | 0,071 giây | HTTP 200 sau 10,316 giây | Rời khi chốt còn giữ. |
| Sau vector | Ngắt phiên giữ khóa | HTTP 500 | 0,063 giây | HTTP 200 sau 8,106 giây | Rời khi chốt còn giữ. |
| Sau graph | SIGKILL | Mất kết nối HTTP, exit 137 | 0,057 giây | HTTP 200 sau 34,643 giây | Còn chờ tới lúc nhả chốt, khoảng 2,80 giây sau bàn giao. |
| Sau vector | SIGKILL | Mất kết nối HTTP, exit 137 | 0,066 giây | HTTP 200 sau 10,952 giây | Còn chờ tới lúc nhả chốt, khoảng 2,63 giây sau bàn giao. |

Số liệu lấy từ lượt chạy lại trên dataset mới, bắt đầu với hai mục có ACL. Thời gian HTTP tính từ lúc gửi request. Lượt thăm dò đủ bốn ca có cùng kết quả về phục hồi dữ liệu và phiên chờ sau SIGKILL.

Cả bốn ca giữ lại đúng hai mục mới mỗi ca. Hai API trả cùng ID, đọc được đủ hai marker bằng `CHUNKS` và `GRAPH_COMPLETION` chỉ lấy context, và trả 403 cho Outsider trước khi phát lại. Chunk graph có cạnh, tham chiếu đúng data item và dùng cùng ID với vector. Phát lại nội dung của request bị gián đoạn giữ nguyên toàn bộ ID đã đối chiếu, gồm cạnh graph. Không ca nào cần phát lại để khôi phục dữ liệu.

Sau SIGKILL, API 1 khỏe lại sau khi khởi động lại. Khi cả hai request đã dừng, không còn phiên điều phối hoặc giao dịch đang hoạt động của API cũ. Trạng thái tổng hợp dataset đã `COMPLETED`, nhưng hai run cũ `indexing_pipeline` và `cognify_pipeline` của mỗi ca SIGKILL vẫn có bản ghi mới nhất là `STARTED`.

## Thứ tự rollback và tiếp quản

Trong hai ca ngắt phiên, API 1 trả HTTP 500 và cả hai pipeline của nó chuyển sang `ERRORED`. Sau khi API 2 lấy khóa, API 1 vẫn commit các thao tác rollback. Ca sau graph xóa hai node. Ca sau vector xóa hai node và một row trong mỗi bảng `DocumentChunk_text`, `TextDocument_name`. Rollback cuối cùng commit trước thao tác đầu tiên có commit của API 2 lần lượt **24,37 ms** và **18,58 ms**. Audit không ghi nhận `INSERT` hoặc `UPDATE` từ API 1 sau bàn giao.

Khóa điều phối hiện tại được giải phóng ngay khi PostgreSQL ngắt phiên. Worker cũ có thể tiếp tục rollback qua các phiên graph và vector khác cùng lúc worker mới đã lấy quyền xử lý. Thứ tự thuận lợi trong hai lượt đo chưa cho thấy điều gì xảy ra nếu rollback chậm hơn.

Trong hai ca SIGKILL, audit không có commit từ API 1 sau bàn giao. API 2 tiếp quản cả khi API 1 mất kết nối sau commit graph và khi vector đã commit.

## Đối chứng và hồi quy

Thử lại SIGKILL sau vector với `client_connection_check_interval=1s`. PostgreSQL báo mất client khoảng **0,72 giây** sau bàn giao, khi chốt còn giữ. API 2 trả HTTP 200 sau **9,748 giây** và đối chiếu dữ liệu đạt trước replay. Hai run cũ vẫn `STARTED`. Cấu hình staging đã trả về `0` sau khi đo.

Chạy lại bài ngắt phiên trước graph và verifier ACL cuối lượt. Cả hai đều đạt, verifier xác nhận user, grant, dữ liệu gốc, graph và recall trên hai API. Không còn phiên điều phối, phiên giữ chốt hoặc schema audit trong hai database được thử.

## Quyết định

Giữ **NO-GO production**. Bài tiếp theo cần cố ý kéo dài rollback sau khi mất phiên giữ khóa để kiểm chứng việc API 2 xử lý lại cùng item. Tiêu chí là rollback cũ không xóa dữ liệu do lượt mới tạo và hai API vẫn thấy cùng dữ liệu. Cần xác định cách kết thúc các run `STARTED` bị bỏ lại sau SIGKILL dựa trên quyền sở hữu đã mất.

Bài rollback chậm đã tái hiện mất chunk graph và vector sau khi API 2 báo hoàn tất. [Kết quả rollback chậm](./phase-1-pggraph-delayed-rollback.md)

## Giới hạn

Các điểm lỗi đều thuộc lượt indexing đầu tiên của `remember` foreground. Hai điểm này bao quát tình trạng graph và vector lệch pha trong các giao dịch được quan sát. Các điểm trong lượt trích xuất tiếp theo, lỗi im lặng trên kết nối còn mở, đường ghi nền và thao tác xóa concurrent cần bài thử riêng.
