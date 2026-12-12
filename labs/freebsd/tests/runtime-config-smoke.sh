#!/usr/bin/env bash
set -eu

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

python3 - "$ROOT" <<'PY'
import os
import pathlib
import subprocess
import sys

root = pathlib.Path(sys.argv[1])
environment = {key: value for key, value in os.environ.items() if not key.startswith("POC_")}
script = 'source "$1/scripts/lib/runtime.sh"; validate_runtime'

def validate(overrides, valid):
    result = subprocess.run(
        ["bash", "-eu", "-c", script, "runtime-test", str(root)],
        env={**environment, **overrides},
        capture_output=True,
        text=True,
    )
    if (result.returncode == 0) != valid:
        raise SystemExit(f"unexpected validation for {overrides}: {result.stderr}")
    if not valid and ("ERROR:" not in result.stderr or result.returncode != 64):
        raise SystemExit(f"invalid configuration must fail explicitly: {result}")

for overrides in (
    {},
    {"POC_VM_MEMORY_MB": "0256", "POC_VM_CPUS": "01"},
    {"POC_VM_FORWARD_PORTS": "19090:9090,19091:80"},
    {"POC_VM_FORWARD_PORTS": "19090:9090", "POC_VM_FORWARD_BIND": "0.0.0.0"},
    {"POC_GUEST_METADATA": "1"},
):
    validate(overrides, True)

for overrides in (
    {"POC_VM_MEMORY_MB": "255"},
    {"POC_VM_CPUS": "17"},
    {"POC_VM_BOOT_TIMEOUT": "0"},
    {"POC_VM_BOOT_TIMEOUT": "999999999999999999999999999"},
    {"POC_VM_SHUTDOWN_TIMEOUT": "1+2"},
    {"POC_VM_HEALTH_PORT": "1023"},
    {"POC_VM_QMP_PORT": "18081"},
    {"POC_GUEST_ARCH": "arm64"},
    {"POC_VM_NETWORK_MODE": "tap"},
    {"POC_VM_CPU_MODEL": "arbitrary,option=1"},
    {"POC_GUEST_METADATA": "yes"},
    {"POC_VM_FORWARD_BIND": "example.com"},
    *({"POC_VM_FORWARD_PORTS": value} for value in (
        "22:22", "19090:0", "19090:65536", "18080:80", "018080:80",
        "19090:80,19090:81", "19090:80,019090:81",
        "19090:80,", ",19090:80", "19090:80,,19091:81",
        "19090", "19090:80:81", "19090:80,hostfwd=tcp::22-:22",
        "19090:80\n19091:81",
    )),
):
    validate(overrides, False)

# Invalid configuration must fail before creating state or downloading images.
result = subprocess.run(
    [str(root / "container/entrypoint.sh")],
    env={**environment, "POC_VM_CPUS": "0"},
    capture_output=True,
    text=True,
)
if result.returncode != 64 or "POC_VM_CPUS" not in result.stderr:
    raise SystemExit(f"entrypoint did not reject invalid configuration early: {result}")
print('{"test":"runtime-config-smoke","status":"pass"}')
PY
