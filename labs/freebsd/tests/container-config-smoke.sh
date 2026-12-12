#!/usr/bin/env bash
set -eu

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
FAILURES=0

fail() {
  printf 'FAIL: %s\n' "$1" >&2
  FAILURES=$((FAILURES + 1))
}

if ! grep -Fq 'ARG BASE_IMAGE_DIGEST=sha256:311f7a192fd9a92b165a86b32fa3aae9005b11849bfb1db2d4fd784559ee464f' \
  "$ROOT/Dockerfile" ||
  ! grep -Eq '^FROM (debian|mirror\.gcr\.io/library/debian):bookworm-slim@[$][{]BASE_IMAGE_DIGEST[}]$' \
  "$ROOT/Dockerfile"; then
  fail "Dockerfile amd64 base is not pinned to the exact Debian child manifest"
fi

if ! grep -Fq 'ARG TARGETPLATFORM=linux/amd64' "$ROOT/Dockerfile" ||
  ! grep -Fq 'ARG TARGETARCH=amd64' "$ROOT/Dockerfile"; then
  fail "Dockerfile does not enforce a default linux/amd64 target platform"
fi

if ! grep -Fq 'ARG TARGETARCH' "$ROOT/Dockerfile"; then
  fail "Dockerfile does not declare BuildKit target architecture"
fi

for package in \
  QEMU_PACKAGE_VERSION \
  CURL_VERSION \
  CA_CERTIFICATES_VERSION \
  GENISOIMAGE_VERSION \
  PYTHON_VERSION \
  TINI_VERSION; do
  if ! grep -Fq "ARG ${package}=" "$ROOT/Dockerfile"; then
    fail "Dockerfile does not pin $package"
  fi
done

if ! grep -Fq '/dev/kvm:/dev/kvm' "$ROOT/docker-compose.yml"; then
  fail "balena compose does not expose /dev/kvm explicitly"
fi

if ! grep -A4 -F 'args:' "$ROOT/docker-compose.yml" |
  grep -Fq 'BASE_IMAGE_DIGEST: sha256:311f7a192fd9a92b165a86b32fa3aae9005b11849bfb1db2d4fd784559ee464f'; then
  fail "balena build does not pin the amd64 Debian child manifest"
fi

if ! grep -Fq 'stop_grace_period: 330s' "$ROOT/docker-compose.yml"; then
  fail "balena compose stop grace is shorter than POC_VM_SHUTDOWN_TIMEOUT"
fi

if ! grep -Fq 'require_stopped_vm' "$ROOT/scripts/launch-vm.sh" ||
  ! grep -Fq 'while pid_is_alive' \
    "$ROOT/scripts/launch-vm.sh" ||
  ! grep -Fq 'qemu_identity_verified=1' "$ROOT/scripts/launch-vm.sh"; then
  fail "launcher live loops must use owned-child liveness after one identity check"
fi

if ! grep -Fq 'unix:qmp.sock' "$ROOT/scripts/launch-vm.sh" ||
  grep -Fq -- '-qmp "tcp:' "$ROOT/scripts/launch-vm.sh"; then
  fail "QMP must use a private Unix socket, never TCP"
fi

signal_trap_line="$(
  grep -n -F 'trap handle_signal TERM INT HUP' "$ROOT/scripts/launch-vm.sh" |
    head -1 |
    cut -d: -f1
)"
spawn_line="$(
  grep -n -F 'qemu_pid=$!' "$ROOT/scripts/launch-vm.sh" |
    head -1 |
    cut -d: -f1
)"
if [ -z "$signal_trap_line" ] || [ -z "$spawn_line" ] ||
  [ "$signal_trap_line" -ge "$spawn_line" ] ||
  ! grep -Fq 'pending_stop=1' "$ROOT/scripts/launch-vm.sh"; then
  fail "launcher signal trap is not installed before QEMU spawn"
fi

