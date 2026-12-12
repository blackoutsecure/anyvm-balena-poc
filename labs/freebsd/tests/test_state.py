import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("state", ROOT / "scripts/state.py")
state = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(state)


@unittest.skipUnless(shutil.which("qemu-img"), "qemu-img required for offline state fixtures")
class State(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.base = self.root / "base.qcow2"
        self.run = self.root / "live"
        self.run.mkdir()
        subprocess.run(["qemu-img", "create", "-q", "-f", "qcow2",
                        str(self.base), "2M"], check=True)
        subprocess.run(["qemu-img", "create", "-q", "-f", "qcow2", "-F", "qcow2",
                        "-b", str(self.base), str(self.run / "disk.qcow2")], check=True)
        (self.run / "cidata.iso").write_bytes(b"fixture seed")
        (self.run / "guest-metadata.json").write_text('{"BALENA_APP_NAME":"fixture"}\n')
        self.args = argparse.Namespace(
            base=str(self.base), base_size=self.base.stat().st_size,
            base_sha512=state.digest(self.base), release="fixture",
            run_dir=str(self.run), directory=str(self.root / "backup"),
        )

    def test_roundtrip_is_standalone_and_restores_to_new_backed_overlay(self):
        if shutil.which("qemu-io"):
            subprocess.run(["qemu-io", "-f", "qcow2", "-c", "write -P 90 0 4096",
                            str(self.run / "disk.qcow2")], check=True,
                           stdout=subprocess.DEVNULL)
        state.backup(self.args)
        backup = Path(self.args.directory)
        self.assertNotIn("backing-filename", state.image_info(backup / "disk.qcow2"))
        self.args.run_dir = str(self.root / "restored")
        state.restore(self.args)
        restored = Path(self.args.run_dir)
        subprocess.run(["qemu-img", "compare", str(self.run / "disk.qcow2"),
                        str(restored / "disk.qcow2")], check=True, stdout=subprocess.DEVNULL)
        self.assertEqual(state.image_info(restored / "disk.qcow2")["full-backing-filename"],
                         str(self.base.resolve()))
        self.assertEqual((restored / "cidata.iso").read_bytes(), b"fixture seed")
        self.assertEqual((restored / "guest-metadata.json").read_bytes(),
                         (self.run / "guest-metadata.json").read_bytes())
        self.assertEqual(state.digest(self.base), self.args.base_sha512)
        self.assertEqual(restored.stat().st_mode & 0o777, 0o700)

    def test_live_state_lock_prevents_backup(self):
        with state.locked(self.run), self.assertRaisesRegex(ValueError, "busy"):
            state.backup(self.args)
        self.assertFalse(Path(self.args.directory).exists())

    def test_lock_exec_is_inherited_and_blocks_another_owner(self):
        script = ("import os,subprocess,sys;"
                  f"sys.path.insert(0,{str(ROOT / 'scripts')!r});import state;"
                  f"state.check_lock({str(self.run)!r});"
                  "print('inherited-lock-ok')")
        result = subprocess.run(
            ["python3", str(ROOT / "scripts/state.py"), "lock-exec", str(self.run),
             "python3", "-c", script], check=True, capture_output=True, text=True,
            env={key: value for key, value in os.environ.items() if key != state.LOCK_ENV},
        )
        self.assertIn("inherited-lock-ok", result.stdout)
        with patch.dict(os.environ, {state.LOCK_ENV: "999999"}):
            with self.assertRaises(OSError):
                state.check_lock(self.run)

    def test_corruption_and_wrong_profile_fail_before_restore_creation(self):
        state.backup(self.args)
        self.args.run_dir = str(self.root / "restored")
        self.args.release = "other"
        with self.assertRaisesRegex(ValueError, "profile"):
            state.restore(self.args)
        self.args.release = "fixture"
        (Path(self.args.directory) / "cidata.iso").write_bytes(b"corrupted")
        with self.assertRaisesRegex(ValueError, "checksum"):
            state.restore(self.args)
        self.assertFalse(Path(self.args.run_dir).exists())

    def test_existing_destinations_and_symlinked_state_are_not_overwritten(self):
        state.backup(self.args)
        with self.assertRaises(FileExistsError):
            state.backup(self.args)
        with self.assertRaises(FileExistsError):
            state.restore(self.args)
        seed = self.run / "cidata.iso"
        seed.unlink()
        seed.symlink_to(self.base)
        self.args.directory = str(self.root / "other-backup")
        with self.assertRaisesRegex(ValueError, "regular file"):
            state.backup(self.args)

    def test_unexpected_manifest_paths_are_rejected(self):
        state.backup(self.args)
        manifest_path = Path(self.args.directory) / "manifest.json"
        manifest = json.loads(manifest_path.read_text())
        manifest["files"]["../escape"] = {"size": 1, "sha512": hashlib.sha512(b"x").hexdigest()}
        manifest_path.write_text(json.dumps(manifest))
        self.args.run_dir = str(self.root / "restored")
        with self.assertRaisesRegex(ValueError, "unexpected files"):
            state.restore(self.args)
