#!/usr/bin/env python3
"""Verify the pinned public CLI and paused emulators offline, without guest boots."""
import argparse
import atexit
import builtins
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import platform
import runpy
import subprocess
import sys
import tempfile
import threading
import time
from unittest.mock import patch
from vnc_probe import check_frame


ROOT = Path("/opt/balena-anyvm")
spec = importlib.util.spec_from_file_location("adapter", ROOT / "runtime.py")
adapter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(adapter)
original_open, original_listdir = builtins.open, os.listdir
original_exists, original_access = os.path.exists, os.access
host_arch = adapter.canonical_arch(platform.machine())
from coverage_matrix import scenarios, summary

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--report", type=Path)
options = parser.parse_args()
report = {"host_arch": host_arch, "complete": False, "cases": []}


def save_report():
    if options.report:
        options.report.write_text(json.dumps(report, indent=2) + "\n")


atexit.register(save_report)


def dry_run(cfg, disk, data, environment, *, amd_hyperv=False):
    def fixture_open(path, *args, **kwargs):
        if path == "/proc/cpuinfo" and host_arch == "x86_64":
            vendor = "AuthenticAMD" if amd_hyperv else "GenuineIntel"
            return io.StringIO(f"vendor_id : {vendor}\nflags :{' hypervisor' if amd_hyperv else ''}\n")
        if path == "/proc/sys/kernel/osrelease":
            return io.StringIO("6.8.0-fixture\n")
        return original_open(path, *args, **kwargs)

    def fixture_listdir(path):
        if path == "/sys/bus/vmbus/devices":
            return ["fixture-device"] if amd_hyperv else []
        return original_listdir(path)

    output = io.StringIO()
    command = adapter.launch_command(cfg, disk, data)
    with (
        contextlib.redirect_stdout(output), contextlib.redirect_stderr(output),
        patch.dict(os.environ, environment), patch.object(sys, "argv", command[1:]),
        patch("builtins.open", fixture_open), patch("os.listdir", fixture_listdir),
        patch("os.path.exists", lambda path: path == "/dev/kvm" or original_exists(path)),
        patch("os.access", lambda path, mode: path == "/dev/kvm" or original_access(path, mode)),
    ):
        try:
            runpy.run_path(str(ROOT / "upstream.py"), run_name="__main__")
        except SystemExit as error:
            if error.code not in (None, 0):
                raise AssertionError(output.getvalue()) from error
    command = json.loads(output.getvalue().splitlines()[-1])["qemu"]
    assert command[0] == "/usr/bin/" + adapter.QEMU_BINARIES[cfg["arch"]], command
    args = adapter.normalize_qemu(command[1:], environment, data, cfg["arch"])
    return command[0:1] + adapter.prepare_firmware(args, cfg, data)


