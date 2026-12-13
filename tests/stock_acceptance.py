#!/usr/bin/env python3
"""Boot unmodified AnyVM Debian images through the selector-only runtime."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import time


def debian_booted(logs):
    plain = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", logs)
    return ("Debian GNU/Linux 13" in plain and
            ("login:" in plain or "Reached target multi-user.target" in plain))


def docker(*arguments):
    return subprocess.run(["docker", *arguments], capture_output=True, text=True, check=True).stdout


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", required=True)
    parser.add_argument("--architecture", choices=("amd64", "arm64"), required=True)
    parser.add_argument("--timeout", type=int, default=1200)
    parser.add_argument("--report-dir", type=Path)
    args = parser.parse_args()
    if docker("image", "inspect", "--format", "{{.Architecture}}", args.image).strip() != args.architecture:
        parser.error("image architecture must match --architecture")
    if args.report_dir:
        args.report_dir.mkdir(parents=True, exist_ok=True)
    container = docker(
        "create", "--read-only", "--memory", "1536m", "--cpus", "2",
        "--cap-drop", "ALL", "--security-opt", "no-new-privileges:true",
        "--volume", "/data", "--tmpfs", "/tmp:rw,noexec,nosuid,nodev,size=64m",
        "--env", "ANYVM_ENABLE_EXPERIMENTAL=1", "--env", "ANYVM_OS=debian",
        "--env", "ANYVM_ACCELERATION=tcg", "--env", "ANYVM_MEMORY_MB=512",
        "--env", "ANYVM_CPUS=1", args.image,
    ).strip()
    try:
        for boot in (1, 2):
            docker("start", container)
            deadline = time.monotonic() + args.timeout
            while time.monotonic() < deadline:
                details = json.loads(docker("inspect", container))[0]
                result = subprocess.run(
                    ["docker", "logs", "--since", details["State"]["StartedAt"], container],
                    capture_output=True, text=True, check=True)
                logs = result.stdout + result.stderr
                if not details["State"]["Running"]:
                    raise RuntimeError("selector-only VM exited before Debian booted:\n" + logs[-6000:])
                if debian_booted(logs):
                    print(docker("exec", container, "python3", "/opt/balena-anyvm/health.py").strip())
                    selected = json.loads(docker("exec", container, "cat", "/data/stock-image/image.json"))
                    expected_arch = "aarch64" if args.architecture == "arm64" else "x86_64"
                    if (selected["os"], selected["release"], selected["arch"]) != ("debian", "13", expected_arch):
                        raise RuntimeError("the VM did not boot the expected stock Debian image")
                    if boot == 2 and "Downloading AnyVM" in logs:
                        raise RuntimeError("restart downloaded a different image instead of using the cache")
                    if args.report_dir:
                        (args.report_dir / f"stock-boot-{boot}.log").write_text(logs)
                    print(f"PASS: unmodified Debian/{args.architecture} boot {boot}, selector-only", flush=True)
                    break
                time.sleep(2)
            else:
                raise TimeoutError("stock Debian did not reach multi-user boot:\n" + logs[-6000:])
            docker("stop", "--time", "330", container)
            state = json.loads(docker("inspect", container))[0]["State"]
            if state["Running"] or state["ExitCode"] != 0:
                raise RuntimeError("stock Debian did not shut down cleanly")
            print("PASS: stock Debian handled ACPI shutdown", flush=True)
    finally:
        result = subprocess.run(["docker", "logs", container], capture_output=True, text=True, check=True)
        if args.report_dir:
            (args.report_dir / "stock-container.log").write_text(result.stdout + result.stderr)
        docker("rm", "--force", "--volumes", container)


if __name__ == "__main__":
    main()
