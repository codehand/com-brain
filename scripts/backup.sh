#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."
[[ -f .env ]] || { echo 'Missing .env; run ./scripts/init.sh' >&2; exit 1; }
for name in postgres neo4j storage; do
  docker volume inspect "m-com-brain-$name" >/dev/null 2>&1 || {
    echo "Missing volume m-com-brain-$name; start the stack before backup." >&2
    exit 1
  }
done
mkdir -p backups
backup_dir="backups/$(date -u +%Y%m%dT%H%M%SZ)"
mkdir "$backup_dir"
chmod 700 "$backup_dir"

# Stop all writers before copying database files. Resume on exit, including errors.
docker compose stop
trap 'docker compose up -d' EXIT
for name in postgres neo4j storage; do
  docker run --rm \
    --mount "type=volume,source=m-com-brain-$name,target=/source,readonly" \
    --mount "type=bind,source=$PWD/$backup_dir,target=/backup" \
    alpine:3.20 tar -C /source -czf "/backup/$name.tar.gz" .
done
cp .env "$backup_dir/.env"
cp compose.yaml "$backup_dir/compose.yaml"
cp Dockerfile.ui "$backup_dir/Dockerfile.ui"
cp AGENTS.md CLAUDE.md .mcp.json "$backup_dir/"
cp -R ui scripts .codex .agents "$backup_dir/"
mkdir "$backup_dir/.claude"
cp .claude/settings.json "$backup_dir/.claude/settings.json"
cp -P .claude/skills "$backup_dir/.claude/skills"
echo "Backup: $backup_dir"
