# Memory bank

- [Concept đã chốt](./shared-access-concept.md): mục tiêu, ranh giới quyền và các giả định.
- [Kế hoạch triển khai để review](./shared-access-plan.md): kiến trúc đích, các giai đoạn, tiêu chí nghiệm thu, rủi ro và quyết định còn mở.
- [Giai đoạn 0: kiểm kê và diễn tập restore](./phase-0-baseline.md): số liệu hiện trạng, backup đã kiểm chứng và đầu vào đã chốt.
- [Giai đoạn 1: PoC ACL trên staging](./phase-1-poc.md): kết quả hai API, memory thật, quyền dataset và failover.
- [Kế hoạch đóng Giai đoạn 1](./phase-1-closeout-plan.md): thứ tự các bài thử và ngưỡng chấp nhận.
- [Bước 4: dung lượng và độ ổn định](./phase-1-capacity.md): số đo 2/4/10 dataset và lỗi dừng/mở graph.
- [Bước 5: backup và restore](./phase-1-restore.md): diễn tập trên daemon mới và kiểm chứng hồi quy.
- [Bước 6: quyết định backend](./phase-1-decision.md): không chuyển PoC `neo4j_community` hiện tại sang production.

Các tài liệu này ghi quyết định, kế hoạch và kết quả kiểm kê. Chưa có thay đổi nào cho cấu hình xác thực hoặc phân quyền của stack đang chạy.
