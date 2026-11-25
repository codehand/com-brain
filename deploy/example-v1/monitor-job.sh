#!/bin/sh
set -u

PRIVATE="$HOME/.config/m-com-brain"
SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
MARKER="$PRIVATE/example-v1-monitor.alert"
umask 077

if output=$(/usr/bin/python3 "$SCRIPT_DIR/monitor.py" "$@" 2>&1); then
  printf '%s\n' "$output"
  if [ -f "$MARKER" ]; then
    rm -f "$MARKER"
    /usr/bin/logger -t example-v1-monitor "Service recovered; monitor checks pass"
    /usr/bin/osascript -e 'display notification "Health checks pass again" with title "Example v1 memory recovered"' >/dev/null 2>&1 || true
  fi
else
  status=$?
  printf '%s\n' "$output"
  if [ ! -f "$MARKER" ]; then
    : > "$MARKER"
    /usr/bin/logger -t example-v1-monitor "Service health check failed; see example-v1-monitor.log"
    /usr/bin/osascript -e 'display notification "Check example-v1-monitor.log" with title "Example v1 memory needs attention"' >/dev/null 2>&1 || true
  fi
  exit "$status"
fi
