# Đo thời gian từng bước của `remember` trên cùng dataset

Ngày 2026-11-23. Staging Docker-in-Docker, hai API chạy image đo `sha256:bc2d98585d973407e1a6285d9627a97038292032f45cd903d30db780248074ee`, giữ bản vá JWT từ commit `39f481e`. Ollama dùng `llama3.2:3b` trên CPU với `OLLAMA_NUM_PARALLEL=1`. FastEmbed, pool PostgreSQL và ngưỡng p95 ghi 60 giây giữ như lượt trước. [Số liệu trước khi đo theo bước](./phase-1-pggraph-jwt-retry.md) · [Hướng dẫn chạy](../poc/postgres-graph/README.md#profile-same-dataset-writes)

## Phép đo

- Ba lượt liên tiếp. Mỗi lượt có cùng 10 user, 3 writer và 7 reader, dùng cùng một dataset đích. Hai writer gọi API 1, writer còn lại gọi API 2. Reader vừa đọc CHUNKS và graph context vừa kiểm tra các thao tác bị cấm. Dataset có hai item seed và tích lũy dữ liệu qua từng lượt. Đây là workload incremental, có chênh lệch số item ban đầu giữa các lượt.
- Probe ghép lần ghi của client với log API bằng marker giả. Ghi thời gian bao quanh `remember`, `add`, `cognify`, indexing, chờ và giữ khóa dataset cùng các lần gọi HTTP tới Ollama. Probe chỉ lưu marker, mốc thời gian, mã trạng thái và số liệu thời lượng/token từ Ollama.
- Khóa dataset của Cognee hiện nằm trong từng process. `add` giữ khóa khi nhập dữ liệu. `cognify` giữ khóa qua indexing và dựng graph. Mô tả bên dưới tách thời gian chờ khóa khỏi thời gian làm việc dưới khóa. Thời gian HTTP Ollama nằm trong các pha cha. Nếu các call HTTP trong một request chồng lấp, chỉ tính khoảng chồng lấp một lần khi báo thời gian của request. Khoảng `total_duration` trừ thời gian eval từ Ollama chứa thời gian ngoài eval, gồm cả chờ và các chi phí khác của provider. [Khóa dataset trong source đã pin](https://github.com/topoteretes/cognee/blob/8853378eae5366addb064e758e560a456146ae1a/cognee/infrastructure/locks/dataset_lock.py)

## Kết quả

| Lượt | Request | p95 `remember` (s) | Chờ khóa `cognify` lâu nhất (s) | Hai API cùng giữ khóa `cognify` (s) | Lần xử lý item / item mới |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1 | 235 | 54,578 | 53,982 | 37,926 | 5 / 3 |
| 2 | 457 | 106,124 | 105,580 | 66,410 | 5 / 3 |
| 3 | 157 | 36,431 | 35,785 | 4,525 | 4 / 3 |

Mỗi p95 trong bảng đến từ ba writer và phản ánh lần ghi chậm nhất của lượt. Lượt 2 tái hiện mức độ trễ khoảng 105 giây của lần đo trước. `add` mất tối đa **0,195 giây**, gồm tối đa **0,088 giây** chờ khóa. Indexing mất tối đa **0,240 giây**. Trong request chậm nhất, writer trên API 1 chờ khóa `cognify` **105,580 giây** và hoàn tất phần giữ khóa của chính nó trong **0,045 giây**. Writer đứng trước giữ khóa **105,587 giây** và ở trong các lượt gọi Ollama **105,219 giây** tính theo thời gian thực dưới khóa.

Hai API cùng giữ khóa của riêng mình trên cùng dataset trong cả ba lượt. Log của pipeline lần lượt báo 5, 5 và 4 lần xử lý item cho mỗi 3 item mới. API 1 xử lý 3 item rồi có một run không còn item để xử lý trong mỗi lượt. API 2 lần lượt xử lý 2, 2 và 1 item. Đây là xử lý lặp giữa các API. Đối chiếu sau tải xác nhận đúng **9 item mới**, marker khớp với graph và vector và đọc được qua cả hai API.

Probe ghi đủ thời lượng của **21 lượt gọi Ollama**. Thời gian HTTP có median **16,031 giây**, tối đa **89,796 giây**. Ollama báo median **4,987 giây** cho prompt eval cộng token eval và median **11,942 giây** ngoài hai phần này, tối đa **70,030 giây**. Trường `load_duration` tối đa 0,017 giây. Kết quả cho thấy phần chờ và xử lý ngoài eval đáng kể khi nhiều lượt gọi cùng đến một Ollama xử lý tuần tự. Probe không tách riêng thời gian chờ trong hàng đợi nội bộ của Ollama khỏi các chi phí ngoài eval khác.

Không có lỗi ngoài dự kiến trong 849 request. Tổng cộng 121 thao tác bị cấm trả đúng HTTP 403. p95 CHUNKS và graph context lần lượt không vượt 0,495 và 0,465 giây. PostgreSQL có tối đa 15/100 kết nối, không có pool timeout và đỉnh lấy mẫu có một advisory waiter. ACL sau tải đạt trên cả hai API. Host còn 86,8 GiB trước tải và 86,7 GiB sau tải, không OOM hay restart. Image hardening mặc định build thành công và không có module probe.

## Bước thử tiếp theo

Ưu tiên thử điều phối `cognify` theo dataset xuyên hai API và gom các item đang chờ vào cùng một run. Đo số lượt xử lý item, số lần gọi model và thời gian từ gửi `remember` đến lúc đọc được graph, tính cả thời gian xếp hàng. So sánh với ba lượt trên cùng cấu hình Ollama. Thử chế độ ghi nền riêng và đo thời gian API nhận việc cùng thời gian hoàn tất thực tế.

**Kết luận.** Điểm tốn thời gian là gọi model khi đang giữ khóa `cognify` và việc hai API có thể xử lý trùng item. Backend vẫn **NO-GO production** vì một lượt vượt p95 ghi 60 giây. Phép đo này dùng graph nhỏ và chín lần ghi nên chưa đủ để dự báo tải dài hạn.

Thử nghiệm điều phối giữa hai API đã có kết quả đối chiếu. [Kết quả thử điều phối](./phase-1-pggraph-cognify-coordination.md)
