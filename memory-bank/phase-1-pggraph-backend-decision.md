# Quyết định backend PostgreSQL graph cho dịch vụ memory dùng chung

**Trạng thái 2026-11-24: đề xuất để chốt, chưa chọn cho production.** [Cổng tải/fault mới](./phase-1-pggraph-cpw-deadline-gate.md) đã đạt trên staging. Bản vá chạy trong image pin theo digest và `patch.py` kiểm hash nguồn trước build. Tuy nhiên source Cognee 1.6.7-local vẫn mô tả `postgres_demo` là demo và chưa production-ready. Đây là cảnh báo còn hiệu lực dù bài thử của project đạt.

## Contract chức năng đề xuất cho bản đầu

- Dùng `remember`, `recall(CHUNKS)` và `GRAPH_COMPLETION` theo UUID dataset; graph UI chỉ đọc graph nhỏ trong guard hiện tại (tối đa 2.000 node/4.000 edge). Đây là các đường đã được thử với ACL trên hai API.
- Không hứa `CYPHER` hoặc `NATURAL_LANGUAGE` trong bản đầu nếu người dùng xác nhận không cần. Adapter có `supports_cypher_queries=False` và `query()` ném `NotImplementedError`, nên hai search type này cần backend khác hoặc một dự án triển khai riêng.
- Các bước danh tính/MCP phải dùng dataset UUID; MCP hiện còn nhận tên dataset cho `remember`/`recall`, nên chưa thể dùng nó làm đường chia sẻ an toàn.

## Phương án duy trì nếu chọn adapter này

Project cần một **owner vận hành được nêu tên** chịu trách nhiệm fork/bản vá và release. Trước mỗi lần nâng cấp Cognee, owner sẽ pin digest mới, review thay đổi upstream, cập nhật các hash trong `patch.py`, dựng image staging, thử nâng cấp backup từ bản cũ, chạy smoke ACL/restore, ba lượt tải 10 người × 180 giây, bốn ca fault và rollback chậm. Nếu gate trượt, giữ bản đang chạy và không cutover. Source, runbook và kết quả gate phải được review trong Git trước release. Đây là đề xuất nghĩa vụ bảo trì; chưa có người/nhóm nào nhận trách nhiệm trong phiên này.

Nếu project yêu cầu backend được upstream hỗ trợ production, hoặc bắt buộc `CYPHER`/`NATURAL_LANGUAGE`, loại `postgres_demo` khỏi ứng viên hiện tại và đánh giá backend OSS khác. Không giải quyết được cảnh báo upstream bằng cách đổi riêng handler shared schema sang database-per-dataset vì cả hai dùng cùng adapter.

## Điều kiện mở Giai đoạn 2

1. Xác nhận contract search/UI của bản đầu.
2. Chỉ định owner cho bản vá và chấp nhận quy trình release nêu trên, **hoặc** chọn backend khác có trách nhiệm hỗ trợ rõ ràng.
3. Review đầy đủ các giới hạn còn lại: chưa thử đứt mạng khi API còn sống, SIGKILL lặp, mọi điểm lỗi graph/vector/relational, xóa dataset đồng thời và dữ liệu production thật.

Cho tới khi ba mục này được chốt, trạng thái quyết định production là **NO-GO** và Giai đoạn 2 chưa bắt đầu. Không đổi cấu hình stack production theo tài liệu này.
