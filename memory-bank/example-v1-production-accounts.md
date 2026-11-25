# Ba tài khoản production cho example backend server v1

Ngày 2026-11-24. Theo yêu cầu của `mofy`, triển khai [service riêng](../deploy/example-v1/README.md)
trên cùng máy để cấp quyền dataset thật cho ba user. Stack `m-com-brain` cũ
vẫn chạy, không đổi auth/ACL hoặc client. Dataset cũ cùng tên
`dd247f1e-81e6-5d8e-8160-f5ce144e7037` có `count=0`; hai dataset khác có
12 item tổng cộng và ở lại stack cũ. Không sao chép dữ liệu.

## Tài khoản và địa chỉ

- UI: `http://example-memory.localhost:42854`
- Tenant `mofy-team`: `47787e50-c2e4-49dd-a778-a182ad5cb3a5`
- Dataset mới `example-backend-server-v1-memory-5dcec5f9`:
  `169b69f8-901a-521d-bc14-f6483c8d072c`, `count=0`

| Role | Email | Quyền dataset |
| --- | --- | --- |
| Owner | `example-v1-owner-4e27909a@example.com` | read, write, delete, share |
| Editor | `example-v1-editor-4e27909a@example.com` | read, write |
| Reader | `example-v1-reader-4e27909a@example.com` | read |

Mật khẩu ở
`/Users/mofy/.config/m-com-brain/production-example-backend-server-v1-accounts.json`
ngoài Git, mode `0600`; bản tạm trong container đã xóa. Đây là mật khẩu mới,
khác staging.

## Bằng chứng

- Image Cognee vá từ source pin bằng [`Dockerfile.hardening`](../poc/postgres-graph/Dockerfile.hardening);
  cùng cấu hình pool, recovery, FastEmbed và Responses proxy như gate staging.
- Lượt thử đầu trên stack mới trượt `remember` HTTP 409 vì Compose thiếu
  `EMBEDDING_PROVIDER=fastembed`; đã sửa cấu hình. Sau sửa,
  [`phase2-identity-smoke.py`](../poc/postgres-graph/hardening/phase2-identity-smoke.py)
  đạt exit 0 qua hai API: role ACL, `CHUNKS`, `GRAPH_COMPLETION`, truy vấn không
  dataset, share/revoke, delete, API key revocation. Xóa toàn bộ fixture giả
  cùng volumes của lượt thử rồi dựng stack sạch.
- Trên stack sạch, ba user production đăng nhập và đọc dataset `count=0` qua
  cả API 1 và API 2, kể cả sau stop/start. Request không credential nhận 401;
  Editor cố chia sẻ nhận 403. CORS preflight từ origin UI trả 200 và
  `access-control-allow-origin` đúng origin. UI hostname trả HTTP 200; frontend
  không chứa mật khẩu system user trong environment.
- Backup lạnh ban đầu có `postgres.dump`, `storage.tar.gz`, `.env` và credential
  file riêng tư. Catalog `pg_restore` đọc được; tar có 49 member hợp lệ; các
  file mode `0600`. Khôi phục vào container và volumes tạm thành công: 37 bảng
  public, 18 file storage. Stack chính khởi động lại khỏe và ba user tiếp tục
  đăng nhập.
- Ngày 2026-11-25, `mofy` xác nhận đã đăng nhập thành công tài khoản Reader
  qua UI riêng ở cổng `42854`. Đây là xác nhận đăng nhập; chưa có bằng chứng
  thao tác đọc hoặc từ chối ghi qua giao diện.

## Giới hạn

Browser attachment của công cụ UI trong phiên báo thiếu network policy. Người
dùng đã xác nhận Reader login, nhưng chưa kiểm hiển thị dataset và các quyền
Owner/Editor/Reader **trong trình duyệt**. Backup
đã khôi phục DB/storage riêng lẻ nhưng chưa chạy API trên bản restore hoặc
restore trên daemon khác. Service không có MCP; client
Codex/Claude hiện tại vẫn trỏ stack cũ. Adapter `postgres_demo` upstream còn
đánh dấu demo, và các giới hạn fault nêu trong
[quyết định backend](./phase-1-pggraph-backend-decision.md) chưa được đóng.
Đây là service production phạm vi một dataset trên localhost; cổng cutover
toàn bộ dịch vụ memory dùng chung vẫn NO-GO.
