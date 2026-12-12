#!/usr/bin/env python3
"""Read-only x86 acceptance capture; exact-device opt-in required for restarts."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import time


def integer(environment, name, default, low, high):
    value = environment.get(name, str(default))
    if not value.isascii() or not value.isdecimal() or not low <= int(value) <= high:
        raise ValueError(f"{name} must be in {low}..{high}")
    return int(value)


def settings(environment):
    device = environment.get("POC_DEVICE_UUID", "")
    service = environment.get("POC_DEVICE_SERVICE", "freebsd")
    if not re.fullmatch(r"[a-f0-9]{32}", device):
        raise ValueError("POC_DEVICE_UUID must be one exact full device UUID")
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,62}", service):
        raise ValueError("invalid POC_DEVICE_SERVICE")
    return {
        "device": device,
        "service": service,
        "count": integer(environment, "POC_DEVICE_BOOT_COUNT", 3, 2, 20),
        "timeout": integer(environment, "POC_DEVICE_READY_TIMEOUT", 1200, 1, 86400),
        "interval": integer(environment, "POC_DEVICE_POLL_INTERVAL", 5, 1, 60),
    }


def allow_restart(cfg, environment):
    if (environment.get("POC_DEVICE_ALLOW_RESTART") != "1"
            or environment.get("POC_DEVICE_DISPOSABLE_UUID") != cfg["device"]):
        raise ValueError("restart requires explicit opt-in and matching disposable device UUID")


def diagnostic(error):
    message = str(error)
    selector = os.environ.get("POC_DEVICE_UUID", "")
    return message.replace(selector, "<device>") if selector else message


REMOTE_PYTHON = r"""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys

root = Path("/opt/freebsd-balena-poc")
run = Path(os.environ.get("POC_RUN_DIR", "/data/vm"))
health = json.loads(subprocess.check_output([str(root / "scripts/health-check.sh")], text=True))
command = shlex.split((run / "qemu-command.txt").read_text())
metadata = run / "guest-metadata.json"
shutdown = run / "last-shutdown.json"
print("POC_RECORD " + json.dumps({
    "observed_at": datetime.now(timezone.utc).isoformat(),
    "host_architecture": sys.argv[2],
    "container": json.loads(sys.argv[1]),
    "health": health,
    "accel": command[command.index("-accel") + 1],
    "qmp": command[command.index("-qmp") + 1],
    "metadata_snapshot_sha256": hashlib.sha256(metadata.read_bytes()).hexdigest() if metadata.exists() else None,
    "last_shutdown": json.loads(shutdown.read_text()) if shutdown.exists() else None,
    "shutdown_timeout": int(os.environ.get("POC_VM_SHUTDOWN_TIMEOUT", "300")),
}, sort_keys=True))
"""


def capture(cfg, timeout=60):
    template = (
        '{"image":{{json .Image}},"started_at":{{json .State.StartedAt}},'
        '"stop_timeout":{{json .Config.StopTimeout}},'
        '"privileged":{{json .HostConfig.Privileged}},'
        '"read_only":{{json .HostConfig.ReadonlyRootfs}},'
        '"network_mode":{{json .HostConfig.NetworkMode}},'
        '"cap_drop":{{json .HostConfig.CapDrop}},'
        '"devices":{{json .HostConfig.Devices}},'
        '"ports":{{json .HostConfig.PortBindings}}}'
    )
    script = (
        "set -eu\n"
        f"cid=$(balena-engine ps --filter label=io.balena.service-name={cfg['service']} --format '{{{{.ID}}}}')\n"
        'test "$(printf \'%s\\n\' "$cid" | wc -l)" -eq 1 && test -n "$cid" || exit 1\n'
        f"contract=$(balena-engine inspect \"$cid\" --format {shlex.quote(template)})\n"
        f"balena-engine exec \"$cid\" python3 -c {shlex.quote(REMOTE_PYTHON)} \"$contract\" \"$(uname -m)\"\n"
        "exit\n"
    )
    result = subprocess.run(
        ["balena", "device", "ssh", cfg["device"]], input=script, text=True,
        capture_output=True, check=True, timeout=timeout,
    )
    records = [line.removeprefix("POC_RECORD ") for line in result.stdout.splitlines()
               if line.startswith("POC_RECORD ")]
    if len(records) != 1:
        raise ValueError("device did not return exactly one sanitized acceptance record")
    return json.loads(records[0])


def validate(record):
    container, health = record["container"], record["health"]
    if (record["host_architecture"] != "x86_64"
            or record["accel"] != "kvm"
            or not record["qmp"].startswith("unix:")):
        raise ValueError("device does not match the native x86 KVM/private-QMP profile")
    if (container["privileged"] or not container["read_only"]
            or container["network_mode"] == "host"
            or "ALL" not in (container["cap_drop"] or [])
            or container["ports"]):
        raise ValueError("container isolation/publication differs from the accepted PoC profile")
    devices = container["devices"] or []
    if (len(devices) != 1 or devices[0]["PathOnHost"] != "/dev/kvm"
            or devices[0]["PathInContainer"] != "/dev/kvm"):
        raise ValueError("expected only the explicit /dev/kvm device")
    if (not isinstance(container["stop_timeout"], int)
            or container["stop_timeout"] < record["shutdown_timeout"] + 30):
        raise ValueError("container stop grace is shorter than the default shutdown contract")
    if (health.get("status") != "ready" or health.get("guest_os") != "FreeBSD"
            or health.get("architecture") != "amd64"
            or type(health.get("boot_count")) is not int or health["boot_count"] < 1):
        raise ValueError("guest readiness/identity/boot count is invalid")
    expected = record["metadata_snapshot_sha256"]
    if expected is not None:
        if health.get("metadata_present") is not True or health.get("metadata_sha256") != expected:
            raise ValueError("guest metadata does not match its provisioning snapshot")
        return "snapshot-matched"
    if health.get("metadata_present") is False:
        return "not-provisioned"
    return "unverified"


def check_transition(previous, current, update=False):
    validate(current)
    if current["container"]["started_at"] == previous["container"]["started_at"]:
        raise ValueError("container has not restarted")
    changed = current["container"]["image"] != previous["container"]["image"]
    if changed != update:
        raise ValueError("expected a changed image for update, unchanged image for restart")
    if current["health"]["boot_count"] != previous["health"]["boot_count"] + 1:
        raise ValueError("persistent guest boot count must advance exactly once")
    if (previous["health"].get("metadata_sha256") != current["health"].get("metadata_sha256")
            or previous["health"].get("metadata_present") != current["health"].get("metadata_present")):
        raise ValueError("provisioned metadata unexpectedly changed across lifecycle operation")
    shutdown = current["last_shutdown"]
    if (not shutdown or not shutdown.get("graceful") or not shutdown.get("requested")
            or shutdown.get("exit_code") != 0
            or datetime.fromisoformat(shutdown["at"]) <= datetime.fromisoformat(previous["observed_at"])):
        raise ValueError("missing fresh successful graceful-shutdown evidence")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("inspect", "restarts", "verify-update"))
    parser.add_argument("--previous", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = None
    try:
        cfg = settings(os.environ)
        if args.output and (args.output.exists() or args.output.is_symlink()):
            raise ValueError("output exists; preserve evidence and select a new file")
        if args.output and not args.output.parent.is_dir():
            raise ValueError("output parent directory must already exist")
        if args.previous:
            prior_report = json.loads(args.previous.read_text())
            if (prior_report["device_sha256"] != hashlib.sha256(cfg["device"].encode()).hexdigest()
                    or prior_report["service"] != cfg["service"]):
                raise ValueError("previous evidence belongs to another device/service")
        if args.operation == "restarts":
            allow_restart(cfg, os.environ)
        if args.operation == "verify-update" and args.previous is None:
            raise ValueError("verify-update requires --previous; deployment is a separate approved action")
        previous = json.loads(args.previous.read_text())["current"] if args.previous else None
        current = capture(cfg)
        report = {"schema": 1, "status": "fail", "operation": args.operation,
                  "device_sha256": hashlib.sha256(cfg["device"].encode()).hexdigest(),
                  "service": cfg["service"], "current": current,
                  "restart_request_warnings": []}
        metadata = validate(current)
        observations = [current]
        if args.operation == "verify-update":
            check_transition(previous, current, update=True)
        if args.operation == "restarts":
            restart_request_warnings = []
            for restart_index in range(cfg["count"]):
                previous = current
                request_error = None
                try:
                    subprocess.run(
                        ["balena", "device", "restart", cfg["device"],
                         "--service", cfg["service"]],
                        check=True, stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL, timeout=cfg["timeout"],
                    )
                except subprocess.CalledProcessError as error:
                    request_error = f"balena restart returned exit status {error.returncode}"
                except subprocess.TimeoutExpired:
                    request_error = "balena restart request timed out"
                if request_error:
                    warning = {"restart": restart_index + 1, "message": request_error}
                    restart_request_warnings.append(warning)
                    print(
                        f"WARNING: {request_error}; observing the device without retry",
                        file=sys.stderr,
                    )
                deadline = time.monotonic() + cfg["timeout"]
                last_error = "no post-restart observation"
                while time.monotonic() < deadline:
                    try:
                        candidate = capture(cfg, timeout=min(60, max(0.1, deadline - time.monotonic())))
                        check_transition(previous, candidate)
                    except (ValueError, KeyError, subprocess.SubprocessError) as error:
                        last_error = diagnostic(error)
                    else:
                        current = candidate
                        break
                    time.sleep(min(cfg["interval"], max(0, deadline - time.monotonic())))
                else:
                    raise ValueError(f"restart readiness/transition deadline exceeded: {last_error}")
                observations.append(current)
        report = {"schema": 1, "status": "pass", "operation": args.operation,
                  "device_sha256": hashlib.sha256(cfg["device"].encode()).hexdigest(),
                  "service": cfg["service"], "metadata": metadata,
                  "restart_request_warnings": restart_request_warnings
                  if args.operation == "restarts" else [],
                  "observations": observations, "current": current}
        encoded = json.dumps(report, indent=2, sort_keys=True) + "\n"
        if args.output:
            os.umask(0o077)
            with args.output.open("x") as stream:
                stream.write(encoded)
        print(encoded, end="")
        return 0
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        message = diagnostic(error)
        print(f"ERROR: {message}", file=sys.stderr)
        if report is not None:
            report["status"] = "fail"
            report["error"] = message
            encoded = json.dumps(report, indent=2, sort_keys=True) + "\n"
            print(encoded, end="")
            if args.output and not args.output.exists():
                try:
                    os.umask(0o077)
                    with args.output.open("x") as stream:
                        stream.write(encoded)
                except OSError as write_error:
                    print(f"ERROR: could not preserve failure evidence: {write_error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
