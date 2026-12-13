import re
from pathlib import Path
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "container"))
from anyvm_catalog import CATALOG, VARIABLES


def headings(markdown):
    return {
        re.sub(r"[^\w -]", "", text.lower()).replace(" ", "-")
        for text in re.findall(r"^#{1,6} (.+)$", markdown, re.MULTILINE)
    }


class DocumentationContract(unittest.TestCase):
    def test_readme_covers_each_supported_variable_and_guest(self):
        readme = (ROOT / "README.md").read_text()
        names = re.findall(r"^\| `(ANYVM_[A-Z0-9_]+)` \|", readme, re.MULTILINE)
        self.assertEqual(len(names), len(set(names)), "duplicate variable rows")
        self.assertEqual(set(names), set(VARIABLES))
        guest_section = readme.split("## Supported guests\n", 1)[1]
        guest_table = re.split(r"^#{2,3} ", guest_section, maxsplit=1, flags=re.MULTILINE)[0]
        rows = [row.split("|")[1:-1] for row in guest_table.splitlines()
                if row.startswith("| `")]
        self.assertEqual(len(rows), len(CATALOG))
        selectors = set()
        for selector, identity, amd64, aarch64, tcg in rows:
            match = re.fullmatch(r"\s*`([^`]+)`(?:\[\^[\w-]+\])?\s*", selector)
            self.assertIsNotNone(match, selector)
            guest = match.group(1)
            self.assertNotIn(guest, selectors)
            selectors.add(guest)
            expected_identity, expected_kvm, expected_tcg = CATALOG[guest]
            self.assertEqual(
                identity.strip(),
                f"[`{expected_identity}`](https://anyvm.org/docs/guests.html#{guest}) · "
                f"[builder](https://github.com/anyvm-org/{guest}-builder)",
            )
            for value, arch in ((amd64, "x86_64"), (aarch64, "aarch64")):
                self.assertEqual(value.strip(), "✅" if arch in expected_kvm else "❌")
            self.assertEqual(set(re.findall(r"`([^`]+)`", tcg)), set(expected_tcg))
        self.assertEqual(selectors, set(CATALOG))

    def test_readme_local_links_and_marketplace_anchors_resolve(self):
        canonical = "https://github.com/blackoutsecure/anyvm-balena-poc"
        for relative in ("README.md", "examples/hello-world/README.md",
                         "pocs/balena-actions-runner/README.md", "labs/freebsd/README.md"):
            path = ROOT / relative
            content = path.read_text()
            for target in re.findall(r"!?\[[^\]\n]*\]\(([^)\s]+)\)", content):
                with self.subTest(path=relative, target=target):
                    if "://" in target:
                        continue
                    file, _, anchor = target.partition("#")
                    destination = (path.parent / file).resolve() if file else path
                    self.assertTrue(destination.is_relative_to(ROOT))
                    self.assertTrue(destination.is_file(), f"missing {destination}")
                    if anchor:
                        self.assertIn(anchor, headings(destination.read_text()))
        manifest = (ROOT / "balena.yml").read_text()
        for anchor in re.findall(re.escape(canonical) + r"#([a-z0-9-]+)", manifest):
            self.assertIn(anchor, headings((ROOT / "README.md").read_text()))


if __name__ == "__main__":
    unittest.main()
