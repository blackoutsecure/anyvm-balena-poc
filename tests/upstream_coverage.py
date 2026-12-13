#!/usr/bin/env python3
"""Detect upstream coverage/release drift without executing downloaded code."""
import argparse
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import sys
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "container"))
from anyvm_catalog import BLOCKED_GUESTS, EMULATED_GUEST_ARCHITECTURES, UPSTREAM_VERSION


ROOT = Path(__file__).resolve().parents[1]
COVERAGE_URL = "https://anyvm.org/"
RELEASE_URL = "https://api.github.com/repos/anyvm-org/anyvm/releases/latest"
FOLDED_ARCHITECTURES = {
    ("reactos", "x86_64"): "i386",
    ("riscos", "aarch64"): "armv7",
    ("netbsd", "powerpc64"): "powerpc",
    ("debian", "powerpc64"): "ppc64le",
    ("rockylinux", "powerpc64"): "ppc64le",
    ("almalinux", "powerpc64"): "ppc64le",
    ("ubuntu", "powerpc64"): "ppc64le",
}


def adapter_coverage(snapshot):
    for guest, arches in snapshot["guests"].items():
        for column in arches:
            arch = FOLDED_ARCHITECTURES.get((guest, column), column)
            mapped = arch in EMULATED_GUEST_ARCHITECTURES.get(guest, ())
            reason = BLOCKED_GUESTS.get(guest, "not mapped by the adapter")
            yield guest, arch, mapped, "configuration candidate" if mapped else reason


class CoverageParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.columns = []
        self.guests = {}
        self.guest = None
        self.cells = []
        self.axis = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = attrs.get("class", "").split()
        if tag == "div" and "cov-band" in classes:
            if self.guest is not None:
                raise ValueError("unexpected nested coverage row")
            self.guest = attrs["data-os"]
            self.cells = []
        if tag == "span" and "axis" in classes:
            self.axis = ""
        if tag == "span" and "cov-cell" in classes and self.guest is not None:
            self.cells.append("on" in classes)

    def handle_data(self, data):
        if self.axis is not None:
            self.axis += data

    def handle_endtag(self, tag):
        if tag == "span" and self.axis is not None:
            self.columns.append(self.axis.strip())
            self.axis = None
        if tag == "div" and self.guest is not None:
            guest = "dragonflybsd" if self.guest == "dragonfly" else self.guest
            if guest in self.guests or len(self.cells) != len(self.columns):
                raise ValueError("duplicate or malformed upstream coverage row")
            self.guests[guest] = [arch for arch, enabled in zip(self.columns, self.cells) if enabled]
            self.guest = None

    def result(self):
        if (not self.columns or len(self.columns) != len(set(self.columns))
                or not self.guests or self.guest is not None):
            raise ValueError("upstream coverage matrix is absent or malformed")
        return {"columns": self.columns, "guests": self.guests}


def parse_coverage(html):
    parser = CoverageParser()
    parser.feed(html)
    return parser.result()


def compare(expected, actual):
    if expected["columns"] != actual["columns"]:
        raise ValueError("upstream architecture columns changed; review the adapter and coverage snapshot")
    before = {(guest, arch) for guest, arches in expected["guests"].items() for arch in arches}
    after = {(guest, arch) for guest, arches in actual["guests"].items() for arch in arches}
    added, removed = after - before, before - after
    guests_changed = set(expected["guests"]) != set(actual["guests"])
    if added or removed or guests_changed:
        raise ValueError(f"upstream coverage changed: added={sorted(added)}, removed={sorted(removed)}; "
                         "review mappings, exclusions, fixtures and the coverage snapshot")


def verify_release(release, dockerfile):
    if release["tag_name"] != "v" + UPSTREAM_VERSION:
        raise ValueError(f"upstream released {release['tag_name']}; adapter remains pinned to v{UPSTREAM_VERSION}")
    pins = re.findall(r"echo '([0-9a-f]{64})  /opt/balena-anyvm/upstream.py'", dockerfile)
    assets = [asset for asset in release["assets"] if asset["name"] == "anyvm.py"]
    if len(pins) != 1 or len(assets) != 1 or assets[0].get("digest") != "sha256:" + pins[0]:
        raise ValueError("upstream release asset digest does not match the reviewed Dockerfile pin")


def fetch(url):
    request = urllib.request.Request(url, headers={"User-Agent": "anyvm-balena-coverage"})
    with urllib.request.urlopen(request, timeout=30) as response:
        body = response.read(2 * 1024**2 + 1)
    if len(body) > 2 * 1024**2:
        raise ValueError("upstream coverage response exceeds 2 MiB")
    return body.decode("utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-live", action="store_true")
    args = parser.parse_args()
    expected = json.loads((ROOT / "tests/upstream-coverage.json").read_text())
    if args.check_live:
        compare(expected, parse_coverage(fetch(COVERAGE_URL)))
        verify_release(json.loads(fetch(RELEASE_URL)), (ROOT / "Dockerfile.anyvm.template").read_text())
        print(f"PASS: live upstream matrix unchanged and release v{UPSTREAM_VERSION} matches the reviewed pin")
        print("\n| Upstream guest | Guest architecture | Adapter status |")
        print("| --- | --- | --- |")
        for guest, arch, _, status in adapter_coverage(expected):
            print(f"| {guest} | {arch} | {status} |")
    else:
        print(json.dumps(expected, indent=2))


if __name__ == "__main__":
    main()
