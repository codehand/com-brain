# Triển khai timeout SDK 24 giây cho example-v1 production

Ngày 2026-11-25, theo chấp thuận của `mofy`. Dataset đích:
`169b69f8-901a-521d-bc14-f6483c8d072c`. [Gate DIND](./example-v1-cpw-sdk24-gate.md)
đã đạt trước rollout. Hai API hiện chạy image
`mcom-pggraph-cpw-responses:sdk24`, ID
`sha256:66ec1251bdc262fda50ebaea508185e61d8c8cce81c27d6afdbbaf79a12d078e`.
Compose mặc định đã đổi sang tag này; image cũ còn nguyên để rollback qua
[`compose.rollback-old.yaml`](../deploy/example-v1/compose.rollback-old.yaml).

## Backup và diễn tập restore

Backup riêng, mode `0700`, tại
`/Users/mofy/.config/m-com-brain/backups/example-v1-sdk24-20261125-112508/`.
Hai API được dừng trước backup, PostgreSQL được dừng trước khi chụp volume.
`postgres-volume.tar.gz` SHA256
`4f033473815dd9620c7553eb0917d5fad5d64b7d79ce315e9669bcb097324e5a`,
`storage.tar.gz` SHA256
`b14b18f982cf6b08927468567682ece35783232abecb779c2185f23ae2b4977e`.
Archive cũng giữ `.env`, credential account và MCP key ở file riêng mode `0600`;
không đưa chúng vào Git. `manifest.json` được giữ cùng backup, không in key.

Lượt restore đầu bằng `pg_dump -Fc` của riêng database `cognee` cho API khỏe
nhưng Reader `recall` trả 409: PostgreSQL còn có database vector riêng theo
dataset. Vì vậy `cognee-only.dump` chỉ là bản bổ sung; đường restore đầy đủ
dùng **cả volume PostgreSQL và storage**. Restore toàn bộ hai volume vào
Compose project/port/volume tách biệt đạt: hai API khỏe, status ban đầu
`ERRORED`, count=2, hai data ID gốc và Reader `CHUNKS` khớp production.
`cognify` trên clone HTTP 200 sau 23,202 giây; status thành `COMPLETED`, count
vẫn 2, hai ID giữ nguyên và Reader đọc được cả hai marker. Clone đã dọn sau
khi kiểm.

## Sự cố khi kiểm MCP và cách khôi phục

Lệnh Postman stdio ban đầu không truyền biến môi trường chọn network và
credential như dự kiến. Hai marker thử đã đi vào **production bằng key Owner**:
count tăng 2→4 và status thành `COMPLETED`. Đây không phải bằng chứng quyền
Reader. Dừng phép ghi, tạo snapshot lạnh tình trạng đó ở
`incident-before-rollback/`, rồi restore hai volume production từ backup gốc.
Sau rollback, hai API production dùng image cũ, status `ERRORED`, count=2,
data IDs gốc `44e62182-349b-4b5a-a9ef-98217b3aec60` và
`ac2f0418-545f-4264-b09e-c8ce6540352f`; hai marker gửi nhầm đã mất.

Các lượt MCP sau dùng wrapper riêng đặt network và credential **trong file
thực thi**. Một marker chỉ có trên clone chứng minh Reader MCP thật sự đọc từ
clone; Reader `remember` bị HTTP 403 và count clone không tăng. Production
vẫn count=2 trước rollout. Không dùng lại kiểu truyền biến môi trường ở
ngoài lệnh `postman mcp` cho kiểm thử có ghi.

## Kết quả production cuối

Đổi hai API sang image `sdk24`, kiểm image ID và health. Owner gọi `POST
/api/v1/cognify` một lần với `runInBackground=false`: HTTP 200, pipeline
`PipelineRunCompleted` sau 24,806 giây. Cả hai API báo
`DATASET_PROCESSING_COMPLETED`, count=2 và giữ hai data ID gốc; Reader
`CHUNKS` đọc được hai marker cũ và `GRAPH_COMPLETION` với `onlyContext=true`
có context của marker đã hoàn thành.

Sau đó Editor MCP dùng marker mới `EXAMPLE_V1_SDK24_PROD_20261125_1144`:
receipt `completed` sau 7,899 giây, data ID mới
`ba697a6a-2c93-403a-82fc-0711ab206951`. Reader MCP `CHUNKS` đọc được
marker và `remember` bị HTTP 403. Hai API cuối cùng đều `COMPLETED`, count=3,
đúng ba data ID trên; Reader đọc được cả ba và graph context chứa marker mới.
PostgreSQL, hai API, proxy UI và frontend đều healthy; UI HTTP 200.

Giới hạn còn lại: kiểm quyền bằng **giao diện** chưa đạt vì UI vẫn hiện nhãn
`Local User` và nút Delete cho Reader; chưa bấm nút đó trên dữ liệu thật.
Timeout SDK 24 giây giảm lỗi ở mốc 20 giây đã quan sát, không bảo đảm mọi call
proxy chậm hơn đều thành công. Write mất receipt vẫn phải đối chiếu trước khi
retry. Repository còn thay đổi chưa commit.
