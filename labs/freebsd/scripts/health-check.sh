#!/usr/bin/env bash
set -eu

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck source=scripts/lib/runtime.sh
source "$ROOT/scripts/lib/runtime.sh"

validate_integer POC_VM_HEALTH_PORT "$POC_VM_HEALTH_PORT" 1024 65535
PORT="$((10#$POC_VM_HEALTH_PORT))"
CONNECT_TIMEOUT="${POC_HEALTH_CONNECT_TIMEOUT:-2}"
MAX_TIME="${POC_HEALTH_MAX_TIME:-5}"

command -v curl >/dev/null 2>&1 || {
  echo "ERROR: required command is missing: curl" >&2
  exit 1
}
command -v python3 >/dev/null 2>&1 || {
  echo "ERROR: required command is missing: python3" >&2
  exit 1
}

body="$(
  curl \
    --fail \
    --silent \
    --show-error \
    --noproxy '*' \
    --connect-timeout "$CONNECT_TIMEOUT" \
    --max-time "$MAX_TIME" \
    "http://127.0.0.1:$PORT/"
)"

python3 - "$body" <<'PY'
import json
import sys

try:
    value = json.loads(sys.argv[1])
except json.JSONDecodeError as error:
    raise SystemExit(f"invalid health JSON: {error}")

if not isinstance(value, dict):
    raise SystemExit("guest health must be a JSON object")
if value.get("status") != "ready":
    raise SystemExit(f'guest is not ready: status={value.get("status")}')
if value.get("guest_os") != "FreeBSD":
    raise SystemExit(f'unexpected guest OS: {value.get("guest_os")}')
if value.get("architecture") != "amd64":
    raise SystemExit(f'unexpected guest architecture: {value.get("architecture")}')
print(json.dumps(value, sort_keys=True))
PY
