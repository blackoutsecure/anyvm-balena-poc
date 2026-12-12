#!/usr/bin/env python3
"""Exercise the tagged AnyVM headless interface without starting a guest."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile


launcher = Path(sys.argv[1])
with tempfile.TemporaryDirectory(dir="/data") as directory:
    root = Path(directory)
    disk = root / "guest.qcow2"
    subprocess.run(["qemu-img", "create", "-q", "-f", "qcow2", str(disk), "1M"], check=True)
    digest = hashlib.sha512(disk.read_bytes()).hexdigest()
    common = [
        sys.executable, str(launcher), "--os", "freebsd", "--release", "15.1",
        "--arch", "x86_64", "--qcow2", str(disk), "--qcow2-size", str(disk.stat().st_size),
        "--tcg", "--vga", "std", "--loopback-only", "--ssh-port", "off",
        "--serial", "off", "--vnc", "off", "--mon", f"unix:{root}/hmp.sock",
        "--qmp", str(root / "qmp.sock"), "--supervise", "--status-file",
        str(root / "status.json"), "--shutdown-timeout-sec", "60",
        "--data-dir", str(root), "--dry-run",
    ]
    result = subprocess.run(common + ["--qcow2-sha512", digest],
                            capture_output=True, text=True, timeout=60, check=True)
    qemu = json.loads(result.stdout.splitlines()[-1])["qemu"]
    assert qemu[qemu.index("-vga") + 1] == "std", qemu
    assert qemu[qemu.index("-monitor") + 1] == f"unix:{root}/hmp.sock,server=on,wait=off", qemu
    assert qemu[qemu.index("-qmp") + 1] == f"unix:{root}/qmp.sock,server=on,wait=off", qemu
    assert "hostfwd=" not in qemu[qemu.index("-netdev") + 1], qemu
    assert "-vnc" not in qemu, qemu
    invalid = subprocess.run(common + ["--qcow2-sha512", "0" * 128],
                             capture_output=True, text=True, timeout=60)
    assert invalid.returncode != 0, "a wrong image digest was accepted"
    print("PASS: AnyVM v0.7.9 offline headless argv and checksum rejection; no guest boot")
