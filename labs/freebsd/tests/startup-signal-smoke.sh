#!/usr/bin/env bash
set -eu

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck disable=SC1091
source "$ROOT/scripts/lib/common.sh"
TMP="$(mktemp -d "${TMPDIR:-/tmp}/freebsd-poc-startup-signal.XXXXXX")"
HEALTH_PORT="${POC_STARTUP_SIGNAL_HEALTH_PORT:-19580}"
LAUNCHER_PID=""
QEMU_PID=""

terminate_pid() {
  pid="$1"
  if pid_is_alive "$pid"; then
    kill -TERM "$pid" 2>/dev/null || true
    deadline=$(( $(date +%s) + 10 ))
    while pid_is_alive "$pid" && [ "$(date +%s)" -lt "$deadline" ]; do
      sleep 1
    done
    if pid_is_alive "$pid"; then
      kill -KILL "$pid" 2>/dev/null || true
    fi
  fi
  wait "$pid" 2>/dev/null || true
}

cleanup() {
  if [ -n "$LAUNCHER_PID" ]; then
    terminate_pid "$LAUNCHER_PID"
  fi
  if [ -n "$QEMU_PID" ] && pid_is_alive "$QEMU_PID"; then
    terminate_pid "$QEMU_PID"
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

POC_RUN_DIR="$TMP" \
  POC_VM_BOOT_TIMEOUT=600 \
  POC_VM_SHUTDOWN_TIMEOUT=30 \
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
kill -TERM "$LAUNCHER_PID"

stop_deadline=$(( $(date +%s) + 60 ))
while kill -0 "$LAUNCHER_PID" 2>/dev/null &&
  [ "$(date +%s)" -lt "$stop_deadline" ]; do
  sleep 1
done
if kill -0 "$LAUNCHER_PID" 2>/dev/null; then
  cat "$TMP/launch.log" >&2
  printf 'ERROR: launcher did not stop within 60s after startup TERM\n' >&2
  exit 1
fi

set +e
wait "$LAUNCHER_PID"
launcher_code=$?
set -e
LAUNCHER_PID=""

if pid_is_alive "$QEMU_PID"; then
  printf 'ERROR: startup TERM left QEMU PID %s alive\n' "$QEMU_PID" >&2
  exit 1
fi
test ! -e "$TMP/qemu.pid"
test ! -e "$TMP/launcher.pid"
if grep -Fq 'treating the requested container stop as success' "$TMP/launch.log"; then
  [ "$launcher_code" -eq 0 ] || {
    printf 'ERROR: graceful startup stop returned %s\n' "$launcher_code" >&2
    exit 1
  }
else
  grep -Eq 'owned child stopped|Pending stop received before QEMU PID identity' \
    "$TMP/launch.log"
  [ "$launcher_code" -ne 0 ] || {
    printf 'ERROR: forced startup stop returned success\n' >&2
    exit 1
  }
fi

printf '{"test":"startup-signal-smoke","status":"pass","launcher_exit":%s,"qemu_pid":%s}\n' \
  "$launcher_code" "$QEMU_PID"
