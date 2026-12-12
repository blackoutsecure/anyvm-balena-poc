from http.client import HTTPSConnection
from contextlib import closing
import base64
import importlib.util
import json
import os
from pathlib import Path
import shutil
import ssl
import subprocess
import tempfile
import threading
import unittest


ROOT = Path(__file__).resolve().parents[1]
APPLICATION = ROOT.parents[1]
SPEC = importlib.util.spec_from_file_location("hardware", ROOT / "scripts/hardware-sidecar.py")
hardware = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(hardware)
GUEST_SPEC = importlib.util.spec_from_file_location("guest_config", ROOT / "scripts/guest-config.py")
guest = importlib.util.module_from_spec(GUEST_SPEC)
GUEST_SPEC.loader.exec_module(guest)


class HardwareConfig(unittest.TestCase):
    def test_disabled_default_and_bounded_stream(self):
        with self.assertRaisesRegex(ValueError, "disabled"):
            hardware.configuration({})
        for key, bad in (("POC_HW_PORT", "443"), ("POC_HW_TIMEOUT", "11"),
                         ("POC_HW_MAX_BYTES", "4097"), ("POC_HW_METADATA", "yes"),
                         ("POC_HW_DEVICE", "/etc/passwd")):
            with self.assertRaises(ValueError):
                hardware.configuration({"POC_HW_ENABLE": "1", key: bad})
        self.assertIsNone(hardware.configuration({
            "POC_HW_ENABLE": "1", "BALENA_APP_NAME": "not-opted-in",
        })["metadata"])
        self.assertEqual(hardware.read_device({
            "device": "/dev/zero", "timeout": 1, "max_bytes": 3,
        }), "AAAA")
        with self.assertRaises(OSError):
            hardware.read_device({"device": "/dev/null", "timeout": 1, "max_bytes": 3})
        for env in (
                {"POC_HW_URL": "https://hardware:8443"},
                {"POC_HW_GUEST_TLS_DIR": "/missing", "POC_HW_URL": "http://hardware"},
                {"POC_HW_GUEST_TLS_DIR": "/missing", "POC_HW_URL": "https://key@hardware"},
                {"POC_HW_GUEST_TLS_DIR": "/missing", "POC_HW_URL": "https://hardware?token=x"}):
            with self.assertRaises(ValueError):
                guest.configuration(env)

    def test_freebsd_source_export_can_include_disabled_sidecar_without_credentials(self):
        if not shutil.which("ruby"):
            self.skipTest("Ruby required for source export")
        (APPLICATION / ".work").mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=APPLICATION / ".work") as directory:
            output = Path(directory) / "export"
            subprocess.run([
                "ruby", str(APPLICATION / "scripts/package-marketplace.rb"), "--runtime", "freebsd",
                "--kind", "app", "--hardware-sidecar", "--repository",
                "https://github.com/example/freebsd-lab", "--output", str(output),
            ], check=True, stdout=subprocess.DEVNULL)
            subprocess.run(["ruby", "-ryaml", "-e",
                            's=YAML.safe_load(File.read(ARGV[0])).fetch("services");'
                            'abort unless s.keys.sort == ["freebsd","hardware"];'
                            'abort unless s["hardware"]["environment"]["POC_HW_ENABLE"] == "0"',
                            str(output / "docker-compose.yml")], check=True)
            for name in ("labs/freebsd/scripts/state.py", "scripts/lib/balena.py",
                         "labs/freebsd/scripts/hardware-sidecar.py",
                         "labs/freebsd/config/cloud-init/hardware-client.sh"):
                self.assertTrue((output / name).is_file())
            self.assertFalse(list(output.rglob("*.key")))


