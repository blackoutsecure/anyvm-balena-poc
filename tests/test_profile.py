import contextlib
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("profile_cli", ROOT / "scripts/anyvm-profile.py")
profile = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(profile)


class ProfileSettings(unittest.TestCase):
    def run_profile(self, *options):
        with tempfile.TemporaryDirectory() as directory:
            image = Path(directory) / "guest.qcow2"
            image.write_bytes(b"reviewed fixture")
            argv = [
                "anyvm-profile.py", str(image), "--url", "https://images.example.org/guest.qcow2",
                "--os", "debian", "--release", "13", "--arch", "amd64", *options,
            ]
            metadata = subprocess.CompletedProcess([], 0, json.dumps({"format": "qcow2"}), "")
            with (patch.object(sys, "argv", argv),
                  patch.object(profile.subprocess, "run", return_value=metadata),
                  contextlib.redirect_stdout(io.StringIO()) as output,
                  contextlib.redirect_stderr(io.StringIO()) as errors):
                status = profile.main()
            return status, output.getvalue(), errors.getvalue()

    def test_optional_settings_produce_a_valid_complete_profile(self):
        status, output, errors = self.run_profile(
            "--state-mode", "temporary",
            "--set", "ANYVM_MEMORY_MB=768", "--set", "ANYVM_CPUS=1",
            "--set", "ANYVM_FORWARD_PORTS=tcp:18081:8080,udp:1053:53",
            "--set", "ANYVM_DEBUG=1",
        )
        self.assertEqual((status, errors), (0, ""))
        variables = dict(line.split("=", 1) for line in output.splitlines())
        cfg = profile.runtime.config(variables)
        self.assertEqual((cfg["memory"], cfg["cpus"], cfg["state_mode"]), (768, 1, "temporary"))
        self.assertTrue(cfg["debug"])
        self.assertEqual(variables["ANYVM_BASE_SHA512"], hashlib.sha512(b"reviewed fixture").hexdigest())
        self.assertEqual(variables["ANYVM_BASE_SIZE"], str(len(b"reviewed fixture")))
        command = profile.runtime.launch_command(cfg, Path("/data/disk.qcow2"))
        self.assertEqual(command[command.index("--mem") + 1], "768")
        self.assertIn("hostfwd=udp:127.0.0.1:1053-:53", profile.runtime.forwards(variables))

    def test_invalid_or_conflicting_settings_never_print_a_partial_profile(self):
        for options in (
            ("--set", "ANYVM_MEMORY_MB"),
            ("--set", "BALENA_API_KEY=secret"),
            ("--set", "ANYVM_QEMU_ARGS=-s"),
            ("--set", "ANYVM_BASE_SHA512=" + "a" * 128),
            ("--set", "ANYVM_ENABLE_EXPERIMENTAL=0"),
            ("--set", "ANYVM_VER=0.7.9"),
            ("--set", "ANYVM_MEMORY_MB=255"),
            ("--set", "ANYVM_MEMORY_MB=512", "--set", "ANYVM_MEMORY_MB=768"),
            ("--set", "ANYVM_FORWARD_PORTS=10022:22"),
            ("--set", "ANYVM_DEBUG=1\nBALENA_API_KEY=value"),
            ("--set", "ANYVM_DEBUG=1\r"),
            ("--set", "ANYVM_DEBUG=1\0"),
            ("--state-mode", "temporary", "--set", "ANYVM_STATE_MODE=persistent"),
            ("--acceleration", "tcg", "--set", "ANYVM_MEMORY_MB=2049"),
        ):
            with self.subTest(options=options):
                status, output, errors = self.run_profile(*options)
                self.assertEqual(status, 1)
                self.assertEqual(output, "")
                self.assertIn("ERROR:", errors)

    def test_reference_commands_refuse_unused_settings(self):
        for option in ("--list", "--variables", "--host", "--balena-context"):
            with (self.subTest(option=option),
                  patch.object(sys, "argv", ["anyvm-profile.py", option, "--set", "ANYVM_DEBUG=1"]),
                  contextlib.redirect_stderr(io.StringIO()),
                  self.assertRaises(SystemExit) as error):
                profile.main()
            self.assertEqual(error.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
