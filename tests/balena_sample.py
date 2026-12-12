#!/usr/bin/env python3
"""Publish a draft and optionally test one explicitly selected balena device."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import time

from local_acceptance import marker


TARGETS = {
    "blackoutsecure/freebsd-x64-poc": ("amd64", "generic-amd64"),
    "blackoutsecure/freebsd-arm64-poc": ("arm64", "raspberrypi3-64"),
}


class BalenaCommandError(RuntimeError):
    def __init__(self, command, returncode, detail):
        super().__init__(f"balena {command} failed ({returncode}): {detail}")
        self.detail = detail


def balena(*arguments, timeout=90, capture=True, check=True):
    result = subprocess.run(["balena", *arguments], text=True, capture_output=capture,
                            timeout=timeout)
    if check and result.returncode:
        detail = (result.stderr or "").strip() if capture else ""
        raise BalenaCommandError(arguments[0], result.returncode, detail)
    return result


def data(*arguments):
    return json.loads(balena(*arguments, "--json").stdout)


def release_id(device):
    pin = device.get("is_pinned_on__release")
    return pin.get("__id") if pin else None


def preflight(fleet, uuid, allow_undervoltage=False, pi3_low_memory=False):
    architecture, device_type = TARGETS[fleet]
    if pi3_low_memory and fleet != "blackoutsecure/freebsd-arm64-poc":
        raise ValueError("the low-memory profile is limited to the ARM64 Pi 3 POC fleet")
    device = data("device", uuid)
    app = data("fleet", fleet)
    if (device.get("fleet") != fleet or device.get("device_type") != device_type
            or app.get("device_type") != device_type):
        raise ValueError("the explicitly selected device is not in the expected fleet/device type")
    if (not device.get("is_online") or device.get("update_status") != "done"
            or device.get("overall_status") != "operational"):
        raise ValueError("device must be online, operational and have no update in progress")
    if device.get("is_undervolted") or device.get("undervoltage_detected"):
        if not allow_undervoltage:
            raise ValueError("device reports undervoltage; resolve power problems before testing")
        print("WARNING: device reports undervoltage; test results may be unreliable and "
              "device data may be corrupted", file=sys.stderr, flush=True)
    memory_total = device.get("memory_total_mb")
    memory_usage = device.get("memory_usage_mb")
    if memory_total is None or memory_usage is None:
        raise ValueError("device memory telemetry is required before testing")
    minimum_total = 900 if pi3_low_memory else 2048
    minimum_available = 256 if pi3_low_memory else 1536
    if pi3_low_memory:
        print("WARNING: experimental Pi 3 low-memory profile; the available-memory "
              "check does not guarantee sufficient runtime memory", file=sys.stderr, flush=True)
    if int(memory_total) < minimum_total:
        raise ValueError("this sample requires at least "
                         + ("900 MiB" if pi3_low_memory else "2 GiB") + " of device memory")
    if int(memory_total) - int(memory_usage) < minimum_available:
        raise ValueError("this sample requires at least "
                         + ("256 MiB" if pi3_low_memory else "1.5 GiB")
                         + " of available device memory")
    storage_total = device.get("storage_total_mb")
    storage_usage = device.get("storage_usage_mb")
    if storage_total is None or storage_usage is None:
        raise ValueError("device storage telemetry is required before testing")
    if int(storage_total) - int(storage_usage) < 4096:
        raise ValueError("this sample requires at least 4 GiB of free device storage")
    commit = device.get("commit")
    desired = device.get("should_be_running__release") or {}
    if not commit or not desired.get("__id"):
        raise ValueError("the device's current and desired releases must be known")
    desired_release = data("release", str(desired["__id"]))
    if desired_release.get("commit") != commit:
        raise ValueError("device is not yet running its desired release")
    original_pin = release_id(device)
    if original_pin:
        if data("release", str(original_pin)).get("commit") != commit:
            raise ValueError("device is not yet running its pinned release")
    elif app.get("commit") != commit:
        raise ValueError("device is not yet running the fleet-tracked release")
    variables = data("env", "list", "--device", uuid)
    conflicts = sorted(item.get("name", "") for item in variables
                       if item.get("name", "").startswith(("ANYVM_", "SAMPLE_")))
    if conflicts:
        raise ValueError("existing sample/adapter variables may override the test: "
                         + ", ".join(conflicts))
    return {"architecture": architecture, "commit": commit, "pin": original_pin,
            "fleet_commit": app.get("commit")}


def wait_release(uuid, commit, timeout):
    deadline = time.monotonic() + timeout
    last_error = None
    while (remaining := deadline - time.monotonic()) > 0:
        try:
            device = json.loads(balena("device", uuid, "--json", timeout=min(90, remaining)).stdout)
        except BalenaCommandError as error:
            if error.detail.splitlines()[:1] != ["fetch failed"]:
                raise
            last_error = error
        except subprocess.TimeoutExpired as error:
            last_error = error
        else:
            if (device.get("is_online") and device.get("commit") == commit
                    and device.get("update_status") == "done"
                    and device.get("overall_status") == "operational"):
                return device
        remaining = deadline - time.monotonic()
        if remaining > 0:
            time.sleep(min(10, remaining))
    raise TimeoutError(f"device did not reach release {commit} within {timeout}s") from last_error


def wait_marker(uuid, run_id, boot, previous_clean, timeout):
    deadline = time.monotonic() + timeout
    last_error = "no sample output yet"
    while time.monotonic() < deadline:
        try:
            logs = balena("device", "logs", uuid, "--service", "anyvm-sample",
                          "--max-retry", "0", timeout=45, check=False)
            output = logs.stdout or ""
            last_error = (logs.stderr or "no matching hello-world readiness marker").strip()
        except subprocess.TimeoutExpired as error:
            output = error.stdout or b""
            if isinstance(output, bytes):
                output = output.decode("utf-8", errors="replace")
            last_error = "timed out retrieving device logs"
        found = marker(output, run_id, boot)
        if found:
            if found["previous_clean"] != previous_clean:
                raise RuntimeError(f"guest clean-shutdown marker did not match: {found}")
            print("PASS: " + json.dumps(found, sort_keys=True), flush=True)
            return
        time.sleep(15)
    raise TimeoutError(f"guest readiness not observed: {last_error}")


def restore(fleet, uuid, original, trial, timeout):
    device = data("device", uuid)
    current_pin = release_id(device)
    target_changed = False
    if current_pin == trial["id"]:
        if original["pin"]:
            balena("device", "pin", uuid, original["commit"], capture=False)
        elif data("fleet", fleet).get("commit") == original["fleet_commit"]:
            balena("device", "track-fleet", uuid, capture=False)
        else:
            balena("device", "pin", uuid, original["commit"], capture=False)
            target_changed = True
    elif current_pin != original["pin"]:
        raise RuntimeError("device pin changed externally; refusing to overwrite the new selection")
    restored = wait_release(uuid, original["commit"], timeout)
    if target_changed:
        if release_id(restored) is None:
            raise RuntimeError("fleet target changed and the original release was not pinned")
        raise RuntimeError("fleet target changed; original release was restored and pinned "
                           "to preserve the workload, but its previous tracking policy changed")
    if release_id(restored) != original["pin"]:
        raise RuntimeError("original release returned but its previous pin policy was not restored")
    print("PASS: original device release and pin policy restored", flush=True)


def test_device(fleet, uuid, original, trial, run_id, timeout, allow_undervoltage=False,
                pi3_low_memory=False):
    if preflight(fleet, uuid, allow_undervoltage, pi3_low_memory) != original:
        raise RuntimeError("device or fleet state changed during the build; not deploying")
    print(f"RESTORE_PLAN device={uuid} original={original['commit']} "
          f"policy={'pin' if original['pin'] else 'track-fleet'}", flush=True)
    try:
        balena("device", "pin", uuid, trial["commit"], capture=False)
        wait_release(uuid, trial["commit"], timeout)
        wait_marker(uuid, run_id, 1, None, timeout)
        restart_error = None
        try:
            balena("device", "restart", uuid, "--service", "anyvm-sample", capture=False)
        except (RuntimeError, subprocess.TimeoutExpired) as error:
            restart_error = error
            print(f"WARNING: restart command failed; observing without retrying: {error}",
                  file=sys.stderr, flush=True)
        try:
            wait_marker(uuid, run_id, 2, True, min(timeout, 300) if restart_error else timeout)
        except (RuntimeError, TimeoutError) as error:
            if restart_error:
                raise RuntimeError(f"restart command reported {restart_error}; {error}") from error
            raise
    finally:
        restore(fleet, uuid, original, trial, timeout)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fleet", choices=TARGETS, required=True)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--device", help="full UUID; omitted builds a draft only")
    parser.add_argument("--timeout", type=int, default=1800)
    parser.add_argument("--allow-undervoltage", action="store_true",
                        help="accept reported undervoltage for this device test only")
    parser.add_argument("--pi3-low-memory", action="store_true",
                        help="use the explicit experimental Pi 3 low-memory sample")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z0-9]{8,32}", args.run_id):
        parser.error("run ID must contain 8–32 lowercase letters or digits")
    if args.device and not re.fullmatch(r"[0-9a-f]{32}", args.device):
        parser.error("device must be its full 32-character UUID")
    if (args.allow_undervoltage or args.pi3_low_memory) and not args.device:
        parser.error("device-test overrides require --device")
    source = args.source.resolve(strict=True)
    if not (source / "balena.yml").is_file() or not (source / "docker-compose.yml").is_file():
        raise ValueError("sample source is missing its App manifest or Compose file")
    sample = json.loads((source / "sample.json").read_text())
    expected = {"run_id": args.run_id, "architecture": TARGETS[args.fleet][0],
                "acceleration": "kvm", "volume": "anyvm-sample-" + args.run_id}
    if args.pi3_low_memory:
        expected["memory_profile"] = "pi3-low"
    if sample != expected:
        raise ValueError("sample identity, architecture or acceleration does not match the fleet")
    original = (preflight(args.fleet, args.device, args.allow_undervoltage, args.pi3_low_memory)
                if args.device else None)
    note = "anyvm-hello-sample-" + args.run_id
    if any(item.get("note") == note for item in data("release", "list", args.fleet)):
        raise ValueError("a draft with this run ID already exists")
    balena("push", args.fleet, "--source", str(source), "--draft", "--note", note,
           capture=False, timeout=3600)
    releases = [item for item in data("release", "list", args.fleet) if item.get("note") == note]
    if (len(releases) != 1 or releases[0].get("status") != "success"
            or releases[0].get("is_final") is not False):
        raise RuntimeError("expected exactly one successful non-final sample release")
    trial = releases[0]
    print(f"DRAFT_RELEASE fleet={args.fleet} commit={trial['commit']} id={trial['id']}", flush=True)
    if not args.device:
        return
    test_device(args.fleet, args.device, original, trial, args.run_id, args.timeout,
                args.allow_undervoltage, args.pi3_low_memory)


if __name__ == "__main__":
    main()
