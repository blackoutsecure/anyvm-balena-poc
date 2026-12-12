#!/usr/bin/env bash
set -eu

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck disable=SC1091
source "$ROOT/scripts/lib/common.sh"

RUN_DIR="${POC_RUN_DIR:-$POC_WORK_ROOT/default}"

if [ ! -d "$RUN_DIR" ]; then
  printf '{"status":"pass","removed":false,"reason":"run-directory-absent"}\n'
  exit 0
fi

with_state_lock "$RUN_DIR" "$@"
require_stopped_vm "$RUN_DIR"
if [ -s "$RUN_DIR/qemu.pid" ]; then
  qemu_pid="$(cat "$RUN_DIR/qemu.pid")"
  if ! pid_is_valid "$qemu_pid"; then
    printf 'WARNING: removing malformed stale QEMU PID file\n' >&2
  elif kill -0 "$qemu_pid" 2>/dev/null; then
    printf 'WARNING: PID %s belongs to another process; stale file removed without signaling it\n' \
      "$qemu_pid" >&2
  fi
fi

rm -f \
  "$RUN_DIR/disk.qcow2" \
  "$RUN_DIR/disk-info.json" \
  "$RUN_DIR/guest-metadata.json" \
  "$RUN_DIR/cidata.iso" \
  "$RUN_DIR/cidata-build" \
  "$RUN_DIR/cidata-build.iso" \
  "$RUN_DIR/cidata-build.cdr" \
  "$RUN_DIR/qemu.pid" \
  "$RUN_DIR/qmp.sock" \
  "$RUN_DIR/launcher.pid"

rm -f \
  "$RUN_DIR/cidata-source/meta-data" \
  "$RUN_DIR/cidata-source/network-config" \
  "$RUN_DIR/cidata-source/user-data"
rmdir "$RUN_DIR/cidata-source" 2>/dev/null || true
rmdir "$RUN_DIR" 2>/dev/null || true

printf '{"status":"pass","removed":true,"logs_preserved":true}\n'
