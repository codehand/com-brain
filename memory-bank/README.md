# Memory bank

- [Concept đã chốt](./shared-access-concept.md): mục tiêu, ranh giới quyền và các giả định.
- [Kế hoạch triển khai để review](./shared-access-plan.md): kiến trúc đích, các giai đoạn, tiêu chí nghiệm thu, rủi ro và quyết định còn mở.
- [Giai đoạn 0: kiểm kê và diễn tập restore](./phase-0-baseline.md): số liệu hiện trạng, backup đã kiểm chứng và đầu vào đã chốt.
- [Giai đoạn 1: PoC ACL trên staging](./phase-1-poc.md): kết quả hai API, memory thật, quyền dataset và failover.
- [Kế hoạch đóng Giai đoạn 1](./phase-1-closeout-plan.md): thứ tự các bài thử và ngưỡng chấp nhận.
- [Bước 4: dung lượng và độ ổn định](./phase-1-capacity.md): số đo 2/4/10 dataset và lỗi dừng/mở graph.
- [Bước 5: backup và restore](./phase-1-restore.md): diễn tập trên daemon mới và kiểm chứng hồi quy.
- [Bước 6: quyết định backend](./phase-1-decision.md): không chuyển PoC `neo4j_community` hiện tại sang production.
- [Sàng lọc graph backend OSS thay thế](./phase-1-backend-survey.md): ứng viên trong image Cognee, rủi ro và cổng PoC kế tiếp.
- [PostgreSQL graph: gate tương thích và failover](./phase-1-pggraph-compatibility.md): kết quả staging với hai API, ACL, graph recall và ghi đồng thời.
- [PostgreSQL graph: dung lượng và restore](./phase-1-pggraph-capacity-restore.md): số đo 2/4/10 dataset, backup lạnh, daemon mới và hồi quy ACL/failover.
- [PostgreSQL graph: review trước production](./phase-1-pggraph-readiness.md): điểm chặn, bằng chứng source và thứ tự hardening.
- [PostgreSQL graph: vòng hardening staging](./phase-1-pggraph-hardening.md): image vá cục bộ, migration, pool/lock, graph UI, fault injection và restore.
- [PostgreSQL graph: tiếp quản khi cognify gián đoạn](./phase-1-pggraph-cognify-faults.md): phục hồi dữ liệu, phiên graph còn chờ sau SIGKILL và thử phát hiện kết nối đã mất.
- [PostgreSQL graph: tiếp quản sau khi commit một phần](./phase-1-pggraph-partial-write-faults.md): audit thứ tự rollback, phục hồi dữ liệu và các run còn STARTED sau SIGKILL.
- [PostgreSQL graph: rollback chậm sau bàn giao](./phase-1-pggraph-delayed-rollback.md): tái hiện API 1 xóa chunk đã được API 2 phục hồi và retry báo hoàn tất khi dữ liệu vẫn thiếu.
- [PostgreSQL graph: kiểm chứng rollback fencing](./phase-1-pggraph-rollback-fencing.md): lỗi tìm thấy khi build/smoke, kết quả sau sửa, receipt 409 và cổng SIGKILL còn mở.
- [PostgreSQL graph: kiểm chứng phục hồi sau SIGKILL](./phase-1-pggraph-sigkill-verification.md): hai điểm lỗi trên image fenced, đối chứng PostgreSQL `1s`, dữ liệu phục hồi và run cũ còn `STARTED`.
- [PostgreSQL graph: sửa phục hồi sau SIGKILL](./phase-1-pggraph-sigkill-recovery-fix.md): recovery giữ khóa dataset, đóng run cũ và kiểm chứng fault cùng tải trên image mới.
- [PostgreSQL graph: sửa reporter timing tải](./phase-1-pggraph-profile-reporter.md): hỗ trợ pha duy trì nhiều write và kiểm tra khóa theo từng dataset.
- [PostgreSQL graph: thử coding proxy Responses](./phase-1-pggraph-cpw-responses.md): ba lượt tải 10 người, fault trên image proxy và production gate.
- [PostgreSQL graph: kế hoạch đóng gate](./phase-1-pggraph-execution-plan.md): thứ tự sửa deadline, kiểm chứng, quyết định backend và chuẩn bị danh tính/MCP.
- [PostgreSQL graph: gate sau deadline proxy](./phase-1-pggraph-cpw-deadline-gate.md): mô phỏng lỗi, ba lượt tải và ma trận fault trên image mới.
- [PostgreSQL graph: quyết định backend cho staging](./phase-1-pggraph-backend-decision.md): contract tìm kiếm, owner duy trì adapter và cổng production còn lại.
- [Giai đoạn 2: danh tính/role/key trên staging](./phase-2-identity-staging.md): kiểm ACL qua hai API và những điểm UI/MCP còn lại.
- [Ba tài khoản production cho example v1](./example-v1-production-accounts.md): service riêng một dataset, quyền theo role và các giới hạn còn lại.
- [Gate image sdk55-f01](./example-v1-sdk55-gate.md): tải, fault và restore staging.
- [Đánh giá example v1](./example-v1-assessment.md): kết quả gate một dataset và quyết định chưa mở rộng service dùng chung.

Các tài liệu này ghi quyết định, kế hoạch và kết quả kiểm kê. Stack cũ vẫn giữ
cấu hình một người dùng; service example v1 là stack riêng đã bật auth và ACL.
