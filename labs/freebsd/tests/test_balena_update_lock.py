import contextlib
import fcntl
import importlib.util
import io
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

MODULE_PATH = Path(__file__).resolve().parents[1] / "scripts" / "balena-update-lock.py"
SPEC = importlib.util.spec_from_file_location("balena_update_lock", MODULE_PATH)
update_lock = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = update_lock
SPEC.loader.exec_module(update_lock)


class BalenaUpdateLockTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.mountinfo = self.root / "mountinfo"
        self.mountinfo.write_text(
            f"1 0 0:1 / {self.root} rw - tmpfs tmpfs rw\n", encoding="utf-8"
        )
        self.lock = self.root / "updates.lock"

    def tearDown(self):
        self.temp.cleanup()

    def test_hold_runs_bounded_operation_and_removes_its_lock(self):
        called = []
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            update_lock.hold(
                seconds=1,
                lock_path=self.lock,
                mountinfo_path=self.mountinfo,
                operation=lambda: called.append(True),
                sleep=lambda _seconds: None,
            )
        self.assertEqual(called, [True])
        self.assertIn("Both balena update locks held", output.getvalue())
        self.assertFalse(self.lock.exists())

    def test_existing_lock_is_never_removed_or_overwritten(self):
        self.lock.write_text("existing lock", encoding="utf-8")
        with self.assertRaisesRegex(RuntimeError, "already exists"):
            update_lock.hold(
                seconds=1,
                lock_path=self.lock,
                mountinfo_path=self.mountinfo,
                sleep=lambda _seconds: None,
            )
        self.assertEqual(self.lock.read_text(encoding="utf-8"), "existing lock")

    def test_failed_flock_does_not_unlink_path(self):
        with mock.patch.object(
            update_lock.fcntl, "flock", side_effect=BlockingIOError
        ):
            with self.assertRaisesRegex(RuntimeError, "path was preserved"):
                update_lock.hold(
                    seconds=1,
                    lock_path=self.lock,
                    mountinfo_path=self.mountinfo,
                    sleep=lambda _seconds: None,
                )
            self.assertTrue(self.lock.exists())

    def test_missing_supervisor_mount_refuses_before_creating_lock(self):
        self.mountinfo.write_text("", encoding="utf-8")
        with self.assertRaisesRegex(RuntimeError, "mount .* is not present"):
            update_lock.hold(
                seconds=1,
                lock_path=self.lock,
                mountinfo_path=self.mountinfo,
                sleep=lambda _seconds: None,
            )
        self.assertFalse(self.lock.exists())

    def test_operation_failure_releases_only_its_lock(self):
        def fail():
            raise RuntimeError("readiness failed")

        with self.assertRaisesRegex(RuntimeError, "readiness failed"):
            update_lock.hold(
                seconds=1,
                lock_path=self.lock,
                mountinfo_path=self.mountinfo,
                operation=fail,
                sleep=lambda _seconds: None,
            )
        self.assertFalse(self.lock.exists())

    def test_probe_reports_lock_contention_without_creating_a_file(self):
        with self.assertRaisesRegex(RuntimeError, "does not exist"):
            update_lock.probe(self.lock)
        self.assertFalse(self.lock.exists())

        fd = os.open(self.lock, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                update_lock.probe(self.lock)
            self.assertIn("PASS", output.getvalue())
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)

    def test_probe_refuses_symlink_lock_path(self):
        target = self.root / "other-file"
        target.write_text("not a lock", encoding="utf-8")
        self.lock.symlink_to(target)
        with self.assertRaises(OSError):
            update_lock.probe(self.lock)


if __name__ == "__main__":
    unittest.main()
