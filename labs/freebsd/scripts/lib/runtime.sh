#!/usr/bin/env bash

export POC_VM_MEMORY_MB="${POC_VM_MEMORY_MB:-1024}"
export POC_VM_CPUS="${POC_VM_CPUS:-2}"
export POC_VM_HEALTH_PORT="${POC_VM_HEALTH_PORT:-18080}"
export POC_VM_BOOT_TIMEOUT="${POC_VM_BOOT_TIMEOUT:-1200}"
export POC_VM_SHUTDOWN_TIMEOUT="${POC_VM_SHUTDOWN_TIMEOUT:-300}"
export POC_VM_READY_POLL_INTERVAL="${POC_VM_READY_POLL_INTERVAL:-2}"
export POC_VM_CPU_MODEL="${POC_VM_CPU_MODEL:-auto}"
export POC_VM_NETWORK_MODE="${POC_VM_NETWORK_MODE:-user}"
export POC_GUEST_ARCH="${POC_GUEST_ARCH:-amd64}"
export POC_VM_FORWARD_PORTS="${POC_VM_FORWARD_PORTS:-}"
export POC_VM_FORWARD_BIND="${POC_VM_FORWARD_BIND:-127.0.0.1}"
export POC_GUEST_METADATA="${POC_GUEST_METADATA:-0}"

runtime_error() {
  printf 'ERROR: %s\n' "$*" >&2
  return 64
}

validate_integer() {
  local name="$1" value="$2" minimum="$3" maximum="$4"
  case "$value" in
    ''|*[!0-9]*) runtime_error "$name must be an integer"; return 64 ;;
  esac
  # Bound length before arithmetic, and interpret leading zeroes as decimal.
  if [ "${#value}" -gt 9 ] ||
    [ "$((10#$value))" -lt "$minimum" ] ||
    [ "$((10#$value))" -gt "$maximum" ]; then
    runtime_error "$name must be in $minimum..$maximum"
    return 64
  fi
}

validate_runtime() {
  validate_integer POC_VM_MEMORY_MB "$POC_VM_MEMORY_MB" 256 16384 || return
  validate_integer POC_VM_CPUS "$POC_VM_CPUS" 1 16 || return
  validate_integer POC_VM_HEALTH_PORT "$POC_VM_HEALTH_PORT" 1024 65535 || return
  if [ -n "${POC_VM_QMP_PORT:-}" ]; then
    runtime_error "POC_VM_QMP_PORT was removed; QMP uses a private Unix socket"
    return 64
  fi
  validate_integer POC_VM_BOOT_TIMEOUT "$POC_VM_BOOT_TIMEOUT" 1 86400 || return
  validate_integer POC_VM_SHUTDOWN_TIMEOUT "$POC_VM_SHUTDOWN_TIMEOUT" 1 86400 || return
  validate_integer POC_VM_READY_POLL_INTERVAL "$POC_VM_READY_POLL_INTERVAL" 1 3600 || return
  [ "$POC_VM_NETWORK_MODE" = user ] ||
    { runtime_error "POC_VM_NETWORK_MODE must be 'user'"; return 64; }
  [ "$POC_GUEST_ARCH" = amd64 ] ||
    { runtime_error "unsupported guest architecture: $POC_GUEST_ARCH"; return 64; }
  case "$POC_VM_CPU_MODEL" in
    auto|host|max) ;;
    *) runtime_error "POC_VM_CPU_MODEL must be auto, host, or max"; return 64 ;;
  esac
  case "$POC_GUEST_METADATA" in
    0|1) ;;
    *) runtime_error "POC_GUEST_METADATA must be 0 or 1"; return 64 ;;
  esac
  case "$POC_VM_FORWARD_BIND" in
    127.0.0.1|0.0.0.0) ;;
    *) runtime_error "POC_VM_FORWARD_BIND must be 127.0.0.1 or 0.0.0.0"; return 64 ;;
  esac

  local mapping host_port guest_port used_ports
  local -a mappings
  used_ports=" $((10#$POC_VM_HEALTH_PORT)) "
  case "$POC_VM_FORWARD_PORTS" in
    *[!0-9:,]*) runtime_error "application port mappings must contain only digits, ':' and ','"; return 64 ;;
    ,*|*,|*,,*) runtime_error "empty application port mapping"; return 64 ;;
  esac
  [ -n "$POC_VM_FORWARD_PORTS" ] || return 0
  IFS=, read -r -a mappings <<< "$POC_VM_FORWARD_PORTS"
  for mapping in "${mappings[@]}"; do
    case "$mapping" in
      *:*:*) runtime_error "use host:guest application port mappings"; return 64 ;;
      *:*) ;;
      *) runtime_error "use host:guest application port mappings"; return 64 ;;
    esac
    host_port="${mapping%%:*}"
    guest_port="${mapping#*:}"
    validate_integer "application host port" "$host_port" 1024 65535 || return
    validate_integer "application guest port" "$guest_port" 1 65535 || return
    host_port="$((10#$host_port))"
    case "$used_ports" in
      *" $host_port "*) runtime_error "duplicate or reserved application host port"; return 64 ;;
    esac
    used_ports="$used_ports$host_port "
  done
}
