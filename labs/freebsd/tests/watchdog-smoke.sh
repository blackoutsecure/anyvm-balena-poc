#!/usr/bin/env bash
set -eu

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TMP="$(mktemp -d "${TMPDIR:-/tmp}/freebsd-poc-watchdog.XXXXXX")"
HEALTH_PORT="${POC_WATCHDOG_HEALTH_PORT:-19480}"

cleanup() {
  if [ -s "$TMP/qemu.pid" ]; then
    pid="$(cat "$TMP/qemu.pid")"
    if [ -n "$pid" ]; then
      kill "$pid" 2>/dev/null || true
    fi
  fi
  rm -f \
    "$TMP"/console.log \
    "$TMP"/qemu.stderr.log \
    "$TMP"/qemu-command.txt \
    "$TMP"/qmp-shutdown.json \
    "$TMP"/runtime-ready.json \
    "$TMP"/boot-timeout.log \
    "$TMP"/launcher.pid \
    "$TMP"/qemu.pid \
    "$TMP"/launch.log \
    "$TMP"/prepare.json \
    "$TMP"/cidata.iso \
    "$TMP"/cidata-build \
    "$TMP"/cidata-build.iso \
    "$TMP"/cidata-build.cdr \
    "$TMP"/disk.qcow2 \
    "$TMP"/disk-info.json
  rm -f \
    "$TMP"/cidata-source/meta-data \
    "$TMP"/cidata-source/network-config \
    "$TMP"/cidata-source/user-data
  rmdir "$TMP/cidata-source" 2>/dev/null || true
  rmdir "$TMP" 2>/dev/null || true
}
trap cleanup EXIT

"$ROOT/scripts/prepare-image.sh" --run-dir "$TMP" >"$TMP/prepare.json"

set +e
POC_RUN_DIR="$TMP" \
  POC_VM_BOOT_TIMEOUT=1 \
  POC_VM_SHUTDOWN_TIMEOUT=1 \
  POC_VM_READY_POLL_INTERVAL=1 \
  POC_VM_HEALTH_PORT="$HEALTH_PORT" \
  "$ROOT/scripts/launch-vm.sh" \
  >"$TMP/launch.log" 2>&1
code=$?
set -e

if [ "$code" -ne 70 ]; then
  cat "$TMP/launch.log" >&2
  printf 'ERROR: watchdog returned %s, expected 70\n' "$code" >&2
  exit 1
fi
grep -Fq "guest health did not become ready within 1s" "$TMP/launch.log"
test -s "$TMP/boot-timeout.log"
test ! -e "$TMP/qemu.pid"

printf '%s\n' \
  '{"test":"watchdog-smoke","status":"pass","exit_code":70,"qemu":"stopped"}'
