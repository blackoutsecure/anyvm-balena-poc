#!/usr/bin/env bash
set -eu

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TMP="$(mktemp -d "${TMPDIR:-/tmp}/freebsd-poc-base-guard.XXXXXX")"
CACHE="$TMP/cache"
RUN="$TMP/run"

cleanup() {
  rm -f \
    "$CACHE/FreeBSD-review.qcow2.xz" \
    "$CACHE/FreeBSD-review.qcow2.xz.manifest.json" \
    "$CACHE/FreeBSD-review.qcow2" \
    "$RUN/disk.qcow2" \
    "$TMP/prepare.log"
  rmdir "$CACHE" 2>/dev/null || true
  rmdir "$RUN" 2>/dev/null || true
  rmdir "$TMP" 2>/dev/null || true
}
trap cleanup EXIT

mkdir -p "$CACHE" "$RUN"
printf 'verified-archive' > "$CACHE/FreeBSD-review.qcow2.xz"
printf 'wrong-expanded-base' > "$CACHE/FreeBSD-review.qcow2"
printf 'preserved-overlay' > "$RUN/disk.qcow2"

archive_sha="$(shasum -a 512 "$CACHE/FreeBSD-review.qcow2.xz" | awk '{print $1}')"
archive_size="$(wc -c < "$CACHE/FreeBSD-review.qcow2.xz" | tr -d ' ')"
expected_base_sha="$(printf 'expected-expanded-base' | shasum -a 512 | awk '{print $1}')"
expected_base_size="$(printf 'expected-expanded-base' | wc -c | tr -d ' ')"
base_before="$(shasum -a 512 "$CACHE/FreeBSD-review.qcow2" | awk '{print $1}')"
disk_before="$(shasum -a 512 "$RUN/disk.qcow2" | awk '{print $1}')"

set +e
POC_CACHE_DIR="$CACHE" \
  POC_RUN_DIR="$RUN" \
  POC_FREEBSD_IMAGE_FILENAME=FreeBSD-review.qcow2.xz \
  POC_FREEBSD_IMAGE_SHA512="$archive_sha" \
  POC_FREEBSD_IMAGE_SIZE="$archive_size" \
  POC_FREEBSD_BASE_IMAGE_SHA512="$expected_base_sha" \
  POC_FREEBSD_BASE_IMAGE_SIZE="$expected_base_size" \
  "$ROOT/scripts/prepare-image.sh" \
  --run-dir "$RUN" \
  >"$TMP/prepare.log" 2>&1
code=$?
set -e

if [ "$code" -eq 0 ]; then
  printf 'ERROR: mismatched expanded base was accepted\n' >&2
  exit 1
fi
grep -Fq "expanded base identity mismatch while an overlay exists" "$TMP/prepare.log"
[ "$(shasum -a 512 "$CACHE/FreeBSD-review.qcow2" | awk '{print $1}')" = "$base_before" ]
[ "$(shasum -a 512 "$RUN/disk.qcow2" | awk '{print $1}')" = "$disk_before" ]

printf '%s\n' \
  '{"test":"base-image-guard-smoke","status":"pass","base":"preserved","overlay":"preserved"}'
