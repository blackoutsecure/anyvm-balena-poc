from copy import deepcopy
from datetime import datetime, timedelta, timezone
import importlib.util
import io
import json
import subprocess
from pathlib import Path
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("device_check", ROOT / "scripts/device-check.py")
device = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(device)


def observation():
    return {
        "observed_at": datetime.now(timezone.utc).isoformat(),
        "host_architecture": "x86_64", "accel": "kvm", "qmp": "unix:qmp.sock,server=on",
        "container": {"image": "sha256:old", "started_at": "first", "stop_timeout": 330,
                      "privileged": False, "read_only": True, "network_mode": "default",
                      "cap_drop": ["ALL"],
                      "devices": [{"PathOnHost": "/dev/kvm", "PathInContainer": "/dev/kvm"}],
                      "ports": {}},
        "health": {"status": "ready", "guest_os": "FreeBSD", "architecture": "amd64",
                   "boot_count": 1, "metadata_present": True, "metadata_sha256": "a" * 64},
        "metadata_snapshot_sha256": "a" * 64,
        "last_shutdown": None,
        "shutdown_timeout": 300,
    }


class DeviceAcceptance(unittest.TestCase):
    def test_restart_requires_exact_disposable_device_opt_in_before_any_cli(self):
        env = {"POC_DEVICE_UUID": "a" * 32}
        for extra in ({}, {"POC_DEVICE_ALLOW_RESTART": "1"},
                      {"POC_DEVICE_ALLOW_RESTART": "1", "POC_DEVICE_DISPOSABLE_UUID": "b" * 32}):
            with patch.dict(device.os.environ, {**env, **extra}, clear=True):
                with patch.object(device.sys, "argv", ["device-check.py", "restarts"]):
                    with patch.object(device.subprocess, "run") as run:
                        with patch("sys.stderr", new_callable=io.StringIO):
                            self.assertEqual(device.main(), 1)
                        run.assert_not_called()
        device.allow_restart(device.settings(env), {
            **env, "POC_DEVICE_ALLOW_RESTART": "1", "POC_DEVICE_DISPOSABLE_UUID": "a" * 32,
        })

    def test_transition_requires_persistence_fresh_clean_shutdown_and_expected_image(self):
        before = observation()
        after = deepcopy(before)
        after["container"]["started_at"] = "second"
        after["health"]["boot_count"] += 1
        after["last_shutdown"] = {
            "at": (datetime.now(timezone.utc) + timedelta(seconds=1)).isoformat(),
            "exit_code": 0, "graceful": True, "requested": True,
        }
        device.check_transition(before, after)
        with self.assertRaisesRegex(ValueError, "changed image"):
            device.check_transition(before, after, update=True)
        after["container"]["image"] = "sha256:new"
        device.check_transition(before, after, update=True)
        for key, bad in (("boot_count", 1), ("metadata_sha256", "b" * 64)):
            changed = deepcopy(after)
            changed["health"][key] = bad
            with self.assertRaises(ValueError):
                device.check_transition(before, changed, update=True)
        after["last_shutdown"]["graceful"] = False
        with self.assertRaisesRegex(ValueError, "shutdown"):
            device.check_transition(before, after, update=True)

    def test_metadata_and_hardware_boundary_are_not_assumed(self):
        value = observation()
        self.assertEqual(device.validate(value), "snapshot-matched")
        value["metadata_snapshot_sha256"] = None
        value["health"].pop("metadata_present")
        self.assertEqual(device.validate(value), "unverified")
        for key, bad in (("privileged", True), ("network_mode", "host"),
                         ("stop_timeout", 10), ("ports", {"19090": []})):
            changed = deepcopy(value)
            changed["container"][key] = bad
            with self.assertRaises(ValueError):
                device.validate(changed)

    def test_device_selectors_are_single_and_not_shell_fragments(self):
        for value in ("fleet-name", "a" * 32 + ",", "$(bad)", ""):
            with self.assertRaises(ValueError):
                device.settings({"POC_DEVICE_UUID": value})

    def test_device_selector_is_redacted_from_cli_failure_diagnostics(self):
        selector = "a" * 32
        error = subprocess.CalledProcessError(1, ["balena", "device", "ssh", selector])
        with patch.dict(device.os.environ, {"POC_DEVICE_UUID": selector}, clear=True):
            self.assertNotIn(selector, device.diagnostic(error))
            self.assertIn("<device>", device.diagnostic(error))

    def test_ambiguous_restart_response_is_observed_without_retry(self):
        before = observation()
        observed_at = datetime.fromisoformat(before["observed_at"])
        first = deepcopy(before)
        first["observed_at"] = (observed_at + timedelta(seconds=2)).isoformat()
        first["container"]["started_at"] = "second"
        first["health"]["boot_count"] = 2
        first["last_shutdown"] = {
            "at": (observed_at + timedelta(seconds=1)).isoformat(),
            "exit_code": 0, "graceful": True, "requested": True,
        }
        second = deepcopy(first)
        second["observed_at"] = (observed_at + timedelta(seconds=4)).isoformat()
        second["container"]["started_at"] = "third"
        second["health"]["boot_count"] = 3
        second["last_shutdown"] = {
            "at": (observed_at + timedelta(seconds=3)).isoformat(),
            "exit_code": 0, "graceful": True, "requested": True,
        }
        selector = "a" * 32
        environment = {
            "POC_DEVICE_UUID": selector,
            "POC_DEVICE_DISPOSABLE_UUID": selector,
            "POC_DEVICE_ALLOW_RESTART": "1",
            "POC_DEVICE_BOOT_COUNT": "2",
        }
        restart = ["balena", "device", "restart", selector, "--service", "freebsd"]
        with patch.dict(device.os.environ, environment, clear=True):
            with patch.object(device.sys, "argv", ["device-check.py", "restarts"]):
                with patch.object(device, "capture", side_effect=[before, first, second]):
                    with patch.object(device.subprocess, "run", side_effect=[
                        subprocess.CalledProcessError(1, restart),
                        subprocess.CompletedProcess(restart, 0),
                    ]) as run:
                        with patch.object(device.time, "sleep"):
                            with patch("sys.stdout", new_callable=io.StringIO) as stdout:
                                with patch("sys.stderr", new_callable=io.StringIO) as stderr:
                                    self.assertEqual(device.main(), 0)
        self.assertEqual(run.call_count, 2)
        self.assertIn("observing the device without retry", stderr.getvalue())
        report = json.loads(stdout.getvalue())
        self.assertEqual(report["status"], "pass")
        self.assertEqual(report["current"]["health"]["boot_count"], 3)
        self.assertEqual(len(report["restart_request_warnings"]), 1)
