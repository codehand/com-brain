# Giai đoạn 1, Bước 6: cổng quyết định backend

**Ngày:** 2026-11-20. **Quyết định kỹ thuật:** **không chuyển `neo4j_community` PoC hiện tại sang production**; đổi phương án graph backend hoặc kiến trúc rồi đánh giá lại Giai đoạn 1. Chưa bắt đầu Giai đoạn 2 và chưa thay đổi production.

| Tiêu chí trong [kế hoạch đóng giai đoạn](./phase-1-closeout-plan.md) | Bằng chứng | Kết quả |
| --- | --- | --- |
| ACL trên memory thật, hai API, revoke/failover | [Bước 1–3](./phase-1-poc.md) và bài chạy lại sau restore | Đạt trong staging với bản vá PoC |
| Backup/restore giữ UUID, user, grant, data, graph và recall | [Bước 5](./phase-1-restore.md): 11 volume/8 container, daemon mới, kiểm tra âm tính và ghi/recall sau restore | Đạt trong staging |
| Container dừng/mở ổn định ở 2–10 dataset | [Bước 4](./phase-1-capacity.md): giới hạn 4 tái hiện 409, graph container thoát; dừng graph từ ngoài có thể gây 500 ở request đầu | Không đạt |
| Dung lượng host còn ít nhất 20% sau tạo dataset và backup | 15,8–15,9% tại Bước 4; 14,7% khi staging restore và bundle còn tồn tại | Không đạt |
| Quyền Docker socket có phương án vận hành chấp nhận được | Hai API PoC chạy quyền root và được gắn Docker socket; chưa có cách giới hạn phạm vi phù hợp | Chưa đạt |
| Chi phí duy trì upstream | Image gốc dừng graph container dùng chung khi API 1 đóng; hai API chỉ qua failover khi dùng [`patch-community-adapter.py`](../poc/rbac/patch-community-adapter.py) | Rủi ro duy trì bản vá |

Các ca ACL và restore chứng minh đường dữ liệu có thể hoạt động; chúng không bù được lỗi vòng đời container và quyền Docker socket ở cổng vận hành. Cấu hình cache 12/giới hạn 10 tránh churn trong bài thử hiện tại, nhưng vượt 10 dataset lại đi vào nhánh dừng container đã lỗi; đây không phải giới hạn an toàn cho dịch vụ dùng chung lâu dài.

## Hướng tiếp theo

1. Giữ production hiện tại. Không bật access control trên volume production hoặc chuyển MCP/UI sang đường dùng chung mới lúc này.
2. Chọn một backend graph OSS hoặc kiến trúc không cần API quản lý Docker daemon, hỗ trợ cô lập dataset và hai API dùng chung. Đánh giá khả năng tương thích Cognee, ACL, backup/restore và tải 2–10 người bằng cùng bộ phép thử của Giai đoạn 1. Nếu muốn giữ `neo4j_community`, trước tiên phải xử lý lỗi churn/first-request, giới hạn quyền Docker, dung lượng host và chi phí duy trì bản vá; sau đó chạy lại cổng này.
3. Chỉ khi ứng viên mới qua các ngưỡng bảo mật, dữ liệu và vận hành mới bắt đầu Giai đoạn 2 (user/role/UI), rồi Giai đoạn 3 (MCP theo user) và cutover ở Giai đoạn 4.

Ưu tiên OSS và phạm vi chỉ máy này vẫn giữ nguyên. Việc chọn ứng viên thay thế là công việc kế tiếp, chưa được chứng minh trong PoC này.

**Cập nhật tiêu chí disk 2026-11-22:** [PoC backend kế tiếp](./phase-1-backend-survey.md) dùng reserve tuyệt đối thay cho tỷ lệ 20% để phù hợp dung lượng máy local. Bảng kết quả của PoC cũ ở trên không bị sửa hồi tố. Quyết định không chuyển `neo4j_community` hiện tại sang production vẫn giữ nguyên vì các lỗi churn và quyền Docker socket độc lập với ngưỡng disk.
