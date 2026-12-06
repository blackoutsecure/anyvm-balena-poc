import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import balena_sample
import local_acceptance
import sample_context


FLEET = "blackoutsecure/freebsd-x64-poc"
DEVICE = "1" * 32


def current_device(**changes):
    device = {
        "fleet": FLEET, "device_type": "generic-amd64", "is_online": True,
        "update_status": "done", "overall_status": "operational",
        "memory_total_mb": 3778, "memory_usage_mb": 1300,
        "storage_total_mb": 50000, "storage_usage_mb": 20000,
        "is_undervolted": False, "commit": "old-commit",
        "should_be_running__release": {"__id": 10},
        "is_pinned_on__release": {"__id": 10},
    }
    return dict(device, **changes)


class FleetSample(unittest.TestCase):
    def test_preflight_refuses_unsafe_or_conflicting_devices(self):
        app = {"device_type": "generic-amd64", "commit": "fleet-commit"}
        cases = (
            (current_device(), [], None),
            (current_device(is_undervolted=True), [], "undervoltage"),
            (current_device(memory_total_mb=957), [], "2 GiB"),
            (current_device(memory_usage_mb=2500), [], "available device memory"),
            (current_device(storage_usage_mb=48000), [], "free device storage"),
            (current_device(storage_usage_mb=None), [], "storage telemetry"),
            (current_device(is_online=False), [], "online"),
            (current_device(overall_status="error"), [], "operational"),
            (current_device(fleet="someone-else/fleet"), [], "expected fleet"),
            (current_device(), [{"name": "ANYVM_OS"}], "variables"),
        )
        for device, variables, expected_error in cases:
            def response(*args):
                if args[0] == "device":
                    return device
                if args[0] == "fleet":
                    return app
                if args[0] == "release":
                    return {"commit": "old-commit"}
                return variables

            with self.subTest(expected_error=expected_error), patch.object(balena_sample, "data", side_effect=response):
                if expected_error:
                    with self.assertRaisesRegex(ValueError, expected_error):
                        balena_sample.preflight(FLEET, DEVICE)
                else:
                    self.assertEqual(balena_sample.preflight(FLEET, DEVICE)["pin"], 10)

    def test_rollback_restores_existing_pin_but_never_overwrites_an_external_change(self):
        original = {"pin": 10, "commit": "old-commit", "fleet_commit": "fleet-commit"}
        trial = {"id": 20}
        with patch.object(balena_sample, "data", return_value={"is_pinned_on__release": {"__id": 20}}):
            with patch.object(balena_sample, "balena") as command:
                with patch.object(balena_sample, "wait_release", return_value=current_device()):
                    balena_sample.restore(FLEET, DEVICE, original, trial, 1)
                command.assert_called_once_with("device", "pin", DEVICE, "old-commit", capture=False)
        with patch.object(balena_sample, "data", return_value={"is_pinned_on__release": {"__id": 30}}):
            with patch.object(balena_sample, "balena") as command:
                with self.assertRaisesRegex(RuntimeError, "externally"):
                    balena_sample.restore(FLEET, DEVICE, original, trial, 1)
                command.assert_not_called()

    def test_unpinned_rollback_tracks_the_original_fleet_target(self):
        original = {"pin": None, "commit": "old-commit", "fleet_commit": "old-commit"}
        trial = {"id": 20}
        with patch.object(balena_sample, "data", side_effect=[
                {"is_pinned_on__release": {"__id": 20}}, {"commit": "old-commit"}]):
            with patch.object(balena_sample, "balena") as command:
                with patch.object(balena_sample, "wait_release", return_value={"is_pinned_on__release": None}):
                    balena_sample.restore(FLEET, DEVICE, original, trial, 1)
                command.assert_called_once_with("device", "track-fleet", DEVICE, capture=False)
        with patch.object(balena_sample, "data", side_effect=[
                {"is_pinned_on__release": {"__id": 20}}, {"commit": "new-commit"}]):
            with patch.object(balena_sample, "balena") as command:
                with patch.object(balena_sample, "wait_release", return_value=current_device()):
                    with self.assertRaisesRegex(RuntimeError, "restored and pinned"):
                        balena_sample.restore(FLEET, DEVICE, original, trial, 1)
                command.assert_called_once_with("device", "pin", DEVICE, "old-commit", capture=False)

    def test_acceptance_marker_is_scoped_to_the_current_run(self):
        logs = ('[Logs] [anyvm-sample] SAMPLE_ACCEPTANCE {"run":"oldrun12","boot":2,"previous_clean":true}\n'
                '[Logs] [anyvm-sample] login: SAMPLE_ACCEPTANCE {"run":"newrun12","boot":1,"previous_clean":null}\n')
        self.assertIsNone(local_acceptance.marker(logs, "newrun12", 2))
        self.assertEqual(local_acceptance.marker(logs, "newrun12", 1)["previous_clean"], None)

    def test_local_failure_logs_include_runtime_stderr(self):
        result = subprocess.CompletedProcess(
            ["docker", "logs"], 0, stdout="guest output\n",
            stderr="ERROR: guest shutdown timed out\n",
        )
        with patch.object(local_acceptance, "run", return_value=result):
            logs = local_acceptance.container_logs("sample", tail=60)
        self.assertIn("guest output", logs)
        self.assertIn("ERROR: guest shutdown timed out", logs)

    def test_wrong_sample_architecture_never_contacts_balena(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary)
            (source / "balena.yml").write_text("type: sw.application\n")
            (source / "docker-compose.yml").write_text("services: {}\n")
            (source / "sample.json").write_text(json.dumps({
                "run_id": "testrun123", "architecture": "arm64", "acceleration": "kvm",
                "volume": "anyvm-sample-testrun123",
            }))
            argv = ["balena_sample.py", "--fleet", FLEET, "--source", str(source),
                    "--run-id", "testrun123"]
            with patch.object(sys, "argv", argv), patch.object(balena_sample, "data") as api:
                with self.assertRaisesRegex(ValueError, "identity, architecture or acceleration"):
                    balena_sample.main()
                api.assert_not_called()

    def test_device_log_timeout_keeps_already_received_acceptance(self):
        output = b'SAMPLE_ACCEPTANCE {"run":"newrun12","boot":1,"previous_clean":null}\n'
        timeout = subprocess.TimeoutExpired(["balena"], 45, output=output)
        with patch.object(balena_sample, "balena", side_effect=timeout):
            balena_sample.wait_marker(DEVICE, "newrun12", 1, None, 1)

    def test_device_failure_restores_and_preflight_drift_never_pins(self):
        original = {"pin": 10, "commit": "old-commit", "fleet_commit": "fleet-commit"}
        trial = {"id": 20, "commit": "trial-commit"}
        with patch.object(balena_sample, "preflight", return_value=original):
            with patch.object(balena_sample, "balena") as command:
                with patch.object(balena_sample, "wait_release"):
                    with patch.object(balena_sample, "wait_marker", side_effect=RuntimeError("failed")):
                        with patch.object(balena_sample, "restore") as restore:
                            with self.assertRaisesRegex(RuntimeError, "failed"):
                                balena_sample.test_device(FLEET, DEVICE, original, trial, "testrun12", 1)
                        restore.assert_called_once_with(FLEET, DEVICE, original, trial, 1)
                command.assert_called_once_with("device", "pin", DEVICE, "trial-commit", capture=False)
        with patch.object(balena_sample, "preflight", return_value={}):
            with patch.object(balena_sample, "balena") as command:
                with self.assertRaisesRegex(RuntimeError, "changed"):
                    balena_sample.test_device(FLEET, DEVICE, original, trial, "testrun12", 1)
                command.assert_not_called()

    def test_ambiguous_restart_is_observed_without_retry(self):
        original = {"pin": 10, "commit": "old-commit", "fleet_commit": "fleet-commit"}
        trial = {"id": 20, "commit": "trial-commit"}
        with patch.object(balena_sample, "preflight", return_value=original):
            with patch.object(balena_sample, "balena", side_effect=[None, RuntimeError("502")]) as command:
                with patch.object(balena_sample, "wait_release"):
                    with patch.object(balena_sample, "wait_marker") as marker:
                        with patch.object(balena_sample, "restore") as restore:
                            balena_sample.test_device(FLEET, DEVICE, original, trial, "testrun12", 1200)
        self.assertEqual(command.call_count, 2)
        marker.assert_any_call(DEVICE, "testrun12", 2, True, 300)
        restore.assert_called_once_with(FLEET, DEVICE, original, trial, 1200)

    def test_generated_sample_is_isolated_and_never_reuses_existing_output(self):
        with tempfile.TemporaryDirectory() as temporary, patch.object(sample_context.subprocess, "run"):
            directory = Path(temporary)
            image = directory / "fixture.qcow2"
            image.write_bytes(b"fixture")
            output = directory / "sample"
            sample_context.create(image, "amd64", "tcg", output, "testrun123")
            compose = (output / "docker-compose.yml").read_text()
            self.assertIn('network_mode: "none"', compose)
            self.assertIn("anyvm-sample-testrun123:/data", compose)
            self.assertNotIn("/dev/kvm:/dev/kvm", compose)
            self.assertNotIn("privileged:", compose)
            self.assertNotIn("ports:", compose)
            self.assertEqual(json.loads((output / "sample.json").read_text())["acceleration"], "tcg")
            with self.assertRaises(FileExistsError):
                sample_context.create(image, "amd64", "tcg", output, "testrun123")
            with self.assertRaises(ValueError):
                sample_context.create(image, "amd64", "kvm", directory / "other", "../../bad")


if __name__ == "__main__":
    unittest.main()
