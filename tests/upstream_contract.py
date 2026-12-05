#!/usr/bin/env python3
"""Probe the pinned launcher's command construction, without booting a guest."""
import contextlib
import builtins
import importlib.util
import io
import os
from pathlib import Path
import platform
import runpy
import subprocess
import sys
import tempfile
from unittest.mock import Mock, patch


ROOT = Path("/opt/balena-anyvm")
spec = importlib.util.spec_from_file_location("adapter", ROOT / "runtime.py")
adapter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(adapter)
original_popen, original_exists, original_access = subprocess.Popen, os.path.exists, os.access
original_open, original_listdir = builtins.open, os.listdir
arch = "aarch64" if platform.machine() in ("aarch64", "arm64") else "x86_64"

with tempfile.TemporaryDirectory(dir="/data") as directory:
    data = Path(directory)
    disk = data / "disk.qcow2"
    subprocess.run(["qemu-img", "create", "-q", "-f", "qcow2", str(disk), "1M"], check=True)
    scenarios = [(guest, "native") for guest in adapter.GUESTS
                 if arch in adapter.GUEST_ARCHITECTURES[guest]]
    if arch == "x86_64":
        scenarios.append(("libernt", "amd-hyperv"))
    for guest, host in scenarios:
        captured = []

        def fake_open(path, *args, **kwargs):
            if str(path) == "/proc/cpuinfo":
                vendor = "AuthenticAMD" if host == "amd-hyperv" else "GenuineIntel"
                return io.StringIO(f"vendor_id : {vendor}\nflags : hypervisor\n")
            return original_open(path, *args, **kwargs)

        def fake_listdir(path):
            if str(path) == "/sys/bus/vmbus/devices" and host == "amd-hyperv":
                return ["synthetic-device"]
            return original_listdir(path)

        def capture(command, *args, **kwargs):
            if (isinstance(command, list) and f"qemu-system-{arch}" in str(command[0])
                    and command[1:] not in (["--version"], ["-version"], ["-accel", "help"])):
                if host == "amd-hyperv":
                    assert "accel=tcg" in command[command.index("-machine") + 1]
                    try:
                        adapter.normalize_qemu(command[1:], {}, data, arch=arch)
                    except ValueError as error:
                        assert "expected native KVM" in str(error)
                    else:
                        raise AssertionError("TCG fallback was not rejected")
                    captured.append("rejected")
                    return Mock(pid=os.getpid(), wait=Mock(return_value=0))
                normalized = adapter.normalize_qemu(command[1:], {}, data, arch=arch)
                assert normalized[normalized.index("-netdev") + 1] == (
                    "user,id=net0,hostfwd=tcp:127.0.0.1:18080-:8080"
                )
                assert "-chardev" not in normalized
                assert normalized[normalized.index("-monitor") + 1] == "none"
                assert normalized[normalized.index("-qmp") + 1] == f"unix:{data}/qmp.sock,server=on,wait=off"
                captured.append(normalized)
                return Mock(pid=os.getpid(), wait=Mock(return_value=0))
            return original_popen(command, *args, **kwargs)

        command = adapter.launch_command(
            {"os": guest, "release": "1.0", "memory": 1024, "cpus": 2, "arch": arch},
            disk,
        )
        command[command.index("--data-dir") + 1] = str(data / guest)
        output = io.StringIO()
        try:
            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
                with patch.dict(os.environ, {"PATH": f"{ROOT}/bin:" + os.environ["PATH"], "HOME": str(data)}):
                    with patch.object(sys, "argv", command[1:]), patch("subprocess.Popen", capture):
                        with patch("builtins.open", fake_open), patch("os.listdir", fake_listdir):
                            with patch("os.path.exists", lambda path: path == "/dev/kvm" or original_exists(path)):
                                with patch("os.access", lambda path, mode: path == "/dev/kvm" or original_access(path, mode)):
                                    try:
                                        runpy.run_path(str(ROOT / "upstream.py"), run_name="__main__")
                                    except SystemExit as error:
                                        if error.code not in (None, 0):
                                            raise
            if len(captured) != 1:
                raise AssertionError(f"expected one QEMU launch, captured {len(captured)}")
        except Exception:
            print(output.getvalue(), file=sys.stderr)
            raise
        print(f"PASS: {guest} {arch} {host} command construction (no guest boot)")
