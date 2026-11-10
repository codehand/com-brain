#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."
backup_dir="${1:-.}"
[[ -d "$backup_dir" ]] || { echo 'Usage: ./scripts/restore.sh backups/YYYYMMDDTHHMMSSZ (or . inside a copied backup folder)' >&2; exit 1; }
backup_dir="$(cd "$backup_dir" && pwd)"
for name in postgres neo4j storage; do
  [[ -f "$backup_dir/$name.tar.gz" ]] || { echo "Missing $name.tar.gz" >&2; exit 1; }
done
[[ -f "$backup_dir/.env" ]] || { echo 'Missing backup .env' >&2; exit 1; }
for file in compose.yaml Dockerfile.ui ui/nginx.conf; do
  [[ -f "$backup_dir/$file" ]] || { echo "Missing backup $file" >&2; exit 1; }
  if ! cmp -s "$backup_dir/$file" "$file"; then
    echo "The current $file differs from the backup. Use the configuration stored in the backup before restoring." >&2
    exit 1
  fi
done

# Refuse to overwrite a stack that already has data.
for name in postgres neo4j storage; do
  if docker volume inspect "m-com-brain-$name" >/dev/null 2>&1; then
    echo "Volume m-com-brain-$name already exists. Restore only on a fresh machine or after explicitly removing the old volumes." >&2
    exit 1
  fi
done

if [[ "$backup_dir/.env" != "$PWD/.env" ]]; then
  cp "$backup_dir/.env" .env
fi
chmod 600 .env
for name in postgres neo4j storage; do
  docker volume create "m-com-brain-$name" >/dev/null
  docker run --rm \
    --mount "type=volume,source=m-com-brain-$name,target=/target" \
    --mount "type=bind,source=$backup_dir,target=/backup,readonly" \
    alpine:3.20 tar -C /target -xzf "/backup/$name.tar.gz"
done
docker compose up -d
