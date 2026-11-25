# Kế hoạch phân quyền cho Cognee dùng chung

**Trạng thái 2026-11-25:** Giai đoạn 0 đã kiểm kê và restore. Sau khi `neo4j_community` trượt [cổng cũ](./phase-1-decision.md), PostgreSQL graph đã đạt [cổng tải/fault kỹ thuật trên staging](./phase-1-pggraph-cpw-deadline-gate.md). [Quyết định backend](./phase-1-pggraph-backend-decision.md) chọn bản vá `postgres_demo` cho Giai đoạn 2 trên staging, với `mofy` là owner vận hành và `mofy-team` phụ trách review. [Bài danh tính/role/key qua hai API](./phase-2-identity-staging.md) đã đạt trên staging. [Service production riêng một dataset](./example-v1-assessment.md) đã đạt gate dữ liệu, tải/fault/restore, ACL qua UI/API/MCP, backup/monitor và failover API 1. Cổng cutover chung vẫn NO-GO vì giới hạn single-host/DB, UI bundle vá và backend graph tự duy trì.
**Concept:** [shared-access-concept.md](./shared-access-concept.md).

## Kết quả cần đạt

Một người dùng đăng nhập được trên UI và dùng Codex/Claude với danh tính của mình. Cognee chỉ cho họ đọc, ghi, xóa hoặc chia sẻ các dataset được cấp quyền. Hai API instance thực thi cùng một chính sách. Không có đường qua MCP, UI, API hoặc truy vấn không chỉ định dataset làm lộ memory của người khác.

### Chính sách ban đầu để review

| Vai trò trong một dataset | read | write | delete | share |
| --- | --- | --- | --- | --- |
| Owner | Có | Có | Có | Có |
| Editor | Có | Có | Không | Không |
| Reader | Có | Không | Không | Không |
| Không được cấp quyền | Không | Không | Không | Không |

Đây là bộ role **đề xuất tạo**, không phải ba role mặc định của Cognee. Owner là chủ sở hữu dataset hoặc principal được cấp đủ bốn quyền. Khả năng quản lý user/role/tenant là quyền cấp tenant riêng, không tự suy ra từ `share` của dataset. Tránh đặt tên role là `admin` cho đến khi xác minh cơ chế kế thừa quyền của phiên bản Cognee đang dùng; mã nguồn hiện có fallback cấp mọi tenant capability cho role tên `admin`.

## Kiến trúc đích đề xuất

```mermaid
flowchart LR
    H[Người dùng] --> C[Codex / Claude]
    H --> UI[Web UI]
    C --> M[MCP theo từng người hoặc gateway có xác thực]
    M --> G[HTTPS ingress]
    UI --> G
    G --> A1[Cognee API 1]
    G --> A2[Cognee API 2]
    A1 --> P[Postgres / pgvector]
    A2 --> P
    A1 --> N[Graph backend hỗ trợ dataset isolation]
    A2 --> N
```

- API: `ENABLE_BACKEND_ACCESS_CONTROL=true`, `REQUIRE_AUTHENTICATION=true`; giữ cùng JWT secret trên hai instance. Mọi lối vào phải đi qua chính sách xác thực và ACL của Cognee.
- Graph: dùng bản vá `postgres_demo` với handler `postgres_graph_shared` và schema theo dataset UUID trên staging. `mofy`/`mofy-team` duy trì bản vá và gate nâng cấp. Backend này chưa được chấp thuận cutover production.
- Vector: giữ pgvector với database theo dataset UUID như cấu hình đã kiểm chứng trên staging.
- MCP: không tiếp tục dùng một HTTP MCP server với một backend token cho mọi người. Ưu tiên tiến trình MCP riêng cho mỗi user/agent client với key của chính user đó; nếu cần một endpoint HTTP chung, gateway phải xác thực từng request và truyền đúng danh tính. Key nằm ngoài Git và có quy trình cấp/thu hồi.
- Dataset chia sẻ: dùng UUID khi gọi API. Cần bổ sung `dataset_id` cho MCP `remember`, `dataset_ids` cho `recall`, và kiểm tra các tool liên quan trước khi bật grant cho người khác. Cập nhật skill/prompt project để dùng UUID cho dataset được share.

