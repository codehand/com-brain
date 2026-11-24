# Dịch vụ riêng cho example backend server v1

Triển khai ngày 2026-11-24 theo yêu cầu cấp ba tài khoản production có quyền
Owner/Editor/Reader thật cho một dataset. Service này chạy song song với stack
`m-com-brain` cũ; không chuyển hai dataset còn lại hoặc thay đổi MCP cũ.

- UI: `http://example-memory.localhost:42854`
- API 1: `http://example-memory.localhost:18100`
- API 2: `http://127.0.0.1:18102`
- Tenant: `mofy-team`
- Dataset: `example-backend-server-v1-memory-5dcec5f9`, UUID
  `169b69f8-901a-521d-bc14-f6483c8d072c`, trống khi bàn giao.

Hai API bật authentication và dataset ACL, dùng PostgreSQL graph vá trên image
Cognee 1.6.7-local đã pin cùng FastEmbed và coding proxy Responses. UI dùng
image chính thức đã pin và chỉ biết API 1 qua hostname riêng. Tất cả cổng host
bind `127.0.0.1`; không có MCP trong stack này. Mật khẩu của system user, DB,
JWT và proxy nằm trong `.env` mode `0600`, bị Git bỏ qua. Mật khẩu ba user nằm
ngoài Git tại
`/Users/mofy/.config/m-com-brain/production-example-backend-server-v1-accounts.json`
mode `0600`. Không đưa hai tệp này vào issue, log hoặc commit.

## Vận hành

Từ root repository:

```sh
docker compose --env-file deploy/example-v1/.env -f deploy/example-v1/compose.yaml ps
docker compose --env-file deploy/example-v1/.env -f deploy/example-v1/compose.yaml up -d --no-build
```

Không chạy `down -v`: hai named volume `mcom-example-v1-postgres` và
`mcom-example-v1-storage` chứa user, ACL và dữ liệu. Trước khi nâng cấp image,
áp dụng [quy trình gate](../../poc/postgres-graph/UPGRADE.md). Bản backup lạnh
ban đầu nằm ngoài Git tại
`/Users/mofy/.config/m-com-brain/backups/example-v1-initial-20261124/`.
Backup gồm `postgres.dump`, `storage.tar.gz`, `service.env`, `accounts.json`;
đã khôi phục PostgreSQL và storage vào volume tạm riêng (37 bảng public,
18 file). Chưa chạy hai API trên bản restore này.

[Báo cáo triển khai](../../memory-bank/example-v1-production-accounts.md) ghi
phép thử và giới hạn. UI HTTP, CORS và API login đã được kiểm, nhưng chưa xác
nhận thao tác đăng nhập bằng trình duyệt trong phiên này. Stack cũ và dataset
cũ cùng tên vẫn tồn tại với UUID riêng.
