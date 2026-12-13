#!/usr/bin/env python3
"""Build a disposable, offline-configured Debian guest for acceptance tests."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import urllib.request


ROOT = Path(__file__).resolve().parents[1]
BUILD = "20261130-2678"
IMAGES = {
    "amd64": "b2afdb141b26bb461a6bb7afe7f31c6f41cbb70fa7c2728cbb10160e77e2eb08693bc7effe1e90977ae2c7df6efcdbb5b5651e1309243fde5eb4495eb98f4c02",
    "arm64": "c30b658bb3ed9268dba72d2c7004f9b64795d019f1c56c903ce7aade9ed9c054775400380d232ff5b45e7240e64b5553a8d126c9bfd6dcea9c5773e623119c56",
}


def digest(path):
    checksum = hashlib.sha512()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            checksum.update(chunk)
    return checksum.hexdigest()


def quote(value):
    value = str(value)
    if "\n" in value or "\r" in value:
        raise ValueError("guestfish paths must not contain newlines")
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def prepare(architecture, output, source=None, *, graphics=False):
    output = output.resolve()
    if output.exists():
        raise FileExistsError(f"refusing to overwrite {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="anyvm-guest-", dir=output.parent) as temp:
        temp = Path(temp)
        original = temp / "original.qcow2"
        if source:
            shutil.copyfile(source, original)
        else:
            name = f"debian-13-nocloud-{architecture}-{BUILD}.qcow2"
            url = f"https://cloud.debian.org/images/cloud/trixie/{BUILD}/{name}"
            with urllib.request.urlopen(url, timeout=60) as response, original.open("wb") as stream:
                shutil.copyfileobj(response, stream, length=1024 * 1024)
        if digest(original) != IMAGES[architecture]:
            raise ValueError("Debian fixture SHA-512 does not match the pinned official image")
        info = json.loads(subprocess.run(
            ["qemu-img", "info", "--output=json", str(original)],
            capture_output=True, text=True, check=True,
        ).stdout)
        if info.get("format") != "qcow2" or any(
                key in info for key in ("backing-filename", "full-backing-filename")):
            raise ValueError("fixture must be a standalone qcow2")

        guest = temp / "guest.qcow2"
        shutil.copyfile(original, guest)
        unit = temp / "anyvm-acceptance.service"
        graphics_option = " --graphics" if graphics else ""
        unit.write_text(
            "[Unit]\nDescription=Disposable AnyVM acceptance guest\n"
            "Wants=network-online.target\nRequires=systemd-logind.service\n"
            "After=network-online.target systemd-logind.service\n"
            "[Service]\nType=simple\n"
            f"ExecStart=/usr/bin/python3 /usr/local/lib/anyvm-acceptance/guest_fixture.py "
            f"--architecture {architecture}{graphics_option}\n"
            "TimeoutStopSec=30\nStandardError=journal+console\n"
            "[Install]\nWantedBy=multi-user.target\n"
        )
        manager = temp / "acceptance-system.conf"
        manager.write_text("[Manager]\nDefaultTimeoutStartSec=5min\n")
        # Both pinned images list their optional EFI mount as fstab entry 2.
        commands = [
            "mkdir-p /usr/local/lib/anyvm-acceptance",
            f"upload {quote(ROOT / 'examples/hello-world/server.py')} /usr/local/lib/anyvm-acceptance/server.py",
            f"upload {quote(ROOT / 'tests/guest_fixture.py')} /usr/local/lib/anyvm-acceptance/guest_fixture.py",
            f"upload {quote(unit)} /etc/systemd/system/anyvm-acceptance.service",
            "mkdir-p /etc/systemd/system/multi-user.target.wants",
            "ln-s /etc/systemd/system/anyvm-acceptance.service /etc/systemd/system/multi-user.target.wants/anyvm-acceptance.service",
            "rm-f /etc/systemd/system/ssh.service",
            "ln-s /dev/null /etc/systemd/system/ssh.service",
            "rm-f /etc/systemd/system/ssh.socket",
            "ln-s /dev/null /etc/systemd/system/ssh.socket",
            "rm-f /etc/systemd/system/systemd-firstboot.service",
            "ln-s /dev/null /etc/systemd/system/systemd-firstboot.service",
            'write /etc/hostname "anyvm-acceptance\\n"',
            "mkdir-p /etc/systemd/system.conf.d",
            f"upload {quote(manager)} /etc/systemd/system.conf.d/acceptance.conf",
            "aug-init / 0",
            "aug-set /files/etc/shadow/root/password !",
            "aug-insert /files/etc/fstab/2/dump opt true",
            "aug-set /files/etc/fstab/2/opt[3] nofail",
            "aug-save",
        ]
        subprocess.run(["guestfish", "--rw", "-a", str(guest), "-i"],
                       input="\n".join(commands) + "\n", text=True, check=True)
        subprocess.run(["qemu-img", "check", "-q", str(guest)], check=True)
        guest.rename(output)
    print(f"Prepared disposable Debian/{architecture} image: {output}")
    print(f"size={output.stat().st_size} sha512={digest(output)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--architecture", choices=IMAGES, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--source", type=Path,
                        help="optional copy of the exact pinned upstream image")
    parser.add_argument("--graphics", action="store_true",
                        help="draw the VNC acceptance pattern on the guest's video console")
    args = parser.parse_args()
    prepare(args.architecture, args.output, args.source, graphics=args.graphics)


if __name__ == "__main__":
    main()