## Các giai đoạn thực hiện

### 0. Chốt đầu vào và dựng bản thử nghiệm

1. Kiểm kê phiên bản image, danh sách dataset ID/chủ sở hữu, số lượng dữ liệu, nguồn file gốc và các client đang kết nối. Ghi metadata tổng hợp, không đưa nội dung memory hay key vào Git.
2. Chạy `scripts/backup.sh` khi có cửa sổ dừng ghi. Thử restore vào môi trường tách biệt và xác nhận đọc được mẫu dữ liệu bằng API/MCP; backup chưa thử restore không được coi là phương án rollback đã kiểm chứng.
3. Ghi nhận phạm vi 2–10 người, một nhóm, chỉ trên máy này, ưu tiên OSS; xác nhận nguồn dữ liệu có thể ingest lại và ma trận quyền thực tế.

**Đạt khi:** có inventory, backup khôi phục được, ma trận quyền được chủ dữ liệu duyệt. **Không động vào stack đang chạy** trong giai đoạn khảo sát.

### 1. Chứng minh backend cô lập được dữ liệu

1. Dựng staging riêng với hai Cognee API, Postgres/pgvector và ứng viên graph backend OSS; dùng image digest được pin. Với `neo4j_community`, kiểm tra cụ thể: handler gọi Docker CLI, phát hành Bolt tại `localhost` của Docker host, tạo một container và một volume theo dataset. Cần chứng minh hai API container cùng kết nối được và các volume mới được backup/restore.
2. Bật access control và xác thực trên staging. Tạo hai user, hai dataset, ít nhất một grant `read` và một grant `write`.
3. Kiểm tra từng API instance: owner ghi/đọc được; user không có grant nhận từ chối; user có `read` không ghi/xóa được; truy vấn không chỉ định dataset không thấy dữ liệu ngoài quyền; graph traversal không lẫn dataset.
4. Đo dung lượng và thời gian tạo database/schema theo dataset. Kiểm tra cả backup/restore của backend mới; nếu chọn Aura hoặc dịch vụ graph từ xa, backup volume Neo4j hiện tại không bao phủ nó.

**Đạt khi:** backend OSS đáp ứng ma trận quyền qua cả hai API và restore được. Nếu không có phương án OSS đạt, dừng tại cổng quyết định kiến trúc: thay đổi backend, số API instance hoặc chính sách license sau khi người dùng review; không bật cờ trên Neo4j Community production để thử.

### 2. Danh tính, role và điểm vào

1. Tạo user/tenant/role và grant theo dataset bằng API chính thức. Xác định ai có tenant capabilities `manage_users`, `grant_capabilities`, `revoke_capabilities`; kiểm tra active tenant khi cấp/quản lý dataset; không dùng role `admin` như lối tắt.
2. Chuyển UI sang đăng nhập từng người, bỏ thói quen dùng chung default user. Xác nhận mọi API call của UI mang đúng credential và cả hai API instance chấp nhận cùng session.
3. Đặt HTTPS ingress trước API/UI nếu có truy cập ngoài localhost; chỉ mở cổng cần thiết. Không để API 18000/18002 hoặc MCP 18001 không xác thực thành đường vòng.
4. Cấp API key riêng cho từng người/client, lưu trong secret store hoặc cấu hình local không commit; kiểm tra cấp lại, thu hồi và hết hạn theo khả năng của Cognee.

**Đạt khi:** cùng một user được nhận diện nhất quán qua UI và hai API; không credential thì 401, thiếu quyền thì 403, thu hồi key chặn được request tiếp theo.

### 3. Tích hợp MCP per-user và dataset ID

