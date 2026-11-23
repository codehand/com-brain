# Kiểm chứng phục hồi sau SIGKILL trên image rollback fencing

Ngày 2026-11-23. Chạy trên commit `324c0a2`, image staging
`sha256:3e1603221b8bdf9fe2f616b2ec83e9e64d0914c10110269514d40e3dff6f4901`,
hai API và PostgreSQL trong Docker-in-Docker. Fixture ACL và dataset được tạo mới,
không dùng dataset có row vector đã xóa cho phép thử receipt trước đó. Stack chính
không thay đổi. Dùng `run-coordinator-partial-faults.py --case api-kill` với cả hai
điểm dừng sau commit graph node và sau commit vector chunk.

## Ma trận quan sát

| `client_connection_check_interval` | Điểm SIGKILL | Dữ liệu trước replay và replay | Phiên graph cũ trước khi nhả chốt | Run cũ chưa kết thúc |
| --- | --- | --- | --- | --- |
| `0` | Sau graph | Đạt | Còn chờ tới lúc nhả chốt, khoảng 2,88 giây sau bàn giao | `indexing_pipeline`, `cognify_pipeline` |
| `0` | Sau vector | Đạt | Còn chờ tới lúc nhả chốt, khoảng 2,57 giây sau bàn giao | Cùng hai run |
| `1s` | Sau graph | Đạt | Đã rời trong mẫu tại 0,94 giây sau bàn giao, trước khi nhả chốt | Cùng hai run |
| `1s` | Sau vector | Đạt | Đã rời trong mẫu tại 1,07 giây sau bàn giao, trước khi nhả chốt | Cùng hai run |

Mỗi ca xác nhận API 1 thoát 137, API 2 hoàn tất request, hai data item mới có
đúng ID và chunk graph/vector, cả hai API đọc được marker bằng `CHUNKS` và
`GRAPH_COMPLETION`, Outsider nhận 403. Audit gán được commit cho từng API,
không thấy upsert cũ sau bàn giao hoặc commit cũ sau commit của API 2. Retry
nguyên payload trả `completed` và giữ nguyên ID. Sau khi các request ổn định,
không còn phiên điều phối hoặc phiên graph cũ chờ. Verifier user, grant, dữ liệu
gốc, recall và ACL đạt trên cả hai API sau các ca.

Tám run cũ từ bốn ca trên vẫn có bản ghi mới nhất là `STARTED` khi kiểm trực tiếp
`pipeline_runs` sau khi API 1 đã được khởi động lại. Cấu hình `1s` giải phóng
phiên graph bị bỏ lại nhưng không kết thúc vòng đời run. Các mốc 0,94 và 1,07
giây là **mẫu đầu tiên thấy phiên đã rời**, không phải thời điểm chính xác mà
PostgreSQL đóng phiên.

## Sửa gate kiểm thử

Runner cũ chỉ đưa `pipeline_runs` vào log; với `1s` nó trả exit 0 dù hai run
vẫn `STARTED`. Đã thêm `no_unterminated_runs` vào `outcome` và liệt kê các run
chưa kết thúc trong `before_retry`. Chạy lại ca sau vector với `1s`: mọi kiểm
tra khác đều `true`, riêng `no_unterminated_runs=false`, runner trả exit 1 như
cổng phục hồi yêu cầu. Ca lặp này cũng để lại hai run cũ `STARTED`. Bài đối
chứng `--cut after-vector --case lock-session` với cấu hình PostgreSQL mặc định
trả exit 0, gồm `no_unterminated_runs=true`. `py_compile` và `git diff --check`
đều đạt.

## Quyết định

**Phục hồi dữ liệu: đạt trong các ca đã thử. Cổng phục hồi sau SIGKILL: chưa đạt.**
Cổng này đã được kiểm tra lại sau bản sửa; xem [báo cáo tiếp theo](./phase-1-pggraph-sigkill-recovery-fix.md).
Cần cơ chế kết thúc hoặc đối chiếu run đã mất owner mà không che run mới, rồi
chạy lại cả hai điểm lỗi với và không có `client_connection_check_interval=1s`.
Chỉ có bốn ca trên một daemon, chưa chứng minh mạng đứt khi API còn sống,
gián đoạn nhiều lần hoặc tải kéo dài. Cấu hình staging đã trả về `0`; hai API,
PostgreSQL và Ollama đều healthy.
