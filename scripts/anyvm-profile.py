#!/usr/bin/env python3
"""Generate non-secret AnyVM service variables for an already reviewed qcow2."""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import platform
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("anyvm_runtime", ROOT / "container/anyvm.py")
runtime = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runtime)
from anyvm_catalog import VARIABLES, canonical_arch, catalog

sys.path.insert(0, str(ROOT / "scripts/lib"))
from balena import context


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path, nargs="?", help="Local reviewed standalone qcow2")
    parser.add_argument("--list", action="store_true", help="List selectable guest profiles")
    parser.add_argument("--variables", action="store_true", help="List accepted variables and their contracts")
    parser.add_argument("--balena-context", action="store_true", help="Print allowlisted balena identity JSON for a provisioning seed")
    parser.add_argument("--host", action="store_true", help="Report container-visible host/KVM facts; not hardware certification")
    parser.add_argument("--json", action="store_true", help="Machine-readable catalog or variable reference")
    parser.add_argument("--url", help="HTTPS URL serving these exact bytes")
    parser.add_argument("--os", choices=runtime.GUESTS)
    parser.add_argument("--release")
    parser.add_argument("--arch", type=canonical_arch, choices=tuple(runtime.QEMU_BINARIES), default="x86_64")
    parser.add_argument("--acceleration", choices=("kvm", "tcg"), default="kvm")
    parser.add_argument("--state-mode", choices=("persistent", "temporary"))
    parser.add_argument("--gic", choices=("host", "2", "3"))
    parser.add_argument("--set", dest="settings", action="append", default=[], metavar="ANYVM_NAME=VALUE",
                        help="Add an optional adapter variable; repeat for more settings")
    args = parser.parse_args()
    if args.list or args.variables or args.balena_context or args.host:
        if sum((args.list, args.variables, args.balena_context, args.host)) != 1:
            parser.error("choose only one reference command")
        if (args.image or args.url or args.os or args.release or args.arch != "x86_64"
                or args.gic is not None or args.state_mode is not None or args.settings):
            parser.error("reference commands cannot be combined with image or profile options")
        if args.host:
            print(json.dumps({
                "system": platform.system(),
                "architecture": canonical_arch(platform.machine()),
                "balena_device_type": os.environ.get("BALENA_DEVICE_TYPE", ""),
                "kvm_mapped": Path("/dev/kvm").is_char_device(),
                "kvm_accessible": os.access("/dev/kvm", os.R_OK | os.W_OK),
            }, sort_keys=True))
        elif args.balena_context:
            print(json.dumps(context(os.environ), sort_keys=True))
        elif args.variables:
            values = {name: {"default": default, "contract": contract}
                      for name, (default, contract) in VARIABLES.items()}
            if args.json:
                print(json.dumps(values, indent=2))
            else:
                for name, item in values.items():
                    print(f"{name}\t{item['default']}\t{item['contract']}")
        elif args.json:
            print(json.dumps(catalog(args.acceleration), indent=2))
        else:
            for guest, item in catalog(args.acceleration).items():
                detail = item["blocked"] or ", ".join(item["architectures"])
                print(f"{guest}\t{item['identity']}\t{detail}")
        return 0
    if args.json:
        parser.error("--json requires --list or --variables")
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
        variables = {
            "ANYVM_ENABLE_EXPERIMENTAL": "1",
            "ANYVM_OS": args.os,
            "ANYVM_RELEASE": args.release,
            "ANYVM_GUEST_ARCH": args.arch,
            "ANYVM_ACCELERATION": args.acceleration,
            "ANYVM_BASE_URL": args.url,
            "ANYVM_BASE_SIZE": str(args.image.stat().st_size),
            "ANYVM_BASE_SHA512": runtime.sha512_file(args.image),
        }
        if args.arch == "aarch64":
            variables["ANYVM_ARM_GIC"] = args.gic or ("3" if args.acceleration == "tcg" else "host")
        elif args.gic is not None:
            raise ValueError("--gic is only applicable to aarch64")
        if args.state_mode is not None:
            variables["ANYVM_STATE_MODE"] = args.state_mode
        for setting in args.settings:
            name, separator, value = setting.partition("=")
            if not separator or name not in VARIABLES:
                raise ValueError("--set requires a supported ANYVM_NAME=VALUE; see --variables")
            if name in variables or name == "ANYVM_VER":
                raise ValueError(f"{name} is already generated, duplicated or build-pinned; use its profile option")
            if any(character in value for character in "\r\n\0"):
                raise ValueError("--set values must be single-line text without NUL")
            variables[name] = value
        runtime.config(variables)
        for key, value in variables.items():
            print(f"{key}={value}")
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
