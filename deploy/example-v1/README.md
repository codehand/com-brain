# Dịch vụ riêng cho example backend server v1

Đây là tài liệu lưu trữ của stack trên cổng `42854`. Dịch vụ hiện tại dùng
[shared memory trên cổng 42864](../multi-dataset/README.md).

Triển khai ngày 2026-11-24 theo yêu cầu cấp ba tài khoản production có quyền
Owner/Editor/Reader thật cho một dataset. Service này chạy song song với stack
`m-com-brain` cũ; không chuyển hai dataset còn lại hoặc thay đổi MCP cũ.

- UI: `http://example-memory.localhost:42854`
- Gateway API (tự chuyển sang API 2 khi API 1 ngừng): `http://example-memory.localhost:18100`
- API 1 trực tiếp: `http://127.0.0.1:18101`
- API 2: `http://127.0.0.1:18102`
- Tenant: `mofy-team`
- Dataset: `example-backend-server-v1-memory-5dcec5f9`, UUID
  `169b69f8-901a-521d-bc14-f6483c8d072c`.
- Project dùng dataset: `/Users/mofy/ws/src/gitlab.com/next-eco/example-backend-server-v1`.

Hai API bật authentication và dataset ACL, dùng PostgreSQL graph vá trên image
Cognee 1.6.7-local đã pin cùng FastEmbed và coding proxy Responses. UI build từ
image chính thức đã pin, vá quyền hiển thị cho ba tài khoản local bằng
[`patch-ui.py`](./patch-ui.py), và gọi gateway qua hostname riêng. Tất cả cổng host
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
hiện là `http://ui-proxy:18100`. Không commit hoặc in nội dung file key.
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
Reader login trong Chrome ẩn danh và thấy `1` item trên Datasets/Graph lúc triển
khai ban đầu. UI lúc đó ghi `Local User` và hiện nút Delete cho Reader; xem mục
kiểm lại quyền UI bên dưới.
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

## Gate hiện tại và quyền

Batch F02–F08 và F09–F25 đã được ghi, đối chiếu manifest và Reader MCP; trạng
thái hai API là `DATASET_PROCESSING_COMPLETED`, count 28. Gate `sdk55-f01`
gồm ba lượt tải 10 user, fault sau commit và restore F01 trên clone; xem
[báo cáo gate](../../memory-bank/example-v1-sdk55-gate.md). Bản backup count 28
`example-v1-20261125T075050Z` đã được restore vào clone riêng tại
`127.0.0.1:18300/18302`: đủ 28 ID, Reader tìm được F01–F25 và graph context
F01/F25. Không dùng clone đó cho write production.

Owner/Editor/Reader đã được kiểm bằng API, MCP và UI clone: Owner xóa dataset
thử, Editor thêm text nhưng không xóa, Reader đọc nhưng không thêm hoặc xóa;
những hành động bị cấm trả HTTP 403. UI production vá từ image UI pin: dùng
email của ba tài khoản production để hiển thị quyền cho dataset này, ẩn hành
động ghi/xóa không được phép, và giữ user trên trang khi API trả 403. Backend
vẫn thực thi ACL. Reader production đã đăng nhập trong Chrome, thấy 28 item và
không còn nút Delete sau tải lại tài nguyên. UI vẫn có nhãn `Local User` ở menu;
đây là nhãn của frontend local, không phải user mà backend xác thực. Khi cập
nhật UI image hoặc tài khoản, `patch-ui.py` phải được kiểm lại; người đã mở UI
trước bản vá cần hard refresh để lấy chunk JavaScript mới.

## Đăng xuất UI

Route `/api/local-signout` của image UI gốc xóa cookie `fastapiusersauth`, nhưng
backend production xác thực bằng cookie `auth_token`. Route cũng lấy địa chỉ
chuyển hướng từ URL nội bộ `0.0.0.0:3000`. [`patch-ui.py`](./patch-ui.py) xóa cả
hai cookie và chuyển về `http://example-memory.localhost:42854/local-login`.
Sau khi thay frontend, một phiên Reader riêng đăng nhập thành công, gọi
`/api/v1/users/me` được 200, logout về trang login và gọi lại endpoint đó được
401; cookie jar rỗng. Chỉ frontend được recreate; monitor vẫn báo hai API
`COMPLETED`, count 28 và UI/gateway HTTP 200.

