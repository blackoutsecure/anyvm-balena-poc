#!/usr/bin/env bash

umask 077

POC_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
POC_CACHE_DIR="${POC_CACHE_DIR:-${XDG_CACHE_HOME:-$HOME/.cache}/freebsd-balenaos-poc}"
POC_WORK_ROOT="${POC_WORK_ROOT:-$POC_ROOT/.work}"

# shellcheck source=scripts/lib/runtime.sh
source "$POC_ROOT/scripts/lib/runtime.sh"

# shellcheck disable=SC1091
source "$POC_ROOT/config/images.env"

die() {
  printf 'ERROR: %s\n' "$*" >&2
  exit 1
}

require_command() {
  command -v "$1" >/dev/null 2>&1 || die "required command is missing: $1"
}

pid_is_valid() {
  case "$1" in
    ''|0*|1|*[!0-9]*) return 1 ;;
    *) return 0 ;;
  esac
}

pid_is_alive() {
  local pid="$1"
  pid_is_valid "$pid" &&
    kill -0 "$pid" 2>/dev/null
}

pid_matches_qemu() {
  local pid="$1" expected_binary="$2"
  local expected_name proc_cmdline argv0 argv_name command_line comm_name
  pid_is_valid "$pid" || return 1

  expected_name="$(basename "$expected_binary")"
  proc_cmdline="/proc/$pid/cmdline"
  if [ -r "$proc_cmdline" ]; then
    argv0="$(tr '\000' '\n' < "$proc_cmdline" | sed -n '1p')"
    argv_name="$(basename "$argv0")"
    [ "$argv_name" = "$expected_name" ]
    return
  fi

  command_line="$(ps -o command= -p "$pid" 2>/dev/null | sed -n '1p')"
  comm_name="$(ps -o comm= -p "$pid" 2>/dev/null | sed -n '1p')"
  [ -n "$command_line$comm_name" ] || return 1

  argv_name="$(printf '%s\n' "$command_line" | awk '{print $1}')"
  comm_name="$(printf '%s\n' "$comm_name" | awk '{print $1}')"
  argv_name="$(basename "$argv_name")"
  comm_name="$(basename "$comm_name")"
  [ "$argv_name" = "$expected_name" ] ||
    [ "$comm_name" = "$expected_name" ]
}

pid_matches_launch_script() {
  local pid="$1" expected_script="$2" proc_cmdline
  pid_is_valid "$pid" || return 1

  proc_cmdline="/proc/$pid/cmdline"
  if [ -r "$proc_cmdline" ]; then
    tr '\000' '\n' < "$proc_cmdline" | grep -Fxq "$expected_script"
    return
  fi

  ps -o command= -p "$pid" 2>/dev/null |
    tr ' ' '\n' |
    grep -Fxq "$expected_script"
}

launch_pid_is_running() {
  local pid="$1" expected_script="$2"
  pid_is_alive "$pid" &&
    pid_matches_launch_script "$pid" "$expected_script"
}

qemu_pid_is_running() {
  local pid="$1" expected_binary="$2"
  pid_is_valid "$pid" || return 1
  kill -0 "$pid" 2>/dev/null &&
    pid_matches_qemu "$pid" "$expected_binary"
}

require_stopped_vm() {
  local run_dir="$1" pid
  if [ -s "$run_dir/launcher.pid" ]; then
    pid="$(cat "$run_dir/launcher.pid")"
    if launch_pid_is_running "$pid" "$POC_ROOT/scripts/launch-vm.sh"; then
      die "refusing disk changes while launcher PID $pid is running"
    fi
  fi
  if [ -s "$run_dir/qemu.pid" ]; then
    pid="$(cat "$run_dir/qemu.pid")"
    if qemu_pid_is_running "$pid" "${QEMU_BIN:-qemu-system-x86_64}"; then
      die "refusing disk changes while QEMU PID $pid is running"
    fi
  fi
}

with_state_lock() {
  local run_dir="$1"
  shift
  if [ -n "${POC_STATE_LOCK_FD:-}" ]; then
    python3 "$POC_ROOT/scripts/state.py" check-lock "$run_dir"
  else
    exec python3 "$POC_ROOT/scripts/state.py" lock-exec "$run_dir" "$0" "$@"
  fi
}

utc_now() {
  date -u '+%Y-%m-%dT%H:%M:%SZ'
}

sha512_file() {
  if command -v sha512sum >/dev/null 2>&1; then
    sha512sum "$1" | awk '{print $1}'
  elif command -v shasum >/dev/null 2>&1; then
    shasum -a 512 "$1" | awk '{print $1}'
  else
    die "sha512sum or shasum is required"
  fi
}

require_file() {
  [ -s "$1" ] || die "required file is missing or empty: $1"
}
