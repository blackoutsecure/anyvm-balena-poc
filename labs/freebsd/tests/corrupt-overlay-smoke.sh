#!/usr/bin/env bash
set -eu

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TMP="$(mktemp -d "${TMPDIR:-/tmp}/freebsd-poc-corrupt-overlay.XXXXXX")"
LOG="$TMP/prepare.log"

cleanup() {
  rm -f \
    "$TMP/disk.qcow2" \
    "$TMP/prepare.log" \
    "$TMP/cidata.iso" \
    "$TMP/disk-info.json"
  rmdir "$TMP/cidata-source" 2>/dev/null || true
  rmdir "$TMP" 2>/dev/null || true
}
trap cleanup EXIT

qemu-img create -q -f qcow2 "$TMP/disk.qcow2" 64M
printf '\000\000\000\000' | dd \
  of="$TMP/disk.qcow2" \
  bs=1 \
  seek=0 \
  count=4 \
  conv=notrunc \
  status=none

set +e
"$ROOT/scripts/prepare-image.sh" --run-dir "$TMP" >"$LOG" 2>&1
code=$?
set -e

if [ "$code" -eq 0 ]; then
  printf 'ERROR: corrupted overlay was accepted\n' >&2
  exit 1
fi
grep -Fq \
  "persistent overlay failed qemu-img check and was preserved for recovery" \
  "$LOG"

printf '%s\n' \
  '{"test":"corrupt-overlay-smoke","status":"pass","overlay":"rejected","real_overlay":"untouched"}'
