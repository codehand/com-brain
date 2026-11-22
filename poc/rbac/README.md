# Staging PoC cho ACL Cognee

Thư mục này là PoC riêng cho Giai đoạn 1. `.env` bị Git bỏ qua. **Không chạy `compose.yaml` này trên Docker daemon production**: hai API có quyền Docker socket, dùng host networking, và các port nội bộ `28000`/`28002`. Kết quả tại [phase-1-poc.md](../../memory-bank/phase-1-poc.md).

## Dựng staging tách biệt

Trên host, tạo secret bằng `./poc/rbac/init.sh`. Chạy từ thư mục gốc repo:

```sh
docker run -d --rm --privileged --name mcom-rbac-poc-dind -v "$PWD/poc/rbac:/poc:ro" docker:27-dind
docker exec -w /poc mcom-rbac-poc-dind docker compose up -d ollama
docker exec mcom-rbac-poc-dind sh /poc/pull-model.sh
docker exec -w /poc mcom-rbac-poc-dind docker compose up -d --build
docker exec mcom-rbac-poc-dind docker cp /poc/llm-smoke.py mcom-rbac-poc-cognee-1-1:/tmp/llm-smoke.py
docker exec mcom-rbac-poc-dind docker exec mcom-rbac-poc-cognee-1-1 python /tmp/llm-smoke.py
docker exec mcom-rbac-poc-dind docker cp /poc/llm-acl-smoke.py mcom-rbac-poc-cognee-1-1:/tmp/llm-acl-smoke.py
docker exec mcom-rbac-poc-dind docker exec -e RBAC_ACL_FILLER_DATASETS=7 mcom-rbac-poc-cognee-1-1 python /tmp/llm-acl-smoke.py
```

`pull-model.sh` kiểm tra manifest SHA256 của `llama3.2:3b` sau khi tải; image Ollama cũng được pin bằng digest trong Compose. `llm-smoke.py` kiểm tra `remember`/`cognify`/`recall(CHUNKS)` với memory do pipeline tạo. `llm-acl-smoke.py` kiểm tra Owner/Reader/Editor/Outsider, recall và graph trên cả hai API với memory thật. `RBAC_ACL_FILLER_DATASETS=7` tạo thêm 7 dataset giả để cùng dataset Bước 1 và 2 dataset ACL đạt mốc 10; bỏ biến này để chạy ca ACL tối thiểu. Mỗi lần chạy tạo user/dataset mới; dùng staging sạch để đánh giá từng lượt. Staging đặt graph-engine cache 12 và tối đa 10 container dataset. `patch-community-adapter.py` vá **chỉ image PoC** để việc một API đóng graph adapter không dừng Neo4j của API còn lại; Docker build sẽ lỗi nếu mã nguồn upstream khác đoạn đã kiểm tra. Xem kết quả và giới hạn ở [phase-1-poc.md](../../memory-bank/phase-1-poc.md). `smoke.py` là phép thử ACL cũ bằng graph marker chèn trực tiếp, không thay cho `cognify`.

## Thu hồi quyền và failover (Bước 3)

Chạy trên staging có ít dataset để vẫn còn chỗ cho bài kiểm chứng hồi quy. Script chạy **trong API 2**, xác nhận nhãn Compose của API 1 trước khi dừng và luôn khởi động lại API 1 trong `finally`:

```sh
docker exec mcom-rbac-poc-dind docker cp /poc/revoke-failover-smoke.py mcom-rbac-poc-cognee-2-1:/tmp/revoke-failover-smoke.py
docker exec mcom-rbac-poc-dind docker exec mcom-rbac-poc-cognee-2-1 python /tmp/revoke-failover-smoke.py
```

Sau đó chạy lại `llm-smoke.py` và `llm-acl-smoke.py` để kiểm chứng Bước 1–2 trên cùng image. Nếu đã có 2 dataset từ hai lượt Bước 3 (một lượt lỗi, một lượt đạt) và 1 dataset từ lượt Bước 1, đặt `RBAC_ACL_FILLER_DATASETS=5` để tổng là 10. Trên staging mới chỉ có một lượt Bước 3 và một lượt Bước 1, dùng 6 dataset giả để đạt 10.

Sau khi ghi kết quả, dừng staging bằng `docker stop mcom-rbac-poc-dind` trên host. Container chạy với `--rm` nên daemon và volume tạm bên trong sẽ bị xóa. Xóa `poc/rbac/.env` do `init.sh` tạo khi không còn cần secret thử nghiệm; đừng chép archive PoC chứa `compose.env` vào Git.

## Diễn tập backup lạnh (Bước 5)

Trên staging đang chạy, tạo fixture riêng tư bằng `RBAC_RESTORE_FIXTURE_OUT=/tmp/rbac-restore-fixture.json` khi chạy `llm-acl-smoke.py`; script này chỉ tạo fixture nếu đường dẫn chưa tồn tại. Kiểm tra fixture trước backup:

```sh
docker exec -i mcom-rbac-poc-dind docker exec -i mcom-rbac-poc-cognee-1-1 python - /tmp/rbac-restore-fixture.json < poc/rbac/verify-restore.py
python3 poc/rbac/backup-bundle.py backup
```

Lệnh backup đối chiếu Postgres với các graph container rồi dừng graph và Compose trước khi lưu volume, manifest và `SHA256SUMS`. Bundle mặc định ở `poc/rbac/backups/phase1-restore/` trên **host**, nên có thể sao chép cả thư mục sang máy khác. Bundle chứa `compose.env` và fixture có mật khẩu thử nghiệm; thư mục `backups/` bị Git bỏ qua nhưng cần giữ riêng tư. Chỉ dùng dữ liệu giả trong daemon tách biệt.

Trên máy đích, dùng cùng phiên bản repo/config. Tạo `.env` từ bundle nếu máy đó chưa có, rồi mở Docker-in-Docker **mới và trống**. Nếu đang diễn tập trên cùng máy, dừng daemon cũ bằng `docker stop mcom-rbac-poc-dind` trước khi tạo daemon mới:

```sh
install -m 600 poc/rbac/backups/phase1-restore/compose.env poc/rbac/.env
docker run -d --rm --privileged --name mcom-rbac-poc-dind -v "$PWD/poc/rbac:/poc:ro" docker:27-dind
python3 poc/rbac/backup-bundle.py check --archive poc/rbac/backups/phase1-restore
python3 poc/rbac/backup-bundle.py restore --archive poc/rbac/backups/phase1-restore
```

`check` từ chối archive thiếu/sai checksum, `.env` khác, volume/container đã tồn tại hoặc port đã bị chiếm **trước khi tạo volume**. `restore` kéo lại model Ollama và kiểm tra digest, tái tạo đúng tên/port/volume graph container theo Postgres rồi chạy verifier trên hai API, kể cả một lượt Editor ghi và recall sau restore. Cần giữ nguyên bundle cho đến khi kiểm chứng xong. Kết quả và giới hạn nằm ở [phase-1-restore.md](../../memory-bank/phase-1-restore.md).

Backup/restore của production trong `scripts/` chưa bao gồm các container và volume mới này. PoC chưa phải runbook production.
