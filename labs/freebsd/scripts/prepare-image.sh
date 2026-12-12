#!/usr/bin/env bash
set -eu

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck disable=SC1091
source "$ROOT/scripts/lib/common.sh"
validate_runtime
python3 "$ROOT/scripts/guest-config.py" check

RUN_DIR="${POC_RUN_DIR:-$POC_WORK_ROOT/default}"
FORCE=0

while [ "$#" -gt 0 ]; do
  case "$1" in
    --run-dir)
      RUN_DIR="${2:?--run-dir requires a path}"
      shift 2
      ;;
    --force)
      FORCE=1
      shift
      ;;
    *)
      die "unknown argument: $1"
      ;;
  esac
done

if [ "$FORCE" = 1 ]; then
  with_state_lock "$RUN_DIR" --run-dir "$RUN_DIR" --force
else
  with_state_lock "$RUN_DIR" --run-dir "$RUN_DIR"
fi
require_stopped_vm "$RUN_DIR"
require_command qemu-img
require_command python3
mkdir -p "$POC_CACHE_DIR" "$RUN_DIR"

"$ROOT/scripts/fetch-image.sh" >/dev/null

archive="$POC_CACHE_DIR/$FREEBSD_IMAGE_FILENAME"
base_image="$POC_CACHE_DIR/${FREEBSD_IMAGE_FILENAME%.xz}"
base_tmp="$base_image.tmp.$$"
disk="$RUN_DIR/disk.qcow2"
seed_source="$RUN_DIR/cidata-source"
seed_iso="$RUN_DIR/cidata.iso"

verify_base_image() {
  candidate="$1"
  [ -s "$candidate" ] || return 1
  candidate_size="$(wc -c < "$candidate" | tr -d ' ')"
  [ "$candidate_size" -eq "$FREEBSD_BASE_IMAGE_SIZE" ] || {
    printf 'expanded base size mismatch: actual=%s expected=%s\n' \
      "$candidate_size" "$FREEBSD_BASE_IMAGE_SIZE" >&2
    return 1
  }
  candidate_sha512="$(sha512_file "$candidate")"
  [ "$candidate_sha512" = "$FREEBSD_BASE_IMAGE_SHA512" ] || {
    printf 'expanded base checksum mismatch: actual=%s expected=%s\n' \
      "$candidate_sha512" "$FREEBSD_BASE_IMAGE_SHA512" >&2
    return 1
  }
  qemu-img check -q "$candidate" || {
    printf 'expanded base failed qemu-img check\n' >&2
    return 1
  }
}

if [ -s "$base_image" ]; then
  if ! base_error="$(verify_base_image "$base_image" 2>&1)"; then
    if [ -s "$disk" ]; then
      die "expanded base identity mismatch while an overlay exists; preserved base=$base_image and overlay=$disk; $base_error"
    fi
    invalid_base="$base_image.invalid-$(date +%Y%m%dT%H%M%SZ)"
    mv "$base_image" "$invalid_base"
    printf 'WARNING: preserved invalid expanded base as %s\n' "$invalid_base" >&2
  fi
fi

if [ ! -s "$base_image" ]; then
  trap 'rm -f "$base_tmp"' EXIT
  python3 - "$archive" "$base_tmp" <<'PY'
import lzma
import shutil
import sys

with lzma.open(sys.argv[1], "rb") as source, open(sys.argv[2], "wb") as target:
    shutil.copyfileobj(source, target, length=1024 * 1024)
PY
  if ! base_error="$(verify_base_image "$base_tmp" 2>&1)"; then
    die "new expanded base did not match pinned identity; temporary file removed; $base_error"
  fi
  mv "$base_tmp" "$base_image"
  trap - EXIT
fi

if [ "$FORCE" -eq 1 ]; then
  rm -f "$disk" "$seed_iso"
fi

new_overlay=0
if [ ! -s "$disk" ]; then
  qemu-img create -q -f qcow2 -F qcow2 -b "$base_image" "$disk"
  new_overlay=1
fi
qemu-img check -q "$disk" ||
  die "persistent overlay failed qemu-img check and was preserved for recovery: $disk"
if ! disk_backing="$(
  python3 - "$disk" "$base_image" <<'PY'
import json
import os
import subprocess
import sys

disk, expected = sys.argv[1:]
info = json.loads(
    subprocess.check_output(["qemu-img", "info", "--output=json", disk], text=True)
)
backing = info.get("full-backing-filename") or info.get("backing-filename")
if not backing:
    raise SystemExit("overlay has no backing file; cannot verify release identity")

actual_path = os.path.realpath(backing)
expected_path = os.path.realpath(expected)
if actual_path != expected_path:
    raise SystemExit(
        f"overlay backing mismatch: actual={actual_path}, expected={expected_path}"
    )
print(actual_path)
PY
)"; then
  die "stale persistent overlay was preserved at $disk; $disk_backing"
fi

mkdir -p "$seed_source"
cp "$ROOT/config/cloud-init/meta-data" "$seed_source/meta-data"
cp "$ROOT/config/cloud-init/network-config" "$seed_source/network-config"
cp "$ROOT/config/cloud-init/user-data" "$seed_source/user-data"
python3 "$ROOT/scripts/guest-config.py" render "$seed_source/user-data" \
  "$RUN_DIR/guest-metadata.json" "$new_overlay"
chmod 0644 "$seed_source"/meta-data "$seed_source"/network-config \
  "$seed_source"/user-data

iso_staging="$RUN_DIR/cidata-build"
rm -f "$iso_staging" "$iso_staging.iso" "$iso_staging.cdr"

if command -v hdiutil >/dev/null 2>&1; then
  hdiutil makehybrid \
    -o "$iso_staging" \
    -iso \
    -joliet \
    -default-volume-name cidata \
    "$seed_source" \
    >/dev/null
elif command -v xorriso >/dev/null 2>&1; then
  xorriso -as mkisofs \
    -output "$iso_staging.iso" \
    -volid cidata \
    -joliet \
    -rock \
    "$seed_source" \
    >/dev/null
elif command -v genisoimage >/dev/null 2>&1; then
  genisoimage \
    -quiet \
    -output "$iso_staging.iso" \
    -volid cidata \
    -joliet \
    -rock \
    "$seed_source"
else
  die "no supported ISO builder is available"
fi

for candidate in "$iso_staging.iso" "$iso_staging.cdr" "$iso_staging"; do
  if [ -s "$candidate" ]; then
    mv "$candidate" "$seed_iso"
    break
  fi
done
require_file "$seed_iso"

disk_info="$RUN_DIR/disk-info.json"
qemu-img info --output=json "$disk" > "$disk_info"

python3 - \
  "$disk_info" \
  "$base_image" \
  "$archive" \
  "$disk" \
  "$seed_iso" \
  "$FREEBSD_BASE_IMAGE_SHA512" <<'PY'
import json
import os
import sys

disk_info_path, base_image, archive, disk, seed_iso, base_sha512 = sys.argv[1:]
with open(disk_info_path, encoding="utf-8") as stream:
    disk_info = json.load(stream)

print(json.dumps({
    "status": "pass",
    "base_image_path": base_image,
    "base_image_bytes": os.path.getsize(base_image),
    "base_image_sha512": base_sha512,
    "archive_path": archive,
    "archive_bytes": os.path.getsize(archive),
    "overlay_path": disk,
    "overlay_bytes": os.path.getsize(disk),
    "virtual_bytes": disk_info["virtual-size"],
    "seed_path": seed_iso,
    "seed_bytes": os.path.getsize(seed_iso),
}))
PY
