# Kế hoạch đóng cổng PostgreSQL graph sau thử coding proxy

Ngày 2026-11-24. Điểm xuất phát: commit `836f095`, PoC hai API trên Docker-in-Docker dùng `gpt-5.6-sol` qua Responses API. Hai trong ba lượt tải 10 người × 180 giây đạt; lượt còn lại có một proxy response 180,1 giây, client timeout và hai write hiện trong storage mà không có receipt thành công. Production vẫn NO-GO. Mọi thay đổi trong kế hoạch trước cổng cuối chỉ áp dụng staging; stack production và dữ liệu thật giữ nguyên.

**Tiến độ 2026-11-24:** Bước 1 và cổng kỹ thuật Bước 2 đã đạt trên staging.
[Báo cáo và giới hạn](./phase-1-pggraph-cpw-deadline-gate.md). Bước 3 đã chốt
[contract và owner backend](./phase-1-pggraph-backend-decision.md): `mofy`/
`mofy-team` tự duy trì bản vá, bản đầu dùng `CHUNKS`/`GRAPH_COMPLETION`.
Bước 4 đã bắt đầu trên staging: [danh tính/role/key qua hai API](./phase-2-identity-staging.md)
đạt, UI và MCP còn lại. Production vẫn NO-GO.

## 1. Deadline và kết quả write chưa xác định

- Đặt một deadline end-to-end cho mỗi lần gọi LLM qua proxy, nhỏ hơn timeout client 150 giây và PostgreSQL statement timeout 120 giây của bài thử. Tắt retry HTTP ngầm; retry structured output cũng phải nằm trong cùng deadline. Ghi rõ giá trị và điểm áp dụng.
- Khi request `remember` không nhận HTTP 200/completed, client giữ marker, dataset, payload và trạng thái **unknown**. Đối chiếu bằng item/graph/vector trên cả hai API; chỉ công nhận completed khi bằng chứng đủ. Không tự replay một write còn unknown.
- Kiểm tra proxy treo lâu hơn deadline và proxy trả lỗi; xác nhận lời gọi kết thúc trong giới hạn, writer sau không bị giữ khóa quá giới hạn, marker unknown được nhận diện và đối chiếu.

**Đạt khi:** ca chậm có thời gian hữu hạn; không có write bị báo thành công khi thiếu dữ liệu và không có dữ liệu bị bỏ qua chỉ vì mất receipt. Ca proxy bình thường vẫn sinh graph hợp lệ.

## 2. Kiểm chứng hồi quy trên image mới

- Build image và chạy smoke `remember`, graph context, ACL với Ollama tắt.
- Chạy ba fixture mới, mỗi fixture 10 người × 180 giây trên hai API. Ghi profile proxy, pool wait, kết nối Postgres và đối chiếu mọi marker với data/graph/vector trên cả hai API.
- Chạy bốn tổ hợp SIGKILL/ngắt phiên khóa sau graph/vector commit và ca rollback chậm. Chạy lại ca proxy treo có kiểm soát sau khi lắp image cuối.

**Đạt khi:** cả ba lượt không lỗi hoặc pool timeout, p95 `remember` ≤ 60 giây; mọi write xác nhận khớp storage và write unknown có kết quả đối chiếu rõ ràng; mọi outcome fault là true. Bất kỳ lượt nào trượt thì production tiếp tục NO-GO và phải điều tra trước khi sang bước 3.

## 3. Quyết định backend và contract sản phẩm

- Ghi rõ ai duy trì bản vá/fork của adapter `postgres_demo`, revision/image pin, cách nâng cấp và chạy lại gate. Xác nhận mức hỗ trợ upstream; chưa gọi adapter là production-ready khi chưa có owner và quy trình phát hành.
- Chốt nhu cầu `CHUNKS`/`GRAPH_COMPLETION`, quy mô graph UI và có bắt buộc `CYPHER`/`NATURAL_LANGUAGE` không. Backend hiện không hỗ trợ hai search type cuối.
- Tổng hợp kết quả gate và quyết định chọn backend OSS hoặc đánh giá ứng viên khác.

**Đạt khi:** có quyết định backend được ghi và các giới hạn chức năng được chấp nhận rõ; production gate của bước 2 đạt. Nếu chưa, dừng trước Giai đoạn 2.

## 4. Giai đoạn 2: danh tính và các điểm vào, chỉ sau cổng backend

- Trên staging, tạo principal riêng, role Owner/Editor/Reader và grant theo UUID; kiểm 401/403, revoke và failover trên hai API.
- Chuyển UI và MCP thử nghiệm sang credential từng người; không dùng chung backend token. Với MCP, nhắm dataset bằng UUID và kiểm không tạo dataset trùng tên.
- Diễn tập backup, di chuyển dữ liệu, rollback và kiểm memory/ACL trước mọi cutover production.

**Đạt khi:** cùng một principal có cùng quyền qua UI/API/MCP; không rò dữ liệu chéo; backup/restore và rollback được diễn tập. Chuyển production là quyết định riêng sau khi review kết quả cụ thể.
