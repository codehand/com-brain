# Dịch vụ riêng cho example backend server v1

Triển khai ngày 2026-11-24 theo yêu cầu cấp ba tài khoản production có quyền
Owner/Editor/Reader thật cho một dataset. Service này chạy song song với stack
`m-com-brain` cũ; không chuyển hai dataset còn lại hoặc thay đổi MCP cũ.

- UI: `http://example-memory.localhost:42854`
- API 1: `http://example-memory.localhost:18100`
- API 2: `http://127.0.0.1:18102`
- Tenant: `mofy-team`
- Dataset: `example-backend-server-v1-memory-5dcec5f9`, UUID
  `169b69f8-901a-521d-bc14-f6483c8d072c`.
- Project dùng dataset: `/Users/mofy/ws/src/gitlab.com/next-eco/example-backend-server-v1`.

Hai API bật authentication và dataset ACL, dùng PostgreSQL graph vá trên image
Cognee 1.6.7-local đã pin cùng FastEmbed và coding proxy Responses. UI dùng
image chính thức đã pin và chỉ biết API 1 qua hostname riêng. Tất cả cổng host
bind `127.0.0.1`; MCP riêng chạy dưới dạng stdio client, không mở thêm cổng.
Mật khẩu của system user, DB,
JWT và proxy nằm trong `.env` mode `0600`, bị Git bỏ qua. Mật khẩu ba user nằm
ngoài Git tại
`/Users/mofy/.config/m-com-brain/production-example-backend-server-v1-accounts.json`
mode `0600`. Không đưa hai tệp này vào issue, log hoặc commit.

## MCP riêng cho dataset này

`.codex/config.toml` và `.mcp.json` có entry `example_v1_memory` /
`example-v1-memory` gọi [`mcp-run.sh`](./mcp-run.sh). Entry `cognee` cũ vẫn
trỏ stack cũ. Khởi động lại Codex hoặc Claude trong repository để nạp entry mới;
Claude có thể yêu cầu duyệt MCP của project lần đầu. `codex mcp list` nhận entry
enabled; `claude mcp list` hiện báo pending approval cho entry mới.

Mỗi tiến trình MCP dùng API key của **một** user, đọc từ
`~/.config/m-com-brain/mcp/example-v1.env` (file đích mode `0600`). Trên máy này, symlink
đó trỏ key Owner của `mofy`. Khi cài cho user OS khác, tạo file riêng trong home
của họ và chỉ cấp key/role tương ứng; không đưa ba key vào cùng một MCP client.
Operator có thể chọn file khác cho lượt kiểm bằng
`EXAMPLE_V1_MCP_CREDENTIAL_FILE=/path/to/user.env`. File cần có
`COGNEE_API_URL`, `COGNEE_API_KEY`, `COGNEE_DATASET_ID`; URL trong Docker network
hiện là `http://cognee-1:8000`. Không commit hoặc in nội dung file key.
Ba file key kiểm thử Owner/Editor/Reader trên máy này đều ở
`/Users/mofy/.config/m-com-brain/mcp/`, mode `0600`; ID để thu hồi nằm trong
`example-v1-key-ids.json` cùng thư mục.

Tool: `remember(data, dataset_id)`,
`recall(query, dataset_id, search_type=CHUNKS|GRAPH_COMPLETION, top_k,
only_context)`, `dataset_count(dataset_id)`. Dùng UUID ở trên cho mọi lệnh.
Bridge từ chối UUID khác trước khi gọi API; Cognee vẫn quyết định role. Bản này
chỉ nhận text, không có tool xóa/chia sẻ hay upload file. Nếu `remember` mất
receipt hoặc trả trạng thái không rõ, kiểm count và dữ liệu trước khi gọi lại.

Ví dụ đọc bằng MCP với key của OS user hiện tại:

```sh
postman mcp tools call recall \
  --arg dataset_id=169b69f8-901a-521d-bc14-f6483c8d072c \
  --arg query=MCP_EXAMPLE_V1_20261125_0249 \
  --allow-stdio --command "$PWD/deploy/example-v1/mcp-run.sh" --json
```

Hướng dẫn test MCP nằm trong `docs/mcp-test.md` của project đích.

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
18 file). Chưa chạy hai API trên bản restore này. Bản dump đó chỉ chứa
database `cognee`, thiếu database vector riêng của dataset; dùng backup toàn
bộ volume PostgreSQL ở mục dưới cho rollback đầy đủ.

[Báo cáo triển khai](../../memory-bank/example-v1-production-accounts.md) ghi
phép thử và giới hạn. MCP đã ghi một fixture text và kiểm đọc/ghi theo key.
Reader login trong Chrome ẩn danh và thấy `1` item trên Datasets/Graph; UI vẫn
ghi `Local User` và hiện nút Delete cho Reader, nên kiểm quyền UI chưa đạt.
Stack cũ và dataset cũ cùng tên vẫn tồn tại với UUID riêng.

## Bản vá timeout 24 giây

[Gate staging](../../memory-bank/example-v1-cpw-sdk24-gate.md) và
[báo cáo triển khai production](../../memory-bank/example-v1-cpw-sdk24-production.md)
ghi các phép thử và sự cố đã khắc phục của bản vá trước. Bản đó dùng image
`mcom-pggraph-cpw-responses:sdk24`; Compose hiện dùng bản `sdk55-f01` ở mục
phục hồi bên dưới. Dataset
đích đã phục hồi bằng `cognify`; không gọi lại `remember` với marker từng nhận
409. Backup lạnh trước nâng cấp nằm ngoài Git tại
`/Users/mofy/.config/m-com-brain/backups/example-v1-sdk24-20261125-112508/`,
mode `0700`. Backup cần cả volume PostgreSQL vì vector của từng dataset nằm
trong database riêng; `cognee-only.dump` chỉ là bản dump bổ sung.

Nếu cần quay về image trước, dùng [`compose.rollback-old.yaml`](./compose.rollback-old.yaml)
với `docker compose -f compose.yaml -f compose.rollback-old.yaml ... up -d
--no-build --wait cognee-1 cognee-2`. Đổi image không hoàn tác write hoặc
migration đã commit; dùng backup lạnh đã kiểm restore khi cần phục hồi dữ liệu.

## Phục hồi F01 của batch ingest 12cf751-b1

Sau khi F01 trả 409 và dataset chuyển sang ERRORED, production được backup
lạnh đầy đủ và nâng hai API lên `mcom-pggraph-cpw-responses:sdk55-f01` với SDK
timeout 55 giây, deadline 60 giây. Gọi `cognify` một lần trên item F01 đã lưu
trả `PipelineRunCompleted`; dataset trở lại COMPLETED, count 4 trên hai API và
data ID F01 giữ nguyên. Không gửi lại `remember` cho F01. Xem
[`example-v1-f01-recovery.md`](../../memory-bank/example-v1-f01-recovery.md)
để biết backup và kết quả kiểm.
