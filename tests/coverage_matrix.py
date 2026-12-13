#!/usr/bin/env python3
"""Plan adapter contracts; configuration coverage is not guest/hardware acceptance."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "container"))
from anyvm_catalog import (
    ARCHITECTURES, EMULATED_GUEST_ARCHITECTURES, EMULATED_RELEASES,
    GUEST_ARCHITECTURES, GUESTS,
)


HOSTS = {
    "x86_64": {
        "runner": "ubuntu-24.04", "balena_arch": "amd64", "image_arch": "amd64",
        "device_types": ["generic-amd64", "genericx86-64-ext", "intel-nuc"],
    },
    "aarch64": {
        "runner": "ubuntu-24.04-arm", "balena_arch": "aarch64", "image_arch": "arm64",
        "device_types": ["generic-aarch64", "raspberrypi4-64", "jetson-tx2"],
    },
}


def matrix(devices):
    known = {device for host in HOSTS.values() for device in host["device_types"]}
    if len(devices) != len(set(devices)) or set(devices) != known:
        raise ValueError("balena manifest device types changed; review the CI host/device mapping")
    if set(HOSTS) != set(ARCHITECTURES):
        raise ValueError("adapter host architectures changed; review the native CI runners")
    return {"include": [dict(host_arch=arch, **values) for arch, values in HOSTS.items()]}


def scenarios(host):
    if host not in HOSTS:
        raise ValueError(f"unsupported contract host: {host}")
    result = []
    for guest in GUESTS:
        if host in GUEST_ARCHITECTURES[guest]:
            result.append((guest, host, "kvm", {}, "1.0"))
        for arch in EMULATED_GUEST_ARCHITECTURES[guest]:
            if host == "x86_64" or arch == host:
                release = EMULATED_RELEASES.get((guest, arch), "1.0")
                result.append((guest, arch, "tcg", {}, release))
    return result


def summary(report):
    host = report["host_arch"]
    expected = {(guest, arch, acceleration)
                for guest, arch, acceleration, _, _ in scenarios(host)}
    passed = {(row["guest"], row["arch"], row["acceleration"])
              for row in report["cases"] if row["status"] == "passed"}
    if not report["complete"] or expected - passed:
        raise ValueError(f"incomplete {host} contract coverage: {sorted(expected - passed)}")
    tcg = {(row["guest"], row["arch"])
           for row in report["cases"] if row["acceleration"] == "tcg" and row["paused"]}
    missing = {(guest, arch) for guest, arch, acceleration in expected
               if acceleration == "tcg"} - tcg
    if missing:
        raise ValueError(f"missing paused-emulator coverage: {sorted(missing)}")
    lines = [
        f"## Adapter contracts: {host}", "",
        "KVM rows use simulated host facts for command validation. TCG rows also",
        "start paused QEMU. No row proves an OS boot or physical-device support.", "",
        "| Guest | Guest architecture | Mode | Result |",
        "| --- | --- | --- | --- |",
    ]
    for guest, arch, acceleration in sorted(expected):
        evidence = "CLI + paused QEMU" if acceleration == "tcg" else "CLI (simulated KVM)"
        lines.append(f"| {guest} | {arch} | {acceleration} | {evidence} |")
    lines.extend(["", "balena device metadata mapped to this host build (not hardware tests): "
                  + ", ".join(HOSTS[host]["device_types"]) + "."])
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--matrix", action="store_true", help="Read balena.yml as JSON on stdin")
    mode.add_argument("--summary", type=Path, help="Validate and summarize a contract JSON report")
    args = parser.parse_args()
    if args.matrix:
        print(json.dumps(matrix(json.load(sys.stdin)["data"]["supportedDeviceTypes"])))
    else:
        print(summary(json.loads(args.summary.read_text())))


if __name__ == "__main__":
    main()
