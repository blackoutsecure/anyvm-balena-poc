#!/usr/bin/env bash
set -eu

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
QMP_COMMAND="$ROOT/scripts/qmp-command.py"
if [ ! -f "$QMP_COMMAND" ]; then
  QMP_COMMAND="$ROOT/../../scripts/qmp-command.py"
fi
# shellcheck disable=SC1091
source "$ROOT/scripts/lib/common.sh"

validate_runtime
RUN_DIR="${POC_RUN_DIR:-$POC_WORK_ROOT/default}"
MEMORY_MB="$((10#$POC_VM_MEMORY_MB))"
CPUS="$((10#$POC_VM_CPUS))"
ACCEL="${POC_VM_ACCEL:-tcg,thread=multi}"
HEALTH_PORT="$((10#$POC_VM_HEALTH_PORT))"
SHUTDOWN_TIMEOUT="$((10#$POC_VM_SHUTDOWN_TIMEOUT))"
BOOT_TIMEOUT="$((10#$POC_VM_BOOT_TIMEOUT))"
READY_POLL_INTERVAL="$((10#$POC_VM_READY_POLL_INTERVAL))"
CONSOLE_NAME="${POC_VM_CONSOLE_NAME:-console.log}"
STDERR_NAME="${POC_VM_STDERR_NAME:-qemu.stderr.log}"
QEMU_BIN="${QEMU_BIN:-qemu-system-x86_64}"
CPU_MODEL="$POC_VM_CPU_MODEL"

