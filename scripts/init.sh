#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."
if [[ -e .env ]]; then
  echo '.env already exists; keeping it unchanged.'
  exit 0
fi

umask 077
postgres_password="$(openssl rand -hex 24)"
neo4j_password="$(openssl rand -hex 24)"
default_user_password="$(openssl rand -hex 24)"
jwt_secret="$(openssl rand -hex 32)"
cat > .env <<EOF
POSTGRES_PASSWORD=$postgres_password
NEO4J_PASSWORD=$neo4j_password
DEFAULT_USER_PASSWORD=$default_user_password
FASTAPI_USERS_JWT_SECRET=$jwt_secret

# Optional Cognee LLM (the default uses local extraction and embeddings):
# LLM_PROVIDER=anthropic
# LLM_MODEL=anthropic/claude-sonnet-5
# LLM_API_KEY=your-anthropic-api-key
EOF
echo 'Created .env with random database passwords.'
