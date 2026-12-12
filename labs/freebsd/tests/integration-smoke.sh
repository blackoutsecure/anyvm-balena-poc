#!/usr/bin/env bash
set -eu

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck source=scripts/lib/common.sh
source "$ROOT/scripts/lib/common.sh"
IMAGE_TAG="${POC_CONTAINER_IMAGE:-freebsd-balena-poc:local}"
ARTIFACT_DIR="${POC_CONTAINER_ARTIFACT_DIR:-$ROOT/artifacts/container-smoke}"
CACHE_DIR="${POC_CONTAINER_CACHE_DIR:-$POC_CACHE_DIR}"
VOLUME="${POC_CONTAINER_VOLUME:-freebsd-poc-integration-state}"
CONTAINER_PREFIX="${POC_CONTAINER_NAME:-freebsd-poc-integration}"
BOOT_TIMEOUT="${POC_CONTAINER_BOOT_TIMEOUT:-1200}"
STOP_TIMEOUT="${POC_CONTAINER_STOP_TIMEOUT:-330}"
BOOT_COUNT="${POC_CONTAINER_BOOT_COUNT:-2}"
BACKUP_RESTORE="${POC_CONTAINER_BACKUP_RESTORE:-0}"
METADATA="${POC_CONTAINER_METADATA:-0}"
MEMORY_MB="${POC_CONTAINER_MEMORY_MB:-768}"
CPUS="${POC_CONTAINER_CPUS:-2}"
UPDATE_TAG="${POC_CONTAINER_UPDATE_IMAGE:-}"
UPDATE_IMAGE=""
BACKUP_VOLUME=""
RESTORE_VOLUME=""
validate_integer POC_CONTAINER_BOOT_COUNT "$BOOT_COUNT" 2 10
validate_integer POC_CONTAINER_MEMORY_MB "$MEMORY_MB" 256 16384
validate_integer POC_CONTAINER_CPUS "$CPUS" 1 16
validate_integer POC_CONTAINER_BOOT_TIMEOUT "$BOOT_TIMEOUT" 1 86400
validate_integer POC_CONTAINER_STOP_TIMEOUT "$STOP_TIMEOUT" 330 86430
case "$BACKUP_RESTORE/$METADATA" in
  0/0|0/1|1/0|1/1) ;;
  *) die "POC_CONTAINER_BACKUP_RESTORE and POC_CONTAINER_METADATA must be 0 or 1" ;;
esac
BOOT_COUNT="$((10#$BOOT_COUNT))"
BOOT_TIMEOUT="$((10#$BOOT_TIMEOUT))"
STOP_TIMEOUT="$((10#$STOP_TIMEOUT))"
MEMORY_MB="$((10#$MEMORY_MB))"
CPUS="$((10#$CPUS))"
if [ "$BACKUP_RESTORE" = 1 ]; then
  BACKUP_VOLUME="$VOLUME-backup"
  RESTORE_VOLUME="$VOLUME-restored"
fi

command -v docker >/dev/null 2>&1 || {
  printf 'ERROR: Docker is required for the container integration smoke\n' >&2
  exit 69
}
docker info >/dev/null 2>&1 || {
  printf 'ERROR: Docker daemon is not available\n' >&2
  exit 69
}
if ! IMAGE="$(docker image inspect --format '{{.Id}}' "$IMAGE_TAG" 2>/dev/null)"; then
  printf 'ERROR: container image is missing: %s\n' "$IMAGE_TAG" >&2
  exit 66
fi

if [ -n "$UPDATE_TAG" ]; then
  UPDATE_IMAGE="$(docker image inspect --format '{{.Id}}' "$UPDATE_TAG")"
  [ "$UPDATE_IMAGE" != "$IMAGE" ] || die "update image must have a different immutable image ID"
fi
for volume in "$VOLUME" "$BACKUP_VOLUME" "$RESTORE_VOLUME"; do
  [ -n "$volume" ] || continue
  if docker volume inspect "$volume" >/dev/null 2>&1; then
    die "test volume already exists: $volume; select a new POC_CONTAINER_VOLUME"
  fi
