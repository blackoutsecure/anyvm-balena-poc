import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

import vnc_probe


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("anyvm_runtime", ROOT / "container/anyvm.py")
runtime = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runtime)


def settings(**overrides):
    env = {
        "ANYVM_ENABLE_EXPERIMENTAL": "1",
        "ANYVM_OS": "freebsd",
        "ANYVM_RELEASE": "15.1",
        "ANYVM_GUEST_ARCH": "x86_64",
        "ANYVM_BASE_URL": "https://images.example.org/approved.qcow2",
        "ANYVM_BASE_SHA512": hashlib.sha512(b"base").hexdigest(),
        "ANYVM_BASE_SIZE": "4",
    }
    return dict(env, **overrides)


def upstream_arguments():
    return [
        "-chardev", "file,id=serial0,path=/data/runtime/freebsd/freebsd-custom.serial.log",
        "-serial", "chardev:serial0",
        "-machine", "pc,accel=kvm,hpet=off",
        "-cpu", "host,kvm=on,l3-cache=on,+hypervisor,migratable=no,+invtsc,pmu=off",
        "-netdev", "user,id=net0,ipv6=off",
        "-monitor", "none",
        "-qmp", "unix:/data/qmp.sock,server=on,wait=off",
        "-display", "none",
    ]


class Configuration(unittest.TestCase):
    def test_disabled_before_network_or_kvm(self):
        with patch.dict(os.environ, {}, clear=True), patch.object(runtime, "require_kvm") as kvm:
            with patch.object(runtime.sys, "argv", ["runtime.py"]):
                with patch("sys.stderr", new_callable=io.StringIO):
                    self.assertEqual(runtime.main(), 78)
            kvm.assert_not_called()

    def test_rejects_unreviewed_inputs(self):
        cases = {
            "ANYVM_OS": ("unknown", "../freebsd"),
            "ANYVM_GUEST_ARCH": ("arm32", "riscv64", ""),
            "ANYVM_ARM_GIC": ("4", "auto", "2", "3"),
            "ANYVM_STATE_MODE": ("ephemeral", "", "/tmp"),
            "ANYVM_RELEASE": ("latest", "../../image", ""),
            "ANYVM_BASE_SHA512": ("", "a" * 127),
            "ANYVM_BASE_SIZE": ("0", "-1", "68719476737", ""),
            "ANYVM_MEMORY_MB": ("255", "16385", "1;id"),
            "ANYVM_CPUS": ("0", "17"),
            "ANYVM_READINESS_PORT": ("0", "65536", "bad"),
            "ANYVM_READINESS_TIMEOUT": ("0", "86401", "bad"),
            "ANYVM_BASE_URL": (
                "http://images.example.org/disk", "https://key@images.example.org/disk",
                "https://images.example.org/disk?token=private", "https://images.example.org/disk#key",
            ),
            "ANYVM_FORWARD_PORTS": ("10022:22", "19090:23", "1023:80", "19090:80,19090:443", "bad"),
            "ANYVM_FORWARD_BIND": ("192.168.1.2",),
            "ANYVM_VNC": ("true", "2", ""),
        }
        for key, values in cases.items():
            for value in values:
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    runtime.config(settings(**{key: value}))

    def test_https_redirect_cannot_downgrade(self):
        with self.assertRaisesRegex(ValueError, "non-HTTPS"):
            runtime.HTTPSRedirect().redirect_request(None, None, 302, "", {}, "http://example.org/disk")

    def test_kvm_ioctl_does_not_require_a_seekable_device(self):
        read_fd, write_fd = os.pipe()
        self.addCleanup(os.close, read_fd)
        self.addCleanup(os.close, write_fd)

        def nonseekable_device(_path, mode, **kwargs):
            return os.fdopen(os.dup(read_fd), mode, **kwargs)

        with patch.object(runtime.platform, "system", return_value="Linux"):
            with patch.object(runtime.platform, "machine", return_value="x86_64"):
                with patch.object(runtime, "open", side_effect=nonseekable_device, create=True):
                    with patch.object(runtime.fcntl, "ioctl", return_value=12):
                        runtime.require_kvm()

    def test_no_upstream_download_or_sharing_arguments(self):
        cfg = runtime.config(settings())
        command = runtime.launch_command(cfg, Path("/data/disk.qcow2"))
        self.assertIn("--qcow2", command)
        self.assertIn("--dry-run", command)
        self.assertNotIn("--console", command)
        self.assertEqual(command[command.index("--vnc") + 1], "off")
        self.assertEqual(command[command.index("--remote-vnc") + 1], "no")
        self.assertNotIn("-v", command)

    def test_native_architecture_and_arm_firmware_selection(self):
        cfg = runtime.config(settings(ANYVM_GUEST_ARCH="aarch64", ANYVM_ARM_GIC="2"))
        command = runtime.launch_command(cfg, Path("/data/disk.qcow2"))
        self.assertEqual(command[command.index("--arch") + 1], "aarch64")
        code, variables = runtime.FIRMWARE["aarch64"]
        self.assertEqual(command[command.index("--firmware") + 1], code)
        self.assertEqual(command[command.index("--firmware-vars") + 1], variables)
        with patch.object(runtime.platform, "system", return_value="Linux"):
            with patch.object(runtime.platform, "machine", return_value="x86_64"):
                with self.assertRaisesRegex(PermissionError, "matching guest"):
                    runtime.require_kvm("aarch64")

    def test_guest_readiness_requires_matching_os_architecture_and_status(self):
        cfg = runtime.config(settings())
        payload = {"status": "ready", "guest_os": "FreeBSD", "architecture": "amd64"}
        response = type("Response", (), {
            "status": 200,
            "__enter__": lambda self: self,
            "__exit__": lambda self, *_: None,
            "read": lambda self, _size: json.dumps(payload).encode(),
        })()
        opener = type("Opener", (), {"open": lambda self, *_args, **_kwargs: response})()
        with patch.object(runtime.urllib.request, "build_opener", return_value=opener):
            self.assertEqual(runtime.guest_readiness(cfg), (True, "ready"))
        for field, value in (("status", "starting"), ("guest_os", "OpenBSD"),
                             ("architecture", "arm64")):
            with self.subTest(field=field):
                wrong = dict(payload, **{field: value})
                response.read = lambda _size, body=json.dumps(wrong).encode(): body
                with patch.object(runtime.urllib.request, "build_opener", return_value=opener):
                    self.assertFalse(runtime.guest_readiness(cfg)[0])
        response.read = lambda _size: b"\xff"
        with patch.object(runtime.urllib.request, "build_opener", return_value=opener):
            ready, detail = runtime.guest_readiness(cfg)
        self.assertFalse(ready)
        self.assertIn("invalid guest readiness JSON", detail)