require_command "$QEMU_BIN"
require_command python3
require_file "$RUN_DIR/disk.qcow2"
require_file "$RUN_DIR/cidata.iso"
with_state_lock "$RUN_DIR" "$@"
require_stopped_vm "$RUN_DIR"
RUN_DIR="$(cd "$RUN_DIR" && pwd)"
QEMU_BIN="$(command -v "$QEMU_BIN")"
case "$QEMU_BIN" in
  /*) ;;
  *) QEMU_BIN="$PWD/$QEMU_BIN" ;;
esac

case "$ACCEL" in
  kvm|tcg|tcg,thread=multi|tcg,thread=single) ;;
  *) die "unsupported POC_VM_ACCEL value" ;;
esac
case "$RUN_DIR/$CONSOLE_NAME/$STDERR_NAME" in
  *,*) die "QEMU file paths must not contain commas" ;;
esac
case "$CONSOLE_NAME/$STDERR_NAME" in
  */*/*|*..*) die "console and stderr names must be plain filenames without '..'" ;;
esac

if [ "$CPU_MODEL" = "auto" ]; then
  case "$ACCEL" in
    kvm|kvm,*) CPU_MODEL=host ;;
    *) CPU_MODEL=max ;;
  esac
fi
netdev="user,id=net0,hostfwd=tcp:127.0.0.1:$HEALTH_PORT-:8080"
if [ -n "$POC_VM_FORWARD_PORTS" ]; then
  IFS=, read -r -a forward_ports <<< "$POC_VM_FORWARD_PORTS"
  for mapping in "${forward_ports[@]}"; do
    host_port="$((10#${mapping%%:*}))"
    guest_port="$((10#${mapping#*:}))"
    netdev="$netdev,hostfwd=tcp:$POC_VM_FORWARD_BIND:$host_port-:$guest_port"
  done
fi

if [ -s "$RUN_DIR/qemu.pid" ]; then
  existing_pid="$(cat "$RUN_DIR/qemu.pid")"
  if pid_is_valid "$existing_pid" && kill -0 "$existing_pid" 2>/dev/null; then
    printf 'WARNING: removing stale QEMU PID file for reused PID %s; no signal sent\n' \
      "$existing_pid" >&2
  fi
  rm -f "$RUN_DIR/qemu.pid"
fi

console_log="$RUN_DIR/$CONSOLE_NAME"
stderr_log="$RUN_DIR/$STDERR_NAME"
command_log="$RUN_DIR/qemu-command.txt"

qemu_args=(
  -name freebsd-poc
  -machine pc
  -accel "$ACCEL"
  -cpu "$CPU_MODEL"
  -smp "$CPUS"
  -m "$MEMORY_MB"
  -boot order=c
  -display none
  -monitor none
  -chardev "file,id=serial0,path=$console_log,append=on"
  -serial chardev:serial0
  -drive "file=$RUN_DIR/disk.qcow2,if=virtio,format=qcow2"
  -drive "file=$RUN_DIR/cidata.iso,media=cdrom,if=ide,format=raw,readonly=on"
  -netdev "$netdev"
  -device "virtio-net-pci,netdev=net0"
  -qmp "unix:qmp.sock,server=on,wait=off"
)

python3 - "$command_log" "$QEMU_BIN" "${qemu_args[@]}" <<'PY'
import shlex
import pathlib
import sys

pathlib.Path(sys.argv[1]).write_text(
    " ".join(shlex.quote(value) for value in sys.argv[2:]) + "\n",
    encoding="utf-8",
)
PY

printf '%s\n' "$$" > "$RUN_DIR/launcher.pid"

shutdown_requested=0
shutdown_graceful=0
qemu_identity_verified=0
pending_stop=0
qemu_pid=""
shutdown_qemu() {
  shutdown_requested=1

  if [ "$qemu_identity_verified" -ne 1 ]; then
    printf 'ERROR: refusing shutdown before QEMU PID identity was verified\n' >&2
    return 1
  fi

  if ! pid_is_alive "$qemu_pid"; then
    shutdown_graceful=1
    return 0
  fi

  "$QMP_COMMAND" \
    --socket "$RUN_DIR/qmp.sock" \
    --timeout 10 \
    system_powerdown \
    > "$RUN_DIR/qmp-shutdown.json" 2>&1 || true

  deadline=$(( $(date +%s) + SHUTDOWN_TIMEOUT ))
  while pid_is_alive "$qemu_pid" &&
    [ "$(date +%s)" -lt "$deadline" ]; do
    sleep 1
  done

  if pid_is_alive "$qemu_pid"; then
    "$QMP_COMMAND" \
      --socket "$RUN_DIR/qmp.sock" \
      --timeout 10 \
      quit \
      >> "$RUN_DIR/qmp-shutdown.json" 2>&1 || true

    force_deadline=$(( $(date +%s) + 5 ))
    while pid_is_alive "$qemu_pid" &&
      [ "$(date +%s)" -lt "$force_deadline" ]; do
      sleep 1
    done

    if pid_is_alive "$qemu_pid"; then
      kill -TERM "$qemu_pid" 2>/dev/null || true
      sleep 1
    fi
    if pid_is_alive "$qemu_pid"; then
      kill -KILL "$qemu_pid" 2>/dev/null || true
    fi
    wait "$qemu_pid" 2>/dev/null || true
    return 1
  fi

  shutdown_graceful=1
  return 0
}

terminate_owned_qemu() {
  if ! pid_is_alive "$qemu_pid"; then
    return 0
  fi

  kill -TERM "$qemu_pid" 2>/dev/null || true
  owned_stop_deadline=$(( $(date +%s) + 5 ))
  while pid_is_alive "$qemu_pid" &&
    [ "$(date +%s)" -lt "$owned_stop_deadline" ]; do
    sleep 1
  done
  if pid_is_alive "$qemu_pid"; then
    kill -KILL "$qemu_pid" 2>/dev/null || true
  fi
  wait "$qemu_pid" 2>/dev/null || true
  if pid_is_alive "$qemu_pid"; then
    return 1
  fi
  return 0
}

# shellcheck disable=SC2317,SC2329
handle_signal() {
  pending_stop=1
  if [ "$qemu_identity_verified" -ne 1 ]; then
    printf '%s\n' \
      'Pending stop received before QEMU PID identity; deferring shutdown' \
      >&2
  fi
  if [ "$qemu_identity_verified" -eq 1 ]; then
    shutdown_qemu || true
  fi
}

# shellcheck disable=SC2317,SC2329
cleanup() {
  original_status="$?"
  trap - EXIT
  set +e
  cleanup_failed=0

  if [ -n "$qemu_pid" ] && pid_is_alive "$qemu_pid"; then
    if [ "$qemu_identity_verified" -eq 1 ]; then
      shutdown_qemu || true
    else
      terminate_owned_qemu || cleanup_failed=1
    fi
  fi

  if [ -n "$qemu_pid" ] && pid_is_alive "$qemu_pid"; then
    cleanup_failed=1
  fi
  if [ -n "$qemu_pid" ] && ! pid_is_alive "$qemu_pid"; then
    wait "$qemu_pid" 2>/dev/null || true
  fi

  if [ "$cleanup_failed" -eq 0 ]; then
    rm -f "$RUN_DIR/launcher.pid" "$RUN_DIR/qemu.pid" "$RUN_DIR/qmp.sock"
  else
    printf 'ERROR: EXIT cleanup could not stop/reap QEMU PID %s; PID files retained\n' \
      "$qemu_pid" >&2
    original_status=1
  fi

  if ! python3 - "$RUN_DIR/last-shutdown.json" "$original_status" \
    "$shutdown_requested" "$shutdown_graceful" <<'PY'
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

path, code, requested, graceful = sys.argv[1:]
Path(path).write_text(json.dumps({
    "at": datetime.now(timezone.utc).isoformat(),
    "exit_code": int(code),
    "requested": requested == "1",
    "graceful": graceful == "1",
}) + "\n")
PY
  then
    printf 'ERROR: failed to record VM shutdown outcome\n' >&2
    original_status=1
  fi
  exit "$original_status"
}
trap cleanup EXIT
trap handle_signal TERM INT HUP

# A relative socket name avoids Unix socket path limits in long worktree paths.
(
  cd "$RUN_DIR"
  exec "$QEMU_BIN" "${qemu_args[@]}"
) >> "$stderr_log" 2>&1 &
qemu_pid=$!
printf '%s\n' "$qemu_pid" > "$RUN_DIR/qemu.pid"

identity_deadline=$(( $(date +%s) + 5 ))
while pid_is_alive "$qemu_pid" &&
  [ "$(date +%s)" -lt "$identity_deadline" ]; do
  if pid_matches_qemu "$qemu_pid" "$QEMU_BIN"; then
    qemu_identity_verified=1
    break
  fi
  sleep 0.1
done
if [ "$qemu_identity_verified" -ne 1 ]; then
  terminate_owned_qemu || true
  die "launched PID $qemu_pid never identified as ${QEMU_BIN##*/}; owned child stopped"
