#!/usr/bin/env bash
set -euo pipefail

: "${RUNNER_TEMP:?RUNNER_TEMP is required}"
: "${GITHUB_WORKSPACE:?GITHUB_WORKSPACE is required}"

image='node:22-bookworm@sha256:7c400d78797d8cbe3f6bb21d2227b86af4cd24b0014cc9f62ff989cc16de988e'
expected_version="${BALENA_OS_EXPECTED_VERSION:-9.1.2}"
if [[ ! "$expected_version" =~ ^[0-9A-Za-z.+_-]{1,64}$ ]]; then
  echo "Invalid expected balenaOS version" >&2
  exit 1
fi
output="$RUNNER_TEMP/balena-cloud-smoke"
mkdir -p "$output"
disk="$RUNNER_TEMP/balena.img"
key="$RUNNER_TEMP/balena-test-key"
known_hosts="$RUNNER_TEMP/balena-known-hosts"
ssh_options=(-i "$key" -p 2222 -o BatchMode=yes -o ConnectTimeout=3
  -o ServerAliveInterval=10 -o ServerAliveCountMax=3
  -o StrictHostKeyChecking=accept-new -o "UserKnownHostsFile=$known_hosts")
vm_pid=
boot=0
: > "$output/host-results.tsv"

remote() {
  # Only fixed commands, the pinned image reference, and fixed test phases are passed.
  # shellcheck disable=SC2029
  ssh "${ssh_options[@]}" root@127.0.0.1 "$@"
}

run_case() {
  local name="$1" start="$SECONDS" status=0
  shift
  "$@" > "$output/$name.log" 2>&1 || status=$?
  cat "$output/$name.log"
  if [ "$status" -ne 0 ]; then
    printf '%s\tfail\t%s\n' "$name" "$((SECONDS - start))" >> "$output/host-results.tsv"
    printf 'FAIL: %s (exit %s)\n' "$name" "$status" >&2
    return "$status"
  fi
  printf '%s\tpass\t%s\n' "$name" "$((SECONDS - start))" >> "$output/host-results.tsv"
}

