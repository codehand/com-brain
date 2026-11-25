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
  `169b69f8-901a-521d-bc14-f6483c8d072c`, `count=1` sau bài thử MCP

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
- Ngày 2026-11-25, tích hợp MCP stdio riêng theo API key từng user và UUID
  dataset. Editor `remember` thành công text thử
  `MCP_EXAMPLE_V1_20261125_0249: Synthetic MCP integration check for example
  backend server v1. Test color is teal.` Receipt `completed`, data ID
  `44e62182-349b-4b5a-a9ef-98217b3aec60`. Reader `recall(CHUNKS)` lấy đúng
  text và data ID; `GRAPH_COMPLETION` với `only_context=true` cũng chứa marker.
  Owner, Editor, Reader đều đọc `count=1`; Reader `remember` bị HTTP 403 và
  count không tăng. Bridge từ chối UUID dataset cũ khác. Hai API production
  đều trả `count=1` sau ghi. `postman mcp inspect` nhận ba tool; `codex mcp list`
  thấy entry enabled; Claude thấy entry mới nhưng còn pending approval.
  Cấu hình và cách cấp/thu hồi key ở [runbook](../deploy/example-v1/README.md).
- Đăng nhập UI trong cửa sổ ẩn danh mới bằng credential Reader: trang Datasets
  hiện dataset đích với `1` item; Graph hiện nguồn `3 entities · 1 item`.
  UI vẫn ghi `Local User / local@cognee.local` trong menu tài khoản và hiện nút
  `Delete` ở hàng dataset cho Reader. Không bấm xóa trên dataset production;
  quyền xóa qua UI chưa được chứng minh. Hai chi tiết này là lỗi/giới hạn hiển thị
  quyền cần xử lý trước khi coi UI role flow đạt.
- Ngày 2026-11-25, xác định project đích là
  `/Users/mofy/ws/src/gitlab.com/next-eco/example-backend-server-v1`, cập nhật
  MCP config và skill của repo đó sang stdio bridge/UUID. Một fact từ
  `README.md` và `go.mod` tại commit `c45624d` được Editor gửi qua MCP với
  marker `EXAMPLE_BACKEND_SERVER_V1_REPO_C45624D_20261125`. `remember` trả
  HTTP 409 do `InstructorRetryException: Request timed out` ở bước trích xuất
  graph; đối chiếu thấy count tăng 1→2 và Reader `CHUNKS` đọc đúng fact,
  data ID `ac2f0418-545f-4264-b09e-c8ce6540352f`. Không retry để tránh
  bản sao. Reader ghi vẫn bị 403 và UUID dataset khác bị bridge từ chối.
  Vì write không có receipt completed, cổng ghi MCP end-to-end chưa đạt.
- Cổng ghi này đã được phục hồi ngày 2026-11-25: image SDK timeout 24 giây,
  `cognify` đưa dataset về `COMPLETED` mà giữ count=2 và hai data ID gốc;
  Editor MCP ghi marker mới có receipt `completed`, Reader đọc được và ghi bị
  HTTP 403. Trạng thái cuối count=3. Xem [báo cáo production](./example-v1-cpw-sdk24-production.md),
  gồm cả sự cố kiểm thử và rollback đã hoàn tất.

## Giới hạn

Browser attachment của công cụ UI trong phiên báo thiếu network policy; dùng
Orca điều khiển cửa sổ Chrome để kiểm Reader. Chưa kiểm role Owner/Editor và
thao tác ghi/xóa/chia sẻ **trong trình duyệt**. Dữ liệu hiện tại gồm fixture giả
và một fact từ `README.md`/`go.mod`, chưa ingest toàn repository example backend
server v1. Backup ban đầu chỉ dump database `cognee`, thiếu database vector
riêng; [lượt backup và restore đầy đủ](./example-v1-cpw-sdk24-production.md)
đã dùng cả volume PostgreSQL và storage. Client cần khởi động lại để nạp MCP
mới; Claude còn
chờ duyệt entry project lần đầu. Endpoint `cognee` cũ vẫn có thể truy cập stack
cũ, nên đây chưa phải cutover MCP chung. Adapter `postgres_demo` upstream còn
đánh dấu demo, và các giới hạn fault nêu trong
[quyết định backend](./phase-1-pggraph-backend-decision.md) chưa được đóng.
Đây là service production phạm vi một dataset trên localhost; cổng cutover
toàn bộ dịch vụ memory dùng chung vẫn NO-GO.
