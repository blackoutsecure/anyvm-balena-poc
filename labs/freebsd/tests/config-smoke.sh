#!/usr/bin/env bash
set -eu

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck disable=SC1091
source "$ROOT/config/images.env"

FAILURES=0

fail() {
  printf 'FAIL: %s\n' "$1" >&2
  FAILURES=$((FAILURES + 1))
}

case "$FREEBSD_IMAGE_URL" in
  https://download.freebsd.org/*) ;;
  *) fail "FreeBSD image URL is not on the official download host" ;;
esac

case "$FREEBSD_CHECKSUM_URL" in
  https://www.freebsd.org/*) ;;
  *) fail "FreeBSD checksum URL is not on the official web host" ;;
esac

if [ "$FREEBSD_RELEASE" != "15.1" ] ||
  [ "$FREEBSD_ARCH" != "amd64" ] ||
  [ "${FREEBSD_IMAGE_FILENAME##*.}" != "xz" ]; then
  fail "pinned FreeBSD image metadata changed unexpectedly"
fi

case "$FREEBSD_IMAGE_SHA512" in
  *[!0-9a-f]*|'') fail "FreeBSD SHA-512 is not lowercase hexadecimal" ;;
esac
if [ "${#FREEBSD_IMAGE_SHA512}" -ne 128 ]; then
  fail "FreeBSD SHA-512 must contain 128 hexadecimal characters"
fi

case "$FREEBSD_BASE_IMAGE_SHA512" in
  *[!0-9a-f]*|'') fail "FreeBSD base SHA-512 is not lowercase hexadecimal" ;;
esac
if [ "${#FREEBSD_BASE_IMAGE_SHA512}" -ne 128 ]; then
  fail "FreeBSD base SHA-512 must contain 128 hexadecimal characters"
fi
if [ "$FREEBSD_BASE_IMAGE_SHA512" != \
  "3b8a202ec367c890ea60c3003f32ab11c152ea9b84625e4a48b6644f80df27ad0fd9f0057a3dc64685e644d48e152dd1b1db19639087d2dc503af8df9fbebde2" ]; then
  fail "FreeBSD expanded base SHA-512 changed unexpectedly"
fi

case "$FREEBSD_IMAGE_SIZE" in
  ''|*[!0-9]*) fail "FreeBSD image size is not a byte count" ;;
esac
case "$FREEBSD_BASE_IMAGE_SIZE" in
  ''|*[!0-9]*) fail "FreeBSD base image size is not a byte count" ;;
esac
if [ "$FREEBSD_BASE_IMAGE_SIZE" != "2671443968" ]; then
  fail "FreeBSD base image byte size changed unexpectedly"
fi

if grep -Eqi \
  '(ssh[-_]?(password|key)|password:|authorized_keys|passwd:|token:)' \
  "$ROOT/config/cloud-init/user-data" \
  "$ROOT/config/cloud-init/meta-data" \
  "$ROOT/config/cloud-init/network-config"; then
  fail "cloud-init seed contains credential material"
fi

if ! grep -Fq 'dhcp4: true' "$ROOT/config/cloud-init/network-config"; then
  fail "cloud-init seed does not request guest DHCP"
fi

if ! grep -Fq 'FREEBSD_POC_READY' "$ROOT/config/cloud-init/user-data"; then
  fail "guest readiness marker is absent"
fi

if ! POC_GUEST_ARCH=arm64 bash -c \
  "source '$ROOT/config/images.env'" >/dev/null 2>&1; then
  :
else
  fail "unsupported guest architecture was not rejected"
fi

if ! POC_FREEBSD_IMAGE_URL=https://example.invalid/file.xz bash -c \
  "source '$ROOT/config/images.env'" >/dev/null 2>&1; then
  :
else
  fail "non-official image URL was not rejected"
fi

if [ "$FAILURES" -ne 0 ]; then
  printf '{"test":"config-smoke","status":"fail","failures":%s}\n' "$FAILURES"
  exit 1
fi

printf '{"test":"config-smoke","status":"pass","release":"%s","architecture":"%s","sha512":"%s"}\n' \
  "$FREEBSD_RELEASE" "$FREEBSD_ARCH" "$FREEBSD_IMAGE_SHA512"