done
for boot in $(seq 1 "$((BOOT_COUNT + BACKUP_RESTORE))"); do
  if docker container inspect "$CONTAINER_PREFIX-$boot" >/dev/null 2>&1; then
    die "test container already exists: $CONTAINER_PREFIX-$boot; select a new POC_CONTAINER_NAME"
  fi
done

archive="$CACHE_DIR/$FREEBSD_IMAGE_FILENAME"
base_image="${archive%.xz}"
if [ ! -s "$archive" ] || [ ! -s "$base_image" ]; then
  printf 'ERROR: verified FreeBSD archive and base image must exist in %s\n' \
    "$CACHE_DIR" >&2
  exit 66
fi

[ ! -e "$ARTIFACT_DIR" ] || die "artifact directory exists; select a new POC_CONTAINER_ARTIFACT_DIR"
mkdir -p "$ARTIFACT_DIR"
started_at="$(date -u '+%Y-%m-%dT%H:%M:%SZ')"
started_epoch="$(date +%s)"
active_container=""

cleanup() {
  exit_code="$?"
  trap - EXIT
  set +e
  if [ -n "$active_container" ]; then
    docker cp "$active_container:/data/vm/console.log" \
      "$ARTIFACT_DIR/failed-console.log" 2>/dev/null
    docker logs "$active_container" \
      > "$ARTIFACT_DIR/docker-logs.txt" 2>&1
    docker rm --force "$active_container" >/dev/null 2>&1
  fi
  if [ "$exit_code" -ne 0 ] ||
    [ "${POC_KEEP_CONTAINER_VOLUME:-0}" = "1" ]; then
    printf '%s\n' "$VOLUME" "$BACKUP_VOLUME" "$RESTORE_VOLUME" \
      > "$ARTIFACT_DIR/preserved-volume.txt"
  else
    for volume in "$VOLUME" "$BACKUP_VOLUME" "$RESTORE_VOLUME"; do
      [ -n "$volume" ] || continue
      docker volume rm "$volume" >/dev/null 2>&1
    done
  fi
  if [ "$exit_code" -ne 0 ]; then
    python3 - \
      "$ARTIFACT_DIR/result.json" \
      "$exit_code" \
      "$started_at" <<'PY'
import datetime
import json
import pathlib
import sys

pathlib.Path(sys.argv[1]).write_text(
    json.dumps(
        {
            "status": "fail",
            "exit_code": int(sys.argv[2]),
            "started_at": sys.argv[3],
            "finished_at": datetime.datetime.now(datetime.timezone.utc)
            .replace(microsecond=0)
            .isoformat()
            .replace("+00:00", "Z"),
            "reason": "container integration smoke stopped before completion",
        },
        indent=2,
        sort_keys=True,
    )
    + "\n",
    encoding="utf-8",
)
PY
  fi
  exit "$exit_code"
}
trap cleanup EXIT

missing_kvm_log="$ARTIFACT_DIR/missing-kvm.log"
set +e
docker run --rm \
  -e POC_REQUIRE_KVM=1 \
  -e POC_VM_ACCEL=auto \
  "$IMAGE" \
  > "$missing_kvm_log" 2>&1
missing_kvm_code=$?
set -e
if [ "$missing_kvm_code" -ne 78 ] ||
  ! grep -Fq '/dev/kvm is required but missing' "$missing_kvm_log"; then
  printf 'ERROR: missing-KVM failure code/log was incorrect: %s\n' \
    "$missing_kvm_code" >&2
  exit 1
fi

tcg_bypass_log="$ARTIFACT_DIR/required-kvm-tcg-bypass.log"
set +e
docker run --rm \
  -e POC_REQUIRE_KVM=1 \
  -e POC_VM_ACCEL=tcg,thread=multi \
  "$IMAGE" \
  > "$tcg_bypass_log" 2>&1
