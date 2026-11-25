# Phục hồi F01 sau HTTP 409

Ngày 2026-11-25. Dataset production `169b69f8-901a-521d-bc14-f6483c8d072c`.
Batch nguồn: `example-backend-server-v1` commit
`12cf751c4e922aac40f44d880b806d5349103d16`, F01 marker
`EXV1_12CF751_F01_RUNTIME_ENV`.

## Chẩn đoán

Editor MCP `remember` nhận HTTP 409 khi bước graph extraction gặp
`InstructorRetryException: Request timed out`. Proxy ghi nhận stream bị hủy
ở mốc SDK 24 giây. Count tăng 3 → 4, F01 tồn tại đúng một lần với data ID
`6dd3a0b6-36b3-499b-be79-7f76c5eea62c`; cả hai API báo
`DATASET_PROCESSING_ERRORED`. Reader tìm thấy F01 qua CHUNKS. F02–F08 chưa
được gửi. Không replay `remember` của F01.

Một lượt `POST /api/v1/cognify` trên API 2 với image `sdk24` trả HTTP 500
sau 32,519 giây: cùng lỗi timeout ở SDK 24 giây và graph rollback. Count và
data ID không đổi.

## Gate và backup

Adapter nhận `PGGRAPH_CPW_SDK_TIMEOUT_SECONDS`, kiểm giá trị nhỏ hơn deadline.
Image mới dùng SDK timeout 55 giây và deadline 60 giây, không bật retry ngầm.
Trên staging, cùng text F01 dài 657 ký tự trả `remember completed` sau 29,296
giây; status COMPLETED, count 1; Reader CHUNKS và GRAPH_COMPLETION context đều
có marker. Xóa item thử bằng data ID: HTTP 200, xóa 19 node/35 edge, staging
trở lại count 0; container thử đã dọn. Đây là một ca thành công, không bảo đảm
mọi fact dài sẽ hoàn tất trong 55 giây.

Trước khi đổi production, dừng hai API rồi PostgreSQL và backup lạnh cả
`mcom-example-v1-postgres` và `mcom-example-v1-storage` tại thư mục riêng mode
`0700`:
`/Users/mofy/.config/m-com-brain/backups/example-v1-f01-sdk55-20261125-133954/`.
`postgres-volume.tar.gz` SHA256
`2ba0232cf72f32905333c51c299145b37f4b6cb84b66f3b3abeeb8195e27f95f`;
`storage.tar.gz` SHA256
`da995dfe230575664ffc6584968413a5b80a23fcdd169fd3f96c39ffd2d10640`.
Hai archive qua `gzip -t`; cùng thư mục giữ `.env` và account file riêng mode
`0600`, không đưa credential vào Git. Chưa diễn tập restore riêng bản backup
này; quy trình hai volume đã được diễn tập ở lượt nâng cấp `sdk24`.

## Production sau phục hồi

Hai API chạy image `mcom-pggraph-cpw-responses:sdk55-f01`, ID
`sha256:139001520e93c46a3c0423cb0460e817e2692fd19abc0a02ce139966f01bffa1`,
healthy và có deadline 60/SDK timeout 55 giây. Trước phục hồi, hai API còn
ERRORED, count 4 và đúng data ID F01 nêu trên.

Owner gọi `POST /api/v1/cognify` một lần qua API 2 với
`runInBackground=false`: HTTP 200 sau 31,048 giây, `PipelineRunCompleted`,
run ID `f2d5ff78-855b-4fe7-86d1-22758662659d`. Response chỉ ra F01 là item
được xử lý, ba item cũ đã hoàn thành. Sau đó hai API đều
`DATASET_PROCESSING_COMPLETED`, count 4, giữ nguyên cả bốn data ID.
Reader MCP CHUNKS trả F01 hạng 1 với commit nguồn; GRAPH_COMPLETION
`only_context=true` có marker F01. Bản manifest đánh dấu
`recovered_completed` để phân biệt khỏi `remember` có receipt completed.

Không gửi tiếp F02–F08 trong lượt xử lý sự cố. Mỗi fact còn lại vẫn cần gate
write receipt, count, CHUNKS và graph; 55 giây vẫn là giới hạn hữu hạn.
