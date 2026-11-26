#!/bin/sh
set -eu

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
CREDENTIAL_FILE=${SHARED_MEMORY_MCP_CREDENTIAL_FILE:-"$HOME/.config/m-com-brain/mcp/shared-memory-owner.env"}
NETWORK=${SHARED_MEMORY_MCP_NETWORK:-mcom-shared-memory_default}
if [ ! -r "$CREDENTIAL_FILE" ]; then
  echo "MCP credential file is missing or unreadable" >&2
  exit 1
fi

exec docker run --rm -i \
  --network "$NETWORK" \
  --env-file "$CREDENTIAL_FILE" \
  --mount "type=bind,src=$SCRIPT_DIR/mcp_server.py,dst=/app/mcp_server.py,readonly" \
  --entrypoint python \
  cognee/cognee-mcp@sha256:32ddfdf969dd6c910d36372af6b50a8de079d2f0880620691acebcda89c6ff30 \
  /app/mcp_server.py
