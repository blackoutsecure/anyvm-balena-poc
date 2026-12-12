#!/usr/bin/env python3
"""Probe the pinned launcher's command construction, without booting a guest."""
import contextlib
import builtins
import importlib.util
import io
import json
import os
from pathlib import Path
import platform
import runpy
import socket
import subprocess
import sys
import tempfile
import time
from unittest.mock import Mock, patch


ROOT = Path("/opt/balena-anyvm")
spec = importlib.util.spec_from_file_location("adapter", ROOT / "runtime.py")
adapter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(adapter)
original_popen, original_exists, original_access = subprocess.Popen, os.path.exists, os.access
original_open, original_listdir = builtins.open, os.listdir
host_arch = "aarch64" if platform.machine() in ("aarch64", "arm64") else "x86_64"


def assert_no_virtio_graphics(socket_path):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.settimeout(10)
        connection.connect(str(socket_path))
        with connection.makefile("rwb", buffering=0) as stream:
            assert "QMP" in json.loads(stream.readline())
            for request_id, request in enumerate((
                {"execute": "qmp_capabilities"},
                {"execute": "human-monitor-command", "arguments": {"command-line": "info qtree"}},
            ), 1):
                request["id"] = request_id
                stream.write(json.dumps(request).encode() + b"\n")
                while True:
                    reply = json.loads(stream.readline())
                    if reply.get("id") == request_id:
                        assert "error" not in reply, reply
                        break
            tree = reply["return"].lower()
            assert "virtio-gpu" not in tree and "virtio-vga" not in tree, tree