finish() {
  local status=$?
  trap - EXIT
  set +e
  if [ -n "$vm_pid" ] && kill -0 "$vm_pid" 2>/dev/null; then
    timeout 20 ssh "${ssh_options[@]}" root@127.0.0.1 \
      'uname -sr; systemctl --failed --no-pager; balena-engine ps --all; journalctl -b -u balena -u balena-supervisor --no-pager -n 100' \
      > "$output/guest-diagnostics.log" 2>&1
    timeout 10 ssh "${ssh_options[@]}" root@127.0.0.1 \
      'cat /mnt/data/cloud-smoke-results.tsv' > "$output/guest-results.tsv"
    kill "$vm_pid"
    wait "$vm_pid"
  fi
  rm -f "$key" "$key.pub" "$known_hosts" "$RUNNER_TEMP/config.json"
  {
    printf '## Cloud-only balenaOS smoke\n\nOverall exit code: %s\n\n' "$status"
    printf '| Test | Result | Seconds |\n| --- | --- | ---: |\n'
    while IFS=$'\t' read -r name result seconds; do
      printf '| %s | %s | %s |\n' "$name" "$result" "$seconds"
    done < "$output/host-results.tsv"
    if [ -s "$output/guest-results.tsv" ]; then
      while IFS=$'\t' read -r name result seconds; do
        printf '| %s | %s | %s |\n' "$name" "$result" "$seconds"
      done < "$output/guest-results.tsv"
    fi
  } > "$output/summary.md"
  if [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then
    cat "$output/summary.md" >> "$GITHUB_STEP_SUMMARY"
  fi
  exit "$status"
}
trap finish EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

ssh-keygen -q -t ed25519 -N '' -f "$key"
python3 - "$key.pub" "$RUNNER_TEMP/config.json" <<'PY'
import json
import sys

with open(sys.argv[1], encoding="utf-8") as f:
    key = f.read().strip()
with open(sys.argv[2], "w", encoding="utf-8") as f:
    json.dump({"deviceType": "generic-amd64", "persistentLogging": False,
               "os": {"sshKeys": [key]}}, f)
PY
mcopy -o -i "$disk@@4194304" "$RUNNER_TEMP/config.json" ::/config.json
qemu-img resize -f raw "$disk" 16G
cp /usr/share/OVMF/OVMF_VARS_4M.fd "$RUNNER_TEMP/OVMF_VARS.fd"
if [ ! -r /dev/kvm ] || [ ! -w /dev/kvm ]; then
  echo "This hosted runner does not have usable /dev/kvm; refusing an emulated performance comparison." >&2
  exit 1
fi

{
  printf 'Hosted CPU: '; lscpu | grep 'Model name:' | head -1
  printf 'Hosted kernel: '; uname -sr
  printf 'VM: 2 vCPUs, 4096 MiB, KVM\n'
  printf 'Workload image: %s\n' "$image"
  printf 'Expected balenaOS version: %s\n' "$expected_version"
} | tee "$output/environment.log"
if [ -f "$RUNNER_TEMP/candidate-provenance.json" ]; then
  cp "$RUNNER_TEMP/candidate-provenance.json" "$output/candidate-provenance.json"
fi

start_vm() {
  boot=$((boot + 1))
  qemu-system-x86_64 -machine q35,accel=kvm -cpu host -smp 2 -m 4096 \
    -drive if=pflash,format=raw,unit=0,readonly=on,file=/usr/share/OVMF/OVMF_CODE_4M.fd \
    -drive if=pflash,format=raw,unit=1,file="$RUNNER_TEMP/OVMF_VARS.fd" \
    -drive if=virtio,format=raw,file="$disk" \
    -netdev user,id=net0,hostfwd=tcp:127.0.0.1:2222-:22222 \
    -device virtio-net-pci,netdev=net0 -display none \
    -serial "file:$output/serial-boot-$boot.log" -monitor none -no-reboot \
    > "$output/qemu-boot-$boot.log" 2>&1 &
  vm_pid=$!
}

wait_ready() {
  local deadline=$((SECONDS + 360))
  while [ "$SECONDS" -lt "$deadline" ]; do
    # shellcheck disable=SC2016
    if timeout 10 ssh "${ssh_options[@]}" root@127.0.0.1 \
      'balena-engine info >/dev/null && systemctl is-active --quiet balena-supervisor.service && test "$(balena-engine inspect --format "{{.State.Running}}" balena_supervisor)" = true' \
      2> "$output/last-readiness-error.log"; then
      return 0
    fi
    if ! kill -0 "$vm_pid" 2>/dev/null; then
      echo "balenaOS VM exited before becoming ready" >&2
      cat "$output/qemu-boot-$boot.log" >&2
      return 1
    fi
    sleep 3
  done
  echo "balenaOS VM did not become ready within 360 seconds" >&2
  cat "$output/last-readiness-error.log" >&2
  tail -80 "$output/serial-boot-$boot.log" >&2
  return 1
}

shutdown_vm() {
  remote 'systemctl poweroff --no-block' || return
  local deadline=$((SECONDS + 120))
  while kill -0 "$vm_pid" 2>/dev/null; do
    if [ "$SECONDS" -ge "$deadline" ]; then
      echo "VM did not shut down within 120 seconds" >&2
      return 1
    fi
    sleep 1
  done
  wait "$vm_pid" || return
  vm_pid=
}

ssh_failure_propagation() {
  local status=0
  remote 'exit 42' || status=$?
  if [ "$status" -ne 42 ]; then
    printf 'Expected remote exit 42, received %s\n' "$status" >&2
    return 1
  fi
}

failure_report_probe() {
  local status=0
  remote sh /mnt/data/test-guest-engine.sh "$image" failure-probe || status=$?
  if [ "$status" -ne 42 ]; then
    printf 'Expected failing guest test to exit 42, received %s\n' "$status" >&2
    return 1
  fi
  remote 'cat /mnt/data/cloud-smoke-expected-failure.tsv' \
    > "$output/expected-failure-results.tsv" || return
  grep -q $'^intentional-failure\tfail\t' "$output/expected-failure-results.tsv"
}

start_vm
run_case first-boot-readiness wait_ready
run_case guest-environment remote \
  'uname -sr; cat /etc/os-release; balena-engine version --format "{{.Server.Version}}"; df -h /mnt/data'
run_case ssh-nonzero-exit ssh_failure_propagation

tar -C "$GITHUB_WORKSPACE/balena-supervisor" --exclude=.git -cf "$RUNNER_TEMP/supervisor.tar" .
remote 'mkdir -p /mnt/data/supervisor'
remote 'tar -xf - -C /mnt/data/supervisor' < "$RUNNER_TEMP/supervisor.tar"
remote 'cat > /mnt/data/test-supervisor-build.sh' \
  < "$GITHUB_WORKSPACE/pocs/balena-actions-runner/test-supervisor-build.sh"
remote 'cat > /mnt/data/test-guest-engine.sh' \
  < "$GITHUB_WORKSPACE/pocs/balena-actions-runner/test-guest-engine.sh"

run_case hosted-image-pull docker pull "$image"
run_case guest-image-pull remote sh -s -- "$image" <<'SH'
balena-engine pull "$1"
SH
run_case guest-engine-suite remote sh /mnt/data/test-guest-engine.sh "$image" first "$expected_version"
run_case expected-failure-reporting failure_report_probe

mkdir "$RUNNER_TEMP/host-supervisor"
tar -xf "$RUNNER_TEMP/supervisor.tar" -C "$RUNNER_TEMP/host-supervisor"
hosted_build() {
  run_case hosted-supervisor-build docker run --rm --cpus=2 -e HOME=/tmp \
    -v "$RUNNER_TEMP/host-supervisor:/work" \
    -v "$GITHUB_WORKSPACE/pocs/balena-actions-runner/test-supervisor-build.sh:/benchmark.sh:ro" \
    "$image" bash /benchmark.sh /work
}

guest_build() {
  run_case guest-supervisor-build remote sh -s -- "$image" <<'SH'
balena-engine run --rm -e HOME=/tmp -v /mnt/data/supervisor:/work \
  -v /mnt/data/test-supervisor-build.sh:/benchmark.sh:ro "$1" bash /benchmark.sh /work
SH
}

if (( ${GITHUB_RUN_NUMBER:-0} % 2 == 0 )); then
  printf 'Workload order: hosted Docker, then balenaOS VM\n' | tee -a "$output/environment.log"
  hosted_build
  guest_build
else
  printf 'Workload order: balenaOS VM, then hosted Docker\n' | tee -a "$output/environment.log"
  guest_build
  hosted_build
fi
run_case first-clean-shutdown shutdown_vm
start_vm
run_case second-boot-readiness wait_ready
run_case reboot-persistence-and-cleanup remote sh /mnt/data/test-guest-engine.sh "$image" second
remote 'cat /mnt/data/cloud-smoke-results.tsv' > "$output/guest-results.tsv"
run_case second-clean-shutdown shutdown_vm
