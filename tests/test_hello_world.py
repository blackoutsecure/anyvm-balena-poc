import importlib.util
import json
from pathlib import Path
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import build_opener, ProxyHandler


ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


example = load("hello_world", "examples/hello-world/server.py")
runtime = load("example_runtime", "container/anyvm.py")


class HelloWorldContract(unittest.TestCase):
    def test_emulated_guest_readiness_matches_guest_not_host(self):
        for arch in ("riscv64", "powerpc64", "ppc64le"):
            with self.subTest(arch=arch):
                guest = "debian" if arch == "ppc64le" else "freebsd"
                server = example.create_server(("127.0.0.1", 0), runtime.GUEST_NAMES[guest], arch)
                worker = threading.Thread(target=server.serve_forever, daemon=True)
                worker.start()
                try:
                    with patch.object(runtime, "READINESS_HOST_PORT", server.server_address[1]):
                        self.assertTrue(runtime.guest_readiness({"os": guest, "arch": arch})[0])
                        self.assertFalse(runtime.guest_readiness({"os": guest, "arch": "x86_64"})[0])
                finally:
                    server.shutdown()
                    worker.join()
                    server.server_close()

    def test_endpoints_and_adapter_readiness(self):
        server = example.create_server(("127.0.0.1", 0), "FreeBSD", "amd64")
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        port = server.server_address[1]
        opener = build_opener(ProxyHandler({}))
        try:
            with opener.open(f"http://127.0.0.1:{port}/", timeout=2) as response:
                self.assertEqual(json.load(response), {
                    "status": "ready", "guest_os": "FreeBSD", "architecture": "amd64",
                })
            with opener.open(f"http://127.0.0.1:{port}/hello", timeout=2) as response:
                self.assertEqual(response.read(), b"Hello from AnyVM on balena!\n")
            with self.assertRaises(HTTPError) as error:
                opener.open(f"http://127.0.0.1:{port}/missing", timeout=2)
            self.assertEqual(error.exception.code, 404)
            with patch.object(runtime, "READINESS_HOST_PORT", port):
                self.assertTrue(runtime.guest_readiness({"os": "freebsd", "arch": "x86_64"})[0])
                self.assertFalse(runtime.guest_readiness({"os": "debian", "arch": "x86_64"})[0])
                self.assertFalse(runtime.guest_readiness({"os": "freebsd", "arch": "aarch64"})[0])
        finally:
            server.shutdown()
            worker.join()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
