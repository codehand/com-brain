# Gate cho bản vá coding proxy SDK timeout 24 giây

Ngày 2026-11-25. Phạm vi: `example-backend-server-v1` dùng MCP riêng và dataset
production `169b69f8-901a-521d-bc14-f6483c8d072c`. Gate này được chạy
trước [lượt triển khai production](./example-v1-cpw-sdk24-production.md).

## Nguyên nhân và bản vá

Editor `remember` marker `EXAMPLE_BACKEND_SERVER_V1_REPO_C45624D_20261125`
nhận HTTP 409, dù item đã được lưu. Graph extraction báo
`InstructorRetryException: Request timed out`; proxy trả HTTP 200 đúng mốc
20.000 ms. Adapter có SDK timeout 20 giây và deadline toàn call 25 giây.
Đổi SDK timeout thành 24 giây, giữ deadline 25 giây, không thêm retry ngầm.
Marker lỗi không được gửi lại.

Simulation 22 giây: image cũ dừng ở 20,215 giây; image vá nhận response sau
22,367 giây rồi từ chối output rỗng có chủ ý của mock. Probe structured output
qua proxy thật trả schema hợp lệ sau 1,708 giây. Simulation chỉ chứng minh
đường SDK vượt qua mốc 20 giây, không chứng minh mọi response dưới 25 giây.

## Gate DIND sạch

- Image cũ từ staging: `sha256:57e586bb150b005aa983d5c4b30db99311b077339a594417f6b700d9f41d14c1`.
- Image vá cho tải/fault: `sha256:536bccfd74849eb70a976ab178c615e7e428b2c8e081a4b1f7db57d1722d450e`.
- Ba lượt 10 user × 180 giây, mỗi lượt workdir mới: 942/925/925 request;
  64/61/61 `remember`, tất cả HTTP 200 và có receipt, không unknown hoặc
  pool timeout. p95 `remember`: 6,904/7,444/6,955 giây. PG peak:
  31/39/47 connections, dưới ngưỡng 80. Verifier data/graph/vector/recall
  trên hai API và profile đều exit 0.
- Dữ liệu staging được cố ý cho lỗi proxy: `remember` HTTP 409, count 0→1,
  data ID `86ed58b1-13ec-48e9-a5cd-aac2df4537ce`, status `ERRORED`.
  Sau khi khôi phục endpoint, `POST /api/v1/cognify` qua API 2 HTTP 200.
  Hai API đều báo `COMPLETED`, count vẫn 1, data ID giữ nguyên và `CHUNKS`
  tìm thấy marker. Không replay `remember`.
- Bốn tổ hợp SIGKILL/ngắt phiên khóa sau graph/vector commit: exit 0 và mọi
  `outcome=true`. Rollback chậm `--replay`: exit 0, mọi `outcome=true`.
- Backup lạnh từ image cũ có 2 dataset và 3 write giả: archive riêng tại
  `/tmp/mcom-cpw-sdk24-upgrade.tar.gz`, SHA256
  `b4aa37648393d92a52adb887529806a1b118a3e8102035a97b237a3a7c7c3fea`.
  `inspect`, `preflight` và `restore` qua daemon mới đều đạt. Archive bỏ key
  coding proxy. Build image vá trên bản restore (image ID
  `sha256:3d8704a53722bd6fb87e16543e575eb1f4307cca89abbd2c7548a5e7f72fc230`),
  UUID và mapping graph/vector khớp. `verify-restore.py` xác nhận user,
  grant, item, graph, ACL, recall trên hai API; Editor write mới và
  `graph-context-smoke.py` đều đạt. Rerun migration `head` trả
  `migrations_applied=[]` cho cả hai dataset.
- Host còn 75,7 GiB sau restore, trên ngưỡng 50 GiB. Không có OOM hoặc
  restart bất thường. `py_compile` và `git diff --check` đạt.

Image host được dùng cho production sau gate:
`mcom-pggraph-cpw-responses:sdk24` →
`sha256:66ec1251bdc262fda50ebaea508185e61d8c8cce81c27d6afdbbaf79a12d078e`.
Compose mặc định sau triển khai: [`compose.yaml`](../deploy/example-v1/compose.yaml).

## Baseline production trước triển khai

Hai API production khi đó chạy image cũ
`sha256:8252d39fb9c58729aff635a05189c2ac21762c6458e90f5da183b0af166dc029`.
Dataset đích ở cả hai API: `DATASET_PROCESSING_ERRORED`, count=2,
data IDs `44e62182-349b-4b5a-a9ef-98217b3aec60` và
`ac2f0418-545f-4264-b09e-c8ce6540352f`.

Backup, restore, phục hồi dataset và phép thử MCP sau rollout được ghi trong
[báo cáo production](./example-v1-cpw-sdk24-production.md). Marker từng nhận
409 không được replay.

Giới hạn: lỗi staging được tạo bằng proxy không khả dụng, không phải response
20 giây của production. Timeout 24 giây vẫn có thể chặn call chậm hơn; mọi
HTTP 409 cần đối chiếu trước khi retry. Bài kiểm quyền trên UI Reader còn
riêng theo [báo cáo tài khoản](./example-v1-production-accounts.md).
