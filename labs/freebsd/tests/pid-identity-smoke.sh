#!/usr/bin/env bash
set -eu

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck disable=SC1091
source "$ROOT/scripts/lib/common.sh"
TMP="$(mktemp -d "${TMPDIR:-/tmp}/freebsd-poc-pid-identity.XXXXXX")"
SLEEPER_PID=""
QEMU_PID=""
LAUNCHER_PID=""
QEMU_BIN="${QEMU_BIN:-qemu-system-x86_64}"

cleanup() {
  if [ -n "$SLEEPER_PID" ] && kill -0 "$SLEEPER_PID" 2>/dev/null; then
    kill "$SLEEPER_PID" 2>/dev/null || true
    wait "$SLEEPER_PID" 2>/dev/null || true
  fi
  if [ -n "$QEMU_PID" ] && kill -0 "$QEMU_PID" 2>/dev/null; then
    kill "$QEMU_PID" 2>/dev/null || true
    wait "$QEMU_PID" 2>/dev/null || true
  fi
  if [ -n "$LAUNCHER_PID" ] && kill -0 "$LAUNCHER_PID" 2>/dev/null; then
    kill "$LAUNCHER_PID" 2>/dev/null || true
    wait "$LAUNCHER_PID" 2>/dev/null || true
  fi
  rm -f \
    "$TMP/qemu.pid" \
    "$TMP/launcher.pid" \
    "$TMP/disk.qcow2" \
    "$TMP/disk-info.json" \
    "$TMP/cidata.iso" \
    "$TMP/cleanup.log" \
    "$TMP/running-guard.log" \
    "$TMP/shutdown.log" \
    "$TMP/expected/launch-vm.sh"
  rmdir "$TMP/expected" 2>/dev/null || true
  rmdir "$TMP/cidata-source" 2>/dev/null || true
  rmdir "$TMP" 2>/dev/null || true
}
trap cleanup EXIT

require_command "$QEMU_BIN"
"$QEMU_BIN" \
  -machine none \
  -nodefaults \
  -display none \
  -S \
  >/dev/null 2>&1 &
QEMU_PID=$!
sleep 1
pid_matches_qemu "$QEMU_PID" "$QEMU_BIN" ||
  {
    printf 'ERROR: live QEMU process identity was not recognized\n' >&2
    exit 1
  }
printf '%s\n' "$QEMU_PID" > "$TMP/qemu.pid"
printf 'preserve-live-disk' > "$TMP/disk.qcow2"
for helper in prepare-image.sh cleanup.sh; do
  if POC_RUN_DIR="$TMP" POC_CACHE_DIR="$TMP/unused-cache" \
    "$ROOT/scripts/$helper" > "$TMP/running-guard.log" 2>&1; then
    printf 'ERROR: %s accepted a live QEMU disk\n' "$helper" >&2
    exit 1
  fi
  grep -Fq 'refusing disk changes while QEMU PID' "$TMP/running-guard.log"
  [ "$(cat "$TMP/disk.qcow2")" = preserve-live-disk ]
  [ ! -e "$TMP/unused-cache" ]
  kill -0 "$QEMU_PID"
done
rm -f "$TMP/qemu.pid" "$TMP/disk.qcow2"
kill "$QEMU_PID"
wait "$QEMU_PID" 2>/dev/null || true
QEMU_PID=""

mkdir -p "$TMP/expected"
cat > "$TMP/expected/launch-vm.sh" <<'EOF'
#!/usr/bin/env bash
trap 'exit 0' TERM INT HUP
while :; do sleep 1; done
EOF
chmod +x "$TMP/expected/launch-vm.sh"
"$TMP/expected/launch-vm.sh" &
LAUNCHER_PID=$!
sleep 1
pid_matches_launch_script "$LAUNCHER_PID" "$TMP/expected/launch-vm.sh" ||
  {
    printf 'ERROR: live launch-vm.sh process identity was not recognized\n' >&2
    exit 1
  }
kill "$LAUNCHER_PID"
wait "$LAUNCHER_PID" 2>/dev/null || true
LAUNCHER_PID=""

sleep 30 &
SLEEPER_PID=$!
printf '%s\n' "$SLEEPER_PID" > "$TMP/qemu.pid"

POC_RUN_DIR="$TMP" \
  QEMU_BIN=qemu-system-x86_64 \
  "$ROOT/scripts/cleanup.sh" \
  >"$TMP/cleanup.log"

[ ! -e "$TMP/qemu.pid" ]
kill -0 "$SLEEPER_PID"

printf '%s\n' "$SLEEPER_PID" > "$TMP/launcher.pid"
set +e
POC_RUN_DIR="$TMP" \
  "$ROOT/scripts/shutdown-vm.sh" \
  >"$TMP/shutdown.log" 2>&1
code=$?
set -e

if [ "$code" -eq 0 ]; then
  printf 'ERROR: reused PID was accepted as launch-vm.sh\n' >&2
  exit 1
fi
grep -Fq "was reused by another command" "$TMP/shutdown.log"
kill -0 "$SLEEPER_PID"

printf '%s\n' \
  '{"test":"pid-identity-smoke","status":"pass","qemu_reuse":"safe","launcher_reuse":"safe"}'
