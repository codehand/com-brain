# Quyết định backend PostgreSQL graph cho dịch vụ memory dùng chung

**Quyết định 2026-11-24:** chọn PostgreSQL graph với bản vá `postgres_demo` làm backend để tiếp tục Giai đoạn 2 **trên staging**. `mofy` là owner vận hành; `mofy-team` là nhóm phụ trách review và duy trì. Đây chưa phải chấp thuận cutover production. [Cổng tải/fault mới](./phase-1-pggraph-cpw-deadline-gate.md) đã đạt trên staging. Bản vá chạy trong image pin theo digest và `patch.py` kiểm hash nguồn trước build. Source Cognee 1.6.7-local vẫn mô tả `postgres_demo` là demo và chưa production-ready; project tự nhận trách nhiệm với bản vá theo quy trình bên dưới.

## Contract chức năng đã chốt cho bản đầu

- Dùng `remember`, `recall(CHUNKS)` và `GRAPH_COMPLETION` theo UUID dataset; graph UI chỉ đọc graph nhỏ trong guard hiện tại (tối đa 2.000 node/4.000 edge). Đây là các đường đã được thử với ACL trên hai API.
- Bản đầu không cung cấp `CYPHER` hoặc `NATURAL_LANGUAGE`. Adapter có `supports_cypher_queries=False` và `query()` ném `NotImplementedError`, nên hai search type này cần backend khác hoặc một dự án triển khai riêng nếu nhu cầu thay đổi.
- Các bước danh tính/MCP phải dùng dataset UUID; MCP hiện còn nhận tên dataset cho `remember`/`recall`, nên chưa thể dùng nó làm đường chia sẻ an toàn.

## Trách nhiệm duy trì adapter

`mofy` chịu trách nhiệm vận hành fork/bản vá và quyết định release; `mofy-team` review source, runbook và kết quả gate trong Git. Trước mỗi lần nâng cấp Cognee, owner sẽ pin digest mới, review thay đổi upstream, cập nhật các hash trong `patch.py`, dựng image staging, thử nâng cấp backup từ bản cũ, chạy smoke ACL/restore, ba lượt tải 10 người × 180 giây, bốn ca fault và rollback chậm. Nếu gate trượt, giữ bản đang chạy và không cutover. Quy trình chi tiết nằm trong [UPGRADE.md](../poc/postgres-graph/UPGRADE.md).

Nếu project yêu cầu backend được upstream hỗ trợ production, hoặc bắt buộc `CYPHER`/`NATURAL_LANGUAGE`, loại `postgres_demo` khỏi ứng viên hiện tại và đánh giá backend OSS khác. Không giải quyết được cảnh báo upstream bằng cách đổi riêng handler shared schema sang database-per-dataset vì cả hai dùng cùng adapter.

## Cổng tiếp theo

1. **Đã chốt:** contract search/UI của bản đầu và owner/quy trình release. Có thể bắt đầu Giai đoạn 2 trên staging.
2. **Trước production:** kiểm chứng hoặc chấp nhận có ghi nhận các giới hạn còn lại: đứt mạng khi API còn sống, SIGKILL lặp, mọi điểm lỗi graph/vector/relational, xóa dataset đồng thời và dữ liệu production thật. Hoàn tất danh tính từng người, MCP theo UUID, chuyển dữ liệu và diễn tập rollback.

Trạng thái production vẫn **NO-GO**. Quyết định này chỉ mở công việc staging của Giai đoạn 2; không đổi stack production.