1. Chọn một trong hai cách: MCP stdio riêng theo user (ưu tiên cho Codex/Claude CLI) hoặc HTTP MCP gateway xác thực từng client. Kiểm chứng cách client đưa token từ môi trường/secret store vào MCP mà không commit key hoặc cài plugin global.
2. Mở rộng hoặc đóng góp upstream cho Cognee MCP: `remember(dataset_id=...)` và `recall(dataset_ids=...)` phải chuyển tới các trường `datasetId`/`datasetIds` API đã hỗ trợ. Rà thêm `cognify_status` và các tool sửa/xóa để thao tác trên dataset được share không dựa vào tên.
3. Thay `scripts/apply-to-project.py`, `.codex/config.toml`, `.mcp.json`, `AGENTS.md`, `CLAUDE.md` và skill để cấu hình theo principal và dataset UUID được cấp. Không tự tạo dataset cùng tên khi user muốn ghi vào dataset được share.
4. Tắt endpoint MCP HTTP dùng chung cũ hoặc giới hạn nó cho quản trị trong mạng riêng sau khi client đã chuyển.

**Đạt khi:** hai user gọi cùng một dataset ID qua MCP và nhận kết quả đúng quyền; một user không dùng key của user khác; `remember` không tạo bản sao dataset cùng tên; thiếu quyền được trả về rõ ràng.

### 4. Di chuyển dữ liệu, cutover và rollback

1. Thử xuất/nhập dữ liệu hiện có trên staging (VM hoặc Docker daemon riêng) bằng cơ chế Cognee hỗ trợ. `scripts/restore.sh` dùng tên volume cố định nên không restore song song với production trên cùng Docker daemon. Nếu không giữ được graph, vector, provenance hoặc metadata cần thiết, ingest lại từ nguồn gốc. Ghi lại mapping dataset cũ → owner/tenant/dataset ID mới và các grant cần cấp.
2. So sánh số lượng data item, trạng thái pipeline và tập câu hỏi recall mẫu sau chuyển. Không so sánh chỉ bằng tên dataset.
3. Đóng băng ghi, tạo backup lạnh lần cuối, chuyển dữ liệu theo runbook đã thử, mở client mới theo từng nhóm nhỏ. Giữ stack cũ tách mạng và chỉ đọc trong thời gian quan sát.
4. Nếu lỗi quyền, mất dữ liệu hoặc suy giảm truy vấn: ngừng ghi ở stack mới, trỏ client về stack cũ theo cấu hình cũ và restore từ backup đã thử khi cần. Không đổi cờ access control qua lại trên cùng volume để rollback.

**Đạt khi:** tất cả dataset được gán owner và grant, recall mẫu khớp, không có truy cập chéo, backup mới restore được, hai API healthy sau cutover.

### 5. Vận hành và kiểm chứng định kỳ

- Ghi log tối thiểu `actor`, hành động, dataset ID, kết quả/403 và request ID; không log token hay nội dung memory. Kiểm tra năng lực audit thực tế của Cognee và bổ sung ở ingress nếu thiếu.
- Có quy trình onboarding/offboarding: tạo user/key, cấp role, thu hồi grant/key, kiểm tra quyền còn lại.
- Kiểm tra định kỳ trường hợp Reader ghi/xóa, user không quyền recall, truy vấn không chỉ định dataset, UI và MCP cùng một principal, failover từ API 1 sang API 2, và restore backup.
- Cập nhật README/runbook khi endpoint, secret handling và phương án backup thay đổi.

## Bộ kiểm thử bắt buộc trước cutover

| Tình huống | Kỳ vọng |
| --- | --- |
| Không credential gọi API/MCP | Bị từ chối trước khi đọc/ghi |
| A không có grant trên dataset B | Không đọc, ghi, xóa hoặc suy ra nội dung B |
| A có `read` trên dataset B bằng UUID | Đọc được; ghi/xóa/chia sẻ bị từ chối |
| A có `write` trên dataset B bằng UUID | Ghi vào đúng dataset B; không tạo dataset mới cùng tên |
| Truy vấn không nêu dataset | Chỉ trả dữ liệu được phép đọc |
| UI, Codex và Claude dùng cùng principal A | Cùng tập quyền, không phụ thuộc client |
| Thu hồi grant/key của A | Request mới bị từ chối trên cả hai API instance |
| API 1 ngừng | API 2 vẫn thực thi đúng ACL |
| Restore từ backup mới | Owner, grant, dữ liệu và key policy được kiểm chứng lại |

