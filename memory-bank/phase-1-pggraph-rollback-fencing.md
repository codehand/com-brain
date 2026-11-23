# Kiểm chứng bản vá rollback fencing trên staging

Ngày 2026-11-23. Base commit `22a84a6`; image staging sau sửa:
`sha256:3e1603221b8bdf9fe2f616b2ec83e9e64d0914c10110269514d40e3dff6f4901`.
Mọi phép thử chạy trong Docker-in-Docker với dữ liệu giả; stack chính không đổi.
**Cổng production vẫn NO-GO.**

## Lỗi tìm thấy khi kiểm chứng

Bản vá ban đầu build được nhưng bài ACL/`remember` đầu tiên trả HTTP 409 với
`name '_verify_pggraph_text' is not defined`. Router truyền cờ kiểm tra tới
`remember`, nhưng hàm này chưa chuyển cờ sang `_remember_inner`, nơi dùng nó.
Đã sửa đường chuyển tham số trong `hardening/patch.py`; build lại thành công và
ba lượt ghi Owner, Outsider, Editor trong smoke ACL đều trả `completed`.
Runner fault được cho phép nhận `MCOM_PGGRAPH_EXPECTED_IMAGE` để kiểm tra đúng
image fenced; mặc định vẫn kiểm tra image coordination cũ.

## Kết quả sau sửa

| Phép thử | Kết quả |
| --- | --- |
| `llm-acl-smoke.py` | Ba lượt ghi thật thành công; user, dataset và grant được tạo. |
| `run-coordinator-rollback-fault.py` | Đạt: API 2 hoàn tất trước khi nhả rollback cũ; API 1 không xóa chunk graph/vector đã được phục hồi, các ID và stamp giữ nguyên; hai API đọc được marker và chặn Outsider. |
| `run-coordinator-partial-faults.py --cut after-graph --case lock-session` | Đạt toàn bộ kiểm tra: API 2 tiếp quản, dữ liệu đủ trước retry, replay giữ ID, không có commit cũ sau commit của API 2. |
| `run-coordinator-partial-faults.py --cut after-vector --case lock-session` | Đạt cùng các kiểm tra trên. |
| Xóa có chủ ý một row `DocumentChunk_text` của marker thử nghiệm rồi retry đúng payload | Trả HTTP 409 `IncompleteRemember`; row vector vẫn thiếu. Bản vá phát hiện kết quả không đầy đủ nhưng chưa tự sửa dữ liệu. |
| `verify-restore.py` sau các phép thử | Đạt trên cả hai API: user, grant, UUID, item gốc, graph, recall và ACL. |
| `python3 -m py_compile` trên các module thay đổi và `git diff --check` | Đạt. |

Ca `--cut after-vector --case api-kill` phục hồi đủ hai item và replay đạt, nhưng
runner trả exit 1 vì phiên graph cũ còn chờ đến khi nhả chốt. Hai run cũ
`indexing_pipeline` và `cognify_pipeline` vẫn có trạng thái mới nhất là `STARTED`.
Đây là cổng phục hồi sau SIGKILL chưa đạt, phù hợp với phát hiện trước bản vá.

## Phạm vi và bước tiếp theo

Receipt hiện chỉ áp dụng cho `remember` foreground với `raw_data` thuần text.
Chưa kiểm chứng tải 2–10 người, các đường ghi nền/upload/session, xóa đồng thời,
hoặc retry có thể tự phục hồi chunk thiếu. Cần đóng lỗi phiên/run cũ sau SIGKILL
và chạy lại các gate tải, lỗi và nâng cấp trước khi xét production.

Staging hiện còn dữ liệu thử: một row vector của marker `PGLOAD_26B984EA_0_1`
đã được xóa có chủ ý cho phép thử HTTP 409. Không dùng dataset đó làm baseline
sạch cho bài đo kế tiếp; tạo dataset staging mới hoặc dựng lại daemon.
