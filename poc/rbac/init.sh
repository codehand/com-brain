#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"
if [[ -e .env ]]; then
  echo '.env already exists; keeping the current PoC credentials.'
  exit 0
fi
umask 077
cat > .env <<EOF
POSTGRES_PASSWORD=$(openssl rand -hex 32)
NEO4J_PASSWORD=$(openssl rand -hex 32)
DEFAULT_USER_PASSWORD=$(openssl rand -hex 32)
FASTAPI_USERS_JWT_SECRET=$(openssl rand -hex 32)
NEO4J_ENCRYPTION_KEY=$(openssl rand -hex 32)
EOF
echo 'Created PoC-only .env (ignored by Git).'
