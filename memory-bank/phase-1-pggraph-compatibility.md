# PostgreSQL graph shared-schema: compatibility and failover gate

**Ngày:** 2026-11-22. **Trạng thái:** gate ngắn và failover **đạt trên staging**, chưa đủ điều kiện production. [Gate capacity/restore tiếp theo](./phase-1-pggraph-capacity-restore.md) cũng đã chạy; production không thay đổi.

## Cấu hình

- Hai API từ image Cognee digest `84584eade25cd9526ef4fe8dd550be69fb974fb1083bde9e498da451fad0dfc6`, `GRAPH_DATABASE_PROVIDER=postgres_demo`, `GRAPH_DATASET_DATABASE_HANDLER=postgres_graph_shared`, pgvector per-dataset và Postgres image digest `7d0a41464797aeb9862dfdc0bbf1526b82cfd324cdd8036df19e3545f4a9ccb8`.
- Ollama image digest `910d0d8107b538fb0894e63163eb195de0cc7aefcbc666dc62d3b18f71124592`; model `llama3.2:3b` có manifest SHA256 `a52a4a87c5affc63e344f4974f75bcc5b478b40e641df57d0f40941dfc406c94`. Docker-in-Docker `docker:27-dind` đã pull digest `aa3df78ecf320f5fafdce71c659f1629e96e9de0968305fe1de670e0ca9176ce`.
- Hai API chạy user `cognee` và chỉ mount `/cognee-storage`; không có Docker socket. Postgres và Ollama cùng mạng host **bên trong daemon thử nghiệm**, không publish ra host production. Secret thử nghiệm ở `.env` bị Git bỏ qua.

## Bằng chứng đã chạy

1. `llm-smoke.py`: `remember/cognify` hoàn tất sau **23 giây**; graph 2 node/1 edge, `recall(CHUNKS)` cùng marker trên API `28000` và `28002`.
2. `llm-acl-smoke.py`: Owner/Reader/Editor/Outsider với hai dataset memory thật; 401 không token, 403 ngoài quyền, Editor ghi bằng UUID, Reader không ghi/xóa/chia sẻ; recall rõ/không nêu dataset và `GET /graph` đúng quyền trên cả hai API. Chạy hai lượt, một lượt lưu fixture riêng tư cho verifier.
3. [`graph-context-smoke.py`](../poc/postgres-graph/graph-context-smoke.py): `GRAPH_COMPLETION` với `onlyContext=true` trả marker được phép trên hai API, không có marker dataset khác; dataset ngoài quyền trả 403. Postgres có schema `ds_<UUID>` cho mỗi dataset, bảng graph của shared chứa 4 node/2 edge, private 2 node/1 edge trước thử concurrent; marker không lẫn schema. Sau concurrent, 6 node/3 edge và 4 node/2 edge; verifier vẫn đạt.
4. [`concurrent-remember-smoke.py`](../poc/postgres-graph/concurrent-remember-smoke.py): hai lời gọi `remember/cognify` đồng thời vào hai dataset qua API 1/2 cùng hoàn tất (wall **24,9 giây**, request elapsed **24,9/12,4 giây**); cả `CHUNKS` và `GRAPH_COMPLETION` trên hai API tìm đúng marker.
5. [`run-failover.sh`](../poc/postgres-graph/run-failover.sh): bên ngoài API dừng API 1, giữ API 2 chạy. Revoke `read/write` tác dụng với token còn hạn trên cả hai API. Khi API 1 dừng, API 2 tiếp tục đọc graph/chunk, Editor ghi và recall memory mới, người đã bị thu hồi quyền vẫn nhận 403. Sau khi API 1 trở lại, cả hai API thấy marker cũ/mới và cùng chặn write đã revoke. Chạy lại verifier fixture cho user/grant/data/graph/vector/ACL và graph context đều đạt.

Ảnh chụp sau failover ở **6 dataset**: API 1/2 RSS khoảng **527/529 MiB**, Postgres **234 MiB**, Ollama **2.791 GiB**; Postgres có **27** connection tại thời điểm chụp; không container nào `OOMKilled` hoặc restart bất thường. Host còn **77 GiB**, trên reserve 50 GiB. Các số đo này chỉ là ảnh chụp, không đại diện tải kéo dài.

## Cổng tiếp theo

- [Đã đo 2/4/10 dataset và restore trên daemon mới](./phase-1-pggraph-capacity-restore.md): UUID, user/grant, data, graph, pgvector/recall, schema và preflight archive/secret đạt trong staging.
- Chưa đo lock wait, độ trễ dưới tải kéo dài, thử lỗi giữa giao dịch hoặc kiểm tra Postgres restart theo một ma trận lỗi đầy đủ.
- Review production-readiness/hardening của adapter `postgres_demo`: source image ghi rõ *not production-ready*. Các bài kiểm thử thành công ở trên không thay đổi trạng thái hỗ trợ này.
