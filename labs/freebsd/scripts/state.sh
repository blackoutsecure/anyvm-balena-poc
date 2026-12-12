#!/usr/bin/env bash
set -eu

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck source=scripts/lib/common.sh
source "$ROOT/scripts/lib/common.sh"
validate_runtime
operation="${1:?use backup or restore}"
case "$operation" in
  backup|restore) ;;
  *) die "use backup or restore" ;;
esac
[ "$#" -eq 1 ] || die "configure POC_RUN_DIR and POC_BACKUP_DIR instead of extra arguments"
: "${POC_BACKUP_DIR:?set POC_BACKUP_DIR to an exact backup directory}"
run_dir="${POC_RUN_DIR:-$POC_WORK_ROOT/default}"
require_stopped_vm "$run_dir"
require_command qemu-img
require_command python3
exec python3 "$ROOT/scripts/state.py" "$operation" \
  --run-dir "$run_dir" --directory "$POC_BACKUP_DIR" \
  --base "$POC_CACHE_DIR/${FREEBSD_IMAGE_FILENAME%.xz}" \
  --base-sha512 "$FREEBSD_BASE_IMAGE_SHA512" \
  --base-size "$FREEBSD_BASE_IMAGE_SIZE" --release "$FREEBSD_RELEASE"
