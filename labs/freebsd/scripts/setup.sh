#!/usr/bin/env bash
set -eu

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck disable=SC1091
source "$ROOT/scripts/lib/common.sh"

required=(
  curl
  qemu-img
  qemu-system-x86_64
  python3
)

for command_name in "${required[@]}"; do
  require_command "$command_name"
done
python3 -c 'import lzma' || die "Python with standard-library lzma support is required"

if command -v hdiutil >/dev/null 2>&1; then
  iso_tool="hdiutil"
elif command -v xorriso >/dev/null 2>&1; then
  iso_tool="xorriso"
elif command -v genisoimage >/dev/null 2>&1; then
  iso_tool="genisoimage"
else
  die "an ISO builder is required: hdiutil, xorriso, or genisoimage"
fi

mkdir -p "$POC_CACHE_DIR"

python3 - "$POC_CACHE_DIR" "$iso_tool" <<'PY'
import json
import os
import platform
import shutil
import subprocess
import sys

cache, iso_tool = sys.argv[1:]
required_bytes = 6 * 1024**3
usage = shutil.disk_usage(cache)
if usage.free < required_bytes:
    print(json.dumps({
        "status": "fail",
        "reason": "insufficient-free-space",
        "free_bytes": usage.free,
        "required_bytes": required_bytes,
    }))
    raise SystemExit(1)

qemu = subprocess.check_output(
    ["qemu-system-x86_64", "--version"], text=True
).splitlines()[0]
accelerators = subprocess.check_output(
    ["qemu-system-x86_64", "-accel", "help"], text=True
).splitlines()[1:]

print(json.dumps({
    "status": "pass",
    "host_os": platform.system().lower(),
    "host_arch": platform.machine(),
    "cache_dir": cache,
    "free_bytes": usage.free,
    "required_bytes": required_bytes,
    "iso_tool": iso_tool,
    "qemu_version": qemu,
    "qemu_accelerators": [line.strip() for line in accelerators if line.strip()],
}))
PY
