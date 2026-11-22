# Giai đoạn 1, Bước 5: backup và restore hoàn chỉnh

**Ngày:** 2026-11-20. **Kết quả:** đạt trên Docker-in-Docker staging, chưa áp dụng production. Dữ liệu, user và mật khẩu trong bài thử đều là giả; bundle và `.env` được giữ ngoài Git.

## Quy trình đã chạy

1. Trên staging có 8 dataset, chạy [`verify-restore.py`](../poc/rbac/verify-restore.py) bằng fixture riêng tư: hai API trả đúng user, grant, dataset UUID, data item UUID, graph có node, `recall(CHUNKS)` cho ba marker và 401/403 khi thiếu quyền.
2. Chạy `python3 poc/rbac/backup-bundle.py backup`. Script đối chiếu graph container với Postgres, dừng graph và Compose để tạo backup lạnh. Bundle chứa manifest, checksum, `.env` riêng tư, fixture riêng tư và **11 volume dữ liệu** (Postgres, Cognee storage, Neo4j base, 8 graph theo dataset); dung lượng nén khoảng **92 MiB**. Model Ollama là cache, được kéo lại và kiểm tra digest khi restore.
3. Kiểm tra âm tính: archive thiếu một thành phần bị từ chối; `.env` không khớp bị từ chối. Dừng daemon cũ, mở Docker-in-Docker mới với **0 volume**. Preflight sạch đạt. Cho listener chiếm port Bolt `7687`: preflight từ chối rõ ràng, số volume vẫn là **0**.
4. Trên daemon mới, chạy `python3 poc/rbac/backup-bundle.py restore --archive poc/rbac/backups/phase1-restore`. Script kiểm tra checksum/config/secret/port trước khi tạo volume, build image, giải nén 11 volume, kéo model, dựng Compose, đối chiếu metadata trong Postgres rồi tái tạo 8 định nghĩa graph container với đúng UUID, volume và port. Verifier đạt trên **cả API 28000 và 28002**; Editor ghi một memory mới bằng dataset UUID sau restore và hai API đều recall được marker mới.
5. Chạy lại bài thu hồi quyền và failover Bước 3 trên daemon vừa restore: token còn hạn bị chặn sau revoke ở cả hai API; API 2 tiếp tục đọc/ghi và áp dụng ACL khi API 1 dừng; sau khởi động lại API 1, cả hai API cùng trả đúng marker/quyền. Chạy lại verifier fixture Bước 1–2 sau failover: hai API vẫn đạt. Sau khi ghi quyết định Bước 6, lặp lại bài Bước 3 ở mốc **10 dataset** và verifier Bước 1–2 vẫn đạt. Script Python biên dịch và `git diff --check` đều đạt.

## Kiểm tra vận hành sau restore

Ảnh chụp cuối tại 10 dataset: 8 graph container đang chạy (2 định nghĩa chưa được truy cập nên còn dừng), RSS PoC **9.096 MiB**, graph volume **5.160 MiB** chưa nén, không có `OOMKilled`, restart count ngoài chủ ý hoặc port Bolt trùng. Host còn **67,5 GiB / 14,7%** khi daemon và bundle thử nghiệm còn tồn tại. Đây là ảnh chụp tại một thời điểm, không xác nhận tải kéo dài và không làm thay đổi kết luận Bước 4 về churn/first-request 500.

## Phạm vi của kết quả

Runbook này cần Docker-in-Docker tách biệt và image/config PoC đã pin. Bản vá vòng đời graph, quyền Docker socket của API, giới hạn container và ngưỡng disk vẫn là rủi ro của backend `neo4j_community`. [`backup-bundle.py`](../poc/rbac/backup-bundle.py) là công cụ thử nghiệm; [`scripts/backup.sh`](../scripts/backup.sh) của production chưa bao phủ các graph volume/metadata này. Không dùng bundle PoC làm backup production.

Sau khi ghi bằng chứng và kiểm chứng cuối ở 10 dataset, daemon Docker-in-Docker được dừng; `.env` và bundle `phase1-restore` thử nghiệm được xóa khỏi host. Không còn secret hoặc archive thử nghiệm trong worktree.
