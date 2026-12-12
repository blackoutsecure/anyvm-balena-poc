#!/usr/bin/env python3
"""Run a bounded, operator-invoked balena update-lock acceptance drill."""

import argparse
import fcntl
import os
from pathlib import Path
import signal
import stat
import subprocess
import sys
import time

LOCK_PATH = Path("/tmp/balena/updates.lock")
MOUNTINFO_PATH = Path("/proc/self/mountinfo")
HEALTH_CHECK = Path(__file__).resolve().with_name("health-check.sh")
MAX_SECONDS = 300


def _unescape_mount_field(value):
    return (
        value.replace(r"\040", " ")
        .replace(r"\011", "\t")
        .replace(r"\012", "\n")
        .replace(r"\134", "\\")
    )


def _require_supervisor_mount(lock_path=LOCK_PATH, mountinfo_path=MOUNTINFO_PATH):
    mount_dir = str(lock_path.parent)
    with open(mountinfo_path, encoding="utf-8") as mountinfo:
        if any(
            len(fields := line.split()) > 5
            and _unescape_mount_field(fields[4]) == mount_dir
            for line in mountinfo
        ):
            return
    raise RuntimeError(
        f"Supervisor lock mount {mount_dir} is not present; refusing the drill"
    )


def hold(seconds=60, lock_path=LOCK_PATH, mountinfo_path=MOUNTINFO_PATH,
         operation=None, sleep=time.sleep):
    if not 1 <= seconds <= MAX_SECONDS:
        raise ValueError(f"seconds must be between 1 and {MAX_SECONDS}")
    _require_supervisor_mount(lock_path, mountinfo_path)
    try:
        fd = os.open(
            lock_path,
            os.O_CREAT | os.O_EXCL | os.O_RDWR | getattr(os, "O_CLOEXEC", 0),
            0o644,
        )
    except FileExistsError as exc:
        raise RuntimeError(
            "Update lock already exists; leave it in place and investigate"
        ) from exc

    flock_acquired = False
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            flock_acquired = True
        except BlockingIOError as exc:
            raise RuntimeError(
                "Could not acquire the host-update flock; the newly created "
                "lock path was preserved. Investigate before removing anything"
            ) from exc

        print("Both balena update locks held for the bounded drill", flush=True)
        if operation is not None:
            operation()
        sleep(seconds)
    finally:
        try:
            if flock_acquired:
                try:
                    current = os.stat(lock_path, follow_symlinks=False)
                except FileNotFoundError:
                    print(
                        "Lock path disappeared; check for an operator override",
                        file=sys.stderr,
                    )
                else:
                    if os.path.samestat(current, os.fstat(fd)):
                        os.unlink(lock_path)
                    else:
                        print(
                            "Lock path was replaced; leaving the replacement in place",
                            file=sys.stderr,
                        )
                fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


def probe(lock_path=LOCK_PATH):
    try:
        fd = os.open(
            lock_path,
            os.O_RDONLY
            | getattr(os, "O_CLOEXEC", 0)
            | getattr(os, "O_NOFOLLOW", 0),
        )
    except FileNotFoundError as exc:
        raise RuntimeError("Update lock does not exist") from exc

    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise RuntimeError("Update lock path is not a regular file")
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("PASS: exclusive host-update flock is held")
            return
        finally:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            except OSError:
                pass
        raise RuntimeError("No exclusive host-update flock was held")
    finally:
        os.close(fd)


def _stop(signum, _frame):
    raise InterruptedError(f"drill interrupted by signal {signum}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    hold_parser = subparsers.add_parser(
        "hold", help="hold both locks during a bounded read-only readiness check"
    )
    hold_parser.add_argument("--seconds", type=int, default=60)
    subparsers.add_parser("probe", help="verify the host-update flock is held")
    args = parser.parse_args(argv)

    if args.command == "probe":
        probe()
        return 0

    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, _stop)
    operation = lambda: subprocess.run(
        [str(HEALTH_CHECK)], check=True, timeout=10
    )
    try:
        hold(seconds=args.seconds, operation=operation)
    except (InterruptedError, OSError, RuntimeError, subprocess.SubprocessError,
            ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