tcg_bypass_code=$?
set -e
if [ "$tcg_bypass_code" -ne 78 ] ||
  ! grep -Fq 'TCG is not permitted when POC_REQUIRE_KVM=1' \
    "$tcg_bypass_log"; then
  printf 'ERROR: required-KVM TCG bypass was not rejected with exit 78: %s\n' \
    "$tcg_bypass_code" >&2
  exit 1
fi

docker volume create "$VOLUME" > "$ARTIFACT_DIR/volume.txt"

wait_ready() {
  container="$1"
  output="$2"
  wait_log="$3"
  started="$4"
  deadline=$((started + BOOT_TIMEOUT))
  : > "$wait_log"

  while [ "$(date +%s)" -lt "$deadline" ]; do
    running="$(docker inspect -f '{{.State.Running}}' "$container" 2>/dev/null || true)"
    if [ "$running" != "true" ]; then
      printf 'container stopped before guest readiness\n' >> "$wait_log"
      return 1
    fi
    if docker exec "$container" \
      /opt/freebsd-balena-poc/scripts/health-check.sh \
      > "$output" 2>>"$wait_log"; then
      return 0
    fi
    docker stats --no-stream --format '{{json .}}' "$container" \
      >> "$ARTIFACT_DIR/resource-samples.jsonl" 2>>"$wait_log" || true
    sleep 2
  done

  printf 'guest readiness timed out after %ss\n' "$BOOT_TIMEOUT" >> "$wait_log"
  return 1
}

run_once() {
  boot_number="$1"
  container="$CONTAINER_PREFIX-$boot_number"
  boot_started="$(date +%s)"
  current_image="$IMAGE"
  state_mount="$VOLUME:/data/vm"
  if [ "$boot_number" -ge 2 ] && [ -n "$UPDATE_IMAGE" ]; then
    current_image="$UPDATE_IMAGE"
  fi
  if [ "$boot_number" -gt "$BOOT_COUNT" ]; then
    state_mount="$RESTORE_VOLUME:/data"
  fi

  docker run --detach \
    --name "$container" \
    --read-only \
    --tmpfs /tmp:rw,noexec,nosuid,nodev,size=64m \
    -e POC_REQUIRE_KVM=0 \
    -e POC_VM_ACCEL=tcg,thread=multi \
    -e POC_VM_MEMORY_MB="$MEMORY_MB" \
    -e POC_VM_CPUS="$CPUS" \
    -e POC_GUEST_METADATA="$METADATA" \
    -e BALENA_APP_NAME=freebsd-poc-integration \
    -e BALENA_RELEASE_HASH="integration-boot-$boot_number" \
    --cap-drop ALL \
    --security-opt no-new-privileges:true \
    -v "$CACHE_DIR:/data/cache:rw" \
    -v "$state_mount" \
    "$current_image" \
    > "$ARTIFACT_DIR/container-id-boot$boot_number.txt"
  active_container="$container"

  wait_ready \
    "$container" \
    "$ARTIFACT_DIR/health-boot$boot_number.json" \
    "$ARTIFACT_DIR/wait-health-boot$boot_number.log" \
    "$boot_started"
  boot_finished="$(date +%s)"
  printf '%s\n' "$((boot_finished - boot_started))" \
    > "$ARTIFACT_DIR/boot-duration-$boot_number.txt"

  docker inspect "$container" > "$ARTIFACT_DIR/inspect-boot$boot_number.json"
  docker stop --time "$STOP_TIMEOUT" "$container" >/dev/null
  docker cp "$container:/data/vm/console.log" \
    "$ARTIFACT_DIR/console-boot$boot_number.log"
  docker cp "$container:/data/vm/qemu.stderr.log" \
    "$ARTIFACT_DIR/qemu-boot$boot_number.stderr.log"
  docker cp "$container:/data/vm/qemu-command.txt" \
    "$ARTIFACT_DIR/qemu-command-boot$boot_number.txt"
  docker cp "$container:/data/vm/last-shutdown.json" \
    "$ARTIFACT_DIR/shutdown-boot$boot_number.json"
  if [ "$METADATA" = 1 ]; then
    docker cp "$container:/data/vm/guest-metadata.json" \
      "$ARTIFACT_DIR/metadata-boot$boot_number.json"
  fi
  docker logs "$container" > "$ARTIFACT_DIR/docker-logs-boot$boot_number.txt" 2>&1
  docker inspect "$container" > "$ARTIFACT_DIR/inspect-stopped-boot$boot_number.json"
  docker rm "$container" >/dev/null
  active_container=""
}

