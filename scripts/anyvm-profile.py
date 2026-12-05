#!/usr/bin/env python3
"""Generate non-secret AnyVM service variables for an already reviewed qcow2."""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("anyvm_runtime", ROOT / "container/anyvm.py")
runtime = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runtime)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path, nargs="?", help="Local reviewed standalone qcow2")
    parser.add_argument("--list", action="store_true", help="List selectable guest profiles")
    parser.add_argument("--url", help="HTTPS URL serving these exact bytes")
    parser.add_argument("--os", choices=runtime.GUESTS)
    parser.add_argument("--release")
    parser.add_argument("--arch", choices=tuple(runtime.QEMU_BINARIES), default="x86_64")
    parser.add_argument("--acceleration", choices=("kvm", "tcg"), default="kvm")
    parser.add_argument("--gic", choices=("host", "2", "3"))
    args = parser.parse_args()
    if args.list:
        if args.image or args.url or args.os or args.release or args.arch != "x86_64" or args.gic is not None:
            parser.error("--list cannot be combined with image or profile options")
        catalog = runtime.GUEST_ARCHITECTURES if args.acceleration == "kvm" else runtime.EMULATED_GUEST_ARCHITECTURES
        for guest in runtime.GUESTS:
            print(f"{guest}\t{runtime.GUEST_NAMES[guest]}\t{', '.join(catalog[guest])}")
        return 0
    if not all((args.image, args.url, args.os, args.release)):
        parser.error("image, --url, --os, and --release are required unless --list is used")
    try:
        info = subprocess.run(
            ["qemu-img", "info", "--output=json", str(args.image)],
            check=True, capture_output=True, text=True,
        )
        metadata = json.loads(info.stdout)
        if (metadata.get("format") != "qcow2"
                or "backing-filename" in metadata
                or "full-backing-filename" in metadata
                or metadata.get("format-specific", {}).get("data", {}).get("data-file")):
            raise ValueError("image must be standalone qcow2 without an external backing/data file")
        digest = hashlib.sha512()
        with args.image.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
        variables = {
            "ANYVM_ENABLE_EXPERIMENTAL": "1",
            "ANYVM_OS": args.os,
            "ANYVM_RELEASE": args.release,
            "ANYVM_GUEST_ARCH": args.arch,
            "ANYVM_ACCELERATION": args.acceleration,
            "ANYVM_BASE_URL": args.url,
            "ANYVM_BASE_SIZE": str(args.image.stat().st_size),
            "ANYVM_BASE_SHA512": digest.hexdigest(),
        }
        if args.arch == "aarch64":
            variables["ANYVM_ARM_GIC"] = args.gic or ("3" if args.acceleration == "tcg" else "host")
        elif args.gic is not None:
            raise ValueError("--gic is only applicable to aarch64")
        runtime.config(variables)
        for key, value in variables.items():
            print(f"{key}={value}")
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
