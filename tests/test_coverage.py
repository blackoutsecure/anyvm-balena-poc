import copy
import importlib.util
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from coverage_matrix import BALENA_DEVICES, HOSTS, matrix, scenarios, summary
from upstream_coverage import adapter_coverage, compare, parse_coverage, verify_release


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("coverage_runtime", ROOT / "container/anyvm.py")
runtime = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runtime)


class CoverageContracts(unittest.TestCase):
    def test_native_runners_cover_every_admissible_catalog_tuple(self):
        for host in HOSTS:
            cases = scenarios(host)
            keys = {(guest, arch, mode) for guest, arch, mode, _, _ in cases}
            self.assertEqual(len(keys), len(cases))
            for guest in runtime.GUESTS:
                for arch in runtime.QEMU_BINARIES:
                    self.assertEqual((guest, arch, "kvm") in keys,
                                     arch == host and arch in runtime.GUEST_ARCHITECTURES[guest])
                    self.assertEqual((guest, arch, "tcg") in keys,
                                     arch in runtime.EMULATED_GUEST_ARCHITECTURES[guest]
                                     and (host == "x86_64" or arch == host))
            for guest, arch, mode, overrides, release in cases:
                cfg = runtime.config(dict(
                    overrides, ANYVM_ENABLE_EXPERIMENTAL="1", ANYVM_OS=guest,
                    ANYVM_GUEST_ARCH=arch, ANYVM_ACCELERATION=mode, ANYVM_RELEASE=release,
                    ANYVM_BASE_URL="https://example.org/guest.qcow2",
                    ANYVM_BASE_SIZE="1", ANYVM_BASE_SHA512="0" * 128,
                ))
                self.assertEqual((cfg["os"], cfg["arch"], cfg["acceleration"]), (guest, arch, mode))

    def test_every_mapped_guest_requires_its_exact_readiness_identity(self):
        pairs = {(guest, arch) for guest, arch, _, _, _ in scenarios("x86_64")}
        with patch.object(runtime.urllib.request, "build_opener") as opener:
            response = opener.return_value.open.return_value.__enter__.return_value
            response.status = 200
            for guest, arch in pairs:
                cfg = {"os": guest, "arch": arch}
                payload = {"status": "ready", "guest_os": runtime.GUEST_NAMES[guest],
                           "architecture": runtime.GUEST_ARCH_NAMES[arch]}
                response.read.return_value = json.dumps(payload).encode()
                self.assertEqual(runtime.guest_readiness(cfg), (True, "ready"), (guest, arch))
                response.read.return_value = json.dumps(dict(payload, guest_os="wrong OS")).encode()
                self.assertFalse(runtime.guest_readiness(cfg)[0], (guest, arch))

    def test_new_or_missing_balena_devices_require_a_reviewed_runner_mapping(self):
        devices = BALENA_DEVICES["amd64"] + BALENA_DEVICES["aarch64"]
        runners = matrix(devices)["include"]
        self.assertEqual({(row["balena_arch"], row["image_arch"]) for row in runners},
                         {("amd64", "amd64"), ("aarch64", "arm64")})
        for changed in (devices + ["new-device"], devices[:-1], devices + devices[:1],
                        devices + BALENA_DEVICES["armv7hf"]):
            with self.assertRaisesRegex(ValueError, "device types changed"):
                matrix(changed)

    def test_summary_rejects_missing_or_unexecuted_guest_contracts(self):
        report = {"host_arch": "aarch64", "complete": True, "cases": [
            {"guest": guest, "arch": arch, "acceleration": mode,
             "status": "passed", "paused": mode == "tcg"}
            for guest, arch, mode, _, _ in scenarios("aarch64")
        ]}
        self.assertIn("not hardware tests", summary(report))
        for changed in (dict(report, complete=False),
                        dict(report, cases=report["cases"][1:])):
            with self.assertRaisesRegex(ValueError, "incomplete"):
                summary(changed)
        changed = copy.deepcopy(report)
        for row in changed["cases"]:
            row["paused"] = False
        with self.assertRaisesRegex(ValueError, "paused-emulator"):
            summary(changed)


class UpstreamDrift(unittest.TestCase):
    def test_html_matrix_tracks_filled_cells_and_normalizes_the_guest_selector(self):
        html = (
            '<span class="axis">x86_64</span><span class="axis">aarch64</span>'
            '<div class="cov-band" data-os="dragonfly"><span>DragonFlyBSD</span>'
            '<span class="cov-cell on"></span><span class="cov-cell"></span></div>'
        )
        expected = {"columns": ["x86_64", "aarch64"], "guests": {"dragonflybsd": ["x86_64"]}}
        self.assertEqual(parse_coverage(html), expected)
        for invalid in ("<html>no matrix</html>", html + html,
                        html.replace('<span class="cov-cell"></span>', "")):
            with self.assertRaises(ValueError):
                parse_coverage(invalid)

    def test_changes_to_upstream_guests_or_architectures_require_review(self):
        expected = json.loads((ROOT / "tests/upstream-coverage.json").read_text())
        self.assertEqual(set(expected["guests"]), set(runtime.GUESTS))
        compare(expected, copy.deepcopy(expected))
        added = copy.deepcopy(expected)
        added["guests"]["freebsd"].append("sparc64")
        removed = copy.deepcopy(expected)
        removed["guests"].pop("riscos")
        columns = copy.deepcopy(expected)
        columns["columns"].append("newarch")
        for changed in (added, removed, columns):
            with self.assertRaisesRegex(ValueError, "changed"):
                compare(expected, changed)

    def test_every_upstream_cell_is_configurable_or_explicitly_rejected(self):
        expected = json.loads((ROOT / "tests/upstream-coverage.json").read_text())
        for guest, arch, mapped, _ in adapter_coverage(expected):
            env = dict(
                ANYVM_ENABLE_EXPERIMENTAL="1", ANYVM_OS=guest,
                ANYVM_GUEST_ARCH=arch, ANYVM_ACCELERATION="tcg",
                ANYVM_RELEASE=runtime.EMULATED_RELEASES.get((guest, arch), "1.0"),
                ANYVM_BASE_URL="https://example.org/guest.qcow2",
                ANYVM_BASE_SIZE="1", ANYVM_BASE_SHA512="0" * 128,
            )
            with self.subTest(guest=guest, arch=arch, mapped=mapped):
                if mapped:
                    self.assertEqual(runtime.config(env)["arch"], arch)
                else:
                    with self.assertRaises(ValueError):
                        runtime.config(env)

    def test_release_changes_or_replaced_assets_do_not_silently_update_the_pin(self):
        digest = "a" * 64
        dockerfile = f"RUN echo '{digest}  /opt/balena-anyvm/upstream.py'"
        release = {"tag_name": "v" + runtime.UPSTREAM_VERSION,
                   "assets": [{"name": "anyvm.py", "digest": "sha256:" + digest}]}
        verify_release(release, dockerfile)
        with self.assertRaisesRegex(ValueError, "remains pinned"):
            verify_release(dict(release, tag_name="v99.0.0"), dockerfile)
        with self.assertRaisesRegex(ValueError, "digest"):
            verify_release(dict(release, assets=[]), dockerfile)
        with self.assertRaisesRegex(ValueError, "digest"):
            verify_release(release, dockerfile.replace(digest, "b" * 64))


if __name__ == "__main__":
    unittest.main()
