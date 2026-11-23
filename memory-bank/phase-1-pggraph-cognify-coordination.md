# Điều phối `cognify` theo dataset qua hai API

Ngày 2026-11-23. PoC Docker-in-Docker trên một máy, dùng image staging `sha256:6d5bb06b9b2977b39c08d7cfb973673697a8534134d462e720805f68ade13716`. FastEmbed, pool PostgreSQL và Ollama `llama3.2:3b` với `OLLAMA_NUM_PARALLEL=1` giữ nguyên. Bài so sánh dùng ba lượt, mỗi lượt có 3 writer và 7 reader trên cùng dataset như lần đo trước. [Kết quả trước điều phối](./phase-1-pggraph-remember-profile.md) · [Hướng dẫn chạy](../poc/postgres-graph/README.md#coordinate-cognify-across-apis)

## Thiết kế thử nghiệm

- Mỗi request chạy `add` trước. Khi đến chuỗi indexing và `cognify` mặc định, chờ 750 ms để các request gần nhau nhập xong dữ liệu. Sau đó giữ khóa PostgreSQL theo UUID của dataset trước khi vào khóa cục bộ của Cognee. Hai API dùng cùng khóa cho cùng dataset.
- Kết nối giữ khóa tách khỏi pool của API và không cần giữ transaction trong lúc gọi model. Hết thời gian chờ tối đa 120 giây thì request lỗi. Đóng phiên PostgreSQL giải phóng khóa. Callback hủy task sở hữu nếu asyncpg báo mất kết nối. Bài smoke dùng PostgreSQL thật đã xác nhận cùng dataset chờ, khóa khác tiến hành độc lập và hủy task giải phóng khóa.
- Request đầu đọc các item đang chờ bên trong khóa. Follower vẫn gọi pipeline incremental sau khi lấy khóa và xem lại trạng thái item. Cách này gom **công việc xử lý item** vào lượt đầu trong điều kiện tải thử nghiệm. Mỗi client vẫn có request riêng và chờ đến khi kết quả của nó hoàn tất.

## Kết quả

| Lượt | Request | p95 `remember` cũ (s) | p95 có điều phối (s) | Item xử lý cũ → mới | Call Ollama cũ → mới |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1 | 88 | 54,578 | 12,719 | 5 → 3 | 7 → 3 |
| 2 | 133 | 106,124 | 30,404 | 5 → 3 | 9 → 4 |
| 3 | 202 | 36,431 | 46,767 | 4 → 3 | 5 → 5 |

Ba lượt đều dưới ngưỡng p95 ghi 60 giây, với tổng cộng **423 request** và 0 lỗi ngoài dự kiến. 66 thao tác bị cấm trả đúng 403. p95 CHUNKS tối đa 0,479 giây và p95 graph context tối đa 0,538 giây. PostgreSQL có đỉnh 19/100 kết nối và 0 pool timeout. Mỗi lượt thấy tối đa hai advisory waiter, đúng với hai writer đợi lượt trước hoàn tất.

Thời gian chồng lấp khóa `cognify` giữa hai API là **0** ở cả ba lượt. Thực tế mỗi lượt chỉ một request có item để xử lý, request đó xử lý cả ba item mới. Hai request còn lại chạy nhanh qua pipeline incremental sau khi chờ; thời gian giữ phối hợp của chúng tối đa 63,1 ms. Số lần xử lý item giảm từ **14 xuống 9** và lượt gọi Ollama từ **21 xuống 12**. Thời gian chờ khóa phối hợp dài nhất là 45,429 giây và đã tính trong p95 `remember` ở trên. Trường hợp chậm nhất mới đạt 46,767 giây. Lượt 3 dài hơn lượt tương ứng trước đó dù số item xử lý giảm, phù hợp với độ biến thiên giữa các lượt model.

Sau ma trận, cả chín item mới đọc được trên hai API. Số data item và marker vật lý trong graph và vector khớp hoàn toàn.

## Xác nhận graph và retry

Lượt riêng có 92 request, không có lỗi ngoài dự kiến. Ba writer truy vấn đúng marker từ API bên kia ngay sau khi nhận kết quả. Thời gian từ gửi request đến xác nhận graph lần lượt là **14,895**, **14,846** và **14,751 giây**. Phép đo tính cả thời gian gom, xếp hàng và gửi truy vấn xác nhận. Đây là thời điểm quan sát sau phản hồi, nên dữ liệu có thể đã đọc được sớm hơn.

Sau bốn lượt, cả 12 item mới đọc được từ hai API và khớp với graph/vector. ACL sau tải đạt. Trên dataset thử riêng, timeout client vẫn được đối chiếu đúng, replay sau khi đã xác nhận lần ghi hoàn tất giữ nguyên ID của data item, graph và vector chunk. Sau thử nghiệm có 0 phiên PostgreSQL mang `application_name=mcom-poc-cognify-lock`. Host còn 86,7 GiB trước và sau tải, không OOM hay container restart. Image mặc định build thành công và không có module điều phối hoặc probe.

## Giới hạn

- Bản vá được bật bằng overlay staging và áp dụng vào đường indexing rồi `cognify` mặc định đi qua `run_memory_pipelines`. Các đường bỏ indexing, thao tác xóa dataset, ghi trực tiếp và luồng reentrant cần phân tích riêng nếu đưa điều phối vào triển khai chung. Chưa đo failover PostgreSQL hoặc worker mất kết nối giữa lúc ghi graph/vector.
- Lượt đo dùng graph nhỏ và chỉ có 3 writer mỗi lượt. p95 ghi phản ánh request chậm nhất trong từng lượt. Ollama có thể trả nội dung dài khác nhau giữa các lần, nên số item thực sự xử lý và số lượt gọi model giúp so sánh bên cạnh độ trễ.

**Kết luận.** Điều phối đạt cổng tải 10 người trên staging cho workload đã đo. Hai ca tiếp quản đã phục hồi dữ liệu. Ca SIGKILL cho thấy phiên graph cũ có thể còn chờ sau khi API 2 lấy khóa điều phối. Backend vẫn **NO-GO production**. [Kết quả kiểm chứng lỗi](./phase-1-pggraph-cognify-faults.md)
