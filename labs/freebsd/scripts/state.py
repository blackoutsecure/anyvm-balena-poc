#!/usr/bin/env python3
"""Offline, checksummed FreeBSD state backups and exclusive VM-state ownership."""
import argparse
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys


LOCK_ENV = "POC_STATE_LOCK_FD"
FILES = ("disk.qcow2", "cidata.iso")
OPTIONAL_FILES = ("guest-metadata.json",)


@contextmanager
def locked(directory):
    directory = Path(directory)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    descriptor = os.open(directory / ".state.lock",
                         os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise ValueError("state lock must be a regular file")
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ValueError("VM state is busy; stop all writers before this operation") from error
        yield descriptor
    finally:
        os.close(descriptor)


def check_lock(directory):
    descriptor = int(os.environ[LOCK_ENV])
    expected = os.stat(Path(directory) / ".state.lock", follow_symlinks=False)
    actual = os.fstat(descriptor)
    if (not stat.S_ISREG(expected.st_mode)
            or (expected.st_dev, expected.st_ino) != (actual.st_dev, actual.st_ino)):
        raise ValueError("inherited state lock does not match the selected directory")
    fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)


def digest(path):
    checksum = hashlib.sha512()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            checksum.update(block)
    return checksum.hexdigest()


def regular(path):
    if not stat.S_ISREG(Path(path).lstat().st_mode):
        raise ValueError(f"expected a regular file, not a symlink/device: {Path(path).name}")


def image_info(path):
    return json.loads(subprocess.check_output(
        ["qemu-img", "info", "--output=json", str(path)], text=True))


def check_image(path, standalone=False):
    info = image_info(path)
    if (info.get("format") != "qcow2"
            or info.get("format-specific", {}).get("data", {}).get("data-file")):
        raise ValueError("expected qcow2 without an external data file")
    if standalone and ("backing-filename" in info or "full-backing-filename" in info):
        raise ValueError("backup disk must not reference another file")
    subprocess.run(["qemu-img", "check", "-q", str(path)], check=True)
    return info


def profile(args):
    base = Path(args.base).resolve(strict=True)
    regular(base)
    if base.stat().st_size != args.base_size or digest(base) != args.base_sha512:
        raise ValueError("base does not match the reviewed profile")
    check_image(base, standalone=True)
    return {
        "release": args.release,
        "architecture": "amd64",
        "base_sha512": args.base_sha512,
        "base_size": args.base_size,
    }


def backup(args):
    run, destination = Path(args.run_dir).resolve(strict=True), Path(args.directory)
    with locked(run):
        expected = profile(args)
        disk = run / "disk.qcow2"
        for name in FILES:
            regular(run / name)
        info = check_image(disk)
        backing = info.get("full-backing-filename")
        if not backing or Path(backing).resolve() != Path(args.base).resolve():
            raise ValueError("live overlay does not match the reviewed backing base")
        destination.mkdir(mode=0o700, parents=False, exist_ok=False)
        subprocess.run(["qemu-img", "convert", "-f", "qcow2", "-O", "qcow2",
                        str(disk), str(destination / "disk.qcow2")], check=True)
        check_image(destination / "disk.qcow2", standalone=True)
        (destination / "cidata.iso").write_bytes((run / "cidata.iso").read_bytes())
        files = list(FILES)
        for name in OPTIONAL_FILES:
            if (run / name).exists() or (run / name).is_symlink():
                regular(run / name)
                (destination / name).write_bytes((run / name).read_bytes())
                files.append(name)
        manifest = {
            "schema": 1,
            "profile": expected,
            "files": {name: {"sha512": digest(destination / name),
                             "size": (destination / name).stat().st_size} for name in files},
        }
        (destination / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")


def restore(args):
    source, run = Path(args.directory), Path(args.run_dir)
    regular(source / "manifest.json")
    manifest = json.loads((source / "manifest.json").read_text())
    if (not isinstance(manifest, dict) or manifest.get("schema") != 1
            or manifest.get("profile") != profile(args)):
        raise ValueError("backup schema/profile does not match the reviewed runtime")
    if not isinstance(manifest.get("files"), dict):
        raise ValueError("backup files must be a mapping")
    files = set(manifest.get("files", {}))
    if not set(FILES) <= files or not files <= set(FILES + OPTIONAL_FILES):
        raise ValueError("backup manifest contains missing or unexpected files")
    for name in files:
        path = source / name
        regular(path)
        if manifest["files"][name] != {"sha512": digest(path), "size": path.stat().st_size}:
            raise ValueError(f"backup checksum/size mismatch: {name}")
    check_image(source / "disk.qcow2", standalone=True)
    run.mkdir(mode=0o700, parents=False, exist_ok=False)
    with locked(run):
        staged = run / "disk.restoring.qcow2"
        subprocess.run([
            "qemu-img", "convert", "-f", "qcow2", "-O", "qcow2",
            "-B", str(Path(args.base).resolve()), "-F", "qcow2",
            str(source / "disk.qcow2"), str(staged),
        ], check=True)
        check_image(staged)
        subprocess.run(["qemu-img", "compare", "-f", "qcow2", "-F", "qcow2",
                        str(source / "disk.qcow2"), str(staged)], check=True,
                       stdout=subprocess.DEVNULL)
        (run / "cidata.iso").write_bytes((source / "cidata.iso").read_bytes())
        for name in OPTIONAL_FILES:
            if name in files:
                (run / name).write_bytes((source / name).read_bytes())
        staged.rename(run / "disk.qcow2")
        (run / "restored.json").write_text(json.dumps({
            "schema": 1, "profile": manifest["profile"],
            "backup_manifest_sha512": digest(source / "manifest.json"),
        }, indent=2) + "\n")


def main():
    os.umask(0o077)
    try:
        if len(sys.argv) > 1 and sys.argv[1] == "lock-exec":
            directory, command = sys.argv[2], sys.argv[3:]
            if not command:
                raise ValueError("lock-exec requires a command")
            with locked(directory) as descriptor:
                os.set_inheritable(descriptor, True)
                os.environ[LOCK_ENV] = str(descriptor)
                os.execvp(command[0], command)
        if len(sys.argv) > 1 and sys.argv[1] == "check-lock":
            check_lock(sys.argv[2])
            return 0
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("operation", choices=("backup", "restore"))
        parser.add_argument("--run-dir", required=True)
        parser.add_argument("--directory", required=True)
        parser.add_argument("--base", required=True)
        parser.add_argument("--base-sha512", required=True)
        parser.add_argument("--base-size", required=True, type=int)
        parser.add_argument("--release", required=True)
        args = parser.parse_args()
        {"backup": backup, "restore": restore}[args.operation](args)
        print(json.dumps({"status": "pass", "operation": args.operation}))
        return 0
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