with tempfile.TemporaryDirectory(dir="/data") as directory:
    data = Path(directory)
    disk = data / "disk.qcow2"
    subprocess.run(["qemu-img", "create", "-q", "-f", "qcow2", str(disk), "1M"], check=True)
    smoke_tested = set()
    scenarios = [(guest, host_arch, "kvm", "native", {}) for guest in adapter.GUESTS
                 if host_arch in adapter.GUEST_ARCHITECTURES[guest]]
    if host_arch == "x86_64":
        scenarios.append(("libernt", host_arch, "kvm", "amd-hyperv", {}))
        scenarios.extend(
            (guest, arch, "tcg", "emulation", {})
            for guest in adapter.GUESTS
            for arch in adapter.EMULATED_GUEST_ARCHITECTURES[guest]
        )
        for variable, catalog in (
            ("ANYVM_CPU_TYPE", adapter.CPU_TYPES),
            ("ANYVM_NETWORK_CARD", adapter.NETWORK_CARDS),
            ("ANYVM_DISK_INTERFACE", adapter.DISK_INTERFACES),
        ):
            scenarios.extend(
                ("freebsd", arch, "tcg", f"{variable}={value}", {variable: value})
                for arch, values in catalog.items() for value in values
            )
        scenarios.append(("freebsd", host_arch, "tcg", "network/debug", {
            "ANYVM_ENABLE_IPV6": "1", "ANYVM_DEBUG": "1",
            "ANYVM_FORWARD_PORTS": "tcp:18081:8080,udp:1053:53",
        }))
    else:
        scenarios.append(("freebsd", host_arch, "tcg", "emulator-smoke-only", {}))
    scenarios.extend(
        ("freebsd", host_arch, "kvm", f"{variable}={value}", {variable: value})
        for variable, catalog in (
            ("ANYVM_NETWORK_CARD", adapter.NETWORK_CARDS),
            ("ANYVM_DISK_INTERFACE", adapter.DISK_INTERFACES),
        )
        for value in catalog[host_arch]
    )
    release_scenarios = (
        [("freebsd", host_arch, "kvm", "release-boundary", {}, release)
         for release in ("10.4", "15.1")]
        + [("dragonflybsd", host_arch, "kvm", "release-boundary", {}, release)
           for release in ("6.4.0", "6.4.1")]
        if host_arch == "x86_64" else
        [(guest, host_arch, "kvm", "release-boundary", {}, release)
         for guest, releases in (("openbsd", ("7.3", "7.4")),
                                 ("netbsd", ("9.4", "10.1")))
         for release in releases]
    )
    for guest, arch, acceleration, host, overrides, release in (
            [(*scenario, None) for scenario in scenarios] + release_scenarios):
        captured = []
        environment = {"ANYVM_ACCELERATION": acceleration, "ANYVM_GUEST_ARCH": arch}
        if arch == "aarch64":
            environment["ANYVM_ARM_GIC"] = "3" if acceleration == "tcg" else "host"
        environment.update(overrides)
        cfg = adapter.config(dict(environment,
            ANYVM_ENABLE_EXPERIMENTAL="1", ANYVM_OS=guest,
            ANYVM_RELEASE=release or adapter.EMULATED_RELEASES.get((guest, arch), "1.0"),
            ANYVM_BASE_URL="https://example.org/unused.qcow2",
            ANYVM_BASE_SHA512="0" * 128, ANYVM_BASE_SIZE="1",
            ANYVM_MEMORY_MB="256", ANYVM_CPUS="1",
        ))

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
            if (isinstance(command, list) and adapter.QEMU_BINARIES[arch] in str(command[0])
                    and command[1:] not in (["--version"], ["-version"], ["-accel", "help"])):
                if host == "amd-hyperv":
                    raise AssertionError("required acceleration must fail before QEMU launch")
                if not str(command[0]).startswith(str(ROOT / "bin") + "/"):
                    raise AssertionError("upstream bypassed the pinned QEMU adapter")
                assert "hostfwd=" not in command[command.index("-netdev") + 1], command
                normalized = adapter.normalize_qemu(command[1:], environment, data, arch=arch)
                if host == "release-boundary":
                    machine = normalized[normalized.index("-machine") + 1]
                    cpu = normalized[normalized.index("-cpu") + 1]
                    if guest in ("openbsd", "netbsd"):
                        assert ("acpi=off" in machine) == (release in ("7.3", "9.4")), machine
                    elif guest == "freebsd":
                        assert cpu.startswith("qemu64") == (release == "10.4"), cpu
                    elif guest == "dragonflybsd":
                        nic = "e1000" if release == "6.4.0" else "virtio-net-pci"
                        assert f"{nic},netdev=net0" in normalized, normalized
                assert normalized[normalized.index("-netdev") + 1] == (
                    ",".join(["user,id=net0", "ipv6=on" if cfg["enable_ipv6"] else "ipv6=off"]
                             + adapter.forwards(environment))
                )
                if cfg["cpu_type"]:
                    assert normalized[normalized.index("-cpu") + 1] == cfg["cpu_type"]
                if cfg["network_card"]:
                    assert f"{cfg['network_card']},netdev=net0" in normalized
                assert "-chardev" not in normalized
                assert normalized[normalized.index("-monitor") + 1] == "none"
                assert normalized[normalized.index("-qmp") + 1] == f"unix:{data}/qmp.sock,server=on,wait=off"
                for index, option in enumerate(normalized[:-1]):
                    value = normalized[index + 1].lower()
                    if option == "-vga":
                        assert not value.startswith("virtio")
                    if option in ("-device", "-global"):
                        assert "virtio-gpu" not in value and "virtio-vga" not in value
                captured.append(normalized)
                return Mock(pid=os.getpid(), wait=Mock(return_value=0))
            return original_popen(command, *args, **kwargs)

        command = adapter.launch_command(cfg, disk)
        command[command.index("--data-dir") + 1] = str(data / guest)
        output = io.StringIO()
        try:
            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
                with patch.dict(os.environ, dict(environment, PATH=f"{ROOT}/bin:" + os.environ["PATH"], HOME=str(data))):
                    with patch.object(sys, "argv", command[1:]), patch("subprocess.Popen", capture):
                        with patch("builtins.open", fake_open), patch("os.listdir", fake_listdir):
                            with patch("os.path.exists", lambda path: path == "/dev/kvm" or original_exists(path)):
                                with patch("os.access", lambda path, mode: path == "/dev/kvm" or original_access(path, mode)):
                                    try:
                                        runpy.run_path(str(ROOT / "upstream.py"), run_name="__main__")
                                    except SystemExit as error:
                                        if host == "amd-hyperv":
                                            assert error.code == 1, error.code
                                        elif error.code not in (None, 0):
                                            raise
            if host == "amd-hyperv":
                assert not captured and "--require-accel" in output.getvalue(), output.getvalue()
            elif len(captured) != 1:
                raise AssertionError(f"expected one QEMU launch, captured {len(captured)}")
        except Exception:
            print(output.getvalue(), file=sys.stderr)
            raise
        print(f"PASS: {guest} {release or 'generic'} {arch} {acceleration} "
              f"{host} command construction (no guest boot)")
        command = captured[0] if captured else []
        graphics = tuple(
            (option, command[index + 1])
            for index, option in enumerate(command[:-1])
            if option in ("-machine", "-vga") or (
                option == "-device" and any(
                    name in command[index + 1].lower() for name in ("vga", "gpu", "ramfb")
                )
            )
        )
        smoke_key = (arch, graphics, tuple(sorted(overrides.items())))
        if acceleration == "tcg" and smoke_key not in smoke_tested:
            process = subprocess.Popen(
                ["/usr/bin/" + adapter.QEMU_BINARIES[arch]] + captured[0] + ["-S"],
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            )
            try:
                deadline = time.monotonic() + 10
                while not (data / "qmp.sock").exists() and process.poll() is None and time.monotonic() < deadline:
                    time.sleep(0.05)
                if process.poll() is not None:
                    raise AssertionError(process.communicate()[0].decode())
                assert_no_virtio_graphics(data / "qmp.sock")
                status = adapter.qmp("query-status", data)
                assert status["return"]["status"] == "prelaunch", status
                adapter.qmp("quit", data)
                assert process.wait(timeout=5) == 0
                smoke_tested.add(smoke_key)
                print(f"PASS: {arch} {host} TCG paused-emulator/private-QMP smoke (no guest boot)")
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
                process.stdout.close()
                (data / "qmp.sock").unlink(missing_ok=True)
