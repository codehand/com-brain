#!/bin/sh
set -eu

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
CREDENTIAL_FILE=${SHARED_MEMORY_MCP_CREDENTIAL_FILE:-"$HOME/.config/m-com-brain/mcp/shared-memory-owner.env"}
if [ ! -r "$CREDENTIAL_FILE" ]; then
  echo "MCP credential file is missing or unreadable" >&2
  exit 1
fi
# MCP clients may start this without the login shell's PATH.
UV=$(command -v uv || echo "$HOME/.local/bin/uv")

exec "$UV" run --quiet --locked --no-project --env-file "$CREDENTIAL_FILE" \
  --script "$SCRIPT_DIR/mcp_server.py"