class Storage(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.data = Path(self.temp.name)
        self.cfg = runtime.config(settings())

    def test_changed_profile_preserves_disk_and_base(self):
        (self.data / "profile.json").write_text(json.dumps({"os": "other"}))
        for name in ("disk.qcow2", "base.qcow2"):
            (self.data / name).write_bytes(b"sentinel")
        with self.assertRaisesRegex(ValueError, "profile changed"):
            runtime.prepare(self.cfg, self.data)
        for name in ("disk.qcow2", "base.qcow2"):
            self.assertEqual((self.data / name).read_bytes(), b"sentinel")

    def test_orphan_state_is_not_adopted(self):
        (self.data / "disk.qcow2").write_bytes(b"sentinel")
        with self.assertRaisesRegex(ValueError, "unidentified"):
            runtime.prepare(self.cfg, self.data)
        self.assertFalse((self.data / "profile.json").exists())

    def test_bad_download_never_becomes_base(self):
        for body in (b"oops", b"oversized"):
            with self.subTest(body=body):
                with patch.object(runtime.urllib.request, "build_opener") as opener:
                    opener.return_value.open.return_value = io.BytesIO(body)
                    with self.assertRaises(ValueError):
                        runtime.prepare(self.cfg, self.data)
                self.assertFalse((self.data / "base.qcow2").exists())
                self.assertFalse((self.data / "disk.qcow2").exists())

    def test_download_with_backing_file_never_becomes_the_temporary_base(self):
        cache = self.data / "temporary-base"
        state = self.data / "state"
        cache.mkdir()
        state.mkdir()
        with (patch.object(runtime.urllib.request, "build_opener") as opener,
              patch.object(runtime, "image_info", return_value={"backing-filename": "/external"})):
            opener.return_value.open.return_value = io.BytesIO(b"base")
            with self.assertRaisesRegex(ValueError, "external backing"):
                runtime.prepare(self.cfg, state, base_dir=cache)
        self.assertFalse((cache / "base.qcow2").exists())
        self.assertFalse((state / "disk.qcow2").exists())

    def test_mismatched_overlay_is_never_rebased(self):
        profile = {key: self.cfg[key] for key in ("os", "release", "sha512", "size")}
        (self.data / "profile.json").write_text(json.dumps(profile))
        (self.data / "base.qcow2").write_bytes(b"base")
        (self.data / "disk.qcow2").write_bytes(b"sentinel")
        with patch.object(runtime, "image_info", side_effect=[
                {"format": "qcow2"}, {"full-backing-filename": "/wrong/base"}]):
            with patch.object(runtime.subprocess, "run") as run:
                with self.assertRaisesRegex(ValueError, "backing mismatch"):
                    runtime.prepare(self.cfg, self.data)
                run.assert_not_called()
        self.assertEqual((self.data / "disk.qcow2").read_bytes(), b"sentinel")

    def test_external_qcow2_data_file_is_rejected(self):
        result = subprocess.CompletedProcess([], 0, json.dumps({
            "format": "qcow2", "format-specific": {"data": {"data-file": "/host/file"}}
        }), "")
        with patch.object(runtime.subprocess, "run", return_value=result):
            with self.assertRaisesRegex(ValueError, "external"):
                runtime.image_info(self.data / "base.qcow2")

    def test_arm_profile_cannot_adopt_existing_x86_disk(self):
        profile = {key: self.cfg[key] for key in ("os", "release", "sha512", "size")}
        (self.data / "profile.json").write_text(json.dumps(profile))
        (self.data / "disk.qcow2").write_bytes(b"sentinel")
        arm = dict(self.cfg, arch="aarch64", gic="host")
        with self.assertRaisesRegex(ValueError, "profile changed"):
            runtime.prepare(arm, self.data)
        self.assertEqual((self.data / "disk.qcow2").read_bytes(), b"sentinel")


class QemuBoundary(unittest.TestCase):
    def test_graphics_probe_waits_for_rendered_pixels_but_does_not_hide_failure(self):
        with patch.object(vnc_probe, "check_frame", side_effect=[AssertionError("not drawn"), None]) as check, \
                patch.object(vnc_probe.time, "sleep") as sleep, patch("builtins.print"):
            vnc_probe.main()
            self.assertEqual(check.call_count, 2)
            sleep.assert_called_once_with(0.25)
        with patch.object(vnc_probe, "check_frame", side_effect=AssertionError("wrong pixels")), \
                patch.object(vnc_probe.time, "monotonic", side_effect=[0, 31]):
            with self.assertRaisesRegex(AssertionError, "wrong pixels"):
                vnc_probe.main()

    def test_vnc_is_opt_in_and_only_uses_the_private_socket(self):
        cfg = runtime.config(settings())
        self.assertFalse(cfg["vnc"])
        self.assertEqual(runtime.add_vnc(["-display", "none"], cfg["vnc"], Path("/data/vnc.sock")),
                         ["-display", "none"])
        cfg = runtime.config(settings(ANYVM_VNC="1"))
        self.assertEqual(runtime.add_vnc(["-display", "none"], cfg["vnc"], Path("/data/vnc.sock")),
                         ["-display", "none", "-vnc", "unix:/data/vnc.sock"])

    def test_vnc_cleanup_only_removes_sockets(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "vnc.sock"
            runtime.remove_vnc_socket(path)
            path.write_text("keep")
            with self.assertRaisesRegex(ValueError, "non-socket"):
                runtime.remove_vnc_socket(path)
            self.assertEqual(path.read_text(), "keep")
            path.unlink()
            path.symlink_to("elsewhere")
            with self.assertRaisesRegex(ValueError, "non-socket"):
                runtime.remove_vnc_socket(path)
            path.unlink()
            with socket.socket(socket.AF_UNIX) as server:
                server.bind(str(path))
            runtime.remove_vnc_socket(path)
            self.assertFalse(path.exists())

    def test_default_drops_all_tcp_management_and_ssh(self):
        normalized = runtime.normalize_qemu(upstream_arguments(), {})
        self.assertNotIn("-chardev", normalized)
        self.assertNotIn("mon:stdio", normalized)
        self.assertEqual(normalized[normalized.index("-monitor") + 1], "none")
        netdev = normalized[normalized.index("-netdev") + 1]
        self.assertIn("hostfwd=tcp:127.0.0.1:18080-:8080", netdev)
        self.assertTrue(netdev.startswith("user,id=net0,"))
        self.assertEqual(normalized[normalized.index("-qmp") + 1], "unix:/data/qmp.sock,server=on,wait=off")
        cpu = normalized[normalized.index("-cpu") + 1]
        self.assertNotIn("pmu=off", cpu)
        self.assertIn("+invtsc", cpu)
        for exposed_management in ("10022", "port=7000", "4444"):
            self.assertNotIn(exposed_management, " ".join(normalized))

    def test_only_explicit_application_forward_survives(self):
        normalized = runtime.normalize_qemu(
            upstream_arguments(),
            {"ANYVM_FORWARD_PORTS": "19090:9090", "ANYVM_FORWARD_BIND": "0.0.0.0"},
        )
        self.assertEqual(normalized[normalized.index("-netdev") + 1],
                         "user,id=net0,ipv6=off,hostfwd=tcp:0.0.0.0:19090-:9090,"
                         "hostfwd=tcp:127.0.0.1:18080-:8080")
        self.assertNotIn("10022", " ".join(normalized))

    def test_readiness_port_is_private_and_reserved(self):
        normalized = runtime.normalize_qemu(
            upstream_arguments(),
            {"ANYVM_READINESS_PORT": "8081"},
        )
        self.assertIn("hostfwd=tcp:127.0.0.1:18080-:8081", " ".join(normalized))
        with self.assertRaisesRegex(ValueError, "reserved"):
            runtime.forwards({"ANYVM_FORWARD_PORTS": "18080:9090"})

    def test_fallback_or_changed_management_contract_is_rejected(self):
        for old, new in (("pc,accel=kvm,hpet=off", "pc,accel=tcg,hpet=off"),
                         ("chardev:serial0", "tcp:0.0.0.0:7000")):
            args = [new if value == old else value for value in upstream_arguments()]
            with self.subTest(new=new), self.assertRaises(ValueError):
                runtime.normalize_qemu(args, {})
        for extra in (["-vnc", ":0"], ["-qmp", "tcp:127.0.0.1:4444"],
                      ["-display", "vnc=:0"], ["-accel", "tcg"],
                      ["-machine", "pc,accel=tcg"],
                      ["-netdev", "user,id=second"]):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                runtime.normalize_qemu(upstream_arguments() + extra, {})

    def test_arm_gic_override_preserves_kvm_and_strips_management(self):
        args = [a.replace("pc,accel=kvm,hpet=off", "virt,accel=kvm,gic-version=3,usb=on")
                for a in upstream_arguments()]
        for gic in ("host", "2", "3"):
            result = runtime.normalize_qemu(args, {"ANYVM_ARM_GIC": gic}, arch="aarch64")
            self.assertIn(f"virt,accel=kvm,gic-version={gic},usb=on", result)
            for exposed_management in ("10022", "port=7000", "4444"):
                self.assertNotIn(exposed_management, " ".join(result))
        with self.assertRaises(ValueError):
            runtime.normalize_qemu(args, {"ANYVM_ARM_GIC": "4"}, arch="aarch64")
        with self.assertRaises(ValueError):
            runtime.normalize_qemu(upstream_arguments(), {}, arch="aarch64")


class Lifecycle(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.data = Path(self.temp.name)

    def test_vnc_socket_is_removed_after_supervision_failure(self):
        cfg = runtime.config(settings(ANYVM_VNC="1"))
        path = self.data / "vnc.sock"

        def fail_after_start(*_args, **_kwargs):
            with socket.socket(socket.AF_UNIX) as server:
                server.bind(str(path))
            raise RuntimeError("guest failed")

        with patch.object(runtime, "DATA", self.data), \
                patch.object(runtime, "prepare", return_value=self.data / "disk.qcow2"), \
                patch.object(runtime, "qemu_command", return_value=["qemu"]), \
                patch.object(runtime, "supervise", side_effect=fail_after_start):
            with self.assertRaisesRegex(RuntimeError, "guest failed"):
                runtime.run_guest(cfg, self.data, None)
        self.assertFalse(path.exists())

    def test_unexpected_success_exit_is_failure_and_cleans_qmp(self):
        with patch.object(runtime.subprocess, "Popen") as popen:
            popen.return_value.poll.return_value = 0
            popen.return_value.returncode = 0
            with patch.object(runtime, "qmp") as qmp:
                with self.assertRaisesRegex(RuntimeError, "unexpected AnyVM exit"):
                    runtime.supervise(["fixture"], {}, 1, self.data)
                qmp.assert_called_once_with("quit", self.data)

    def test_acpi_stop_must_precede_clean_exit(self):
        stop = threading.Event()
        stop.set()
        with patch.object(runtime.subprocess, "Popen") as popen:
            process = popen.return_value
            process.poll.side_effect = [None, 0, 0]
            process.returncode = 0
            with patch.object(runtime, "qmp") as qmp:
                self.assertEqual(runtime.supervise(["fixture"], {}, 1, self.data, stop), 0)
                qmp.assert_called_once_with("system_powerdown", self.data)
            self.assertEqual(json.loads((self.data / "qemu-exit.json").read_text()), {"returncode": 0})

    def test_guest_failure_during_stop_cannot_look_successful(self):
        stop = threading.Event()
        stop.set()
        with patch.object(runtime.subprocess, "Popen") as popen:
            popen.return_value.poll.side_effect = [None, 1, 1]
            popen.return_value.returncode = 1
            with patch.object(runtime, "qmp") as qmp:
                with self.assertRaisesRegex(RuntimeError, "unexpected AnyVM exit"):
                    runtime.supervise(["fixture"], {}, 1, self.data, stop)

    def test_stop_during_query_still_sends_powerdown(self):
        stop = threading.Event()
        with patch.object(runtime.subprocess, "Popen") as popen:
            popen.return_value.poll.side_effect = [None, None, 0, 0]
            popen.return_value.returncode = 0

            def control(command, _data):
                if command == "query-status":
                    stop.set()
                elif command == "system_powerdown":
                    (self.data / "qemu-exit.json").write_text('{"returncode":0}')

            with patch.object(runtime, "qmp", side_effect=control) as qmp:
                self.assertEqual(runtime.supervise(["fixture"], {}, 1, self.data, stop), 0)
                self.assertEqual([call.args[0] for call in qmp.call_args_list],
                                 ["query-status", "system_powerdown"])

    def test_forced_stop_is_failure(self):
        stop = threading.Event()
        stop.set()
        with patch.object(runtime.subprocess, "Popen") as popen:
            popen.return_value.poll.return_value = None
            popen.return_value.returncode = None
            with patch.object(runtime, "qmp") as qmp:
                with self.assertRaisesRegex(RuntimeError, "deadline"):
                    runtime.supervise(["fixture"], {}, 0, self.data, stop)
                self.assertEqual([call.args[0] for call in qmp.call_args_list],
                                 ["system_powerdown", "quit"])
            popen.return_value.wait.assert_called_once_with(timeout=5)

    def test_guest_must_pass_readiness_before_startup_deadline(self):
        with patch.object(runtime.subprocess, "Popen") as popen:
            popen.return_value.poll.return_value = None
            popen.return_value.returncode = None
            with patch.object(runtime, "qmp") as qmp:
                with self.assertRaisesRegex(RuntimeError, "guest readiness deadline"):
                    runtime.supervise(
                        ["fixture"], {}, 1, self.data, threading.Event(),
                        ready_check=lambda: (False, "endpoint unavailable"),
                        ready_timeout=0,
                    )
                self.assertEqual(
                    [call.args[0] for call in qmp.call_args_list],
                    ["query-status", "quit"],
                )


class Packaging(unittest.TestCase):
    def test_same_repository_app_and_block_use_separate_root_manifests(self):
        work = ROOT / ".work"
        work.mkdir(exist_ok=True)
        original = (ROOT / "balena.yml").read_bytes()
        with tempfile.TemporaryDirectory(dir=work, prefix="package-listings-") as directory:
            for kind in ("app", "block"):
                with self.subTest(kind=kind):
                    target = Path(directory) / kind
                    subprocess.run([
                        "ruby", str(ROOT / "scripts/package-marketplace.rb"),
                        "--kind", kind, "--repository",
                        "https://github.com/blackoutsecure/anyvm-balena-poc",
                        "--output", str(target),
                    ], check=True, capture_output=True)
                    manifest = json.loads(subprocess.check_output([
                        "ruby", "-ryaml", "-rjson", "-e",
                        "puts JSON.generate(YAML.safe_load(File.read(ARGV.fetch(0))))",
                        str(target / "balena.yml"),
                    ]))
                    self.assertEqual(manifest["type"], "sw.block" if kind == "block" else "sw.application")
                    self.assertEqual(manifest["data"]["defaultDeviceType"], "generic-aarch64")
                    self.assertEqual(manifest["assets"]["repository"]["data"]["url"],
                                     "https://github.com/blackoutsecure/anyvm-balena-poc")
                    self.assertRegex(manifest["assets"]["logo"]["data"]["url"],
                                     r"/[0-9a-f]{40}/logo\.png$")
                    self.assertEqual((target / "logo.png").read_bytes(), (ROOT / "logo.png").read_bytes())
                    if kind == "block":
                        self.assertNotIn("post-provisioning", manifest)
                        self.assertNotIn("joinable", manifest)
                        self.assertNotIn("applicationEnvironmentVariables", manifest["data"])
                        self.assertIn("AnyVM Runtime Block", manifest["name"])
                    else:
                        self.assertIn("post-provisioning", manifest)
                        self.assertIn("applicationEnvironmentVariables", manifest["data"])
        self.assertEqual((ROOT / "balena.yml").read_bytes(), original)

    def test_manifest_check_rejects_stale_generated_listing(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory)
            shutil.copyfile(ROOT / "balena.yml", target / "balena.yml")
            command = [
                "ruby", "-r", str(ROOT / "scripts/marketplace-manifests.rb"), "-e",
                "MarketplaceManifests.sync(ARGV.fetch(0), check: ARGV.fetch(1) == 'check')",
                str(target),
            ]
            subprocess.run(command + ["write"], check=True, capture_output=True)
            subprocess.run(command + ["check"], check=True, capture_output=True)
            block = target / "balena-block.yml"
            block.write_text(block.read_text().replace("sw.block", "sw.application"))
            result = subprocess.run(command + ["check"], capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("balena-block.yml is stale", result.stderr)

    def test_export_is_self_contained_and_never_overwrites(self):
        work = ROOT / ".work"
        work.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=work, prefix="package-test-") as directory:
            for guest in ("freebsd", "anyvm"):
                for kind in ("app", "block"):
                    destination = Path(directory) / (guest + "-" + kind)
                    command = [
                        "ruby", str(ROOT / "scripts/package-marketplace.rb"),
                        "--runtime", guest, "--kind", kind,
                        "--repository", "https://github.com/blackoutsecure/anyvm-lab",
                        "--output", str(destination),
                    ]
                    subprocess.run(command, check=True, capture_output=True)
                    self.assertTrue((destination / "docker-compose.yml").is_file())
                    self.assertTrue((destination / "logo.svg").is_file())
                    if guest == "anyvm":
                        readme = (destination / "README.md").read_text()
                        self.assertIn("## Quick start", readme)
                        self.assertIn("--set ANYVM_MEMORY_MB=768", readme)
                        self.assertIn("No guest is bundled or automatically installed.", readme)
                        self.assertIn("The file is not auto-imported.", readme)
                        self.assertNotIn("#{", readme)
                        self.assertTrue((destination / "Dockerfile.anyvm.template").is_file())
                        self.assertTrue((destination / "scripts/anyvm-profile.py").is_file())
                        self.assertTrue((destination / "scripts/anyvm-health.py").is_file())
                        helper = [sys.executable, str(destination / "scripts/anyvm-profile.py")]
                        for option in ("--variables", "--balena-context"):
                            subprocess.run(helper + [option], check=True, capture_output=True)
                    manifest = (destination / "balena.yml").read_text()
                    self.assertIn("sw.block" if kind == "block" else "sw.application", manifest)
                    logo = "logo.png" if guest == "anyvm" else "logo.svg"
                    self.assertIn(f"raw.githubusercontent.com/blackoutsecure/anyvm-lab/main/{logo}", manifest)
                    device_type = "generic-aarch64" if guest == "anyvm" else "generic-amd64"
                    self.assertIn(f"defaultDeviceType: {device_type}\n", manifest)
                    if kind == "app":
                        self.assertIn(f"&defaultDeviceType={device_type})",
                                      (destination / "README.md").read_text())
                    before = manifest
                    result = subprocess.run(command, capture_output=True, text=True)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("output exists", result.stderr)
                    self.assertEqual((destination / "balena.yml").read_text(), before)

    def test_export_rejects_wrong_repository_or_unsafe_output(self):
        for repository, destination in (
                ("https://token@github.com/org/repo", ".work/no-export"),
                ("https://github.com/org/repo", "README.md")):
            result = subprocess.run(
                ["ruby", str(ROOT / "scripts/package-marketplace.rb"), "--repository", repository,
                 "--output", destination],
                capture_output=True, text=True, cwd=ROOT,
            )
            self.assertNotEqual(result.returncode, 0)

    def test_legacy_export_requires_a_separate_balena_source(self):
        result = subprocess.run([
            "ruby", str(ROOT / "scripts/package-marketplace.rb"), "--runtime", "freebsd",
            "--repository", "https://github.com/blackoutsecure/anyvm-balena-poc",
            "--output", ".work/no-export",
        ], cwd=ROOT, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("separate source", result.stderr)

    def test_export_cannot_follow_a_symlink(self):
        work = ROOT / ".work"
        work.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=work, prefix="package-link-") as directory:
            link = Path(directory) / "link"
            target = Path(directory) / "target"
            target.mkdir()
            link.symlink_to(target, target_is_directory=True)
            result = subprocess.run(
                ["ruby", str(ROOT / "scripts/package-marketplace.rb"),
                 "--repository", "https://github.com/blackoutsecure/anyvm-lab",
                 "--output", str(link / "must-not-exist")],
                capture_output=True, text=True,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse((target / "must-not-exist").exists())

    def test_exports_advertise_only_their_pinned_host_architecture(self):
        work = ROOT / ".work"
        work.mkdir(exist_ok=True)
        inventory = json.loads((ROOT / "tests/balena-device-types.json").read_text())
        with tempfile.TemporaryDirectory(dir=work, prefix="package-arm-") as directory:
            for option, arch in (("amd64", "amd64"), ("arm64", "aarch64")):
                with self.subTest(arch=arch):
                    target = Path(directory) / arch
                    subprocess.run(
                        ["ruby", str(ROOT / "scripts/package-marketplace.rb"),
                         "--arch", option, "--repository", "https://github.com/example/anyvm-app",
                         "--output", str(target)],
                        capture_output=True, check=True,
                    )
                    manifest = json.loads(subprocess.check_output(
                        ["ruby", "-ryaml", "-rjson", "-e",
                         "puts JSON.generate(YAML.safe_load(File.read(ARGV.fetch(0))))",
                         str(target / "balena.yml")]))
                    self.assertEqual(manifest["data"]["defaultDeviceType"], f"generic-{arch}")
                    self.assertCountEqual(manifest["data"]["supportedDeviceTypes"], inventory[arch])
                    self.assertIn(f"ANYVM_GUEST_ARCH: {arch}",
                                  (target / "docker-compose.yml").read_text())
                    self.assertTrue((target / "container/install-anyvm-packages.sh").is_file())

    @unittest.skipUnless(shutil.which("qemu-img"), "qemu-img not installed")
    def test_profile_helper_reports_image_identity_and_rejects_backing(self):
        with tempfile.TemporaryDirectory() as directory:
            base, overlay = (Path(directory) / name for name in ("base.qcow2", "overlay.qcow2"))
            subprocess.run(["qemu-img", "create", "-q", "-f", "qcow2", str(base), "1M"], check=True)
            command = [
                sys.executable, str(ROOT / "scripts/anyvm-profile.py"), str(base),
                "--os", "freebsd", "--release", "15.1", "--arch", "aarch64",
                "--url", "https://images.example.org/approved.qcow2",
                "--set", "ANYVM_MEMORY_MB=768",
                "--set", "ANYVM_FORWARD_PORTS=tcp:18081:8080",
            ]
            result = subprocess.run(command, capture_output=True, text=True, check=True)
            variables = dict(line.split("=", 1) for line in result.stdout.splitlines())
            self.assertEqual(variables["ANYVM_BASE_SHA512"], hashlib.sha512(base.read_bytes()).hexdigest())
            self.assertEqual(variables["ANYVM_BASE_SIZE"], str(base.stat().st_size))
            self.assertEqual(variables["ANYVM_GUEST_ARCH"], "aarch64")
            self.assertEqual(runtime.config(variables)["memory"], 768)
            self.assertEqual(variables["ANYVM_FORWARD_PORTS"], "tcp:18081:8080")
            subprocess.run(["qemu-img", "create", "-q", "-f", "qcow2", "-F", "qcow2",
                            "-b", str(base), str(overlay)], check=True)
            command[2] = str(overlay)
            result = subprocess.run(command, capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("standalone", result.stderr)


if __name__ == "__main__":
    unittest.main()
