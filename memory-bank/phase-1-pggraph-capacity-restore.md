# PostgreSQL shared-schema graph: capacity and restore gate

**Ngày:** 2026-11-22. **Kết quả:** gate 2/4/10 dataset và backup/restore lạnh **đạt trên staging riêng**, chưa đủ điều kiện production. Không đổi production hoặc cấu hình MCP/plugin global.

## Dung lượng và cold restart

Docker-in-Docker giới hạn 19,57 GiB RAM và 7 CPU. Hai API Cognee không mount Docker socket. Mỗi mốc tạo memory giả trong dataset mới; sau đó chạy verifier user/grant/data/graph/`recall(CHUNKS)`, graph context và restart hai API. Các số đo RSS là ảnh chụp, chưa phải đỉnh tải kéo dài.

| Dataset | RSS toàn PoC | Kết nối Postgres / max 100 | API healthy sau restart | Host còn trống |
| ---: | ---: | ---: | ---: | ---: |
| 2 | 4.055,6 MiB | 15 | 9,417 s | trên 50 GiB |
| 4 | 4.130,2 MiB | 21 | 9,267 s | trên 50 GiB |
| 10 | 4.238,2 MiB | 35 | 9,700 s | 76,9 GiB |

Ở mốc 10, Postgres volume **124,6 MiB**, Cognee storage **65,0 MiB**, Ollama model cache **1.925,9 MiB**. Dataset row, schema `ds_<UUID>` và vector database UUID đều có đúng 10 mục. Không thấy `OOMKilled` hoặc restart bất thường. Tỷ lệ RSS khoảng 21% giới hạn Docker tại ảnh chụp mốc 10, dưới ngưỡng 80% của kế hoạch; đây chưa phải thử tải 2–10 người kéo dài.

## Backup và restore trên daemon mới

1. [`backup-bundle.py`](../poc/postgres-graph/backup-bundle.py) lấy metadata và fixture riêng tư trước khi dừng Compose, tạo backup lạnh của hai volume Postgres/Cognee và lưu `.env`, fixture, manifest SHA256 trong archive bị Git bỏ qua. Archive **89.957.024 byte**, SHA256 `d5651b137598da0ca54f6e370d0f7bc9683d6f667eeea0f68325ec3cf481159f`; `inspect` xác nhận 10 dataset và đủ member.
2. Dừng daemon cũ rồi mở DIND mới, ban đầu không có volume. Preflight từ chối archive thiếu member, `.env` không khớp và port `28000` bị chiếm; sau các lần từ chối vẫn **0 volume**. Preflight hợp lệ báo trước restore còn **82,7 GiB**, cần tối thiểu **50,32 GiB** gồm reserve 50 GiB, dữ liệu giải nén và archive.
3. Restore hai volume, kéo lại Ollama `llama3.2:3b` và kiểm tra manifest model SHA256 `a52a4a87c5affc63e344f4974f75bcc5b478b40e641df57d0f40941dfc406c94`, dựng hai API. So đủ 10 dataset UUID, graph schema và vector database với manifest: **đạt**.
4. `verify-restore.py --post-restore-write` đạt trên API `28000` và `28002`: user, grant, UUID, data, graph, recall, 401/403; Editor ghi memory mới sau restore và cả hai API recall được. `graph-context-smoke.py` đạt trên cả hai API; schema shared có 6 node/3 edge, private 2 node/1 edge.
5. Chạy lại revoke/failover trên daemon restore: khi API 1 dừng, API 2 vẫn đọc graph/chunk, Editor ghi, quyền đã revoke trả 403; API 1 trở lại cùng nhìn thấy memory và ACL. Verifier fixture chạy lại trên cả hai API **đạt**. Bài failover tạo thêm một dataset, nên ảnh chụp cuối có 11 dataset, RSS **4.109,3 MiB**, 32/100 kết nối Postgres, host còn **76,7 GiB**, không OOM/restart bất thường.

## Giới hạn và quyết định tiếp theo

Kết quả chứng minh tính đúng và khả năng khôi phục của cấu hình PoC ở quy mô thử nghiệm. Adapter `postgres_demo` trong image Cognee tự ghi là **chưa sẵn sàng cho production**. Cần review riêng về tính năng graph bắt buộc, migration, lỗi giữa giao dịch, giới hạn query/pool và chi phí duy trì upstream trước khi chọn backend cho dịch vụ chung. Các số đo không chứng minh độ ổn định dưới tải kéo dài. Bundle có secret giả và chỉ là công cụ staging; không dùng làm backup production.

Sau khi ghi kết quả, daemon DIND tạm đã dừng; `.env` và archive thử nghiệm bị xóa khỏi host. Không còn secret hoặc bundle thử nghiệm trong worktree.
