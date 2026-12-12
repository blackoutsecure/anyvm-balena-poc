#!/usr/bin/env bash
set -eu

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck disable=SC1091
source "$ROOT/scripts/lib/common.sh"
validate_runtime

EXPERIMENT_ID="${POC_EXPERIMENT_ID:-EXP-001}"
RUN_DIR="${POC_RUN_DIR:-$POC_WORK_ROOT/$EXPERIMENT_ID}"
ARTIFACT_DIR="$ROOT/artifacts/experiments/$EXPERIMENT_ID"
BOOT_TIMEOUT="$((10#$POC_VM_BOOT_TIMEOUT))"
MEMORY_MB="$POC_VM_MEMORY_MB"
CPUS="$POC_VM_CPUS"
HEALTH_PORT="$POC_VM_HEALTH_PORT"

case "$EXPERIMENT_ID" in
  ''|*[!A-Za-z0-9_-]*) die "POC_EXPERIMENT_ID contains unsafe characters" ;;
esac

mkdir -p "$RUN_DIR" "$ARTIFACT_DIR"

started_at="$(utc_now)"
started_epoch="$(date +%s)"
current_phase="setup"
result_status="fail"
launcher_pid=""
boot_one_seconds=0
boot_two_seconds=0

force_stop() {
  if [ -s "$RUN_DIR/launcher.pid" ] && [ -n "$launcher_pid" ]; then
    POC_RUN_DIR="$RUN_DIR" \
      POC_VM_SHUTDOWN_TIMEOUT="${POC_VM_SHUTDOWN_TIMEOUT:-300}" \
      "$ROOT/scripts/shutdown-vm.sh" \
      >> "$RUN_DIR/force-shutdown.log" 2>&1 || true
  fi
  if [ -n "$launcher_pid" ]; then
    wait "$launcher_pid" 2>/dev/null || true
  fi
}

