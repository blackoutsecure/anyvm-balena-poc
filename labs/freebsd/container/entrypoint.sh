#!/usr/bin/env bash
set -eu

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

export POC_CACHE_DIR="${POC_CACHE_DIR:-/data/cache}"
export POC_RUN_DIR="${POC_RUN_DIR:-/data/vm}"
# shellcheck source=scripts/lib/common.sh
source "$ROOT/scripts/lib/common.sh"
validate_runtime
python3 "$ROOT/scripts/guest-config.py" check

require_kvm="${POC_REQUIRE_KVM:-auto}"
case "$require_kvm" in
  auto|0|1) ;;
  *)
    printf 'ERROR: POC_REQUIRE_KVM must be auto, 0, or 1 (got %s)\n' \
      "$require_kvm" >&2
    exit 64
    ;;
esac

if [ "$require_kvm" = "auto" ]; then
  if [ -n "${BALENA_DEVICE_TYPE:-}" ] || [ -n "${BALENA_DEVICE_UUID:-}" ]; then
    require_kvm=1
  else
    require_kvm=0
  fi
fi

accel="${POC_VM_ACCEL:-auto}"
if [ "$accel" = "auto" ]; then
  if [ "$(uname -m)" = "x86_64" ] && [ -c /dev/kvm ]; then
    accel="kvm"
  elif [ "$require_kvm" = "1" ]; then
    printf '%s\n' \
      'ERROR: /dev/kvm is required but missing; expose /dev/kvm with a container device mapping' \
      'ERROR: TCG fallback is disabled because POC_REQUIRE_KVM=1' \
      >&2
    exit 78
  else
    accel="tcg,thread=multi"
  fi
fi

if [ "$require_kvm" = "1" ]; then
  case "$accel" in
    tcg|tcg,thread=multi|tcg,thread=single)
      printf '%s\n' \
        'ERROR: TCG is not permitted when POC_REQUIRE_KVM=1' \
        'ERROR: set POC_VM_ACCEL=kvm and expose a readable/writable /dev/kvm' \
        >&2
      exit 78
      ;;
  esac
fi

case "$accel" in
  kvm)
    if [ ! -c /dev/kvm ] || [ ! -r /dev/kvm ] || [ ! -w /dev/kvm ]; then
      printf '%s\n' \
        'ERROR: POC_VM_ACCEL=kvm requires a readable and writable /dev/kvm character device' \
        'ERROR: confirm the balena service has devices: /dev/kvm:/dev/kvm' \
        >&2
      exit 78
    fi
    ;;
  tcg|tcg,*)
    ;;
  *)
    printf 'ERROR: unsupported POC_VM_ACCEL value: %s\n' "$accel" >&2
    printf 'ERROR: use kvm, tcg, tcg,thread=multi, or auto\n' >&2
    exit 64
    ;;
esac

export POC_VM_ACCEL="$accel"

printf 'FreeBSD POC runtime: arch=%s accel=%s cache=%s state=%s\n' \
  "$(uname -m)" "$accel" "$POC_CACHE_DIR" "$POC_RUN_DIR"

if [ "$require_kvm" = "1" ] && [ "$(uname -m)" != "x86_64" ]; then
  printf '%s\n' \
    'ERROR: the KVM balena contract currently supports linux/amd64 only' \
    'ERROR: run AArch64 TCG explicitly for development or implement and validate a separate ARM guest profile' \
    >&2
  exit 78
fi

mkdir -p "$POC_CACHE_DIR" "$POC_RUN_DIR"
if [ ! -w "$POC_CACHE_DIR" ] || [ ! -w "$POC_RUN_DIR" ]; then
  die "cache and VM directories must be writable"
fi

"$ROOT/scripts/setup.sh" > "$POC_RUN_DIR/host-setup.json"
"$ROOT/scripts/prepare-image.sh" \
  --run-dir "$POC_RUN_DIR" \
  > "$POC_RUN_DIR/image-prepare.json"

exec "$ROOT/scripts/launch-vm.sh"
