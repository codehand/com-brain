# Coding proxy deadline và cổng tải PostgreSQL graph

Ngày 2026-11-24. PoC Docker-in-Docker, hai API Cognee trên image
`mcom-pggraph-cpw-responses:1.6.7-local`
(`sha256:57e586bb150b005aa983d5c4b30db99311b077339a594417f6b700d9f41d14c1`).
Production không thay đổi. Đây là bản tiếp theo của [lượt proxy trước](./phase-1-pggraph-cpw-responses.md), nơi một call 180,1 giây làm hai write mất receipt.

## Sửa và phép thử có kiểm soát

- Adapter Responses có deadline **25 giây cho mỗi call**, gồm thời gian chờ rate limiter và xử lý SDK/instructor. SDK timeout 20 giây, connect timeout 5 giây, SDK không retry, instructor thử một lần. Adapter không dùng retry policy chung của Cognee với sàn 240 giây.
- Load client giữ marker, dataset và exact payload của mọi `remember` không nhận receipt 200/completed trong `unknown_writes`. Verifier đọc data hash, graph, vector và recall trên cả hai API trước khi phân loại unknown là `completed`; marker chưa có đủ bằng chứng vẫn là `unknown`. Không tự gửi lại write chưa rõ kết quả.
- Postman simulation tạo độ trễ 5 giây. Với deadline thử nghiệm 2 giây, adapter plain và structured dừng sau **2,005 / 2,003 giây**. Route đến simulation được kiểm bằng curl từ inner Docker: HTTP 200 sau 5,007 giây. Simulation HTTP 503 khiến plain/structured trả lỗi sau **0,149 / 0,008 giây**; không có retry 240 giây.
- Trên hai API thật, API 1 dùng endpoint mô phỏng chậm, API 2 dùng proxy thật. Write API 1 trả 409 sau **8,722 giây**; write theo sau ở API 2 trả 200/completed sau **7,020 giây**. Verifier thấy write mất receipt trong data, graph và vector, đồng thời recall được trên cả hai API; phân loại `completed` trước khi replay. Ca này chứng minh ranh giới client và đối chiếu sau mất receipt, không chứng minh mọi đường lỗi của backend.
- Sau khi thêm kiểm tra trạng thái pipeline, lặp lại ca qua API với fixture mới: API 1 trả 409 sau **9,000 giây**, API 2 hoàn tất sau **9,000 giây**. Verifier chỉ phân loại marker cũ `completed` khi status dataset là `DATASET_PROCESSING_COMPLETED`, data/graph/vector có marker và hai API recall được nó. Không có sai lệch storage. Simulation được dừng và hai API trở lại proxy thật sau ca này.
- Smoke trên endpoint proxy thật: ba write, graph-backed recall và ACL trên hai API đều đạt. Ollama tắt.

## Ba lượt tải 10 người × 180 giây

Mỗi lượt dùng fixture mới trên cùng image, hai API và proxy thật. Gate: không lỗi/pool timeout, p95 `remember` ≤ 60 giây, p95 CHUNKS ≤ 2 giây, p95 graph context ≤ 5 giây, Postgres đỉnh ≤ 80 kết nối và mọi write/storage khớp.

| Lượt | Request | Write 200/completed | p95 `remember` | PG đỉnh | Pool timeout | Verifier |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| 1 | 950 | 61/61 | 8,509 s | 21 | 0 | 61/61, không sai lệch |
| 2 | 944 | 64/64 | 6,835 s | 31 | 0 | 64/64, không sai lệch |
| 3 | 947 | 61/61 | 7,428 s | 42 | 0 | 61/61, không sai lệch |

Cả ba lượt có 0 lỗi, 0 unknown write, 0 lời gọi Ollama và 0 giây chồng lấp khóa cognify giữa hai API trên cùng dataset. Profiler ghép đúng 61/64/61 lời gọi proxy. Host còn 84,5 GiB sau mỗi lượt; không container nào OOMKilled trong snapshot. Các kết quả này đóng cổng tải **đã định nghĩa cho ba lượt**, không bảo đảm proxy sẽ không bao giờ có đuôi latency dài. Deadline khiến đuôi dài trở thành lỗi hữu hạn cần đối chiếu, thay vì giữ khóa quá thời hạn client.

## Fault trên cùng image

Bốn tổ hợp ngắt phiên khóa/SIGKILL API 1 sau graph hoặc vector commit đều có mọi `outcome=true`: run cũ không còn `STARTED`, writer theo sau `COMPLETED`, dữ liệu/ACL và replay giữ ID. Ca rollback chậm cũng có mọi `outcome=true`: không xóa chunk mới, ID và pipeline stamp giữ nguyên, không còn work treo.

## Trạng thái quyết định

**Cổng kỹ thuật của bước deadline, tải và fault: đạt trên staging. Production vẫn NO-GO** cho tới khi chốt nhu cầu search/graph UI, người sở hữu bản vá `postgres_demo` và quy trình nâng cấp, cùng các bước danh tính/MCP và chuyển dữ liệu. Adapter vẫn được upstream đánh dấu là demo. Các phép thử chưa bao phủ đứt mạng khi API còn sống, SIGKILL lặp nhiều lần, mọi vị trí lỗi graph/vector/relational, hoặc dữ liệu production thật.

Artifact tạm: `/tmp/mcom-cpw-deadline-run1`, `run2`, `run3`, `/tmp/mcom-cpw-deadline-partial.jsonl`, `/tmp/mcom-cpw-deadline-delayed-rollback.jsonl` trên máy thử. Không commit fixture hoặc key.
