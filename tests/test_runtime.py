import hashlib
import importlib.util
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("runtime", ROOT / "container/anyvm.py")
runtime = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runtime)


def settings(**overrides):
    env = {
        "ANYVM_ENABLE_EXPERIMENTAL": "1",
        "ANYVM_OS": "freebsd",
        "ANYVM_RELEASE": "15.1",
        "ANYVM_BASE_URL": "https://images.example.org/approved.qcow2",
        "ANYVM_BASE_SHA512": hashlib.sha512(b"base").hexdigest(),
        "ANYVM_BASE_SIZE": "4",
    }
    return dict(env, **overrides)


def upstream_arguments():
    return [
        "-chardev", "socket,id=serial0,host=127.0.0.1,port=7000,server=on,wait=off",
        "-serial", "mon:stdio",
        "-machine", "pc,accel=kvm,hpet=off",
        "-cpu", "host,kvm=on,+invtsc,pmu=off",
        "-netdev", "user,id=net0,hostfwd=tcp:192.168.1.2:10022-:22",
        "-monitor", "tcp:127.0.0.1:4444,server,nowait,nodelay",
        "-display", "none",
    ]


class RuntimeContract(unittest.TestCase):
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
                         "user,id=net0,hostfwd=tcp:127.0.0.1:18080-:8080")

    def test_x86_pmu_compatibility_preserves_other_features(self):
        command = runtime.normalize_qemu(upstream_arguments(), {})
        self.assertEqual(command[command.index("-cpu") + 1], "host,kvm=on,+invtsc")

    def test_unapproved_management_forwards_are_rejected(self):
        for forward in ("10022:22", "10023:23", "18080:80"):
            with self.subTest(forward=forward), self.assertRaises(ValueError):
                runtime.forwards({"ANYVM_FORWARD_PORTS": forward})


if __name__ == "__main__":
    unittest.main()
