#!/usr/bin/env bash
set -eu

ROOT="${1:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"

python3 - "$ROOT" <<'PY'
import hashlib
import json
import lzma
import os
import pathlib
import shlex
import stat
import subprocess
import sys
import tempfile

root = pathlib.Path(sys.argv[1])
environment = {key: value for key, value in os.environ.items()
               if not key.startswith(("POC_", "BALENA_"))}
with tempfile.TemporaryDirectory(prefix="freebsd-image-prepare-") as directory:
    directory = pathlib.Path(directory)
    cache, run = directory / "cache", directory / "run"
    cache.mkdir()
    base = directory / "fixture.qcow2"
    subprocess.run(["qemu-img", "create", "-q", "-f", "qcow2", str(base), "16M"], check=True)
    data = base.read_bytes()
    compressed = lzma.compress(data)
    filename = "FreeBSD-fixture.qcow2.xz"
    (cache / filename).write_bytes(compressed)
    metadata = "a name with \"quotes\", $(false), and\nnewlines"
    env = {
        **environment,
        "POC_CACHE_DIR": str(cache),
        "POC_RUN_DIR": str(run),
        "POC_FREEBSD_IMAGE_FILENAME": filename,
        "POC_FREEBSD_IMAGE_SHA512": hashlib.sha512(compressed).hexdigest(),
        "POC_FREEBSD_IMAGE_SIZE": str(len(compressed)),
        "POC_FREEBSD_BASE_IMAGE_SHA512": hashlib.sha512(data).hexdigest(),
        "POC_FREEBSD_BASE_IMAGE_SIZE": str(len(data)),
        "POC_GUEST_METADATA": "1",
        "BALENA_APP_NAME": metadata,
        "BALENA_DEVICE_UUID": "test-device",
        "BALENA_API_KEY": "test-only-do-not-copy",
        "UNRELATED_VALUE": "test-only-do-not-copy-either",
    }

    def prepare(extra=None):
        result = subprocess.run(
            [str(root / "scripts/prepare-image.sh")],
            env={**env, **(extra or {})}, capture_output=True, text=True,
        )
        if result.returncode:
            raise SystemExit(result.stderr)
        return json.loads(result.stdout)

    result = prepare()
    if result["base_image_sha512"] != hashlib.sha512(data).hexdigest():
        raise SystemExit("fixture base identity changed")
    seed = (run / "cidata-source/user-data").read_text()
    delimiter = "BALENA_CONTEXT_JSON"
    context = json.loads(seed.split(f"<<'{delimiter}'\n", 1)[1].split(f"\n{delimiter}", 1)[0])
    if context != {"BALENA_APP_NAME": metadata, "BALENA_DEVICE_UUID": "test-device"}:
        raise SystemExit(f"metadata allowlist/escaping failed: {context}")
    if "test-only-do-not-copy" in seed:
        raise SystemExit("unapproved environment data leaked into seed")
    subprocess.run(["sh", "-n", str(run / "cidata-source/user-data")], check=True)
    target = directory / "guest-context.json"
    fragment = seed[seed.index("\ncat > /var/db/freebsd-balena-poc/balena.json"):]
    subprocess.run(
        ["sh", "-eu", "-c", fragment.replace(
            "/var/db/freebsd-balena-poc/balena.json", shlex.quote(str(target)))],
        check=True,
    )
    if json.loads(target.read_text()) != context:
        raise SystemExit("guest metadata was evaluated instead of written literally")
    expected_snapshot = (run / "guest-metadata.json").read_bytes()
    if json.loads(expected_snapshot) != context:
        raise SystemExit("provisioning snapshot was not recorded")
    if stat.S_IMODE(run.stat().st_mode) != 0o700:
        raise SystemExit("new VM state directory must be private")
    disk = (run / "disk.qcow2").read_bytes()
    prepare({"POC_GUEST_METADATA": "0"})
    if (run / "disk.qcow2").read_bytes() != disk:
        raise SystemExit("existing overlay was replaced")
    if delimiter in (run / "cidata-source/user-data").read_text():
        raise SystemExit("disabled metadata remained in seed")
    if (run / "guest-metadata.json").read_bytes() != expected_snapshot:
        raise SystemExit("existing guest metadata snapshot was removed/rewritten")
    prepare({"BALENA_APP_NAME": "changed-service-environment",
             "BALENA_RELEASE_HASH": "different-service-release"})
    if (run / "guest-metadata.json").read_bytes() != expected_snapshot:
        raise SystemExit("service-variable changes rewrote original guest metadata identity")
    (run / "qemu.pid").write_text("0\n")
    # Unsafe special PIDs must never be treated as a process-group target.
    subprocess.run(
        ["bash", "-eu", "-c", 'source "$1/scripts/lib/common.sh"; ! pid_is_valid 0 && ! pid_is_valid 1',
         "pid-test", str(root)],
        env=env, check=True,
    )
print('{"test":"image-prepare-smoke","status":"pass","download":"not-needed","xz":"stdlib","metadata":"allowlisted"}')
PY
