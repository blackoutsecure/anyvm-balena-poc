#!/usr/bin/env bash
set -eu

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck disable=SC1091
source "$ROOT/scripts/lib/common.sh"
TMP="$(mktemp -d "${TMPDIR:-/tmp}/freebsd-poc-unexpected-exit.XXXXXX")"
HEALTH_PORT="${POC_UNEXPECTED_HEALTH_PORT:-19680}"
LAUNCHER_PID=""
QEMU_PID=""

cleanup() {
  if [ -n "$LAUNCHER_PID" ] && pid_is_alive "$LAUNCHER_PID"; then
    kill -TERM "$LAUNCHER_PID" 2>/dev/null || true
    wait "$LAUNCHER_PID" 2>/dev/null || true
  fi
  if [ -n "$QEMU_PID" ] && pid_is_alive "$QEMU_PID"; then
    kill -TERM "$QEMU_PID" 2>/dev/null || true
    wait "$QEMU_PID" 2>/dev/null || true
  fi
  rm -f \
    "$TMP"/bin/curl \
    "$TMP"/console.log \
    "$TMP"/qemu.stderr.log \
    "$TMP"/qemu-command.txt \
    "$TMP"/qmp-shutdown.json \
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
  rmdir "$TMP/runtime-ready.json" 2>/dev/null || true
  rmdir "$TMP/cidata-source" 2>/dev/null || true
  rmdir "$TMP/bin" 2>/dev/null || true
  rmdir "$TMP" 2>/dev/null || true
}
trap cleanup EXIT

"$ROOT/scripts/prepare-image.sh" --run-dir "$TMP" >"$TMP/prepare.json"
mkdir -p "$TMP/bin" "$TMP/runtime-ready.json"
cat > "$TMP/bin/curl" <<'EOF'
#!/bin/sh
sleep 1
printf '%s\n' '{"status":"ready","guest_os":"FreeBSD","architecture":"amd64","boot_count":1}'
EOF
chmod +x "$TMP/bin/curl"

PATH="$TMP/bin:$PATH" \
  POC_RUN_DIR="$TMP" \
  POC_VM_BOOT_TIMEOUT=600 \
  POC_VM_SHUTDOWN_TIMEOUT=5 \
  POC_VM_READY_POLL_INTERVAL=1 \
  POC_VM_HEALTH_PORT="$HEALTH_PORT" \
  "$ROOT/scripts/launch-vm.sh" \
  >"$TMP/launch.log" 2>&1 &
LAUNCHER_PID=$!

pid_deadline=$(( $(date +%s) + 20 ))
while [ ! -s "$TMP/qemu.pid" ] && [ "$(date +%s)" -lt "$pid_deadline" ]; do
  if ! kill -0 "$LAUNCHER_PID" 2>/dev/null; then
    cat "$TMP/launch.log" >&2
    printf 'ERROR: launcher exited before creating qemu.pid\n' >&2
    exit 1
  fi
  sleep 0.05
done
if [ ! -s "$TMP/qemu.pid" ]; then
  printf 'ERROR: qemu.pid was not created within 20s\n' >&2
  exit 1
fi
QEMU_PID="$(cat "$TMP/qemu.pid")"

stop_deadline=$(( $(date +%s) + 60 ))
while kill -0 "$LAUNCHER_PID" 2>/dev/null &&
  [ "$(date +%s)" -lt "$stop_deadline" ]; do
  sleep 1
done
if kill -0 "$LAUNCHER_PID" 2>/dev/null; then
  cat "$TMP/launch.log" >&2
  printf 'ERROR: unexpected-exit cleanup did not finish within 60s\n' >&2
  exit 1
fi

set +e
wait "$LAUNCHER_PID"
launcher_code=$?
set -e
LAUNCHER_PID=""

if [ "$launcher_code" -eq 0 ]; then
  printf 'ERROR: post-health runtime write failure returned success\n' >&2
  exit 1
fi
if qemu_pid_is_running "$QEMU_PID" "${QEMU_BIN:-qemu-system-x86_64}"; then
  printf 'ERROR: unexpected-exit cleanup left QEMU PID %s alive\n' "$QEMU_PID" >&2
  exit 1
fi
test ! -e "$TMP/qemu.pid"
test ! -e "$TMP/launcher.pid"
grep -Eq 'Is a directory|runtime-ready.json' "$TMP/launch.log"

printf '{"test":"unexpected-exit-smoke","status":"pass","launcher_exit":%s,"qemu_pid":%s}\n' \
  "$launcher_code" "$QEMU_PID"