write_result() {
  result_code="$1"
  cp "$RUN_DIR"/console-boot*.log "$ARTIFACT_DIR/" 2>/dev/null || true
  cp "$RUN_DIR"/qemu-boot*.stderr.log "$ARTIFACT_DIR/" 2>/dev/null || true
  cp "$RUN_DIR"/health-boot*.json "$ARTIFACT_DIR/" 2>/dev/null || true
  cp "$RUN_DIR"/shutdown-boot*.json "$ARTIFACT_DIR/" 2>/dev/null || true
  cp "$RUN_DIR"/qemu-command-boot*.txt "$ARTIFACT_DIR/" 2>/dev/null || true
  cp "$RUN_DIR"/metrics-boot*.tsv "$ARTIFACT_DIR/" 2>/dev/null || true
  cp "$RUN_DIR"/wait-health-boot*.log "$ARTIFACT_DIR/" 2>/dev/null || true
  cp "$RUN_DIR/qmp-shutdown-trace.jsonl" "$ARTIFACT_DIR/" 2>/dev/null || true

  python3 - \
    "$ARTIFACT_DIR/result.json" \
    "$result_status" \
    "$result_code" \
    "$EXPERIMENT_ID" \
    "$started_at" \
    "$(utc_now)" \
    "$current_phase" \
    "$boot_one_seconds" \
    "$boot_two_seconds" \
    "$RUN_DIR" \
    "$ARTIFACT_DIR" \
    "$MEMORY_MB" \
    "$CPUS" \
    "$FREEBSD_RELEASE" \
    "$FREEBSD_ARCH" \
    "$FREEBSD_IMAGE_FILENAME" \
    "$FREEBSD_IMAGE_SHA512" \
    "$BOOT_TIMEOUT" <<'PY'
import json
import os
import pathlib
import platform
import subprocess
import sys

def load_json_record(path: pathlib.Path):
    text = path.read_text(encoding="utf-8")
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        for line in reversed(text.splitlines()):
            try:
                return json.loads(line)
            except json.JSONDecodeError:
                continue
        raise

(
    result_path,
    status,
    exit_code,
    experiment_id,
    started_at,
    finished_at,
    failed_phase,
    boot_one_seconds,
    boot_two_seconds,
    run_dir,
    artifact_dir,
    memory_mb,
    cpus,
    release,
    architecture,
    image_filename,
    image_sha512,
    boot_timeout,
) = sys.argv[1:]

result = {
    "status": status,
    "exit_code": int(exit_code),
    "experiment_id": experiment_id,
    "started_at": started_at,
    "finished_at": finished_at,
    "failed_phase": None if status == "pass" else failed_phase,
    "host": {
        "uname": platform.uname()._asdict(),
        "architecture": platform.machine(),
        "qemu_version": subprocess.check_output(
            ["qemu-system-x86_64", "--version"], text=True
        ).splitlines()[0],
    },
    "guest": {
        "os": "FreeBSD",
        "release": release,
        "architecture": architecture,
        "image_filename": image_filename,
        "image_sha512": image_sha512,
    },
    "configuration": {
        "memory_mb": int(memory_mb),
        "cpus": int(cpus),
        "boot_timeout_seconds": int(boot_timeout),
        "network": "QEMU user-mode",
        "health": "127.0.0.1 host forward only",
        "persistent_storage": "qcow2 overlay",
    },
    "boot_one_duration_seconds": int(boot_one_seconds),
    "boot_two_duration_seconds": int(boot_two_seconds),
    "run_dir": run_dir,
    "artifact_dir": artifact_dir,
}

run_path = pathlib.Path(run_dir)
artifact_path = pathlib.Path(artifact_dir)
for label, path in (
    ("boot_one", artifact_path / "health-boot1.json"),
    ("boot_two", artifact_path / "health-boot2.json"),
):
    if path.exists():
        result[label] = load_json_record(path)

for label, path in (
    ("boot_one_shutdown", artifact_path / "shutdown-boot1.json"),
    ("boot_two_shutdown", artifact_path / "shutdown-boot2.json"),
):
    if path.exists():
        result[label] = load_json_record(path)

disk_info = run_path / "disk-info.json"
if disk_info.exists():
    result["disk"] = json.loads(disk_info.read_text(encoding="utf-8"))

resources = {}
for boot_label, metrics_path in (
    ("boot_one", artifact_path / "metrics-boot1.tsv"),
    ("boot_two", artifact_path / "metrics-boot2.tsv"),
):
    if metrics_path.exists():
        samples = metrics_path.read_text(encoding="utf-8").splitlines()[1:]
        rows = [line.split("\t") for line in samples]
        if rows:
            resources[boot_label] = {
                "sample_count": len(rows),
                "max_rss_kib": max(int(row[2]) for row in rows),
                "max_cpu_percent": max(float(row[3]) for row in rows),
            }
if resources:
    result["resources"] = resources

result["artifacts"] = sorted(
    os.path.relpath(path, artifact_path)
    for path in artifact_path.rglob("*")
    if path.is_file()
)
pathlib.Path(result_path).write_text(
    json.dumps(result, indent=2, sort_keys=True) + "\n",
    encoding="utf-8",
)
print(json.dumps(result, sort_keys=True))
PY
}

finish() {
  exit_code="$?"
  trap - EXIT
  set +e
  force_stop
  if [ "$exit_code" -eq 0 ]; then
    result_status="pass"
  fi
  if ! write_result "$exit_code"; then
    printf 'ERROR: failed to write machine-readable experiment result\n' >&2
    exit 1
  fi
  exit "$exit_code"
}
trap finish EXIT
trap 'exit 130' INT TERM HUP

wait_for_health() {
  boot_number="$1"
  boot_started="$2"
  wait_log="$RUN_DIR/wait-health-boot$boot_number.log"
  metrics="$RUN_DIR/metrics-boot$boot_number.tsv"
  : > "$wait_log"
  printf 'epoch\tpid\trss_kib\tcpu_percent\n' > "$metrics"

  deadline=$((boot_started + BOOT_TIMEOUT))
  while [ "$(date +%s)" -lt "$deadline" ]; do
    if ! kill -0 "$launcher_pid" 2>/dev/null; then
      printf 'launcher exited before readiness\n' >> "$wait_log"
      return 1
    fi

    if health="$(
      POC_VM_HEALTH_PORT="$HEALTH_PORT" \
        "$ROOT/scripts/health-check.sh" 2>>"$wait_log"
    )"; then
      printf '%s\n' "$health" > "$RUN_DIR/health-boot$boot_number.json"
      printf '%s\n' "$(( $(date +%s) - boot_started ))"
      return 0
    fi

    if [ -s "$RUN_DIR/qemu.pid" ]; then
      qemu_pid="$(cat "$RUN_DIR/qemu.pid")"
      if kill -0 "$qemu_pid" 2>/dev/null; then
        rss="$(ps -o rss= -p "$qemu_pid" | awk '{print $1}')"
        cpu="$(ps -o pcpu= -p "$qemu_pid" | awk '{print $1}')"
        printf '%s\t%s\t%s\t%s\n' \
          "$(date +%s)" "$qemu_pid" "${rss:-0}" "${cpu:-0}" >> "$metrics"
      fi
    fi
    sleep 2
  done

  printf 'readiness timed out after %ss\n' "$BOOT_TIMEOUT" >> "$wait_log"
  return 1
}

