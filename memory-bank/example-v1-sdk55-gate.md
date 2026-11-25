# Gate cho image example v1 `sdk55-f01`

Ngày 2026-11-25. Phạm vi: image production
`mcom-pggraph-cpw-responses:sdk55-f01` (host ID
`sha256:139001520e93c46a3c0423cb0460e817e2692fd19abc0a02ce139966f01bffa1`),
SDK timeout 55 giây, deadline mỗi call 60 giây. Image staging có ID khác do
build daemon khác nhưng file `/app/cognee/_cpw_responses.py` trên hai image có
cùng SHA256 `a1c5253e8f0b4ada6e9f1de6d2c64f6c9aaa478de9fe2d7b14d1cc82abd72b2e`.
Hai API staging healthy và cùng dùng tag `sdk55-f01`.
Sau khi build lại UI clone, tag local `sdk55-f01` trỏ image host
`sha256:cf2ddc2dd77c4191e18d216beada4d4a48bc9df4207bc062efd853d12579eea4`.
Đã so SHA256 nội dung 17 file vá/module với image `sha256:139001…` đã qua gate:
tất cả trùng. Hai API production sau chuyển gateway chạy cùng image host mới,
healthy và giữ status `COMPLETED`, count 28; đây không phải một lần chạy lại
toàn bộ gate trên image ID mới.

## Tải 10 user, ba fixture mới

Chạy `run-cpw-sustained.py --image mcom-pggraph-cpw-responses:sdk55-f01`
ba lần, mỗi lần một workdir và fixture ACL mới trên DIND staging hiện có. Mỗi
lượt duy trì write/read/ACL 180 giây trên hai API, có verifier data, graph,
vector, recall, profile và mẫu PostgreSQL.

| Lượt | Request | Write 200/completed | p95 remember | PG đỉnh | Pool timeout | Unknown | Verifier/profile |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 1 | 948 | 63/63 | 6,747 s | 21 | 0 | 0 | exit 0/0 |
| 2 | 931 | 62/62 | 6,726 s | 31 | 0 | 0 | exit 0/0 |
| 3 | 943 | 61/61 | 7,241 s | 43 | 0 | 0 | exit 0/0 |

Cả ba lượt đạt gate hiện hành: 0 lỗi, p95 CHUNKS dưới 2 giây, p95 graph
context dưới 5 giây, p95 remember dưới 60 giây, PG peak dưới 80 kết nối,
không pool timeout, mọi write có receipt và khớp storage. Workdir riêng ở
`/tmp/mcom-sdk55-gate-run{1,2,3}-827b4b6` trên máy này; không có credential
trong Git.

## Fault cùng image

Bật overlay coordinator fault cùng image `sdk55-f01`. Bốn tổ hợp ngắt phiên
khóa/SIGKILL API 1 sau commit graph/vector đều exit 0 và mọi trường `outcome`
là true. API 2 hoàn tất, run cũ không còn STARTED, data/graph/vector và ACL
được đối chiếu trước replay, replay giữ nguyên ID. Ca rollback chậm với
`--replay` cũng exit 0: không xóa chunk API 2 đã dựng lại, item stamp và ID
giữ nguyên. JSONL ở `/tmp/mcom-sdk55-gate-fault-{api-kill,lock-session}-827b4b6.jsonl`
và `/tmp/mcom-sdk55-gate-delayed-rollback-827b4b6.jsonl`.

## Restore backup F01 trên clone

Backup lạnh trước rollout SDK 55 tại
`/Users/mofy/.config/m-com-brain/backups/example-v1-f01-sdk55-20261125-133954/`
được kiểm lại SHA256 đúng manifest và `gzip -t` qua. Restore toàn bộ volume
PostgreSQL và Cognee storage vào volume mới `mcom-example-v1-restore-gate-*`,
chạy clone qua [`compose.restore-gate.yaml`](../deploy/example-v1/compose.restore-gate.yaml)
ở cổng 18200/18202, cùng image `sdk55-f01`. Không trỏ vào volume production.

Hai API clone ban đầu healthy, dataset ERRORED, count 4 và đúng bốn data ID
trước phục hồi, gồm F01. Một lần `POST /api/v1/cognify` trên clone API 2 trả
HTTP 200 `PipelineRunCompleted`, run ID
`700536eb-295e-429a-b79a-b3ac00bde6df`. Sau đó hai API đều COMPLETED,
count 4, giữ nguyên bốn ID; Reader CHUNKS và GRAPH_COMPLETION context tìm được
F01 trên cả hai API. `phase2-identity-smoke.py` exit 0 trên clone: role
Owner/Editor/Reader, denied write/delete/share, revoke key/quyền, một Editor
write mới và recall qua hai API đều đạt.

Giới hạn: backup này được tạo trước F02–F08, nên bài restore chưa kiểm bản
backup sau batch count 11. DIND tải/fault là daemon staging đã tồn tại, dùng
fixture mới từng lượt, không phải daemon sạch mới. Những fact dài hơn vẫn có
thể vượt SDK timeout 55 giây. UI, backup định kỳ, giám sát và failover đường
truy cập chưa nằm trong gate này.
