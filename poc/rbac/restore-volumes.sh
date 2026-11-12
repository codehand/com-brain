#!/bin/sh
# Run only inside the isolated PoC Docker-in-Docker container after the PoC
# volumes have been removed. Refuses to overwrite existing volumes.
set -eu

archive_dir=${1:-/tmp/rbac-backup}
cd "$archive_dir"
sha256sum -c SHA256SUMS
cmp -s ./compose.env /poc/.env || {
  echo "PoC .env differs from the backup; restore the matching credentials first." >&2
  exit 1
}

while IFS= read -r volume; do
  case "$volume" in
    mcom-rbac-poc-postgres|mcom-rbac-poc-neo4j-base|mcom-rbac-poc-storage|cognee-neo4j-data-[a-f0-9]*) ;;
    *) echo "Unexpected volume name: $volume" >&2; exit 1 ;;
  esac
  if docker volume inspect "$volume" >/dev/null 2>&1; then
    echo "Refusing to overwrite existing volume: $volume" >&2
    exit 1
  fi
done < volumes.txt

while IFS= read -r volume; do
  docker volume create "$volume" >/dev/null
  mountpoint=$(docker volume inspect --format '{{.Mountpoint}}' "$volume")
  tar -C "$mountpoint" -xzf "$volume.tar.gz"
done < volumes.txt
echo "Restored $(wc -l < volumes.txt) PoC data volumes."
