import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

import balena_sample
import fixture_bootstrap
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

    def test_explicit_undervoltage_override_keeps_memory_guard(self):
        device = current_device(is_undervolted=True)
        def response(*args):
            if args[0] == "device":
                return device
            if args[0] == "fleet":
                return {"device_type": "generic-amd64", "commit": "fleet-commit"}
            if args[0] == "release":
                return {"commit": "old-commit"}
            return []

        with patch.object(balena_sample, "data", side_effect=response):
            with contextlib.redirect_stderr(io.StringIO()) as warning:
                self.assertEqual(balena_sample.preflight(FLEET, DEVICE, True)["pin"], 10)
                self.assertIn("data may be corrupted", warning.getvalue())
                device["memory_total_mb"] = 957
                with self.assertRaisesRegex(ValueError, "2 GiB"):
                    balena_sample.preflight(FLEET, DEVICE, True)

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

    def test_rollback_verification_retries_transport_errors_without_repinning(self):
        original = {"pin": 10, "commit": "old-commit", "fleet_commit": "fleet-commit"}
        result = subprocess.CompletedProcess([], 0, stdout=json.dumps(current_device()))
        with patch.object(balena_sample, "data", return_value={"is_pinned_on__release": {"__id": 20}}):
            with patch.object(balena_sample, "balena", side_effect=[
                None, balena_sample.BalenaCommandError("device", 1, "fetch failed\nCLI help"),
                subprocess.TimeoutExpired(["balena", "device"], 90), result,
            ]) as command, patch.object(balena_sample.time, "sleep"):
                balena_sample.restore(FLEET, DEVICE, original, {"id": 20}, 120)
        arguments = [call.args for call in command.call_args_list]
        self.assertEqual(arguments[0], ("device", "pin", DEVICE, "old-commit"))
        self.assertEqual(arguments[1:], [("device", DEVICE, "--json")] * 3)

    def test_release_verification_does_not_retry_permanent_cli_errors(self):
        error = balena_sample.BalenaCommandError("device", 1, "not authorized")
        with patch.object(balena_sample, "balena", side_effect=error) as command:
            with self.assertRaisesRegex(balena_sample.BalenaCommandError, "not authorized"):
                balena_sample.wait_release(DEVICE, "old-commit", 90)
        command.assert_called_once()

    def test_release_verification_preserves_transport_error_at_deadline(self):
        error = balena_sample.BalenaCommandError("device", 1, "fetch failed")
        with patch.object(balena_sample, "balena", side_effect=error) as command:
            with patch.object(balena_sample.time, "monotonic", side_effect=[0, 1, 2, 2]):
                with self.assertRaises(TimeoutError) as failure:
                    balena_sample.wait_release(DEVICE, "old-commit", 2)
        command.assert_called_once_with("device", DEVICE, "--json", timeout=1)
        self.assertIs(failure.exception.__cause__, error)

    def test_acceptance_marker_is_scoped_to_the_current_run(self):
        logs = ('[Logs] [anyvm-sample] SAMPLE_ACCEPTANCE {"run":"oldrun12","boot":2,"previous_clean":true}\n'
                '[Logs] [anyvm-sample] login: SAMPLE_ACCEPTANCE {"run":"newrun12","boot":1,"previous_clean":null}\n')
        self.assertIsNone(local_acceptance.marker(logs, "newrun12", 2))
        self.assertEqual(local_acceptance.marker(logs, "newrun12", 1)["previous_clean"], None)

    def test_observer_survives_nonblocking_log_backpressure(self):
        class StopObservation(Exception):
            pass

        class Opener:
            def __init__(self):
                self.responses = iter((
                    b'{"status":"ready","guest_os":"Debian","architecture":"arm64"}',
                    b"Hello from AnyVM on balena!\n",
                    b'{"boot":2,"previous_clean":true}',
                ))

            def open(self, *_args, **_kwargs):
                return io.BytesIO(next(self.responses))

        read_fd, write_fd = os.pipe()
        errors = []
        blocked = threading.Event()
        write = os.write

        class Output:
            def fileno(self):
                return write_fd

            def write(self, text):
                return os.write(write_fd, text.encode())

            def flush(self):
                pass

        def observe():
            try:
                fixture_bootstrap.observe()
            except StopObservation:
                pass
            except Exception as error:
                errors.append(error)

        def track_write(fd, data):
            try:
                return write(fd, data)
            except BlockingIOError:
                blocked.set()
                raise

        try:
            os.set_blocking(write_fd, False)
            try:
                while True:
                    os.write(write_fd, b"x" * 4096)
            except BlockingIOError:
                pass
            with patch.dict(os.environ, {"SAMPLE_ARCHITECTURE": "arm64", "SAMPLE_RUN_ID": "testrun12"}):
                with patch.object(fixture_bootstrap.urllib.request, "build_opener", return_value=Opener()):
                    with patch.object(fixture_bootstrap.time, "sleep", side_effect=StopObservation):
                        with patch.object(sys, "stdout", Output()):
                            with patch.object(fixture_bootstrap.os, "write", side_effect=track_write):
                                worker = threading.Thread(target=observe, daemon=True)
                                worker.start()
                                self.assertTrue(blocked.wait(3), "observer never reached the full pipe")
                                os.read(read_fd, 4096)
                                worker.join(timeout=3)
            self.assertFalse(worker.is_alive(), "observer did not recover when the log pipe drained")
            self.assertEqual(errors, [])
            os.set_blocking(read_fd, False)
            output = bytearray()
            while True:
                try:
                    output.extend(os.read(read_fd, 65536))
                except BlockingIOError:
                    break
            self.assertIn(b'SAMPLE_ACCEPTANCE {"architecture": "arm64"', output)
        finally:
            os.close(read_fd)
            os.close(write_fd)

    def test_log_preserves_partial_writes(self):
        class Output:
            def fileno(self):
                return 42

        output = bytearray()
        writes = 0

        def write(fd, data):
            nonlocal writes
            self.assertEqual(fd, 42)
            writes += 1
            if writes == 2:
                raise BlockingIOError()
            count = 2 if writes == 1 else len(data)
            output.extend(data[:count])
            return count

        with patch.object(sys, "stdout", Output()):
            with patch.object(fixture_bootstrap.os, "write", side_effect=write):
                with patch.object(fixture_bootstrap.select, "select") as wait:
                    fixture_bootstrap.log("hello")
        self.assertEqual(output, b"hello\n")
        wait.assert_called_once_with([], [42], [])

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

    def test_device_rechecks_the_requested_power_override(self):
        original = {"pin": 10, "commit": "old-commit", "fleet_commit": "fleet-commit"}
        trial = {"id": 20, "commit": "trial-commit"}
        with patch.object(balena_sample, "preflight", return_value={}) as preflight:
            with self.assertRaisesRegex(RuntimeError, "changed"):
                balena_sample.test_device(FLEET, DEVICE, original, trial, "testrun12", 1, True)
        preflight.assert_called_once_with(FLEET, DEVICE, True, False)

    def test_pi3_profile_is_narrow_and_checks_memory(self):
        fleet = "blackoutsecure/freebsd-arm64-poc"
        device = current_device(fleet=fleet, device_type="raspberrypi3-64",
                                memory_total_mb=957, memory_usage_mb=600)
        def response(*args):
            if args[0] == "device":
                return device
            if args[0] == "fleet":
                return {"device_type": "raspberrypi3-64", "commit": "fleet-commit"}
            if args[0] == "release":
                return {"commit": "old-commit"}
            return []

        with patch.object(balena_sample, "data", side_effect=response):
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(balena_sample.preflight(fleet, DEVICE, False, True)["pin"], 10)
                device["memory_usage_mb"] = 750
                with self.assertRaisesRegex(ValueError, "256 MiB"):
                    balena_sample.preflight(fleet, DEVICE, False, True)
                with self.assertRaisesRegex(ValueError, "limited to"):
                    balena_sample.preflight(FLEET, DEVICE, False, True)

    def test_pi3_sample_sets_the_low_memory_profile(self):
        with tempfile.TemporaryDirectory() as temporary, patch.object(sample_context.subprocess, "run"):
            directory = Path(temporary)
            image = directory / "fixture.qcow2"
            image.write_bytes(b"fixture")
            output = directory / "sample"
            sample_context.create(image, "arm64", "kvm", output, "testrun123", True)
            compose = (output / "docker-compose.yml").read_text()
            self.assertIn("mem_limit: 640m", compose)
            self.assertIn('ANYVM_MEMORY_MB: "384"', compose)
            self.assertIn("platform: linux/arm64", (output / "docker-compose.local.yml").read_text())
            self.assertEqual(json.loads((output / "sample.json").read_text()), {
                "run_id": "testrun123", "architecture": "arm64", "acceleration": "kvm",
                "volume": "anyvm-sample-testrun123", "memory_profile": "pi3-low",
            })
            with self.assertRaisesRegex(ValueError, "ARM64 and KVM"):
                sample_context.create(image, "amd64", "kvm", directory / "other", "testrun123", True)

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

    def test_arm64_local_host_is_used_for_native_tcg_only(self):
        with tempfile.TemporaryDirectory() as temporary, patch.object(sample_context.subprocess, "run"):
            directory = Path(temporary)
            image = directory / "fixture.qcow2"
            image.write_bytes(b"fixture")
            output = directory / "sample"
            sample_context.create(image, "arm64", "tcg", output, "testrun123", local_host="arm64")
            compose = (output / "docker-compose.local.yml").read_text()
            self.assertIn("platform: linux/arm64", compose)
            self.assertNotIn("/dev/kvm", compose)
            self.assertIn("/run/anyvm-state:rw,noexec,nosuid,nodev,size=256m,mode=0700", compose)
            self.assertNotIn("/run/anyvm-state", (output / "docker-compose.yml").read_text())
            self.assertEqual(json.loads((output / "sample.json").read_text())["sha512"],
                             sample_context.digest(image))
            self.assertTrue((output / "Dockerfile.local").read_text().startswith("ARG BALENA_ARCH=aarch64\n"))
            with self.assertRaisesRegex(ValueError, "only support ARM64 TCG"):
                sample_context.create(image, "amd64", "tcg", directory / "other", "testrun123",
                                      local_host="arm64")

    def test_alternate_runtime_is_rejected_for_fleet_fixture(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            output = directory / "sample"
            with self.assertRaisesRegex(ValueError, "offline TCG"):
                sample_context.create(directory / "unused.qcow2", "arm64", "kvm", output,
                                      "testrun123", runtime_source=directory / "baseline")
            self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