start_boot() {
  boot_number="$1"
  boot_started="$(date +%s)"
  POC_RUN_DIR="$RUN_DIR" \
    POC_VM_MEMORY_MB="$MEMORY_MB" \
    POC_VM_CPUS="$CPUS" \
    POC_VM_HEALTH_PORT="$HEALTH_PORT" \
    POC_VM_CONSOLE_NAME="console-boot$boot_number.log" \
    POC_VM_STDERR_NAME="qemu-boot$boot_number.stderr.log" \
    "$ROOT/scripts/launch-vm.sh" \
    > "$RUN_DIR/launcher-boot$boot_number.log" 2>&1 &
  launcher_pid=$!

  for _ in $(seq 1 50); do
    if [ -s "$RUN_DIR/qemu.pid" ]; then
      break
    fi
    if ! kill -0 "$launcher_pid" 2>/dev/null; then
      return 1
    fi
    sleep 0.2
  done
  cp "$RUN_DIR/qemu-command.txt" "$RUN_DIR/qemu-command-boot$boot_number.txt"
  boot_duration_seconds="$(wait_for_health "$boot_number" "$boot_started")"
}

stop_boot() {
  boot_number="$1"
  POC_RUN_DIR="$RUN_DIR" \
    POC_VM_SHUTDOWN_TIMEOUT="${POC_VM_SHUTDOWN_TIMEOUT:-300}" \
    "$ROOT/scripts/shutdown-vm.sh" \
    > "$RUN_DIR/shutdown-boot$boot_number.json"
  wait "$launcher_pid"
  launcher_pid=""
}

current_phase="host-setup"
"$ROOT/scripts/setup.sh" > "$ARTIFACT_DIR/host-setup.json"

current_phase="image-fetch"
"$ROOT/scripts/fetch-image.sh" > "$ARTIFACT_DIR/image-fetch.json"

current_phase="image-prepare"
"$ROOT/scripts/prepare-image.sh" \
  --run-dir "$RUN_DIR" \
  --force \
  > "$ARTIFACT_DIR/image-prepare.json"

current_phase="boot-one"
start_boot 1
boot_one_seconds="$boot_duration_seconds"

current_phase="boot-one-network-check"
python3 - "$RUN_DIR/health-boot1.json" <<'PY'
import json
import sys

value = json.load(open(sys.argv[1], encoding="utf-8"))
if value.get("network_egress") != "pass":
    raise SystemExit(f"guest network egress failed: {value}")
PY

grep -Fq "FREEBSD_POC_READY" "$RUN_DIR/console-boot1.log" ||
  die "boot one console marker was not captured"

current_phase="boot-one-shutdown"
stop_boot 1

current_phase="boot-two"
start_boot 2
boot_two_seconds="$boot_duration_seconds"

current_phase="boot-two-persistence-check"
python3 - \
  "$RUN_DIR/health-boot1.json" \
  "$RUN_DIR/health-boot2.json" <<'PY'
import json
import sys

with open(sys.argv[1], encoding="utf-8") as stream:
    first = json.load(stream)
with open(sys.argv[2], encoding="utf-8") as stream:
    second = json.load(stream)
if second.get("boot_count") != first.get("boot_count", 0) + 1:
    raise SystemExit(
        f"persistent boot count did not advance: first={first}, second={second}"
    )
if second.get("network_egress") != "pass":
    raise SystemExit(f"guest network egress failed after restart: {second}")
PY

grep -Fq "FREEBSD_POC_READY" "$RUN_DIR/console-boot2.log" ||
  die "boot two console marker was not captured"

current_phase="boot-two-shutdown"
stop_boot 2

current_phase="complete"
total_seconds=$(( $(date +%s) - started_epoch ))
printf '{"status":"pass","experiment_id":"%s","total_seconds":%s}\n' \
  "$EXPERIMENT_ID" "$total_seconds"