## Rủi ro và cổng quyết định để review

| Vấn đề | Tác động | Đề xuất |
| --- | --- | --- |
| Backend graph OSS | Community không có multi-database cho handler mặc định; handler `neo4j_community` cần Docker host, Bolt localhost và volume riêng | PoC trên staging với hai API và backup đầy đủ; nếu không đạt, xem lại ràng buộc kiến trúc trước khi triển khai |
| MCP chỉ nhận tên dataset | Shared dataset không thể nhắm đích an toàn bằng tên | Bổ sung dataset ID vào MCP trước khi rollout role/grant |
| Một MCP token dùng chung | Mọi client có cùng quyền | MCP theo user hoặc gateway có xác thực; bỏ endpoint chung cũ |
| Dữ liệu chế độ cũ | Bật cờ không tự chuyển dữ liệu | Backup + staging + thử import/ingest lại + cutover riêng |
| Hai API và UI | Có thể lệch auth/session hoặc đi vòng ingress | Test cùng JWT secret, ACL trên cả hai và route UI qua điểm vào chung |

**Đã chốt:** 2–10 người, một nhóm, chỉ trên máy này, ưu tiên OSS; PostgreSQL graph vá có owner cho Giai đoạn 2 trên staging; bản đầu dùng `CHUNKS`/`GRAPH_COMPLETION`. **Còn cần chốt trước khi cutover:** (1) ai là Owner/Editor/Reader trên từng dataset thật; (2) nguồn dữ liệu nào có thể ingest lại; (3) MCP stdio per-user có phù hợp các client đang dùng không; (4) các giới hạn fault còn lại của backend. Production vẫn cần review riêng.

## Nguồn đối chiếu

- Cấu hình thực tế: [`compose.yaml`](../compose.yaml), [`.mcp.json`](../.mcp.json), [`.codex/config.toml`](../.codex/config.toml). Image Cognee hiện báo `1.6.7-local`; Neo4j báo `5.26.33 community`.
- Mã nguồn đúng revision image Cognee: [handler hỗ trợ](https://github.com/topoteretes/cognee/blob/8853378eae5366addb064e758e560a456146ae1a/cognee/infrastructure/databases/dataset_database_handler/supported_dataset_database_handlers.py), [permission types](https://github.com/topoteretes/cognee/blob/8853378eae5366addb064e758e560a456146ae1a/cognee/modules/users/permissions/permission_types.py), [API remember](https://github.com/topoteretes/cognee/blob/8853378eae5366addb064e758e560a456146ae1a/cognee/api/v1/remember/routers/get_remember_router.py), [API recall](https://github.com/topoteretes/cognee/blob/8853378eae5366addb064e758e560a456146ae1a/cognee/api/v1/recall/routers/get_recall_router.py), [MCP client](https://github.com/topoteretes/cognee/blob/8853378eae5366addb064e758e560a456146ae1a/cognee-mcp/src/cognee_client.py), [hướng dẫn permission](https://github.com/topoteretes/cognee/blob/8853378eae5366addb064e758e560a456146ae1a/.agents/skills/cognee-permissions/SKILL.md).
- Chi tiết ứng viên Community: [Neo4jCommunityDatasetDatabaseHandler](https://github.com/topoteretes/cognee/blob/8853378eae5366addb064e758e560a456146ae1a/cognee/infrastructure/databases/graph/neo4j_driver/Neo4jCommunityDatasetDatabaseHandler.py) và [neo4j_community_containers](https://github.com/topoteretes/cognee/blob/8853378eae5366addb064e758e560a456146ae1a/cognee/infrastructure/databases/graph/neo4j_driver/neo4j_community_containers.py).
