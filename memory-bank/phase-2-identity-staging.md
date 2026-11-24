# Giai đoạn 2: kiểm chứng danh tính và role trên staging

Ngày 2026-11-24. Chạy trên Docker-in-Docker tách biệt với production, hai API
Cognee cùng image `sha256:57e586bb150b005aa983d5c4b30db99311b077339a594417f6b700d9f41d14c1`
và PostgreSQL graph vá. Dùng user, tenant, dataset, marker và API key giả; script
không in credential. Production không thay đổi.

## Phép thử

[`phase2-identity-smoke.py`](../poc/postgres-graph/hardening/phase2-identity-smoke.py)
tạo một team tenant, ba role Owner/Editor/Reader và một dataset dùng chung bằng
API chính thức. Mỗi role nhận đúng tập quyền dataset. Ba user được thêm vào
team và gán role; một user thuộc team không có role và một outsider được dùng
để kiểm tra từ chối. Script xác nhận active tenant và capability trên cả hai
API. Chỉ tenant owner có `manage_users`, `grant_capabilities` và
`revoke_capabilities`; role Owner của dataset không có quyền quản trị tenant.

Editor ghi một marker thật; Owner, Editor và Reader đều recall được bằng UUID
trên hai API. Reader cũng lấy được graph context bằng `GRAPH_COMPLETION`.
Outsider bị từ chối với cả `CHUNKS` và `GRAPH_COMPLETION`; user team không có
grant nhận 403. Truy vấn `CHUNKS` không chỉ định dataset của hai user này trả
200 nhưng không chứa marker. Reader không
ghi hoặc xóa được; Editor không chia sẻ được. Owner chia sẻ quyền đọc cho user
team không có role, rồi thu hồi; hai API cập nhật quyền ngay. Owner xóa một
dataset thử riêng, Reader bị từ chối. API key của Editor xác định đúng user
và recall được trên hai API; sau khi xóa key, cả hai trả 401. Thu hồi quyền
`write` của role Editor làm lần ghi mới trả 403 trên cả hai API, trong khi
quyền đọc vẫn còn. Request thiếu credential trả 401.

Chạy `python3 -m py_compile` đạt. Script được copy vào API 1 trong DIND và
chạy bằng Python của image; **exit code 0**, mọi kiểm tra status và nội dung
đều đạt. Bài chạy cuối mất khoảng 8 giây. Lệnh chạy lại:

```sh
docker exec mcom-pggraph-poc-dind docker cp \
  /poc/hardening/phase2-identity-smoke.py \
  mcom-pggraph-poc-cognee-1-1:/tmp/phase2-identity-smoke.py
docker exec mcom-pggraph-poc-dind docker exec \
  mcom-pggraph-poc-cognee-1-1 python /tmp/phase2-identity-smoke.py
```

## Giới hạn và bước tiếp theo

Kết quả xác nhận đường API/ACL với user giả trong staging, chưa xác nhận UI
đăng nhập từng người, MCP với dataset UUID, ingress, danh sách người dùng thật
hoặc chuyển dữ liệu. Script tạo fixture giả mới ở mỗi lần chạy trong daemon
thử nghiệm; không dùng daemon này làm baseline tải sạch. Tiếp theo kiểm UI
với credential riêng, rồi MCP per-user; production vẫn **NO-GO**.

## Tài khoản mẫu cho `example-backend-server-v1`

Theo yêu cầu ngày 2026-11-24, đã tạo tenant staging `mofy-team` với ID
`42b58469-0419-4ee9-931c-80be11bb73ee` và dataset **trống** tên
`example-backend-server-v1-memory-5dcec5f9`, ID
`5c137d48-d3b2-5137-8c8f-b5d3473a6f0d`. Dataset production cùng tên có
UUID khác và không bị sửa hoặc sao chép dữ liệu. Script
[`provision-example-staging.py`](../poc/postgres-graph/provision-example-staging.py)
đã tạo ba user có role riêng:

| Role | Email staging |
| --- | --- |
| Owner | `example-v1-owner-9ef65515@example.com` |
| Editor | `example-v1-editor-9ef65515@example.com` |
| Reader | `example-v1-reader-9ef65515@example.com` |

Login và đọc số item `0` của dataset qua cả hai API đã đạt cho cả ba user.
Mật khẩu riêng được lưu ngoài Git ở
`/Users/mofy/.config/m-com-brain/staging-example-backend-server-v1-accounts.json`
với quyền file `0600`; bản tạm trong API container đã xóa. UI staging chưa
được dựng, nên các tài khoản này hiện chỉ được kiểm qua API.