def paused_smoke(command, data, vnc_path=None):
    process = subprocess.Popen(command + ["-S"], stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    try:
        deadline = time.monotonic() + 10
        error = "no private QMP socket"
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise AssertionError(process.communicate()[0].decode())
            if (data / "qmp.sock").exists():
                try:
                    status = adapter.qmp("query-status", data)
                except (RuntimeError, subprocess.TimeoutExpired) as exc:
                    error = str(exc)
                else:
                    break
            time.sleep(0.05)
        else:
            raise AssertionError(f"{command[0]} did not start: {error}")
        assert status["return"]["status"] == "prelaunch", status
        if vnc_path is not None:
            check_frame(vnc_path)
        adapter.qmp("quit", data)
        assert process.wait(timeout=5) == 0
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
        process.stdout.close()
        (data / "qmp.sock").unlink(missing_ok=True)


with tempfile.TemporaryDirectory(dir="/data") as directory:
    data = Path(directory)
    disk = data / "disk.qcow2"
    subprocess.run(["qemu-img", "create", "-q", "-f", "qcow2", str(disk), "1M"], check=True)
    cases = scenarios(host_arch)
    if host_arch == "x86_64":
        cases.extend(
            ("freebsd", arch, "tcg", {variable: value}, "15.1")
            for _, variable, _, catalog in adapter.CLI_VALUES
            for arch, values in catalog.items() for value in values
        )
        cases.extend(("freebsd", host_arch, "kvm", {}, release) for release in ("10.4", "15.1"))
        cases.extend(("dragonflybsd", host_arch, "kvm", {}, release) for release in ("6.4.0", "6.4.1"))
    else:
        cases.extend((guest, host_arch, "kvm", {}, release)
                         for guest, releases in (("openbsd", ("7.3", "7.4")), ("netbsd", ("9.4", "10.1")))
                         for release in releases)
        cases.append(("freebsd", host_arch, "tcg", {}, "15.1"))
    cases.extend(("freebsd", host_arch, "kvm", {variable: value}, "15.1")
                     for key, variable, _, catalog in adapter.CLI_VALUES if key != "cpu_type"
                     for value in catalog[host_arch])
    cases.append(("freebsd", host_arch, "kvm",
                      {"ANYVM_ENABLE_IPV6": "1", "ANYVM_DEBUG": "1",
                       "ANYVM_FORWARD_PORTS": "tcp:18081:8080,udp:1053:53"}, "15.1"))
    vnc_arches = set()
    for guest, arch, acceleration, overrides, release in cases:
        record = {"guest": guest, "arch": arch, "acceleration": acceleration,
                  "release": release, "overrides": overrides,
                  "status": "started", "paused": False}
        report["cases"].append(record)
        env = dict(overrides, ANYVM_ACCELERATION=acceleration, ANYVM_GUEST_ARCH=arch)
        cfg = adapter.config(dict(env, ANYVM_ENABLE_EXPERIMENTAL="1", ANYVM_OS=guest,
                                  ANYVM_RELEASE=release, ANYVM_MEMORY_MB="256", ANYVM_CPUS="1",
                                  ANYVM_BASE_URL="https://example.org/unused.qcow2",
                                  ANYVM_BASE_SHA512="0" * 128, ANYVM_BASE_SIZE="1"))
        command = dry_run(cfg, disk, data, env)
        assert "-chardev" not in command and "-vnc" not in command
        assert command[command.index("-monitor") + 1] == "none"
        assert command[command.index("-qmp") + 1] == f"unix:{data}/qmp.sock,server=on,wait=off"
        assert command[command.index("-netdev") + 1] == ",".join(
            ["user,id=net0", "ipv6=on" if cfg["enable_ipv6"] else "ipv6=off"] + adapter.forwards(env))
        machine = command[command.index("-machine") + 1]
        cpu = command[command.index("-cpu") + 1]
        if guest in ("openbsd", "netbsd") and host_arch == arch == "aarch64" and release != "1.0":
            assert ("acpi=off" in machine) == (release in ("7.3", "9.4")), machine
        if guest == "freebsd" and arch == "x86_64" and acceleration == "kvm":
            assert cpu.startswith("qemu64") == (release == "10.4"), cpu
        if guest == "dragonflybsd" and release in ("6.4.0", "6.4.1"):
            nic = "e1000" if release == "6.4.0" else "virtio-net-pci"
            assert f"{nic},netdev=net0" in command
        if cfg["cpu_type"]:
            assert cpu == cfg["cpu_type"]
        if cfg["network_card"]:
            assert f"{cfg['network_card']},netdev=net0" in command
        assert not any("virtio-gpu" in value or "virtio-vga" in value for value in command)
        print(f"PASS: {guest}/{arch}/{release} {acceleration} {overrides} public CLI (no guest boot)")
        if acceleration == "tcg":
            paused_smoke(command, data)
            record["paused"] = True
            print(f"PASS: {arch} private-QMP paused emulator (no guest boot)")
            if arch not in vnc_arches:
                vnc_path = data / "vnc.sock"
                previous_umask = os.umask(0o077)
                try:
                    paused_smoke(adapter.add_vnc(command, True, vnc_path), data, vnc_path)
                finally:
                    os.umask(previous_umask)
                    adapter.remove_vnc_socket(vnc_path)
                vnc_arches.add(arch)
                print(f"PASS: {arch} private VNC and RFB handshake (no guest boot)")
        record["status"] = "passed"

    seed = data / "seed.raw"
    seed.write_bytes(b"seed".ljust(512, b"\0"))
    cfg = adapter.config(dict(ANYVM_ENABLE_EXPERIMENTAL="1", ANYVM_OS="freebsd",
                              ANYVM_RELEASE="15.1", ANYVM_GUEST_ARCH=host_arch, ANYVM_ACCELERATION="tcg",
                              ANYVM_BASE_URL="https://example.org/unused.qcow2",
                              ANYVM_BASE_SHA512="0" * 128, ANYVM_BASE_SIZE="1"))
    command = dry_run(dict(cfg, seed=str(seed)), disk, data, {"ANYVM_ACCELERATION": "tcg"})
    assert any(f"file={seed}," in value and "readonly=on" in value for value in command)
    paused_smoke(command, data)
    print("PASS: upstream read-only seed attachment")

    # Exercise the actual subprocess boundary and direct QEMU lifecycle together.
    command = adapter.qemu_command(cfg, disk, {"PATH": os.environ["PATH"],
                                  "HOME": str(data), "ANYVM_ACCELERATION": "tcg"}, data)
    assert "-vnc" not in command
    adapter.DATA = data
    vnc_path = data / "vnc.sock"
    vnc_command = adapter.qemu_command(dict(cfg, vnc=True), disk, {"PATH": os.environ["PATH"],
                                       "HOME": str(data), "ANYVM_ACCELERATION": "tcg"}, data)
    assert vnc_command[-2:] == ["-vnc", f"unix:{vnc_path}"]
    previous_umask = os.umask(0o077)
    try:
        paused_smoke(vnc_command, data, vnc_path)
    finally:
        os.umask(previous_umask)
        adapter.remove_vnc_socket(vnc_path)
    print("PASS: private VNC socket and RFB handshake (no guest boot)")
    stop = threading.Event()
    timer = threading.Timer(0.5, stop.set)
    timer.start()
    try:
        try:
            adapter.supervise(command + ["-S"], dict(os.environ), 1, data, stop)
        except RuntimeError as error:
            assert "shutdown deadline" in str(error), error
        else:
            raise AssertionError("an unbooted paused VM cannot have shut down via guest ACPI")
    finally:
        timer.cancel()
        timer.join()
    assert json.loads((data / "qemu-exit.json").read_text()) == {"returncode": 0}
    print("PASS: direct QEMU forced-stop is reported as failure")

    if host_arch == "x86_64":
        native = dict(cfg, os="libernt", acceleration="kvm")
        try:
            dry_run(native, disk, data, {}, amd_hyperv=True)
        except AssertionError as error:
            assert "--require-accel" in str(error) and "Hyper-V" in str(error), error
        else:
            raise AssertionError("upstream silently fell back from required KVM")
        print("PASS: required acceleration rejects the simulated AMD/Hyper-V host")

report["complete"] = True
save_report()
print(summary(report))
