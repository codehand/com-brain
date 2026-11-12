# Staging PoC cho ACL Cognee

Thư mục này là PoC riêng cho Giai đoạn 1. `.env` bị Git bỏ qua. **Không chạy `compose.yaml` này trên Docker daemon production**: hai API có quyền Docker socket, dùng host networking, và các port nội bộ `28000`/`28002`. Kết quả tại [phase-1-poc.md](../../memory-bank/phase-1-poc.md).

## Dựng staging tách biệt

Trên host, tạo secret bằng `./poc/rbac/init.sh`. Chạy từ thư mục gốc repo:

```sh
docker run -d --rm --privileged --name mcom-rbac-poc-dind -v "$PWD/poc/rbac:/poc:ro" docker:27-dind
docker exec -w /poc mcom-rbac-poc-dind docker compose up -d --build
docker exec mcom-rbac-poc-dind docker cp /poc/smoke.py mcom-rbac-poc-cognee-1-1:/tmp/rbac-smoke.py
docker exec mcom-rbac-poc-dind docker exec mcom-rbac-poc-cognee-1-1 python /tmp/rbac-smoke.py
```

`smoke.py` tạo user/dataset thử nghiệm mới; chỉ chạy trên staging sạch. Graph marker được chèn trực tiếp để thử định tuyến ACL, không thay cho `cognify`.

## Diễn tập backup lạnh

Dừng các container `cognee-neo4j-*` theo dataset, rồi `docker compose down` (không dùng `-v`). Chạy `sh /poc/backup-volumes.sh` **trong Docker-in-Docker**; archive mặc định ở `/tmp/rbac-backup`. Chép ra host bằng tar stream:

```sh
docker exec mcom-rbac-poc-dind sh -lc 'docker ps -q --filter name=cognee-neo4j- | xargs -r docker stop'
docker exec -w /poc mcom-rbac-poc-dind docker compose down
docker exec mcom-rbac-poc-dind sh /poc/backup-volumes.sh
mkdir -p poc/rbac/backups
docker exec mcom-rbac-poc-dind tar -C /tmp -cf - rbac-backup > poc/rbac/backups/verify.tar
```

Archive chứa `compose.env` và dữ liệu memory; thư mục `backups/` bị Git bỏ qua nhưng phải được giữ riêng tư. Trên máy khác, giải nén `compose.env` thành `poc/rbac/.env` trước khi dựng staging.

Trên daemon trống có cùng image, chép archive trở vào `/tmp/rbac-backup`, chạy `sh /poc/restore-volumes.sh`, rồi `docker compose up -d`. Copy và chạy `recreate-containers.py` bên trong `cognee-1` để tái tạo định nghĩa Docker cho từng graph container, sau đó xác minh bằng `verify-restore.py <dataset-id> <other-dataset-id> <graph-marker>`:

```sh
docker exec -i mcom-rbac-poc-dind tar -C /tmp -xf - < poc/rbac/backups/verify.tar
docker exec mcom-rbac-poc-dind sh /poc/restore-volumes.sh
docker exec -w /poc mcom-rbac-poc-dind docker compose up -d
docker exec mcom-rbac-poc-dind docker cp /poc/recreate-containers.py mcom-rbac-poc-cognee-1-1:/tmp/recreate-containers.py
docker exec mcom-rbac-poc-dind docker exec mcom-rbac-poc-cognee-1-1 python /tmp/recreate-containers.py
```

Backup/restore của production trong `scripts/` chưa bao gồm các container và volume mới này. PoC chưa phải runbook production.
