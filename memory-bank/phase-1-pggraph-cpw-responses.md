# Thử coding proxy Responses API trên PoC PostgreSQL graph

Ngày 2026-11-23. Phạm vi: Docker-in-Docker staging với hai API Cognee,
PostgreSQL graph shared schema, coordination, rollback fencing và phục hồi
SIGKILL. Image `mcom-pggraph-cpw-responses:1.6.7-local` có ID
`sha256:7605bb284cd3dda224cd44befac003536a75fe45cd31f6757b24e866747c4a84`.
Embedding FastEmbed giữ nguyên. Chỉ LLM được chuyển từ Ollama sang model
`gpt-5.6-sol` qua `http://host.docker.internal:18080/openai/responses`.
Adapter dùng `instructor.Mode.RESPONSES_TOOLS`, tương ứng Responses API trong
cấu hình Langfuse. Key lấy từ `CPW_KEY_HUMAN` trong `.env` bị Git bỏ qua, mode
`0600`; không lưu giá trị trong báo cáo. [Cách chạy](../poc/postgres-graph/README.md#test-the-coding-proxy-responses-route)
Overlay đặt Ollama vào profile tùy chọn và bỏ dependency của API 1. Sau các
bài fault, dừng hẳn Ollama rồi chạy lại ba write smoke, graph recall và ACL
trên hai API: đều đạt. Force recreate hai API khi Ollama vẫn dừng cũng đạt
health check; daemon thử nghiệm lúc đó chỉ chạy hai API và PostgreSQL.

## Chức năng và tải

Smoke ba write thật, graph recall và ACL trên cả hai API đều đạt. Ba lượt tải
độc lập, mỗi lượt 10 người với cửa sổ ghi 180 giây, dùng fixture mới:

| Lượt | Request | Write HTTP 200 | p95 `remember` của write thành công | Kết quả |
| --- | ---: | ---: | ---: | --- |
| 1 | 931 | 61/61 | 6,998 s | Đạt; 61 write khớp trên hai API |
| 2 | 994 | 27/29 | 38,368 s | Trượt; một client timeout, một HTTP 409; hai item thừa trong graph/vector so với receipt |
| 3 | 929 | 60/60 | 7,573 s | Đạt; 60 write khớp trên hai API |

Cả ba lượt không có pool timeout; p95 `chunks` dưới 0,14 giây và p95 graph
context dưới 0,27 giây. Reporter ghi 61 và 60 lời gọi proxy, 0 lời gọi Ollama
ở hai lượt đạt, và 0 giây chồng lấp khóa cognify giữa API 1/2 trên cùng
dataset. Host còn 84,1 GiB sau lượt 1 và 3; không container nào OOMKilled hay
restart bất thường trong các ảnh chụp capacity này. So với ba lượt Ollama 3b
trước đó (p95 `remember` 62,0 / 30,755 / 37,179 giây), proxy giảm độ trễ
thông thường rõ rệt nhưng chưa đạt tính ổn định cần cho gate.
Hai overlay `compose.ollama-1b.yaml` và `compose.ollama-parallel-2.yaml`
chỉ giữ lại để tái chạy phép so sánh cũ; chúng không tham gia cấu hình proxy.

Lượt 2 có một request `/openai/responses` HTTP 200 mất **180,110 giây** trong
profiler. Log proxy của cùng request ghi `/responses`, `codex-personal`,
`elapsed_ms=180105`, `ttfb_ms=695`, 1.138 input token và 148 output token.
Profiler thấy writer giữ coordinator lock khoảng 180,481 giây. Client của
writer đó hết hạn ở 150 giây; một writer cùng dataset nhận HTTP 409 sau
PostgreSQL statement timeout khoảng 121 giây. Cả hai marker về sau xuất hiện
trong graph/vector dù không có receipt thành công. Đây là failure của hợp
đồng xác nhận write và giới hạn đuôi latency, không phải lỗi thiếu dữ liệu
trong hai lượt đạt. Từ log hiện có chưa tách được phần chậm ở backend Codex,
đường truyền stream hay proxy collector.

## Fault trên cùng image

Bốn ca partial commit đều đạt toàn bộ `outcome`: ngắt phiên giữ khóa và
SIGKILL API 1 sau graph commit hoặc sau vector commit. Mỗi ca xác nhận run cũ
không còn `STARTED`, writer theo sau `COMPLETED`, graph/vector/ACL đúng và
replay payload cũ giữ ID. Ca rollback chậm cũng đạt: API 1 không xóa chunk
API 2 đã dựng lại, ID và pipeline stamp giữ nguyên, không còn công việc treo.

## Gate và bước kế tiếp

**Production: NO-GO.** Hai lượt tải đạt không bù được một lượt có timeout và
receipt lệch storage. Cần đặt deadline cho lời gọi proxy ngắn hơn cả timeout
client và PostgreSQL, rồi kiểm chứng cơ chế đối chiếu write khi mất receipt.
Sau bản sửa, chạy lại ba lượt 10 người × 180 giây và bốn ca fault; mọi lượt
phải không lỗi, không pool timeout, p95 `remember` tối đa 60 giây, và mọi
write/graph/vector khớp receipt hoặc được phân loại rõ là kết quả chưa xác
định cần reconciliation. Chưa áp dụng cấu hình này cho production.

Log thử ở `/tmp/mcom-cpw-t3-run1`, `/tmp/mcom-cpw-t3-run2`,
`/tmp/mcom-cpw-t3-run3`, `/tmp/mcom-cpw-t4-partial.jsonl` và
`/tmp/mcom-cpw-t4-delayed-rollback.jsonl` trên máy thử. Đây là artifact tạm,
không phải bằng chứng được commit. `py_compile` và `git diff --check` đạt.