@unittest.skipUnless(shutil.which("openssl"), "OpenSSL required for local mTLS fixtures")
class HardwareTLS(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temp.name)

        def openssl(*args):
            subprocess.run(["openssl", *args], check=True, cwd=cls.root,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        openssl("req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
                "-nodes", "-keyout", "ca.key", "-out", "ca.pem", "-days", "1",
                "-subj", "/CN=Disposable-Test-CA",
                "-addext", "basicConstraints=critical,CA:TRUE",
                "-addext", "keyUsage=critical,keyCertSign,cRLSign")
        for name, usage in (("server", "serverAuth"), ("client", "clientAuth")):
            openssl("req", "-new", "-newkey", "ec", "-pkeyopt",
                    "ec_paramgen_curve:prime256v1", "-nodes", "-keyout", f"{name}.key",
                    "-out", f"{name}.csr", "-subj", f"/CN={name}")
            (cls.root / "extensions").write_text(
                f"extendedKeyUsage={usage}\nsubjectAltName=DNS:localhost\n")
            openssl("x509", "-req", "-in", f"{name}.csr", "-CA", "ca.pem",
                    "-CAkey", "ca.key", "-CAcreateserial", "-out", f"{name}.crt",
                    "-days", "1", "-extfile", "extensions")
            (cls.root / f"{name}.key").chmod(0o600)
        cfg = hardware.configuration({
            "POC_HW_ENABLE": "1", "POC_HW_METADATA": "1", "POC_HW_TIMEOUT": "1",
            "BALENA_APP_NAME": 'test "name"', "UNRELATED_SECRET": "never-forward",
            "POC_HW_CA_FILE": str(cls.root / "ca.pem"),
            "POC_HW_CERT_FILE": str(cls.root / "server.crt"),
            "POC_HW_KEY_FILE": str(cls.root / "server.key"),
        })
        cls.server = hardware.Server(("127.0.0.1", 0), cfg)
        cls.thread = threading.Thread(target=cls.server.serve_forever)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()
        cls.temp.cleanup()

    def connection(self, authenticated=True):
        context = ssl.create_default_context(cafile=str(self.root / "ca.pem"))
        if authenticated:
            context.load_cert_chain(str(self.root / "client.crt"), str(self.root / "client.key"))
        return closing(HTTPSConnection(
            "localhost", self.server.server_port, context=context, timeout=3))

    def test_mutual_tls_and_allowlisted_metadata(self):
        with self.connection() as connection:
            connection.request("GET", "/v1/metadata")
            response = connection.getresponse()
            self.assertEqual(response.status, 200)
            self.assertEqual(json.loads(response.read()), {
                "schema": 1, "metadata": {"BALENA_APP_NAME": 'test "name"'},
            })
        with self.connection(authenticated=False) as connection:
            with self.assertRaises((ssl.SSLError, ConnectionError)):
                connection.request("GET", "/v1/metadata")
                connection.getresponse().read()

    def test_only_enabled_read_only_endpoints_are_available(self):
        for method, path, body, expected in (
                ("GET", "/v1/stream", None, 404),
                ("GET", "/v1/metadata?path=/etc/passwd", None, 404),
                ("POST", "/v1/metadata", None, 501),
                ("GET", "/v1/metadata", b"body", 400)):
            with self.subTest(method=method, path=path), self.connection() as connection:
                connection.request(method, path, body=body)
                response = connection.getresponse()
                self.assertEqual(response.status, expected)
                response.read()

    def test_guest_seed_contains_only_the_explicit_client_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            output, snapshot = Path(directory) / "user-data", Path(directory) / "snapshot"
            output.write_text("#!/bin/sh\n")
            guest.render(output, snapshot, True, {
                "POC_HW_GUEST_TLS_DIR": str(self.root),
                "POC_HW_URL": "https://hardware:8443",
                "BALENA_SUPERVISOR_API_KEY": "fixture-must-not-be-copied",
            })
            data = output.read_text()
            payloads = [part.split("\nPOC_CLIENT_IDENTITY", 1)[0]
                        for part in data.split("<<'POC_CLIENT_IDENTITY'\n")[1:]]
            self.assertEqual([base64.b64decode(value) for value in payloads], [
                (self.root / name).read_bytes() for name in ("ca.pem", "client.crt", "client.key")
            ] + [b"https://hardware:8443\n"])
            self.assertNotIn("fixture-must-not-be-copied", data)
            self.assertNotIn(base64.b64encode((self.root / "ca.key").read_bytes()).decode(), data)
            subprocess.run(["sh", "-n", str(output)], check=True)
