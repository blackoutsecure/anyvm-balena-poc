#!/usr/bin/env bash
set -eu

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck disable=SC1091
source "$ROOT/scripts/lib/common.sh"

require_command curl
mkdir -p "$POC_CACHE_DIR"

archive="$POC_CACHE_DIR/$FREEBSD_IMAGE_FILENAME"
manifest="$archive.manifest.json"
part="$archive.part"

actual_sha512=""
if [ -s "$archive" ]; then
  actual_sha512="$(sha512_file "$archive")"
fi
if [ "$actual_sha512" = "$FREEBSD_IMAGE_SHA512" ]; then
  cache_status="hit"
else
  if [ -s "$part" ]; then
    cache_status="resumed"
    resumed_bytes="$(wc -c < "$part" | tr -d ' ')"
  else
    cache_status="downloaded"
    resumed_bytes=0
    : > "$part"
  fi

  if [ "$resumed_bytes" -gt "$FREEBSD_IMAGE_SIZE" ]; then
    invalid="$part.invalid-$(date +%Y%m%dT%H%M%SZ)"
    mv "$part" "$invalid"
    die "partial archive exceeded the pinned size; preserved as $invalid"
  fi

  if [ "$resumed_bytes" -lt "$FREEBSD_IMAGE_SIZE" ]; then
    curl \
      --fail \
      --silent \
      --show-error \
      --location \
      --proto '=https' \
      --proto-redir '=https' \
      --retry 3 \
      --retry-delay 2 \
      --connect-timeout 30 \
      --max-time "${FREEBSD_DOWNLOAD_TIMEOUT:-14400}" \
      --continue-at - \
      --output "$part" \
      "$FREEBSD_IMAGE_URL"
  fi

  actual_size="$(wc -c < "$part" | tr -d ' ')"
  if [ "$actual_size" -ne "$FREEBSD_IMAGE_SIZE" ]; then
    invalid="$part.incomplete-$(date +%Y%m%dT%H%M%SZ)"
    mv "$part" "$invalid"
    die "downloaded size was $actual_size, expected $FREEBSD_IMAGE_SIZE; preserved as $invalid"
  fi

  actual_sha512="$(sha512_file "$part")"
  if [ "$actual_sha512" != "$FREEBSD_IMAGE_SHA512" ]; then
    invalid="$part.corrupt-$(date +%Y%m%dT%H%M%SZ)"
    mv "$part" "$invalid"
    die "FreeBSD image checksum mismatch: expected $FREEBSD_IMAGE_SHA512, got $actual_sha512; preserved as $invalid"
  fi

  mv "$part" "$archive"
fi

archive_size="$(wc -c < "$archive" | tr -d ' ')"
if [ "$archive_size" -ne "$FREEBSD_IMAGE_SIZE" ]; then
  die "cached archive size is $archive_size, expected $FREEBSD_IMAGE_SIZE"
fi
downloaded_at="$(utc_now)"

python3 - \
  "$manifest" \
  "$archive" \
  "$FREEBSD_IMAGE_URL" \
  "$FREEBSD_CHECKSUM_URL" \
  "$FREEBSD_IMAGE_FILENAME" \
  "$actual_sha512" \
  "$archive_size" \
  "$FREEBSD_IMAGE_SIZE" \
  "$downloaded_at" \
  "$cache_status" \
  "${resumed_bytes:-0}" <<'PY'
import json
import pathlib
import sys

(
    manifest_path,
    archive_path,
    source_url,
    checksum_url,
    filename,
    sha512,
    size,
    expected_size,
    verified_at,
    cache_status,
    resumed_bytes,
) = sys.argv[1:]

result = {
    "status": "pass",
    "cache_status": cache_status,
    "resumed_bytes": int(resumed_bytes),
    "filename": filename,
    "archive_path": archive_path,
    "source_url": source_url,
    "checksum_url": checksum_url,
    "sha512": sha512,
    "size_bytes": int(size),
    "expected_size_bytes": int(expected_size),
    "verified_at": verified_at,
}
pathlib.Path(manifest_path).write_text(
    json.dumps(result, indent=2, sort_keys=True) + "\n",
    encoding="utf-8",
)
print(json.dumps(result, sort_keys=True))
PY
