#!/bin/sh
# Run only inside the isolated PoC Docker-in-Docker container after all services
# and per-dataset Neo4j containers have stopped.
set -eu

archive_dir=${1:-/tmp/rbac-backup}
mkdir -p "$archive_dir"
test ! -e "$archive_dir/SHA256SUMS" || {
  echo "Backup destination already contains SHA256SUMS: $archive_dir" >&2
  exit 1
}

docker volume ls --format '{{.Name}}' |
  grep -E '^(mcom-rbac-poc-(postgres|neo4j-base|storage)|cognee-neo4j-data-[a-f0-9]+)$' |
  sort > "$archive_dir/volumes.txt"
test "$(wc -l < "$archive_dir/volumes.txt")" -ge 5

while IFS= read -r volume; do
  mountpoint=$(docker volume inspect --format '{{.Mountpoint}}' "$volume")
  tar -C "$mountpoint" -czf "$archive_dir/$volume.tar.gz" .
done < "$archive_dir/volumes.txt"

cd "$archive_dir"
sha256sum ./*.tar.gz > SHA256SUMS
cp /poc/.env ./compose.env
chmod 600 ./compose.env
echo "Backed up $(wc -l < volumes.txt) PoC data volumes. Keep compose.env private."
