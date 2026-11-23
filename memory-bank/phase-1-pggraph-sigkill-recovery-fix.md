# Phục hồi run sau SIGKILL trên staging

Ngày 2026-11-23. Base commit `324c0a2`; image staging
`sha256:2a6fca70451b8cd46398ad084fecb52a9aec3589baa0385249be647c8b113bba`.
Hai API, PostgreSQL/pgvector và Ollama chạy trong Docker-in-Docker với dữ liệu
giả. Stack chính không thay đổi. [Báo cáo trước sửa](./phase-1-pggraph-sigkill-verification.md)
ghi nhận dữ liệu phục hồi nhưng run của API bị SIGKILL còn `STARTED`.

## Bản sửa

- PostgreSQL bật `client_connection_check_interval=1s` để nhận biết client đã
  mất trong khi backend đang chờ câu lệnh dài.
- Recovery của Cognee giữ cùng advisory lock theo dataset với writer, kèm
  rollback fencing, từ lúc claim ownership đến khi rollback và ghi run
  `ERRORED`. Nhờ đó writer mới không thể chen vào giữa cleanup của run cũ.
- Staging đặt tuổi tối thiểu của run là 15 giây, quét mỗi 5 giây. Recovery vẫn
  chỉ xử lý run claim được ownership marker; ngưỡng tuổi không tự chứng minh
  writer đã chết. Các thông số này chỉ ở overlay staging.
- Runner coi run còn `STARTED` sau thời hạn chờ là lỗi và giữ audit mutation
  cho tới khi recovery kết thúc.

## Ma trận fault

Chạy `run-coordinator-partial-faults.py` tại hai điểm đã commit graph node hoặc
vector chunk, với `--case api-kill` và ca đối chứng `--case lock-session`.
Mỗi ca có audit commit PostgreSQL, kiểm tra dữ liệu trước replay, chạy replay
nguyên payload và xác nhận ACL trên hai API.

| Điểm dừng | Fault | Run cũ | Run theo sau | Toàn bộ gate |
| --- | --- | --- | --- | --- |
| Sau graph | SIGKILL API 1 | `ERRORED` | `COMPLETED` | Đạt |
| Sau vector | SIGKILL API 1 | `ERRORED` | `COMPLETED` | Đạt |
| Sau graph | Ngắt phiên khóa | `ERRORED` | `COMPLETED` | Đạt |
| Sau vector | Ngắt phiên khóa | `ERRORED` | `COMPLETED` | Đạt |

Mỗi ca đều không còn run `STARTED`; API 2 hoàn tất và đã commit sau bàn giao.
Không thấy upsert cũ sau bàn giao hoặc commit cũ sau commit của API 2. Dữ liệu,
graph chunk và vector chunk khớp, hai API đọc được marker, Outsider nhận 403.
Replay trả `completed` và giữ nguyên ID. Audit trigger được gỡ sau phép thử.
Log thô nằm ngoài repo tại `/tmp/mcom-sigkill-recovery-verify.jsonl` và
`/tmp/mcom-sigkill-recovery-lock-control.jsonl`.

## Tải 10 người trên image sau sửa

Runner chạy cùng dataset, hai dataset và cửa sổ duy trì 180 giây. Gate đặt p95
CHUNKS ≤ 2 giây, graph context ≤ 5 giây, `remember` ≤ 60 giây, không lỗi,
tối đa 80 kết nối PG và không pool timeout.

| Lượt | Request | Lỗi | p95 CHUNKS (s) | p95 graph (s) | p95 `remember` (s) | PG đỉnh | Pool timeout | Gate |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 10 người, cùng dataset | 248 | 0 | 0,454 | 0,479 | 58,599 | 19 | 0 | Đạt |
| 10 người, hai dataset | 136 | 0 | 0,490 | 0,389 | 31,377 | 19 | 0 | Đạt |
| 10 người, duy trì | 865 | 0 | 0,256 | 0,345 | **65,229** | 22 | 0 | **Không đạt** |

Đỉnh đồng thời là 10 request ở cả ba lượt. Tất cả 22 write đã được API xác nhận
đọc được từ hai API; số item trên mỗi dataset khớp và verifier không thấy chênh
lệch storage. Lượt duy trì trượt gate `remember` 5,229 giây. Profile của request
chậm nhất ghi 63,402 giây ở hai lời gọi Ollama trong 65,229 giây phía client;
request dài 61,541 giây khác chờ khóa điều phối 60,339 giây và không gọi Ollama.
Đây là một mẫu runtime, chưa đủ để quy khác biệt độ trễ cho riêng bản vá recovery.
Sau tải không có OOM hoặc container restart; host còn 84,9 GiB, trên mức dự trữ
50 GiB. Kết quả chi tiết ở `/tmp/mcom-sigkill-recovery-load/` trên máy thử.

Chạy lại ca rollback chậm trên cùng image đạt mọi `outcome`: API cũ không xóa
chunk graph/vector đã được API 2 dựng lại, ID và stamp giữ nguyên. Verifier
user, grant, dữ liệu, recall và ACL đạt qua cả hai API. `py_compile` và
`git diff --check` đạt.

## Phạm vi

Cổng SIGKILL đạt cho bốn ca fault trên staging. Cổng tải tổng thể **chưa đạt**
vì p95 `remember` của lượt duy trì vượt 60 giây; do đó **NO-GO production**.
Bài thử chưa bao phủ mạng đứt khi API còn sống, SIGKILL lặp nhiều lần hay
triển khai production. Overlay recovery là cấu hình staging. Cần kiểm chứng
thêm độ trễ model và writer dưới tải duy trì trước khi xét lại gate tải.
