#!/usr/bin/env bash
set -eu

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck disable=SC1091
source "$ROOT/scripts/lib/common.sh"

RUN_DIR="${POC_RUN_DIR:-$POC_WORK_ROOT/default}"
validate_integer POC_VM_SHUTDOWN_TIMEOUT "$POC_VM_SHUTDOWN_TIMEOUT" 1 86400
GUEST_TIMEOUT="$((10#$POC_VM_SHUTDOWN_TIMEOUT))"
TIMEOUT="${POC_VM_LAUNCHER_STOP_TIMEOUT:-$((GUEST_TIMEOUT + 30))}"
LAUNCH_SCRIPT="$ROOT/scripts/launch-vm.sh"

validate_integer POC_VM_LAUNCHER_STOP_TIMEOUT "$TIMEOUT" 1 86430
TIMEOUT="$((10#$TIMEOUT))"

if [ ! -s "$RUN_DIR/launcher.pid" ]; then
  die "QEMU launcher PID file is missing: $RUN_DIR/launcher.pid"
fi

launcher_pid="$(cat "$RUN_DIR/launcher.pid")"
if ! pid_is_valid "$launcher_pid"; then
  rm -f "$RUN_DIR/launcher.pid"
  die "launcher PID file did not contain a numeric PID; stale file removed"
fi
if pid_is_alive "$launcher_pid" &&
  ! pid_matches_launch_script "$launcher_pid" "$LAUNCH_SCRIPT"; then
  rm -f "$RUN_DIR/launcher.pid"
  die "launcher PID $launcher_pid was reused by another command; stale file removed and no signal sent"
fi
if ! launch_pid_is_running "$launcher_pid" "$LAUNCH_SCRIPT"; then
  rm -f "$RUN_DIR/launcher.pid"
  die "launcher PID $launcher_pid is not running the expected launch-vm.sh"
fi

started_at="$(date +%s)"
kill -TERM "$launcher_pid"

deadline=$((started_at + TIMEOUT))
while launch_pid_is_running "$launcher_pid" "$LAUNCH_SCRIPT" &&
  [ "$(date +%s)" -lt "$deadline" ]; do
  sleep 1
done

if pid_is_alive "$launcher_pid" &&
  ! pid_matches_launch_script "$launcher_pid" "$LAUNCH_SCRIPT"; then
  die "launcher PID $launcher_pid changed ownership during shutdown; no further signal sent"
fi
if launch_pid_is_running "$launcher_pid" "$LAUNCH_SCRIPT"; then
  die "launch-vm.sh did not exit within ${TIMEOUT}s after TERM"
fi

printf '{"status":"pass","graceful":"yes","launcher_pid":%s,"duration_seconds":%s}\n' \
  "$launcher_pid" "$(( $(date +%s) - started_at ))"