Khi cập nhật image UI, build lại frontend và kiểm chuỗi login/logout trên URL
production. Tag `mcom-example-v1-frontend:pre-logout-fix` giữ image trước bản
vá trên máy này để quay lại nếu cần.

## Backup và restore

`backup.py` tạo backup lạnh gồm cả hai volume PostgreSQL và storage, Compose,
credential file riêng tư và manifest SHA256. Nó chỉ chạy khi hai API đồng ý về
status/count/ID, dataset `COMPLETED`, và ổn định 15 giây. Ingest và backup
dùng cùng khóa `~/.config/m-com-brain/example-v1-write.lock`; nếu có lượt ingest
đang chạy, backup thất bại an toàn và lịch sẽ thử lại ngày sau. Khi ghi bằng
UI hoặc MCP ngoài `ingest.py`, đặt cửa sổ bảo trì không có write trước khi backup.

```sh
python3 deploy/example-v1/backup.py
python3 deploy/example-v1/monitor.py
```

Backup count 28 ở `example-v1-20261125T075050Z` đã được giải nén vào hai
volume clone, khởi động hai API clone và đối chiếu đủ 28 ID, CHUNKS cùng graph
context. Để diễn tập lại, tạo **hai volume mới**, giải nén
`postgres-volume.tar.gz` và `storage.tar.gz` vào volume tương ứng bằng
`alpine:3.20`, rồi dùng [`compose.restore-gate.yaml`](./compose.restore-gate.yaml)
để chạy `postgres cognee-1 cognee-2` tại 18200/18202. Overlay dùng volume
`external: true`, nên không chạy nếu tên volume đã tồn tại và còn dữ liệu cần
giữ. Sau khi hai API healthy, so status, count, toàn bộ ID trong `manifest.json`
và Reader recall. Không dùng `docker compose down -v` với production.

Hai LaunchAgent trong [`launchd/`](./launchd/) đã cài tại
`~/Library/LaunchAgents/`: monitor mỗi 5 phút, backup hằng ngày lúc 00:30
giờ máy (Asia/Ho_Chi_Minh). Monitor kiểm hai API trực tiếp, gateway, UI, backup
SHA256 và tuổi backup dưới 24 giờ, cùng dung lượng trống tối thiểu 50 GiB.
Lần kiểm lỗi đầu tiên ghi `example-v1-monitor.alert`, gửi macOS notification và
syslog; khi hồi phục, nó xóa cờ và thông báo lại. Log JSON ở
`~/.config/m-com-brain/example-v1-monitor.log`, log backup ở
`~/.config/m-com-brain/example-v1-backup.log`; thư mục này mode `0700`.
Kiểm job bằng `launchctl print gui/$(id -u)/com.mcom.example-v1.monitor`
và `.backup`. Job backup đã được kickstart thủ công, exit 0, tạo bản count 28
`example-v1-20261125T081754Z`; nhánh monitor lỗi/hồi phục đã được chạy thử.

## Khi API 1 ngừng hoạt động

Gateway `18100` dùng API 1 chính và API 2 dự phòng. UI và các file credential
MCP riêng trỏ vào gateway; ingest và monitor dùng hai API trực tiếp
`18101/18102` để phát hiện bất đồng. Khi API 1 dừng, Reader vẫn đọc được
count 28 qua gateway và qua MCP; UI trả 200. Đã thử trên production và khởi
động lại API 1 healthy. Trên clone, Editor ghi một lần qua gateway lúc API 1
dừng, Reader đọc được và write bị 403; sau khi API 1 trở lại, hai API thấy cùng
dữ liệu. Với write mất receipt, kiểm status/count/tên dữ liệu trước khi gửi lại.

```sh
docker compose --env-file deploy/example-v1/.env -f deploy/example-v1/compose.yaml stop cognee-1
python3 deploy/example-v1/monitor.py --api1 http://127.0.0.1:18100 --skip-backup
docker compose --env-file deploy/example-v1/.env -f deploy/example-v1/compose.yaml up -d --no-build --no-deps --wait cognee-1
python3 deploy/example-v1/monitor.py
```

`--api1` trong dòng kiểm failover đo gateway khi API 1 đã tắt; kiểm bình thường
dùng giá trị mặc định `18101`. Đây là dự phòng tiến trình API trên cùng host và
cùng PostgreSQL, không bảo vệ khi host hoặc DB ngừng hoạt động.
