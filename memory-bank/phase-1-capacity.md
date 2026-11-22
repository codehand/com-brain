# Giai đoạn 1, Bước 4: dung lượng và độ ổn định

**Ngày:** 2026-11-19. **Kết quả đánh giá:** không đạt tiêu chí dừng/mở container; chỉ cấu hình giữ tối đa 10 graph container chạy liên tục qua các bài ACL/failover đã thử. Chưa đổi production.

## Môi trường và cách đo

- Docker-in-Docker tách biệt, Cognee image đúng digest production nhưng có [bản vá PoC](../poc/rbac/patch-community-adapter.py) để một API đóng cache không dừng graph container đang dùng chung. Hai API, Postgres/pgvector, Neo4j base, Ollama `llama3.2:3b`; `DATABASE_MAX_LRU_CACHE_SIZE=12`. Docker daemon được cấp **19,57 GiB RAM và 7 CPU**.
- [`measure-capacity.py`](../poc/rbac/measure-capacity.py) đọc `docker stats`, trạng thái graph container, volume và dung lượng host. RSS là **ảnh chụp tại một thời điểm**, không phải đỉnh tải hoặc số đo kéo dài. [`measure-cold-start.py`](../poc/rbac/measure-cold-start.py) dừng một graph container, khởi động lại cả hai API để bỏ cache cũ, đợi `/health`, rồi đo GET graph đầu tiên và recall có marker trên cả hai API. Mỗi mốc có một lượt cold start.
- Các mốc dataset được đo sau khi tạo rồi xóa **dữ liệu giả** trong daemon tạm. Neo4j base và Ollama đang chạy, model còn nạp khi chụp ba mốc dưới đây; không cộng lặp bộ nhớ container DIND ở host.

| Dataset | Graph container chạy | RSS graph | RSS toàn PoC | Disk  volume graph | API healthy lại | GET graph đầu tiên | Recall sau đó |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2 | 2 | 1.080 MiB | 5.599 MiB | 1.031 MiB | 8,769 s | 5,112 s | 0,366 s |
| 4 | 4 | 2.214 MiB | 6.750 MiB | 2.063 MiB | 8,921 s | 4,972 s | 0,372 s |
| 10 | 10 | 5.163 MiB | 10.005 MiB | 5.157 MiB | 9,122 s | 5,128 s | 0,399 s |

Số trong bảng dùng dấu chấm để tách hàng nghìn MiB. API 2 truy vấn cùng marker sau API 1: GET graph **0,08–0,09 s**, recall **0,13–0,15 s**. Các graph container có port Bolt riêng, không phát hiện trùng port ở cả ba mốc. Không có `OOMKilled` hoặc Docker restart count ngoài chủ ý trong các ảnh chụp này. Mốc 10 dùng khoảng **50%** RAM 19,57 GiB của Docker cho riêng PoC, dưới ngưỡng 80% đề xuất; chưa chứng minh ngưỡng này dưới tải kéo dài cùng các dịch vụ khác. Một dataset gần rỗng đã chiếm khoảng **516 MiB disk** và thường **430–585 MiB RSS**.

Filesystem host còn **72,6–73,1 GiB, tương đương 15,8–15,9%**, đã thấp hơn ngưỡng 20% của [kế hoạch](./phase-1-closeout-plan.md) trước khi chụp backup. Với filesystem khoảng 460 GiB, cần thêm khoảng **19 GiB trống** để đạt 20%; chưa có quyền tự xóa dữ liệu khác của host.

## Các ca dừng/mở và giới hạn cấu hình

1. **Neo4j base:** khi dừng base, GET graph và recall dataset đang hoạt động vẫn trả 200. Sau khi tạo lại API mà base vẫn dừng, `/health` trả **503** vì không kết nối được `127.0.0.1:7687`; Compose đợi API 1 healthy nên API 2 không được mở. Base vẫn cần cho cấu hình/health hiện tại.
2. **Dừng graph bên ngoài handler:** khi dừng một graph container đã được hai API cache, GET graph đầu tiên trả **500**. Sau khi container được khởi động lại, API 2 còn trả 500 một lần do kết nối Bolt cũ; retry sau đó 200. Nếu khởi động lại **cả hai API** sau khi dừng graph, lần truy vấn đầu tự mở graph và trả 200 với độ trễ khoảng 5 giây như bảng. Đây là quy trình phục hồi có phối hợp, không phải tự phục hồi trong suốt.
3. **Giới hạn 4 container:** với 8 dataset, `NEO4J_COMMUNITY_MAX_CONTAINERS=4` làm handler ghi nhiều lần chọn cùng một container để dừng trong recall không chỉ định dataset; API 1 trả **409**. Hai container graph thử nghiệm sau đó `Exited (64)` và log Neo4j báo lỗi thiết lập mật khẩu khi khởi động; một container khác `Exited (137)` nhưng `OOMKilled=false`. Không thể khẳng định data trong các volume lỗi còn sử dụng được. Marker của dataset có nội dung vẫn recall 200 sau khi đưa giới hạn về 10; các container lỗi không được dùng làm nguồn backup.

Vì vậy giới hạn 4 **không đáp ứng** tiêu chí ổn định của Bước 4. Cấu hình 10 container và cache 12 qua bài ACL/failover ở 10 dataset mà không có 409, nhưng nếu tạo thêm dataset vượt giới hạn, handler lại bắt đầu dừng container. Trước khi dùng chung lâu dài cần giới hạn số dataset ở tầng API/vận hành hoặc thay kiến trúc graph. API hiện chạy quyền root và gắn Docker socket của daemon; chưa có biện pháp giới hạn quyền Docker socket.

Sau bài thử Bước 4, staging được dựng lại sạch với giới hạn 10. Chạy lại **Bước 1** (`remember`, 2 node/1 edge, recall hai API), **Bước 2** (Owner/Reader/Editor/Outsider, 200/401/403, graph và recall rõ/không nêu dataset trên hai API) và **Bước 3** (revoke bằng token còn hạn, API 2 vẫn đọc/ghi khi API 1 dừng, API 1 trở lại cùng quyền) đều đạt. Đây là kiểm chứng hồi quy sau khi đổi giới hạn về 10; không xóa được lỗi của chế độ dừng/mở.

**Kết luận Bước 4:** đánh giá và kiểm chứng hồi quy đã hoàn thành; **ngưỡng chấp nhận vận hành không đạt**. Bước 5 vẫn sẽ diễn tập backup/restore để có đủ bằng chứng cho cổng quyết định Bước 6. Không chuyển production sang backend này khi các rủi ro trên chưa được giải quyết hoặc chấp nhận rõ ràng.