: > "$ARTIFACT_DIR/resource-samples.jsonl"
for boot in $(seq 1 "$BOOT_COUNT"); do
  run_once "$boot"
done

if [ "$BACKUP_RESTORE" = 1 ]; then
  docker volume create "$BACKUP_VOLUME" >/dev/null
  docker volume create "$RESTORE_VOLUME" >/dev/null
  backup_image="${UPDATE_IMAGE:-$IMAGE}"
  docker run --rm --network none --read-only \
    --tmpfs /tmp:rw,noexec,nosuid,nodev,size=64m \
    --cap-drop ALL --security-opt no-new-privileges:true \
    -v "$CACHE_DIR:/data/cache:ro" -v "$VOLUME:/data/vm:rw" \
    -v "$BACKUP_VOLUME:/backup" -e POC_BACKUP_DIR=/backup/snapshot \
    --entrypoint /bin/bash "$backup_image" \
    /opt/freebsd-balena-poc/scripts/state.sh backup > "$ARTIFACT_DIR/backup.json"
  docker run --rm --network none --read-only \
    --tmpfs /tmp:rw,noexec,nosuid,nodev,size=64m \
    --cap-drop ALL --security-opt no-new-privileges:true \
    -v "$CACHE_DIR:/data/cache:ro" -v "$RESTORE_VOLUME:/restore" \
    -v "$BACKUP_VOLUME:/backup:ro" \
    -e POC_BACKUP_DIR=/backup/snapshot -e POC_RUN_DIR=/restore/vm \
    --entrypoint /bin/bash "$backup_image" \
    /opt/freebsd-balena-poc/scripts/state.sh restore > "$ARTIFACT_DIR/restore.json"
  run_once "$((BOOT_COUNT + 1))"
fi

python3 - \
  "$ARTIFACT_DIR" \
  "$IMAGE" \
  "$started_at" \
  "$started_epoch" \
  "$VOLUME" \
  "$missing_kvm_code" \
  "$tcg_bypass_code" \
  "$IMAGE_TAG" "$BOOT_COUNT" "$UPDATE_IMAGE" "$BACKUP_RESTORE" "$METADATA" \
  "$MEMORY_MB" "$CPUS" <<'PY'
import datetime
import json
import hashlib
import pathlib
import shlex
import subprocess
import sys

artifact_dir = pathlib.Path(sys.argv[1])
image = sys.argv[2]
started_at = sys.argv[3]
started_epoch = int(sys.argv[4])
volume_name = sys.argv[5]
missing_kvm_code = int(sys.argv[6])
tcg_bypass_code = int(sys.argv[7])
image_tag = sys.argv[8]
boot_count, update_image, backup_restore, metadata, memory_mb, cpus = sys.argv[9:]
total_boots = int(boot_count) + int(backup_restore)
health1 = json.loads((artifact_dir / "health-boot1.json").read_text())
health2 = json.loads((artifact_dir / "health-boot2.json").read_text())
if health1.get("guest_os") != "FreeBSD" or health2.get("guest_os") != "FreeBSD":
    raise SystemExit("container guest health did not identify FreeBSD")
if health2.get("boot_count", 0) <= health1.get("boot_count", 0):
    raise SystemExit("container persistent boot count did not advance")
if health1.get("network_egress") != "pass" or health2.get("network_egress") != "pass":
    raise SystemExit("container guest network egress failed")