if ! grep -Fq 'shutdown_requested' "$ROOT/scripts/launch-vm.sh" ||
  ! grep -Fq 'shutdown_graceful' "$ROOT/scripts/launch-vm.sh" ||
  ! grep -Fq 'treating the requested container stop as success' \
    "$ROOT/scripts/launch-vm.sh"; then
  fail "launcher does not preserve a pre-readiness graceful-stop success"
fi

if grep -Eq 'qmp-command|QMP_PORT|system_powerdown' \
  "$ROOT/scripts/shutdown-vm.sh" ||
  ! grep -Fq 'launcher.pid' "$ROOT/scripts/shutdown-vm.sh" ||
  ! grep -Fq 'pid_matches_launch_script' "$ROOT/scripts/shutdown-vm.sh"; then
  fail "shutdown helper bypasses or does not validate the launch-vm owner"
fi

if ! grep -Fq 'defaultDeviceType: generic-amd64' "$ROOT/balena.yml" ||
  ! grep -Fq 'io.balena.device-type="generic-amd64"' "$ROOT/Dockerfile"; then
  fail "balena target device type is not consistently generic-amd64"
fi

# shellcheck disable=SC2016
if ! grep -Fq 'POC_GUEST_ARCH="${POC_GUEST_ARCH:-amd64}"' "$ROOT/scripts/lib/runtime.sh"; then
  fail "shared guest architecture default is not amd64"
fi

if grep -Eq 'privileged[[:space:]]*:[[:space:]]*true|network_mode[[:space:]]*:[[:space:]]*host' \
  "$ROOT/docker-compose.yml"; then
  fail "balena compose enables privileged mode or host networking"
fi

if grep -Fq '/dev/net/tun' "$ROOT/docker-compose.yml"; then
  fail "default balena compose exposes /dev/net/tun without a TAP design"
fi

if ! grep -A2 -F 'cap_drop:' "$ROOT/docker-compose.yml" | grep -Fq 'ALL'; then
  fail "balena compose does not drop Linux capabilities"
fi

if grep -Eq '^[[:space:]]+ports:' "$ROOT/docker-compose.yml"; then
  fail "guest health or QMP ports must not be published to the host"
fi

if ! grep -Fq 'POC_REQUIRE_KVM=1' "$ROOT/container/entrypoint.sh"; then
  fail "entrypoint does not enforce the balena KVM requirement"
fi

if ! grep -Fq 'currently supports linux/amd64 only' \
  "$ROOT/container/entrypoint.sh"; then
  fail "entrypoint does not reject a KVM profile on a non-amd64 target"
fi

if ! grep -Fq 'POC_REQUIRE_KVM must be auto, 0, or 1' \
  "$ROOT/container/entrypoint.sh"; then
  fail "entrypoint does not validate POC_REQUIRE_KVM"
fi

if ! grep -Fq 'TCG is not permitted when POC_REQUIRE_KVM=1' \
  "$ROOT/container/entrypoint.sh"; then
  fail "entrypoint allows explicit TCG to bypass required KVM"
fi

if ! grep -Fq 'POC_VM_CPU_MODEL' "$ROOT/scripts/launch-vm.sh"; then
  fail "launch script does not select a validated CPU model"
fi

if ! grep -Fq 'freebsd-data:/data' "$ROOT/docker-compose.yml"; then
  fail "balena compose does not persist /data in a named volume"
fi

if grep -Eq 'ADD|COPY .*\\.xz|COPY .*\\.qcow2|COPY .*\\.img' "$ROOT/Dockerfile"; then
  fail "large VM binary is copied into the Docker build"
fi

if [ "$FAILURES" -ne 0 ]; then
  printf '{"test":"container-config-smoke","status":"fail","failures":%s}\n' \
    "$FAILURES"
  exit 1
fi

printf '%s\n' \
  '{"test":"container-config-smoke","status":"pass","privileged":false,"host_network":false,"tun":false,"published_ports":false,"volume":"/data","kvm":"explicit"}'