fi

if [ "$pending_stop" -eq 1 ]; then
  if shutdown_qemu; then
    shutdown_status=0
  else
    shutdown_status=1
  fi
  wait "$qemu_pid" 2>/dev/null || true
  if [ "$shutdown_status" -eq 0 ] && [ "$shutdown_graceful" -eq 1 ]; then
    printf '%s\n' \
      'Pending QEMU stop completed; treating the requested container stop as success' \
      >&2
    exit 0
  fi
  printf 'ERROR: pending stop could not shut QEMU down gracefully\n' >&2
  exit 1
fi

boot_deadline=$(( $(date +%s) + BOOT_TIMEOUT ))
boot_ready=0
while pid_is_alive "$qemu_pid"; do
  if health_json="$(
    POC_VM_HEALTH_PORT="$HEALTH_PORT" \
      "$ROOT/scripts/health-check.sh" 2>/dev/null
  )"; then
    boot_ready=1
    printf '%s\n' "$health_json" > "$RUN_DIR/runtime-ready.json"
    break
  fi

  if [ "$(date +%s)" -ge "$boot_deadline" ]; then
    printf \
      'ERROR: guest health did not become ready within %ss; requesting VM shutdown\n' \
      "$BOOT_TIMEOUT" \
      | tee "$RUN_DIR/boot-timeout.log" >&2
    if shutdown_qemu; then
      :
    fi
    wait "$qemu_pid" 2>/dev/null || true
    exit 70
  fi
  sleep "$READY_POLL_INTERVAL"
done

if [ "$boot_ready" -eq 0 ]; then
  status=0
  wait "$qemu_pid" || status=$?
  if [ "$shutdown_requested" -eq 1 ] && [ "$shutdown_graceful" -eq 1 ]; then
    printf '%s\n' \
      'QEMU stopped gracefully before internal readiness detection; treating the requested container stop as success' \
      >&2
    exit 0
  fi
  [ "$status" -ne 0 ] || status=1
  printf 'ERROR: QEMU exited before guest health became ready\n' >&2
  exit "$status"
fi

status=0
wait "$qemu_pid" || status=$?
if pid_is_alive "$qemu_pid"; then
  shutdown_qemu || true
fi
if [ "$shutdown_requested" -eq 1 ]; then
  if [ "$shutdown_graceful" -eq 1 ]; then
    status=0
  else
    printf 'ERROR: QEMU required forced quit after ACPI shutdown timeout\n' >&2
    status=1
  fi
fi

exit "$status"