container_image_ids = []
observations = []
previous_health = None
for number in range(1, total_boots + 1):
    boot = f"boot{number}"
    health = json.loads((artifact_dir / f"health-{boot}.json").read_text())
    if health.get("guest_os") != "FreeBSD" or health.get("architecture") != "amd64":
        raise SystemExit(f"{boot} guest identity invalid")
    if previous_health and health.get("boot_count") != previous_health["boot_count"] + 1:
        raise SystemExit(f"{boot} did not preserve the exact boot counter")
    previous_health = health
    shutdown = json.loads((artifact_dir / f"shutdown-{boot}.json").read_text())
    if not shutdown["graceful"] or not shutdown["requested"] or shutdown["exit_code"] != 0:
        raise SystemExit(f"{boot} shutdown was not clean")
    if metadata == "1":
        snapshot = (artifact_dir / f"metadata-{boot}.json").read_bytes()
        if health.get("metadata_sha256") != hashlib.sha256(snapshot).hexdigest():
            raise SystemExit(f"{boot} metadata snapshot mismatch")
        if snapshot != (artifact_dir / "metadata-boot1.json").read_bytes():
            raise SystemExit(f"{boot} provisioning metadata unexpectedly changed")
    inspect = json.loads((artifact_dir / f"inspect-stopped-{boot}.json").read_text())[0]
    if inspect["State"]["ExitCode"] != 0:
        raise SystemExit(f"container {boot} stopped with {inspect['State']}")
    if not inspect["HostConfig"]["ReadonlyRootfs"]:
        raise SystemExit(f"container {boot} did not use a read-only root")
    container_image_ids.append(inspect["Image"])
    observations.append({"boot": number, "health": health, "shutdown": shutdown,
                         "image": inspect["Image"]})
    command = shlex.split((artifact_dir / f"qemu-command-{boot}.txt").read_text())
    if command[command.index("-qmp") + 1] != "unix:qmp.sock,server=on,wait=off":
        raise SystemExit(f"container {boot} did not use private Unix QMP")
if container_image_ids != [image] + [update_image or image] * (total_boots - 1):
    raise SystemExit("container boots did not use the expected immutable images")

image_inspect = json.loads(
    subprocess.check_output(["docker", "image", "inspect", image], text=True)
)[0]
result = {
    "status": "pass",
    "started_at": started_at,
    "finished_at": datetime.datetime.now(datetime.timezone.utc)
    .replace(microsecond=0)
    .isoformat()
    .replace("+00:00", "Z"),
    "total_seconds": int(__import__("time").time()) - started_epoch,
    "image": {
        "tag": image_tag,
        "id": image_inspect["Id"],
        "architecture": image_inspect["Architecture"],
        "size_bytes": image_inspect["Size"],
    },
    "configuration": {
        "acceleration": "tcg,thread=multi",
        "memory_mb": int(memory_mb),
        "cpus": int(cpus),
        "kvm_mapping": False,
        "network": "QEMU user-mode",
        "persistent_volume": volume_name,
        "read_only_root": True,
        "qmp_transport": "unix",
    },
    "total_boots": total_boots,
    "observations": observations,
    "container_image_replacement": "pass" if update_image else "not-requested",
    "offline_backup_restore": "pass" if backup_restore == "1" else "not-requested",
    "metadata": "snapshot-matched" if metadata == "1" else "not-requested",
    "boot_one": health1,
    "boot_two": health2,
    "boot_one_duration_seconds": int(
        (artifact_dir / "boot-duration-1.txt").read_text()
    ),
    "boot_two_duration_seconds": int(
        (artifact_dir / "boot-duration-2.txt").read_text()
    ),
    "missing_kvm_failure": {
        "status": "pass",
        "exit_code": missing_kvm_code,
        "log": "missing-kvm.log",
    },
    "required_kvm_tcg_bypass": {
        "status": "pass",
        "exit_code": tcg_bypass_code,
        "log": "required-kvm-tcg-bypass.log",
    },
}
(artifact_dir / "result.json").write_text(
    json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8"
)
print(json.dumps(result, sort_keys=True))
PY
