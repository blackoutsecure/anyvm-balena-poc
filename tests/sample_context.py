#!/usr/bin/env python3
"""Create a self-contained, private, disposable balena acceptance release."""
import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
import uuid

from prepare_guest import digest


ROOT = Path(__file__).resolve().parents[1]


def create(image, architecture, acceleration, output, run_id, pi3_low_memory=False,
           local_host="amd64", runtime_source=ROOT):
    if not re.fullmatch(r"[a-z0-9]{8,32}", run_id):
        raise ValueError("run ID must contain 8–32 lowercase letters or digits")
    if pi3_low_memory and (architecture != "arm64" or acceleration != "kvm"):
        raise ValueError("the Pi 3 low-memory profile requires ARM64 and KVM")
    if acceleration == "tcg" and local_host == "arm64" and architecture != "arm64":
        raise ValueError("ARM64 hosts only support ARM64 TCG guests")
    if runtime_source != ROOT and acceleration != "tcg":
        raise ValueError("an alternate runtime is allowed only in the offline TCG fixture")
    image = image.resolve(strict=True)
    if output.exists():
        raise FileExistsError(f"refusing to overwrite {output}")
    output.mkdir(parents=True)
    runtime_files = ["container/anyvm.py", "container/anyvm_catalog.py",
                     "scripts/qmp-command.py", "scripts/anyvm-health.py"]
    installer = "container/install-anyvm-packages.sh"
    if (runtime_source / installer).is_file():
        runtime_files.append(installer)
    if (runtime_source / "container/anyvm_images.py").is_file():
        runtime_files.append("container/anyvm_images.py")
    for relative in runtime_files:
        target = output / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(runtime_source / relative, target)
    (output / "tests").mkdir()
    shutil.copyfile(ROOT / "tests/fixture_bootstrap.py", output / "tests/fixture_bootstrap.py")
    shutil.copyfile(image, output / "guest.qcow2")
    subprocess.run([
        "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "365",
        "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost",
        "-keyout", str(output / "localhost.key"), "-out", str(output / "localhost.crt"),
    ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    template = (runtime_source / "Dockerfile.anyvm.template").read_text()
    template += (
        "\nCOPY guest.qcow2 localhost.key localhost.crt /opt/anyvm-acceptance/\n"
        "COPY tests/fixture_bootstrap.py /opt/anyvm-acceptance/bootstrap.py\n"
        "ENV SSL_CERT_FILE=/opt/anyvm-acceptance/localhost.crt\n"
        'ENTRYPOINT ["/usr/bin/python3", "/opt/anyvm-acceptance/bootstrap.py"]\n'
    )
    (output / "Dockerfile.anyvm.template").write_text(template)
    host = architecture if acceleration == "kvm" else local_host
    (output / "Dockerfile.local").write_text(
        template.replace("%%BALENA_ARCH%%", "aarch64" if host == "arm64" else "amd64")
    )
    guest_arch = "x86_64" if architecture == "amd64" else "aarch64"
    volume = "anyvm-sample-" + run_id
    container_memory = "640m" if pi3_low_memory else "1536m"
    guest_memory = "384" if pi3_low_memory else "512"
    device = "    devices:\n      - /dev/kvm:/dev/kvm\n" if acceleration == "kvm" else ""
    sha512 = digest(image)
    compose = f'''version: "2.4"

services:
  anyvm-sample:
    build:
      context: .
      dockerfile: Dockerfile.anyvm.template
    restart: "no"
    read_only: true
    network_mode: "none"
    mem_limit: {container_memory}
    cpu_quota: 200000
    stop_grace_period: 330s
    tmpfs:
      - /tmp:rw,noexec,nosuid,nodev,size=64m
{device}    cap_drop:
      - ALL
    security_opt:
      - no-new-privileges:true
    volumes:
      - {volume}:/data
    environment:
      ANYVM_ENABLE_EXPERIMENTAL: "1"
      ANYVM_OS: "debian"
      ANYVM_RELEASE: "13"
      ANYVM_GUEST_ARCH: "{guest_arch}"
      ANYVM_ACCELERATION: "{acceleration}"
      ANYVM_BASE_URL: "https://localhost:18443/guest.qcow2"
      ANYVM_BASE_SHA512: "{sha512}"
      ANYVM_BASE_SIZE: "{image.stat().st_size}"
      ANYVM_MEMORY_MB: "{guest_memory}"
      ANYVM_CPUS: "1"
      ANYVM_READINESS_TIMEOUT: "1800"
      ANYVM_FORWARD_PORTS: "18081:8080,18082:8081"
      SAMPLE_ARCHITECTURE: "{architecture}"
      SAMPLE_RUN_ID: "{run_id}"

volumes:
  {volume}: {{}}
'''
    (output / "docker-compose.yml").write_text(compose)
    (output / "docker-compose.local.yml").write_text(
        compose.replace("  anyvm-sample:\n", f"  anyvm-sample:\n    platform: linux/{host}\n", 1)
        .replace("dockerfile: Dockerfile.anyvm.template", "dockerfile: Dockerfile.local")
        .replace("    tmpfs:\n", "    tmpfs:\n"
                 "      - /run/anyvm-state:rw,noexec,nosuid,nodev,size=256m,mode=0700\n")
    )
    device_type = "generic-amd64" if architecture == "amd64" else "raspberrypi3-64"
    (output / "balena.yml").write_text(f'''name: AnyVM hello-world acceptance
type: sw.application
version: 0.1.2
description: >-
  Temporary, isolated community-preview fixture for testing the AnyVM adapter
  and guest hello-world service. Not a production image or public App release.
assets:
  repository:
    type: blob.asset
    data:
      url: https://github.com/blackoutsecure/anyvm-balena-poc
  logo:
    type: blob.asset
    data:
      url: https://raw.githubusercontent.com/blackoutsecure/anyvm-balena-poc/ae9cebecca29874d6b3176de628d560c77a535ab/logo.png
data:
  defaultDeviceType: {device_type}
  supportedDeviceTypes:
    - {device_type}
''')
    sample = {
        "run_id": run_id, "architecture": architecture, "acceleration": acceleration,
        "volume": volume,
    }
    if acceleration == "tcg":
        sample["sha512"] = sha512
    if pi3_low_memory:
        sample["memory_profile"] = "pi3-low"
    (output / "sample.json").write_text(json.dumps(sample, sort_keys=True) + "\n")
    print(f"run_id={run_id} volume={volume} architecture={architecture} acceleration={acceleration}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", type=Path, required=True)
    parser.add_argument("--architecture", choices=("amd64", "arm64"), required=True)
    parser.add_argument("--acceleration", choices=("kvm", "tcg"), required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--run-id", default=uuid.uuid4().hex)
    parser.add_argument("--pi3-low-memory", action="store_true",
                        help="use the experimental 384 MiB guest/640 MiB container profile")
    parser.add_argument("--local-host", choices=("amd64", "arm64"), default="amd64",
                        help="Docker host architecture for local TCG (default: amd64)")
    parser.add_argument("--runtime-source", type=Path, default=ROOT,
                        help="trusted App source for an offline upgrade baseline")
    args = parser.parse_args()
    create(args.image, args.architecture, args.acceleration, args.output, args.run_id,
           args.pi3_low_memory, args.local_host, args.runtime_source.resolve(strict=True))


if __name__ == "__main__":
    main()
