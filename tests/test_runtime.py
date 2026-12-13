import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("runtime", ROOT / "container/anyvm.py")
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
        "-cpu", "host,kvm=on,+invtsc,pmu=off",
        "-netdev", "user,id=net0,ipv6=off",
        "-monitor", "none",
        "-qmp", "unix:/data/qmp.sock,server=on,wait=off",
        "-display", "none",
    ]


class RuntimeContract(unittest.TestCase):
    def test_native_headless_command_is_validated_before_direct_launch(self):
        cfg = runtime.config(settings())
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)
            args = upstream_arguments()
            args[args.index("-qmp") + 1] = f"unix:{data}/qmp.sock,server=on,wait=off"
            command = ["/usr/bin/qemu-system-x86_64"] + args
            result = subprocess.CompletedProcess([], 0, "upstream log\n" + json.dumps({"qemu": command}), "")
            with patch.object(runtime.subprocess, "run", return_value=result) as run:
                normalized = runtime.qemu_command(cfg, data / "disk.qcow2", {}, data)
            self.assertEqual(normalized[0], command[0])
            self.assertNotIn("-chardev", normalized)
            self.assertEqual(normalized[normalized.index("-serial") + 1], "stdio")
            cli = run.call_args.args[0]
            self.assertIn("--dry-run", cli)
            for flag in ("--serial", "--mon", "--ssh-port", "--vnc"):
                self.assertEqual(cli[cli.index(flag) + 1], "off")
            self.assertNotIn("--console", cli)
            for bad in (
                ["/tmp/unreviewed-qemu"] + args,
                ["/usr/bin/qemu-system-aarch64"] + args,
                [],
            ):
                result.stdout = json.dumps({"qemu": bad})
                with patch.object(runtime.subprocess, "run", return_value=result):
                    with self.assertRaisesRegex(ValueError, "pinned system emulator"):
                        runtime.qemu_command(cfg, data / "disk.qcow2", {}, data)
            result.returncode, result.stderr = 1, "firmware is missing"
            with patch.object(runtime.subprocess, "run", return_value=result):
                with self.assertRaisesRegex(RuntimeError, "firmware is missing"):
                    runtime.qemu_command(cfg, data / "disk.qcow2", {}, data)

    def test_seed_is_verified_and_locked_to_profile(self):
        digest = hashlib.sha512(b"seed").hexdigest()
        cfg = runtime.config(settings(ANYVM_SEED_PATH="/run/anyvm-seed/config.iso",
                                      ANYVM_SEED_SHA512=digest))
        cli = runtime.launch_command(cfg, Path("/data/disk.qcow2"))
        self.assertEqual(cli[cli.index("--seed") + 1], cfg["seed"])
        for overrides in (
            {"ANYVM_SEED_PATH": "/data/disk.qcow2", "ANYVM_SEED_SHA512": digest},
            {"ANYVM_SEED_PATH": "/run/anyvm-seed/../host.iso", "ANYVM_SEED_SHA512": digest},
            {"ANYVM_SEED_PATH": "/run/anyvm-seed/config.iso"},
            {"ANYVM_SEED_SHA512": digest},
        ):
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                runtime.config(settings(**overrides))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            seed = root / "seed.iso"
            seed.write_bytes(b"seed")
            runtime.verify_seed(dict(cfg, seed=str(seed)), root)
            seed.write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "checksum"):
                runtime.verify_seed(dict(cfg, seed=str(seed)), root)
            link = root / "link.iso"
            link.symlink_to(seed)
            with self.assertRaisesRegex(ValueError, "regular file"):
                runtime.verify_seed(dict(cfg, seed=str(link)), root)
            data = root / "data"
            data.mkdir()
            plain = runtime.config(settings())
            (data / "profile.json").write_text(json.dumps({key: plain[key] for key in ("os", "release", "sha512", "size")}))
            (data / "disk.qcow2").write_bytes(b"sentinel")
            with patch.object(runtime, "verify_seed"):
                with self.assertRaisesRegex(ValueError, "profile changed"):
                    runtime.prepare(cfg, data)
            self.assertEqual((data / "disk.qcow2").read_bytes(), b"sentinel")

    def test_dry_run_firmware_is_persistent_and_cannot_escape_state(self):
        cfg = runtime.config(settings())
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)
            path = data / "runtime/freebsd/vars.fd"
            args = ["-drive", f"if=pflash,format=raw,file={path}"]
            runtime.prepare_firmware(args, cfg, data)
            self.assertEqual(path.stat().st_size, 4 * 1024**2)
            path.write_bytes(b"persistent variables")
            runtime.prepare_firmware(args, cfg, data)
            self.assertEqual(path.read_bytes(), b"persistent variables")
            outside = data / "outside.fd"
            with self.assertRaisesRegex(ValueError, "runtime directory"):
                runtime.prepare_firmware(["-drive", f"if=pflash,format=raw,file={outside}"], cfg, data)
            path.unlink()
            path.symlink_to(outside)
            with self.assertRaisesRegex(ValueError, "runtime directory"):
                runtime.prepare_firmware(args, cfg, data)
            self.assertFalse(outside.exists())
            escaped = data / "escaped"
            escaped.mkdir()
            linked = data / "linked"
            linked.mkdir()
            (linked / "runtime").symlink_to(escaped, target_is_directory=True)
            with self.assertRaisesRegex(ValueError, "runtime directory"):
                runtime.prepare_firmware(
                    ["-drive", f"if=pflash,format=raw,file={linked}/runtime/vars.fd"], cfg, linked
                )
            self.assertEqual(list(escaped.iterdir()), [])

    def test_incomplete_firmware_copy_is_not_reused_after_restart(self):
        cfg = runtime.config(settings(ANYVM_GUEST_ARCH="aarch64"))
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)
            path = data / "runtime/freebsd/vars.fd"
            template = data / "template.fd"
            template.write_bytes(b"firmware template")
            args = ["-drive", f"if=pflash,format=raw,file={path}"]

            def interrupted_copy(source, target):
                target.write(source.read(4))
                raise OSError("interrupted firmware copy")

            with patch.dict(runtime.FIRMWARE, aarch64=("../unused", template)):
                with patch.object(runtime.shutil, "copyfileobj", side_effect=interrupted_copy):
                    with self.assertRaisesRegex(OSError, "interrupted firmware copy"):
                        runtime.prepare_firmware(args, cfg, data)
                self.assertEqual(list(path.parent.iterdir()), [])
                runtime.prepare_firmware(args, cfg, data)
            self.assertEqual(path.read_bytes(), template.read_bytes())

    def test_incompatible_persistent_flash_is_preserved_and_not_booted(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)
            path = data / "runtime/vars.fd"
            path.parent.mkdir()
            template = data / "template.fd"
            template.write_bytes(b"firmware template")
            path.write_bytes(b"truncated")
            args = ["-drive", f"if=pflash,format=raw,file={path}"]
            with patch.dict(runtime.FIRMWARE, aarch64=("../unused", template)):
                with self.assertRaisesRegex(ValueError, "pinned flash size"):
                    runtime.prepare_firmware(args, {"arch": "aarch64"}, data)
                self.assertEqual(path.read_bytes(), b"truncated")
                variables = b"v" * len(template.read_bytes())
                path.write_bytes(variables)
                runtime.prepare_firmware(args, {"arch": "aarch64"}, data)
                self.assertEqual(path.read_bytes(), variables)

    def test_temporary_state_rejects_missing_tmpfs_before_touching_volume(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory) / "data"
            with (patch.object(runtime, "DATA", data),
                  patch.object(runtime, "TEMP_STATE", Path(directory)),
                  patch.object(runtime, "require_host"),
                  patch.dict(os.environ, settings(ANYVM_STATE_MODE="temporary"), clear=True)):
                self.assertEqual(runtime.main(), 78)
            self.assertFalse(data.exists())

    def test_temporary_state_requires_tmpfs_at_the_exact_mount_point(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            path = root / "anyvm-state"
            mounts = root / "mountinfo"
            path.mkdir()
            with patch.object(Path, "is_mount", return_value=True):
                for target, filesystem in ((root, "tmpfs"), (path, "ext4"), (path, "tmpfs")):
                    with self.subTest(target=target, filesystem=filesystem):
                        mounts.write_text(f"10 1 0:1 / {target} rw - {filesystem} none rw\n")
                        if target == path and filesystem == "tmpfs":
                            runtime.require_tmpfs(path, mounts)
                        else:
                            with self.assertRaisesRegex(PermissionError, "explicit tmpfs"):
                                runtime.require_tmpfs(path, mounts)

    def test_reference_commands_are_offline_and_do_not_export_credentials(self):
        helper = [sys.executable, str(ROOT / "scripts/anyvm-profile.py")]
        env = dict(os.environ, **{
            "BALENA_DEVICE_TYPE": "raspberrypi3-64",
            "BALENA_API_KEY": "fixture-only",
            "BALENA_SUPERVISOR_API_KEY": "fixture-only",
            "CUSTOM_SECRET": "fixture-only",
        })
        result = subprocess.run(helper + ["--balena-context"], env=env,
                                capture_output=True, text=True, check=True)
        context = json.loads(result.stdout)
        self.assertEqual(context.get("BALENA_DEVICE_TYPE"), "raspberrypi3-64")
        self.assertNotIn("BALENA_API_KEY", context)
        self.assertNotIn("BALENA_SUPERVISOR_API_KEY", context)
        self.assertNotIn("CUSTOM_SECRET", context)
        variables = json.loads(subprocess.run(helper + ["--variables", "--json"],
                               capture_output=True, text=True, check=True).stdout)
        self.assertIn("ANYVM_SEED_PATH", variables)
        self.assertEqual(variables["ANYVM_STATE_MODE"]["default"], "persistent")
        self.assertEqual(runtime.config(settings())["state_mode"], "persistent")
        self.assertNotIn("ANYVM_QEMU_ARGS", variables)
        guests = json.loads(subprocess.run(helper + ["--list", "--json", "--acceleration", "tcg"],
                            capture_output=True, text=True, check=True).stdout)
        self.assertEqual(guests["reactos"]["architectures"], ["i386"])
        self.assertTrue(guests["riscos"]["blocked"])
        self.assertEqual(guests["riscos"]["architectures"], [])

    def test_architecture_aliases_and_implicit_management_forward_rejection(self):
        for alias, expected in (("arm64", "aarch64"), ("amd64", "x86_64")):
            with self.subTest(alias=alias):
                self.assertEqual(runtime.config(settings(ANYVM_GUEST_ARCH=alias))["arch"], expected)
        self.assertEqual(runtime.config(settings(ANYVM_OS="reactos", ANYVM_GUEST_ARCH="i386",
                                               ANYVM_ACCELERATION="tcg"))["arch"], "i386")
        args = upstream_arguments()
        args[args.index("-netdev") + 1] += ",hostfwd=tcp:127.0.0.1:10022-:22"
        with self.assertRaisesRegex(ValueError, "implicit network forwards"):
            runtime.normalize_qemu(args, {})

    def test_emulation_is_explicit_and_keeps_resource_limits(self):
        with self.assertRaises(ValueError):
            runtime.config(settings(ANYVM_GUEST_ARCH="riscv64"))
        cfg = runtime.config(settings(ANYVM_GUEST_ARCH="riscv64", ANYVM_ACCELERATION="tcg"))
        self.assertEqual((cfg["acceleration"], cfg["cpus"], cfg["readiness_timeout"]), ("tcg", 1, 3600))
        for overrides in (
            {"ANYVM_ACCELERATION": "auto"},
            {"ANYVM_GUEST_ARCH": "sparc64", "ANYVM_ACCELERATION": "tcg"},
            {"ANYVM_GUEST_ARCH": "aarch64", "ANYVM_ACCELERATION": "tcg", "ANYVM_ARM_GIC": "host"},
            {"ANYVM_ACCELERATION": "tcg", "ANYVM_CPUS": "3"},
            {"ANYVM_ACCELERATION": "tcg", "ANYVM_MEMORY_MB": "2049"},
            {"ANYVM_OS": "debian", "ANYVM_GUEST_ARCH": "riscv64", "ANYVM_ACCELERATION": "tcg", "ANYVM_RELEASE": "12"},
        ):
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                runtime.config(settings(**overrides))
        with patch.object(runtime.platform, "system", return_value="Linux"):
            with patch.object(runtime.platform, "machine", return_value="aarch64"):
                with self.assertRaisesRegex(PermissionError, "Linux x86_64"):
                    runtime.require_host(cfg)
            with patch.object(runtime.platform, "machine", return_value="x86_64"):
                with patch.object(runtime, "require_kvm", side_effect=AssertionError("TCG must not require KVM")):
                    with patch.object(Path, "is_file", return_value=True):
                        runtime.require_host(cfg)

    def test_tcg_contract_never_silently_falls_back(self):
        args = upstream_arguments()
        args[args.index("-machine") + 1] = "pc,accel=tcg,hpet=off"
        args[args.index("-cpu") + 1] = "max"
        with self.assertRaisesRegex(ValueError, "native KVM"):
            runtime.normalize_qemu(args, {})
        normalized = runtime.normalize_qemu(args, {"ANYVM_ACCELERATION": "tcg"})
        self.assertIn("pc,accel=tcg,hpet=off", normalized)
        self.assertEqual(normalized[normalized.index("-monitor") + 1], "none")
        with self.assertRaisesRegex(ValueError, "explicit TCG"):
            runtime.normalize_qemu(upstream_arguments(), {"ANYVM_ACCELERATION": "tcg"})

    def test_changing_acceleration_preserves_existing_volume(self):
        cfg = runtime.config(settings())
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)
            (data / "profile.json").write_text(json.dumps({key: cfg[key] for key in ("os", "release", "sha512", "size")}))
            (data / "disk.qcow2").write_bytes(b"sentinel")
            with self.assertRaisesRegex(ValueError, "profile changed"):
                runtime.prepare(runtime.config(settings(ANYVM_ACCELERATION="tcg")), data)
            self.assertEqual((data / "disk.qcow2").read_bytes(), b"sentinel")

    def test_guest_architecture_defaults_to_native_and_rejects_unknown(self):
        env = settings()
        del env["ANYVM_GUEST_ARCH"]
        for machine, expected in (("x86_64", "x86_64"), ("amd64", "x86_64"),
                                  ("aarch64", "aarch64"), ("arm64", "aarch64")):
            with self.subTest(machine=machine), patch.object(runtime.platform, "machine", return_value=machine):
                self.assertEqual(runtime.config(env)["arch"], expected)
        with patch.object(runtime.platform, "machine", return_value="armv7l"):
            with self.assertRaisesRegex(ValueError, "ANYVM_GUEST_ARCH"):
                runtime.config(env)

    def test_disabled_and_invalid_image_inputs_fail_closed(self):
        with self.assertRaises(PermissionError):
            runtime.config({})
        for overrides in (
            {"ANYVM_BASE_URL": "http://images.example.org/disk"},
            {"ANYVM_BASE_URL": "https://images.example.org/disk?token=secret"},
            {"ANYVM_BASE_SHA512": "invalid"},
            {"ANYVM_BASE_SIZE": "0"},
        ):
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                runtime.config(settings(**overrides))

    def test_default_qemu_control_and_readiness_stay_private(self):
        command = runtime.normalize_qemu(upstream_arguments(), {})
        self.assertNotIn("-chardev", command)
        self.assertEqual(command[command.index("-monitor") + 1], "none")
        self.assertEqual(command[command.index("-qmp") + 1],
                         "unix:/data/qmp.sock,server=on,wait=off")
        self.assertEqual(command[command.index("-netdev") + 1],
                         "user,id=net0,ipv6=off,hostfwd=tcp:127.0.0.1:18080-:8080")

    def test_virtio_graphics_are_replaced_without_changing_other_devices(self):
        x86 = upstream_arguments() + [
            "-vga", "virtio", "-global", "virtio-vga.xres=1280",
            "-global", "virtio-vga.yres=800", "-device", "virtio-net-pci,netdev=net0",
        ]
        command = runtime.normalize_qemu(x86, {})
        self.assertEqual(command[command.index("-vga") + 1], "std")
        self.assertIn("VGA.xres=1280", command)
        self.assertIn("VGA.yres=800", command)
        self.assertIn("virtio-net-pci,netdev=net0", command)
        self.assertFalse(any("virtio-vga" in arg for arg in command))

        arm = upstream_arguments()
        arm[arm.index("-machine") + 1] = "virt,accel=tcg,gic-version=3"
        arm[arm.index("-cpu") + 1] = "max"
        arm += ["-device", "virtio-gpu-pci", "-global", "virtio-gpu-pci.xres=1280",
                "-global", "virtio-gpu-pci.yres=800"]
        command = runtime.normalize_qemu(arm, {"ANYVM_ACCELERATION": "tcg"}, arch="aarch64")
        self.assertIn("ramfb", command)
        self.assertFalse(any("virtio-gpu" in arg for arg in command))

        existing = upstream_arguments() + ["-vga", "std", "-global", "VGA.xres=1280"]
        self.assertIn("VGA.xres=1280", runtime.normalize_qemu(existing, {}))
        arm[-5] = "ramfb"
        self.assertIn("ramfb", runtime.normalize_qemu(
            arm, {"ANYVM_ACCELERATION": "tcg"}, arch="aarch64"))

    def test_unexpected_virtio_graphics_fail_closed(self):
        for graphics in (
            ["-vga", "virtio,unexpected"],
            ["-device", "virtio-vga"],
            ["-device", "driver=virtio-gpu-device"],
            ["-global", "virtio-vga.unexpected=1"],
            ["-vga"],
        ):
            with self.subTest(graphics=graphics), self.assertRaises(ValueError):
                runtime.normalize_qemu(upstream_arguments() + graphics, {})
        arm = upstream_arguments()
        arm[arm.index("-machine") + 1] = "virt,accel=tcg,gic-version=3"
        with self.assertRaisesRegex(ValueError, "virtio graphics device"):
            runtime.normalize_qemu(
                arm + ["-device", "virtio-gpu-pci,unexpected=on"],
                {"ANYVM_ACCELERATION": "tcg"}, arch="aarch64")

    def test_validated_virtual_device_options_and_diagnostics(self):
        cfg = runtime.config(settings(
            ANYVM_ACCELERATION="tcg", ANYVM_CPU_TYPE="qemu64",
            ANYVM_NETWORK_CARD="e1000e", ANYVM_DISK_INTERFACE="sata",
            ANYVM_DEBUG="1", ANYVM_ENABLE_IPV6="1",
        ))
        command = runtime.launch_command(cfg, Path("/data/disk.qcow2"))
        for option, value in (("--cpu-type", "qemu64"), ("--nc", "e1000e"), ("--disktype", "sata")):
            self.assertEqual(command[command.index(option) + 1], value)
        self.assertIn("--debug", command)
        self.assertIn("--enable-ipv6", command)
        for overrides in (
            {"ANYVM_CPU_TYPE": "host"},
            {"ANYVM_CPU_TYPE": "max"},
            {"ANYVM_NETWORK_CARD": "e1000,romfile=/tmp/untrusted"},
            {"ANYVM_GUEST_ARCH": "aarch64", "ANYVM_DISK_INTERFACE": "ide"},
            {"ANYVM_ACCELERATION": "tcg", "ANYVM_GUEST_ARCH": "riscv64", "ANYVM_CPU_TYPE": "max"},
            {"ANYVM_DEBUG": "yes"},
            {"ANYVM_ENABLE_IPV6": "true"},
            {"ANYVM_QEMU_ARGS": "-net nic"},
            {"ANYVM_VNC": "yes"},
            {"ANYVM_VER": "latest"},
        ):
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                runtime.config(settings(**overrides))

    def test_application_forward_protocols_and_ipv6_are_explicit(self):
        env = {"ANYVM_FORWARD_PORTS": "18081:8080,tcp:1053:53,udp:1053:53", "ANYVM_ENABLE_IPV6": "1"}
        command = runtime.normalize_qemu(upstream_arguments(), env)
        self.assertEqual(command[command.index("-netdev") + 1],
                         "user,id=net0,ipv6=on,hostfwd=tcp:127.0.0.1:18081-:8080,"
                         "hostfwd=tcp:127.0.0.1:1053-:53,hostfwd=udp:127.0.0.1:1053-:53,"
                         "hostfwd=tcp:127.0.0.1:18080-:8080")
        for forward in ("udp:10022:22", "udp:10023:23", "udp:18080:80",
                        "1053:53,tcp:1053:53", "udp:1053:53,udp:1053:53", "sctp:1053:53"):
            with self.subTest(forward=forward), self.assertRaises(ValueError):
                runtime.forwards({"ANYVM_FORWARD_PORTS": forward})

    def test_virtual_device_change_preserves_existing_profile(self):
        cfg = runtime.config(settings())
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)
            (data / "profile.json").write_text(json.dumps({key: cfg[key] for key in ("os", "release", "sha512", "size")}))
            (data / "disk.qcow2").write_bytes(b"sentinel")
            with self.assertRaisesRegex(ValueError, "profile changed"):
                runtime.prepare(runtime.config(settings(ANYVM_NETWORK_CARD="e1000")), data)
            self.assertEqual((data / "disk.qcow2").read_bytes(), b"sentinel")

    def test_x86_pmu_compatibility_preserves_other_features(self):
        command = runtime.normalize_qemu(upstream_arguments(), {})
        self.assertEqual(command[command.index("-cpu") + 1], "host,kvm=on,+invtsc")

    def test_unapproved_management_forwards_are_rejected(self):
        for forward in ("10022:22", "10023:23", "18080:80"):
            with self.subTest(forward=forward), self.assertRaises(ValueError):
                runtime.forwards({"ANYVM_FORWARD_PORTS": forward})

    def test_guest_readiness_requires_matching_identity(self):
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
            self.assertTrue(runtime.guest_readiness(cfg)[0])
            payload["architecture"] = "arm64"
            self.assertFalse(runtime.guest_readiness(cfg)[0])
            cfg = runtime.config(settings(ANYVM_OS="rockylinux", ANYVM_GUEST_ARCH="aarch64"))
            payload.update(guest_os="Rocky Linux", architecture="arm64")
            self.assertTrue(runtime.guest_readiness(cfg)[0])
            payload["guest_os"] = "rockylinux"
            self.assertFalse(runtime.guest_readiness(cfg)[0])

    def test_guest_catalog_architecture_and_identity(self):
        for guest, name in runtime.GUEST_NAMES.items():
            for arch in runtime.GUEST_ARCHITECTURES[guest]:
                with self.subTest(guest=guest, arch=arch):
                    cfg = runtime.config(settings(ANYVM_OS=guest, ANYVM_GUEST_ARCH=arch))
                    self.assertEqual(cfg["os"], guest)
                    self.assertTrue(name)
        for guest, arch in (("haiku", "aarch64"), ("reactos", "x86_64"), ("riscos", "aarch64")):
            with self.subTest(guest=guest, arch=arch), self.assertRaises(ValueError):
                runtime.config(settings(ANYVM_OS=guest, ANYVM_GUEST_ARCH=arch))

    def test_changed_profile_preserves_existing_disk(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)
            (data / "profile.json").write_text(json.dumps({"os": "other"}))
            (data / "disk.qcow2").write_bytes(b"sentinel")
            with self.assertRaisesRegex(ValueError, "profile changed"):
                runtime.prepare(runtime.config(settings()), data)
            self.assertEqual((data / "disk.qcow2").read_bytes(), b"sentinel")

    def test_graceful_stop_requires_acpi_and_clean_qemu_exit(self):
        stop = threading.Event()
        stop.set()
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)
            with patch.object(runtime.subprocess, "Popen") as popen:
                popen.return_value.poll.side_effect = [None, 0, 0]
                popen.return_value.returncode = 0
                with patch.object(runtime, "qmp") as qmp:
                    self.assertEqual(runtime.supervise(["fixture"], {}, 1, data, stop), 0)
                    qmp.assert_called_once_with("system_powerdown", data)

    def test_unexpected_process_exit_is_not_success(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)
            with patch.object(runtime.subprocess, "Popen") as popen:
                popen.return_value.poll.return_value = 0
                popen.return_value.returncode = 0
                with patch.object(runtime, "qmp") as qmp:
                    with self.assertRaisesRegex(RuntimeError, "unexpected AnyVM exit"):
                        runtime.supervise(["fixture"], {}, 1, data)
                    qmp.assert_called_once_with("quit", data)

    def test_profile_list_matches_runtime_selectors(self):
        helper = ROOT / "scripts/anyvm-profile.py"
        result = subprocess.run(
            [sys.executable, str(helper), "--list"],
            check=True, capture_output=True, text=True,
        )
        self.assertEqual(
            result.stdout.splitlines(),
            [f"{guest}\t{runtime.GUEST_NAMES[guest]}\t"
             f"{runtime.BLOCKED_GUESTS.get(guest) or ', '.join(runtime.GUEST_ARCHITECTURES[guest])}"
             for guest in runtime.GUESTS],
        )
        missing = subprocess.run([sys.executable, str(helper)], capture_output=True, text=True)
        self.assertNotEqual(missing.returncode, 0)
        self.assertIn("image, --url, --os, and --release are required", missing.stderr)


if __name__ == "__main__":
    unittest.main()
