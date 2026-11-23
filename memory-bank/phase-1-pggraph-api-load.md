# Tải 2, 5 và 10 người dùng qua hai API Cognee

Ngày 2026-11-23. Bài thử chạy trong Docker-in-Docker với image `1.6.7-local` (`sha256:1841b069554a0fc8ac165a7e2b7673e747e53a246f70de0a986a9a8583aed3fc`), PostgreSQL/pgvector và graph shared schema. Docker có 7 CPU và 19,57 GiB RAM. Cognee dùng FastEmbed `BAAI/bge-small-en-v1.5` và Ollama chạy `llama3.2:3b` trên CPU với `OLLAMA_NUM_PARALLEL=1`. Mốc migration là commit `8cfc08f`. [Hướng dẫn chạy](../poc/postgres-graph/README.md#api-load-test)

## Tải và cách đo

- Tạo 10 tài khoản giả và hai dataset có dữ liệu từ pipeline Cognee thật. Chia tài khoản qua hai API. Mức 2, 5 và 10 lần lượt có 1, 2 và 3 người gửi `remember` đồng bộ. Những người còn lại gửi CHUNKS, graph context và một số request kiểm tra ACL, nghỉ 1,5 giây giữa các request. Mỗi mức chạy trên một dataset rồi chia tải qua hai dataset. Mỗi lượt ngắn tiếp tục đọc ít nhất 20 giây và chờ các lượt ghi hoàn tất.
- Lượt duy trì đặt cửa sổ lên lịch ghi 180 giây. Người ghi lặp lại `remember`, đọc lại marker và nghỉ 3 giây. Người đọc tiếp tục đến khi các lượt ghi cuối kết thúc. Đỉnh request đồng thời được tính từ mốc gửi và nhận tại client. Đây là tải theo số người dùng, mỗi người chờ request hiện tại trả về trước khi gửi request tiếp theo.
- Ngưỡng tham khảo cho staging là p95 tối đa 2 giây với CHUNKS, 5 giây với graph context, 60 giây với `remember`. Yêu cầu không có lỗi ngoài dự kiến, còn tối thiểu 20/100 kết nối PostgreSQL tại đỉnh lấy mẫu, không có pool timeout và giữ 50 GiB trống trên host. Các request ACL dự kiến HTTP 403 được tính riêng.
- Runner lấy mẫu `pg_stat_activity` khoảng mỗi giây, đếm tất cả client backend qua các database và bỏ phiên lấy mẫu. Probe ở mỗi API ghi lượt chờ trong hàng đợi pool SQLAlchemy từ 1 ms và mọi timeout. Phép đo này không bao gồm thời gian mở kết nối mới, kiểm tra kết nối hoặc thực thi SQL.

## Kết quả

| Người dùng và dataset | Thời gian (s) | Request | Lỗi ngoài dự kiến | p95 CHUNKS (s) | p95 graph context (s) | p95 `remember` (s) | Kết nối PG đỉnh | Pool timeout |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2, cùng dataset | 20,28 | 14 | 0 | 0,098 | 0,130 | 16,157 | 15 | 0 |
| 2, hai dataset | 20,29 | 14 | 0 | 0,133 | 0,112 | 15,901 | 15 | 0 |
| 5, cùng dataset | 52,98 | 102 | 0 | 0,228 | 0,334 | 51,835 | 17 | 0 |
| 5, hai dataset | 39,17 | 75 | 0 | 0,295 | 0,362 | 37,918 | 19 | 0 |
| 10, cùng dataset | 33,42 | 10 | 6 | 32,904 | — | — | 20 | 11 |
| 10, hai dataset | 32,30 | 10 | 9 | 31,637 | — | — | 20 | 10 |
| 10, duy trì trên hai dataset | 242,88 | 291 | 32 | 29,638 | 0,268 | 34,948 | 20 | 51 |

Ở cả hai lượt ngắn 10 người, cả ba lần `remember` đều trả HTTP 409 hoặc 500. Phần lớn request đầu tiên đợi hơn 30 giây, nên hai lượt này không gửi đến graph context hoặc phép thử ACL theo lịch sau lần đọc đầu. Ở mức 5, thời gian chờ pool lớn nhất là 30 ms và cả bốn lượt ngắn 2 hoặc 5 người đều đạt ngưỡng.

Lượt duy trì đạt 10 request đồng thời, gửi lần ghi cuối ở giây 178,28 và mất thêm thời gian chờ các request cuối. Tỷ lệ lỗi **32/291 (11,0%)**, trung bình 1,20 request/giây tính cả khoảng chờ. Trong lượt này, p99 lần lượt là **31,761 giây** cho CHUNKS, **0,299 giây** cho graph context và **34,948 giây** cho `remember` thành công. Có 19/196 lỗi CHUNKS, 5/46 lỗi graph context và 6/14 lỗi ghi. Trong 35 lần thử thao tác bị cấm, 33 trả HTTP 403 và 2 trả HTTP 500. Không có lần nào được cấp quyền ngoài dự kiến.

## Đối chiếu sau tải

Toàn ma trận có 14 lượt ghi được API xác nhận hoàn tất. Cả 14 marker đều đọc được bằng CHUNKS từ hai API và mỗi dataset có một marker mới kiểm tra được bằng graph context. Verifier ban đầu dùng `items[0].id`, nhưng Cognee trả cùng ID đầu tiên cho nhiều lượt ghi trong một dataset. Verifier đã chuyển sang kiểm marker riêng của từng request và đếm data item ở cả hai API.

Ngoài 14 lượt đã được xác nhận, PostgreSQL có hai marker `PGLOAD_0FD40033_0_2` và `PGLOAD_0FD40033_6_2` trong graph lẫn vector. Cả hai khớp với lần ghi hết 150 giây ở phía client trong lượt duy trì. Hai API cùng báo 9 data item trong dataset shared và 10 trong dataset private, mỗi dataset hơn một item so với các lần ghi đã được xác nhận. Không thấy marker của lần ghi bị từ chối. Đối với client, timeout có thể đi kèm một lần ghi đã lưu và cần đối chiếu trước khi retry.

Sau khi tính cả hai lần ghi bị timeout, cả 16 marker đọc được trên hai API, số data item khớp và không còn chênh lệch giữa graph và vector. Kiểm tra ACL sau tải đạt trên cả hai API. Không có OOM hoặc container restart. Host còn 87,3 GiB trước tải và 87,2 GiB sau tải, trên mức dự trữ 50 GiB. RSS toàn PoC sau tải là 4.087,7 MiB.

## Nút thắt ở mức 10 người

Lỗi là `QueuePool limit of size 2 overflow 2 reached` với `pool_timeout=30s`. PostgreSQL ghi nhận đỉnh 20/100 kết nối ở hai lượt ngắn, không thấy phiên đợi lock trong mẫu. Trong lượt duy trì, truy vấn trực tiếp ghi nhận 8 client relational `idle in transaction`; câu lệnh gần nhất của cả tám phiên là `SELECT` từ `principals`. Stack trace có timeout ở `get_authenticated_user`/`get_user`, `PasswordBoundJWTStrategy.read_token` và các lần lấy quyền dataset của `remember`/`recall`.

Code trong image cho thấy luồng JWT lấy user qua session của dependency `get_user_db`. Dependency giữ session đến khi request kết thúc. Sau đó `get_authenticated_user` tải lại user bằng một session riêng, và kiểm quyền còn gọi thêm truy vấn relational. Bằng chứng phù hợp với tình huống các request cùng giữ kết nối xác thực và tranh slot cho truy vấn tiếp theo. Code xác thực bằng API key trong cùng image đã có ví dụ lấy user và trả kết nối trong một session ngắn. [Dependency user DB](https://github.com/topoteretes/cognee/blob/8853378eae5366addb064e758e560a456146ae1a/cognee/modules/users/get_user_db.py) · [Cách API key dùng session](https://github.com/topoteretes/cognee/blob/8853378eae5366addb064e758e560a456146ae1a/cognee/modules/users/get_user_manager.py)

## Giới hạn

- Lượt ngắn có ít mẫu `remember`, nên p95 và p99 chủ yếu phản ánh lần ghi chậm nhất. Báo cáo tách số lỗi khỏi percentile trên request trả đúng kết quả.
- Hai dataset tăng dần dữ liệu qua các lượt. Không dùng chênh lệch giữa hai cách phân tải để quy mọi khác biệt về layout. Bài thử bao phủ truy vấn graph có tập dữ liệu nhỏ, tải duy trì ba phút và một workload có tối đa ba writer. Graph lớn, tải dài hơn và giới hạn bộ nhớ của adapter vẫn cần đo riêng.

**Kết luận.** Cấu hình đạt ở 2 và 5 người theo workload đã đo. Mốc 10 người không đạt cổng tải, nên backend vẫn **NO-GO production**. Ưu tiên thu ngắn vòng đời session xác thực JWT và kiểm tra lại việc cấp quyền. Sau đó chạy lại mốc 10 người và kiểm chứng cơ chế đối chiếu hoặc idempotency cho lần ghi bị timeout trước khi dùng retry tự động.

Bản vá JWT, bài tải lại và kiểm tra replay sau timeout đã có kết quả. [Báo cáo lượt tiếp theo](./phase-1-pggraph-jwt-retry.md)
