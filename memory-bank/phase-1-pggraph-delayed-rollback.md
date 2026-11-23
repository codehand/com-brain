# Rollback cũ xóa dữ liệu sau khi API 2 đã phục hồi

Ngày 2026-11-23. **Đã tái hiện mất dữ liệu trên staging. Production vẫn NO-GO.** Mốc trước là `56ad01c`. Hai API thử chạy trên Docker-in-Docker với PostgreSQL 17.11 và dữ liệu ACL giả. Image điều phối có ID `sha256:b40a8151bd5683c102b066e670af26581ba3e1ac6fa6efa1f9232716d7f442dc`. [Lệnh tái hiện](../poc/postgres-graph/README.md#check-whether-a-delayed-rollback-removes-recovered-data)

## Cách kiểm chứng

1. Sau khi API 1 đã commit node graph và vector của một mục, giữ nó trước giao dịch ghi cạnh. Đợi API 2 xếp hàng trên đúng khóa điều phối của dataset rồi ngắt riêng phiên PostgreSQL giữ khóa. API 1 vẫn chạy.
2. Chốt ở API 1 giữ rollback sau khi đã đọc các ref và row sẽ xóa. Tại chốt, API 1 chưa giữ giao dịch PostgreSQL. Đợi API 2 trả `200/completed` rồi xác nhận bằng audit rằng nó đã commit ghi vào đúng chunk ID đang nằm trong danh sách xóa cũ.
3. Chụp data item, graph, vector, stamp và kết quả recall qua hai API. Nhả chốt để rollback chạy bình thường. Đối chiếu cùng các ID sau khi API 1 trả lỗi. Sau khi ghi nhận kết quả và xác nhận cả hai lần ghi đã dừng, gửi lại đúng payload một lần qua API 2.

## Kết quả

Trong ca đầu, API 2 xác nhận `completed` trong **8,074 giây**. Trước lúc nhả rollback, hai API đều tìm được marker qua `CHUNKS` và `GRAPH_COMPLETION`. Data item có stamp hoàn tất ở cả indexing lẫn cognify và chunk có cạnh graph. Audit có giao dịch API 2 ghi đúng node chunk. Không có giao dịch API 2 ghi lại row vector của chunk đó trong lượt này, nên nó đã dùng vector có sẵn từ lần ghi đầu.

| Dữ liệu hoặc trạng thái | Trước khi nhả rollback | Sau khi API 1 rollback |
| --- | --- | --- |
| Data item của request bị ngắt | Có đúng một ID | ID vẫn tồn tại |
| Graph và vector của cùng chunk ID | Có node, cạnh và vector | API 1 commit xóa node chunk, node tài liệu, hai cạnh và hai row vector của chunk/tài liệu |
| Stamp của item | Indexing và cognify đều hoàn tất | Stamp indexing bị xóa. Stamp cognify vẫn hoàn tất |
| Dataset và recall trên cả hai API | `COMPLETED`. Cả hai đường recall tìm thấy marker | `ERRORED`. `CHUNKS` không tìm thấy marker, còn `GRAPH_COMPLETION` vẫn có marker trong context |
| ACL của Outsider | HTTP 403 trên cả hai đường recall | Vẫn HTTP 403 |

API 1 trả HTTP 500. Mục ghi riêng của API 2 còn nguyên. Trong cả hai lượt, phát lại nguyên payload trả `200/completed` và chuyển trạng thái dataset về `COMPLETED`. Chunk graph và vector vẫn thiếu, và hai API vẫn thiếu marker qua `CHUNKS`.

Lượt lặp dùng dataset mới và tái hiện cùng lỗi. API 2 trả `200/completed` sau **9,322 giây**. Audit thấy rollback cũ xóa hai node, bốn cạnh và hai row vector. Bài đối chứng ngắt phiên sau commit vector chạy trên cùng dataset với marker riêng và để rollback chạy bình thường. API 2 hoàn tất trong **7,817 giây**, cả hai mục vẫn đọc được và replay giữ nguyên ID. Verifier ACL sau lượt lặp đạt trên hai API ở các mục gốc. Không còn phiên giữ khóa điều phối, phiên giữ chốt hoặc schema audit sau thử nghiệm.

Đường rollback đã pin quyết định row nào không còn chủ sở hữu dựa trên ref đọc trước khi xóa. Ghi lại cùng source ref hiện có không thêm quyền sở hữu mới theo run. Khi rollback chạy trễ, nó vẫn có thể xóa row mà run mới đã dùng. Mã xóa stamp indexing theo data item và dataset, còn incremental indexing bỏ qua item có stamp cognify hoàn tất. Điều này phù hợp với việc replay báo hoàn tất dù chunk vẫn thiếu.

## Quyết định

Ưu tiên bảo vệ thao tác xóa và cập nhật stamp theo quyền sở hữu của từng run. Bản sửa cần có bài hồi quy với chính thứ tự trên và thêm bài xác nhận retry chỉ báo hoàn tất khi dữ liệu vật lý đã đủ. Điều chỉnh thời gian phát hiện kết nối PostgreSQL chỉ xử lý phiên còn chờ, trong khi phép thử này API 1 còn sống và tiếp tục rollback qua các kết nối khác.

Phép thử dùng `remember` foreground trên image và backend đã pin, tại đúng điểm indexing sau commit vector. Kết quả xác nhận thứ tự giao dịch này có thể làm mất dữ liệu và trạng thái hoàn tất có thể bị báo sai. Các chế độ ghi khác cần bằng chứng riêng.
