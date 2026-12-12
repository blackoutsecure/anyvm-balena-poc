#!/usr/bin/env bash
set -eu

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TMP="$(mktemp -d "${TMPDIR:-/tmp}/freebsd-poc-stale-overlay.XXXXXX")"
LOG="$TMP/prepare.log"

cleanup() {
  rm -f \
    "$TMP/stale-base.qcow2" \
    "$TMP/disk.qcow2" \
    "$TMP/prepare.log" \
    "$TMP/cidata.iso" \
    "$TMP/disk-info.json"
  rmdir "$TMP/cidata-source" 2>/dev/null || true
  rmdir "$TMP" 2>/dev/null || true
}
trap cleanup EXIT

qemu-img create -q -f qcow2 "$TMP/stale-base.qcow2" 64M
qemu-img create \
  -q \
  -f qcow2 \
  -F qcow2 \
  -b "$TMP/stale-base.qcow2" \
  "$TMP/disk.qcow2"

set +e
"$ROOT/scripts/prepare-image.sh" --run-dir "$TMP" >"$LOG" 2>&1
code=$?
set -e

if [ "$code" -eq 0 ]; then
  printf 'ERROR: stale overlay was accepted\n' >&2
  exit 1
fi
grep -Fq "stale persistent overlay was preserved" "$LOG"
grep -Fq "overlay backing mismatch" "$LOG"

printf '%s\n' \
  '{"test":"stale-overlay-smoke","status":"pass","overlay":"rejected","real_overlay":"untouched"}'
