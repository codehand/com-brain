# Dịch vụ Cognee dùng chung có phân quyền

**Trạng thái:** concept đã chốt ngày 2026-11-10; chưa triển khai.

## Quyết định

Cognee sẽ là một dịch vụ memory dùng chung lâu dài cho nhiều người, nhiều project và cả Codex/Claude. Mỗi người có danh tính riêng. Quyền được quyết định tại Cognee theo dataset và được áp dụng giống nhau qua API, Web UI và MCP.

Sử dụng cơ chế user, role, tenant và ACL theo dataset có sẵn của Cognee. Các thao tác cần phân quyền là `read`, `write`, `delete` và `share`. Bắt đầu với ba mức dễ hiểu: Owner (quản lý và chia sẻ), Editor (đọc/ghi), Reader (chỉ đọc). Quyền mặc định là không có quyền; chỉ cấp những dataset cần dùng. Chưa xây ABAC hoặc policy engine riêng. Chỉ xem xét ABAC nếu sau này có quy tắc theo thuộc tính như độ nhạy cảm, thời gian hoặc ngữ cảnh truy cập mà ACL theo dataset không diễn đạt được.

Codex và Claude là client hoạt động dưới danh tính của người dùng hoặc danh tính dịch vụ được cấp riêng. Skill và prompt chỉ hướng dẫn cách dùng memory, không phải lớp bảo mật. Một MCP endpoint dùng chung một token backend không thể thực thi quyền khác nhau cho từng người.

## Ranh giới dữ liệu dự kiến

| Loại dataset | Chủ sở hữu | Ai được truy cập |
| --- | --- | --- |
| Cá nhân | Một người | Chính người đó và người được cấp quyền rõ ràng |
| Project/team | Chủ project hoặc tenant | Thành viên theo grant/role của project |
| Dùng chung toàn tổ chức | Chủ quản trị nội dung | Phần lớn Reader; quyền ghi/xóa được cấp riêng |

Tên dataset giúp nhận biết. **Dataset ID và ACL mới xác định quyền** khi một dataset được chia sẻ giữa nhiều chủ thể. Không dùng tên dataset, prompt, skill hoặc cổng loopback làm ranh giới bảo mật.

## Hiện trạng cần thay đổi trước khi chia sẻ nhiều người

- `compose.yaml` đang đặt `ENABLE_BACKEND_ACCESS_CONTROL=false` và `REQUIRE_AUTHENTICATION=false` cho API; MCP cũng chạy không xác thực. Hai API instance dùng chung Postgres, Neo4j và volume. Các cổng bind `127.0.0.1` chỉ giới hạn truy cập mạng, không phân quyền người dùng trên cùng máy.
- Neo4j hiện là bản Community 5.26.33. Handler `neo4j` mặc định của chế độ multi-tenant tạo database theo dataset, cần Neo4j có multi-database. Handler `neo4j_community` thay bằng một container cho mỗi dataset, nhưng tăng gánh vận hành và cần đánh giá riêng.
- MCP hiện tại dùng một `API_URL` và có thể cấu hình một `API_TOKEN` cho toàn server. Tool `remember`/`recall` hiện chỉ nhận tên dataset. API Cognee đã nhận `datasetId`/`datasetIds`, nhưng MCP chưa chuyển các tham số này. Người được share dataset cần nhắm tới dataset bằng ID; nếu ghi bằng tên, có nguy cơ tạo dataset riêng cùng tên.
- Dữ liệu ghi ở chế độ access control tắt không tự chuyển sang kho cô lập khi bật cờ. Việc chuyển chế độ cần thử nghiệm xuất/nhập hoặc ingest lại, kiểm chứng rồi mới cutover.

## Nguyên tắc triển khai

1. Giữ tối thiểu hai API instance, khả năng backup/restore và cấu hình Codex/Claude ở phạm vi project.
2. Không bật cờ bảo mật trực tiếp trên kho dữ liệu đang chạy. Dựng môi trường thử nghiệm và chứng minh cô lập trước.
3. Mỗi người có credential riêng; không lưu key trong Git, skill, prompt hoặc backup chia sẻ công khai.
4. Chỉ mở API/UI qua HTTPS và một điểm vào có xác thực khi triển khai ngoài máy local. Bỏ hoặc khóa endpoint MCP HTTP dùng chung cũ khi chuyển sang per-user.
5. Chứng minh quyền bằng các bài thử từ chối, không chỉ bằng bài thử truy cập thành công.

## Chưa quyết định trong concept

- Số lượng người/tenant, nơi chạy dịch vụ và có cần truy cập qua mạng hay không.
- Lựa chọn backend graph cho multi-tenant: Neo4j Enterprise/Aura hay phương án khác được thử nghiệm; không mặc định mua license hoặc dùng handler Community.
- Nguồn dữ liệu gốc để chuyển sang kho mới; định dạng xuất/nhập nào giữ được metadata và provenance.
- Mô hình MCP per-user cuối cùng: tiến trình riêng theo user hoặc gateway nhận diện user và chuyển credential an toàn.

Các mục này là cổng quyết định trong [kế hoạch](./shared-access-plan.md), không phải lý do để bật cấu hình hiện tại ngay.

## Ràng buộc được bổ sung ngày 2026-11-12

Giai đoạn đầu phục vụ 2–10 người trong một nhóm, chỉ truy cập trên máy này và ưu tiên mã nguồn mở. Các ràng buộc này không thay đổi quyết định dùng ACL/role của Cognee; chúng chuyển lựa chọn graph backend thành một PoC OSS bắt buộc trước khi triển khai.
