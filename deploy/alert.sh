#!/usr/bin/env bash
set -euo pipefail

unit="$1"
[ -n "${ALERT_WEBHOOK_URL:-}" ] || exit 0

curl -fsS --proto '=https' --max-time 10 -H 'Content-Type: application/json' \
    --data "{\"content\":\"⚠️ \`$unit\` failed on $(hostname): \`journalctl -u $unit -n 50\`\"}" \
    "$ALERT_WEBHOOK_URL"
