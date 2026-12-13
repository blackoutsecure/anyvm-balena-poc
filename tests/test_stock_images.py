import hashlib
import importlib.util
import io
import json
import lzma
from pathlib import Path
import shutil
import tempfile
import threading
import unittest
from unittest.mock import patch

from stock_acceptance import debian_booted


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("stock_runtime", ROOT / "container/anyvm.py")
runtime = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runtime)
images = __import__("anyvm_images")


def settings(**overrides):
    return dict(ANYVM_ENABLE_EXPERIMENTAL="1", ANYVM_OS="debian",
                ANYVM_GUEST_ARCH="amd64", **overrides)


class StockImages(unittest.TestCase):
    def test_stock_boot_detection_handles_serial_colors_without_accepting_partial_boot(self):
        banner = "Debian GNU/Linux 13 localhost ttyAMA0"
        target = "Reached target \x1b[0;1;39mmulti-user.target\x1b[0m - Multi-User System."
        self.assertTrue(debian_booted(target + "\n" + banner))
        self.assertTrue(debian_booted(banner + "\nlocalhost login:"))
        self.assertFalse(debian_booted(banner))
        self.assertFalse(debian_booted(target))
        self.assertFalse(debian_booted("Ubuntu 26.04 localhost login:"))

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name).resolve()
        self.upstream = self.directory / "upstream.py"
        self.upstream.write_text("DEFAULT_BUILDER_VERSIONS = {'debian': '2.0.0'}\n")
        self.prefix = "https://github.com/anyvm-org/debian-builder/releases/download/v2.0.0/"
        self.cfg = runtime.config(settings())
        self.entries = [
            {"release": "12", "tag": "12", "arch": "x86_64", "build": True, "desktop": False},
            {"release": "13", "tag": "13", "arch": "x86_64", "build": True, "desktop": False},
            {"release": "14", "tag": "14-aarch64", "arch": "aarch64", "build": True, "desktop": False},
            {"release": "99-xfce", "tag": "99-xfce", "arch": "x86_64", "build": True, "desktop": True},
        ]
        self.assets = [self.asset(name) for name in (
            "releases.json", "debian-12.qcow2.xz", "debian-13.qcow2.xz",
            "debian-14-aarch64.qcow2.xz", "debian-99-xfce.qcow2.xz")]

    def asset(self, name):
        return {"name": name, "size": 4, "digest": "sha256:" + "a" * 64,
                "browser_download_url": self.prefix + name}

    def select(self, cfg=None):
        responses = [{"tag_name": "v2.0.0", "assets": self.assets},
                     {"os": "debian", "releases": self.entries}]
        with patch.object(images, "read_json", side_effect=responses) as fetch:
            selected = images.select_image(cfg or self.cfg, self.upstream)
        self.assertIn("/releases/tags/v2.0.0", fetch.call_args_list[0].args[0])
        return selected

    def test_selector_needs_no_image_or_release_and_keeps_native_architecture(self):
        self.assertEqual(self.cfg["image_source"], "stock")
        selected = self.select()
        self.assertEqual((selected["release"], selected["arch"]), ("13", "x86_64"))
        selected = self.select(dict(self.cfg, arch="aarch64"))
        self.assertEqual((selected["release"], selected["arch"]), ("14", "aarch64"))
        self.assertEqual(self.select(dict(self.cfg, release="12"))["release"], "12")
        with self.assertRaisesRegex(ValueError, "no stock image"):
            self.select(dict(self.cfg, arch="i386"))
        self.entries = [entry for entry in self.entries if entry["desktop"]]
        self.assertEqual(self.select()["release"], "99-xfce")

    def test_stock_images_fail_closed_without_published_integrity_or_expected_url(self):
        for field, value in (("digest", None), ("digest", "sha256:short"),
                             ("browser_download_url", "https://other.example/image"),
                             ("size", -1), ("size", True)):
            with self.subTest(field=field, value=value):
                original = self.assets[2][field]
                self.assets[2][field] = value
                try:
                    with self.assertRaisesRegex(ValueError, "published SHA-256"):
                        self.select()
                finally:
                    self.assets[2][field] = original
        self.assets.append(self.asset("debian-13.qcow2.xz.2"))
        with self.assertRaisesRegex(ValueError, "missing archive part"):
            self.select()

    def test_download_checks_each_archive_part_and_cleans_failed_acquisition(self):
        payload = b"good"
        asset = {"name": "disk.xz", "url": self.prefix + "disk.xz",
                 "size": len(payload), "sha256": hashlib.sha256(payload).hexdigest()}
        target = self.directory / "archive"
        with patch.object(images, "open_url", return_value=io.BytesIO(b"evil")):
            with self.assertRaisesRegex(ValueError, "checksum mismatch"):
                images.download_archive([asset], target, threading.Event())
        target.unlink()
        with patch.object(images, "open_url", return_value=io.BytesIO(payload + b"!")):
            with self.assertRaisesRegex(ValueError, "exceeded its published size"):
                images.download_archive([asset], target, threading.Event())
        with patch.object(images, "open_url", return_value=io.BytesIO(b"{}")):
            with self.assertRaisesRegex(ValueError, "index checksum mismatch"):
                images.read_json(self.prefix + "releases.json", sha256="0" * 64)

    @unittest.skipUnless(shutil.which("xz"), "xz is required for archive acquisition")
    def test_verified_image_is_cached_without_updates_and_selection_changes_preserve_it(self):
        base = b"stand-in for a guest disk"
        archive = lzma.compress(base)
        selected = {"os": "debian", "arch": "x86_64", "release": "13", "builder": "2.0.0",
                    "assets": [{"name": "debian-13.qcow2.xz", "url": self.prefix + "debian-13.qcow2.xz",
                                "size": len(archive), "sha256": hashlib.sha256(archive).hexdigest()}]}
        cache = self.directory / "stock-image"
        with patch.object(images, "select_image", return_value=selected), \
                patch.object(images, "open_url", return_value=io.BytesIO(archive)):
            resolved = images.acquire(self.cfg, cache, self.upstream, threading.Event())
        self.assertEqual((resolved["release"], resolved["size"]), ("13", len(base)))
        self.assertEqual(resolved["sha512"], hashlib.sha512(base).hexdigest())
        with patch.object(images, "select_image") as select:
            self.assertEqual(images.acquire(self.cfg, cache, self.upstream, threading.Event()), resolved)
            select.assert_not_called()
        with self.assertRaisesRegex(ValueError, "selection changed"):
            images.acquire(dict(self.cfg, os="freebsd"), cache, self.upstream, threading.Event())
        self.assertEqual((cache / "base.qcow2").read_bytes(), base)

    def test_partial_custom_settings_still_require_the_complete_custom_contract(self):
        for fields in ({"ANYVM_BASE_URL": "https://images.example/image.qcow2"},
                       {"ANYVM_BASE_SHA512": "a" * 128}, {"ANYVM_BASE_SIZE": "1"}):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                runtime.config(dict(settings(), **fields))

    def test_stock_health_uses_actual_qmp_status_not_guest_http(self):
        (self.directory / "active-state.json").write_text(json.dumps({"directory": str(self.directory)}))
        with patch.object(runtime, "DATA", self.directory), \
                patch.object(runtime, "qmp", return_value={"return": {"status": "running"}}) as qmp, \
                patch.object(runtime, "guest_readiness") as http:
            healthy, detail = runtime.health(self.cfg)
            self.assertTrue(healthy)
            self.assertIn("not checked", detail)
            http.assert_not_called()
            qmp.assert_called_once_with("query-status", self.directory)
            qmp.return_value = {"return": {"status": "paused"}}
            self.assertFalse(runtime.health(self.cfg)[0])


if __name__ == "__main__":
    unittest.main()
