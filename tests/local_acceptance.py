#!/usr/bin/env python3
"""Check disposable guest persistence, offline restore and temporary state with Docker."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import time
import uuid


def run(*command, capture=False, check=True, timeout=None, input=None):
    return subprocess.run(command, check=check, text=True, timeout=timeout,
                          capture_output=capture, input=input)


def inspect(container):
    return json.loads(run("docker", "inspect", container, capture=True).stdout)[0]


def container_logs(container, tail=None, since=None):
    command = ["docker", "logs"]
    if tail is not None:
        command.extend(["--tail", str(tail)])
    if since is not None:
        command.extend(["--since", since])
    result = run(*command, container, capture=True, check=False)
    return result.stdout + result.stderr


def marker(logs, run_id, boot):
    for line in logs.splitlines():
        if "SAMPLE_ACCEPTANCE " not in line:
            continue
        try:
            data, _ = json.JSONDecoder().raw_decode(line.split("SAMPLE_ACCEPTANCE ", 1)[1])
        except ValueError:
            continue
        if data.get("run") == run_id and data.get("boot") == boot:
            return data
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--context", type=Path, required=True)
    parser.add_argument("--baseline-context", type=Path,
                        help="boot this trusted older sample before restoring its stopped state with the candidate")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--timeout", type=int, default=1800)
    parser.add_argument("--graphics", action="store_true",
                        help="check private VNC pixels from a guest prepared with --graphics")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z0-9]{8,32}", args.run_id):
        parser.error("run ID must contain 8–32 lowercase letters or digits")
    context = args.context.resolve(strict=True)
    baseline = args.baseline_context.resolve(strict=True) if args.baseline_context else context
    upgrade = baseline != context
    sample = json.loads((context / "sample.json").read_text())
    if (sample.get("run_id") != args.run_id or sample.get("acceleration") != "tcg"
            or not re.fullmatch(r"[a-f0-9]{128}", sample.get("sha512", ""))):
        parser.error("context must be a matching local TCG fixture with a reviewed base digest")
    if upgrade and sample != json.loads((baseline / "sample.json").read_text()):
        parser.error("baseline and candidate must use the same sample identity and base image")
    restore_file = context / "restore.yml"
    if restore_file.exists() or restore_file.is_symlink():
        raise FileExistsError("refusing to overwrite an existing restore.yml")
    project = "anyvmtest" + uuid.uuid4().hex[:12]
    restore_project = project + "restore"
    backup = project + "backup"
    source_volume = project + "_anyvm-sample-" + args.run_id
    source_reserved = False
    backup_created = False
    restore_created = False
    print(f"ACCEPTANCE_PROJECT={project}", flush=True)
    graphics_override = 'services:\n  anyvm-sample:\n    environment:\n      ANYVM_VNC: "1"\n'
    probe = Path(__file__).with_name("vnc_probe.py").read_text() if args.graphics else None

    def compose_run(*command, capture=False, check=True, timeout=None, restored=False):
        directory = context if restored else baseline
        name = restore_project if restored else project
        prefix = ["docker", "compose", "-p", name, "-f", str(directory / "docker-compose.local.yml")]
        if restored:
            prefix += ["-f", str(restore_file)]
        enabled = args.graphics and (restored or not upgrade)
        if enabled:
            prefix += ["-f", "-"]
        return run(*prefix, *command, capture=capture, check=check, timeout=timeout,
                   input=graphics_override if enabled else None)

    def container_id(restored=False):
        result = compose_run("ps", "-aq", "anyvm-sample", capture=True, restored=restored)
        value = result.stdout.strip()
        if not value or "\n" in value:
            raise RuntimeError("expected exactly one sample container")
        return value

    def wait_for(boot, previous_clean, restored=False):
        deadline = time.monotonic() + args.timeout
        container = container_id(restored)
        while time.monotonic() < deadline:
            info = inspect(container)
            logs = container_logs(container, since=info["State"]["StartedAt"])
            found = marker(logs, args.run_id, boot)
            if found:
                if found["previous_clean"] != previous_clean:
                    raise RuntimeError(f"guest did not report the expected clean stop: {found}")
                run("docker", "exec", container, "/usr/bin/python3",
                    "/opt/balena-anyvm/health.py", capture=True)
                if probe is not None and (restored or not upgrade):
                    run("docker", "exec", "-i", container, "/usr/bin/python3", "-",
                        input=probe, timeout=60)
                print("PASS: " + json.dumps(found, sort_keys=True), flush=True)
                return container
            if not info["State"]["Running"]:
                raise RuntimeError("sample exited before readiness:\n" + logs[-6000:])
            time.sleep(5)
        logs = container_logs(container, tail=60)
        raise TimeoutError("guest readiness deadline exceeded:\n" + logs[-6000:])

    def stop(container, restored=False):
        compose_run("stop", "-t", "330", "anyvm-sample", restored=restored, timeout=350)
        state = inspect(container)["State"]
        if state["Running"] or state["ExitCode"] != 0:
            logs = container_logs(container, tail=60)
            raise RuntimeError("guest did not stop cleanly:\n" + logs[-6000:])
        print("PASS: adapter requested powerdown and QEMU exited cleanly", flush=True)

    def verify_isolation(info, expected):
        if info["HostConfig"]["NetworkMode"] != "none":
            raise RuntimeError("sample container must be offline")
        mounts = [mount for mount in info["Mounts"] if mount["Destination"] == "/data"]
        if len(mounts) != 1 or (mounts[0]["Type"], mounts[0].get("Name")) != ("volume", expected):
            raise RuntimeError(f"sample did not mount its expected data volume: {expected}")

    def helper(image, entrypoint, *command, mounts=()):
        return run(
            "docker", "run", "--rm", "--network", "none", "--read-only",
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            *mounts, "--entrypoint", entrypoint, image, *command,
            timeout=600, capture=True,
        ).stdout

    def volume_hashes(image, volume):
        return helper(
            image, "/bin/bash", "-c", "set -euo pipefail; cd /data; "
            "find . -path ./temporary-base -prune -o -type f -print0 | "
            "sort -z | xargs -0 -r sha256sum",
            mounts=("--mount", f"type=volume,src={volume},dst=/data,readonly"),
        )

    try:
        if run("docker", "volume", "inspect", source_volume, capture=True, check=False).returncode == 0:
            raise RuntimeError("refusing to reuse an existing sample volume")
        source_reserved = True
        compose_run("build", "--quiet", timeout=1800)
        compose_run("create", "--no-build", timeout=120)
        first_info = inspect(container_id())
        verify_isolation(first_info, source_volume)
        compose_run("start", "anyvm-sample", timeout=120)
        first = wait_for(1, None)
        source_image = first_info["Image"]
        stop(first)
        if run("docker", "volume", "inspect", backup, capture=True, check=False).returncode == 0:
            raise RuntimeError("refusing to reuse an existing restore volume")
        run("docker", "volume", "create", backup, capture=True)
        backup_created = True
        helper(
            source_image, "/bin/bash", "-c",
            "set -euo pipefail; "
            "tar --sparse -C /source --exclude=./qmp.sock -cf - . | tar -C /target -xf -; "
            "diff -qr --exclude=qmp.sock /source /target",
            mounts=("--mount", f"type=volume,src={source_volume},dst=/source,readonly",
                    "--mount", f"type=volume,src={backup},dst=/target"),
        )
        print("PASS: stopped volume copied and compared with the isolated restore volume", flush=True)
        source_hashes = volume_hashes(source_image, source_volume)
        restore_config = (
            "services:\n  anyvm-sample:\n"
            + ("" if upgrade else f"    image: {first_info['Config']['Image']}\n")
            + "    volumes:\n      - restored:/data\nvolumes:\n  restored:\n"
            f"    external: true\n    name: {backup}\n"
        )
        with restore_file.open("x") as configuration:
            restore_created = True
            configuration.write(restore_config)
        if upgrade:
            compose_run("build", "--quiet", restored=True, timeout=1800)
        compose_run("create", "--no-build", restored=True, timeout=120)
        restored_info = inspect(container_id(restored=True))
        verify_isolation(restored_info, backup)
        restored_image = restored_info["Image"]
        if upgrade:
            before, after = (helper(image, "/usr/bin/qemu-img", "--version").splitlines()[0]
                             for image in (source_image, restored_image))
            print(f"BASELINE: {before}\nCANDIDATE: {after}", flush=True)
            if before == after:
                raise RuntimeError("upgrade fixture did not change the QEMU build")
        compose_run("start", "anyvm-sample", restored=True, timeout=120)
        restored = wait_for(2, True, restored=True)
        stop(restored, restored=True)
        if volume_hashes(source_image, source_volume) != source_hashes:
            raise RuntimeError("restoring the copy changed the stopped source volume")
        print("PASS: verified copy booted independently with guest state and clean-shutdown marker;"
              " source unchanged", flush=True)
        compose_run("start", "anyvm-sample", timeout=120)
        second = wait_for(2, True)
        stop(second)

        persistent_hashes = volume_hashes(restored_image, backup)
        restore_file.write_text(restore_config.replace(
            "    volumes:\n", '    environment:\n      ANYVM_STATE_MODE: "temporary"\n    volumes:\n', 1))
        compose_run("create", "--force-recreate", "--no-build", restored=True, timeout=120)
        verify_isolation(inspect(container_id(restored=True)), backup)
        for _ in range(2):
            compose_run("start", "anyvm-sample", restored=True, timeout=120)
            disposable = wait_for(1, None, restored=True)
            stop(disposable, restored=True)
        if volume_hashes(restored_image, backup) != persistent_hashes:
            raise RuntimeError("temporary guest changed the existing persistent state")
        print("PASS: temporary state reset on restart without changing the persistent guest", flush=True)
    finally:
        errors = []
        if restore_created:
            cleanup = compose_run("down", "-t", "330", "--rmi", "local", "--volumes",
                                  restored=True, capture=True, check=False, timeout=350)
            restore_file.unlink()
            if cleanup.returncode:
                errors.append("restore container cleanup failed: " + cleanup.stderr.strip())
        cleanup = compose_run("down", "-t", "330", "--rmi", "local",
                              capture=True, check=False, timeout=350)
        if cleanup.returncode:
            errors.append("sample container cleanup failed: " + cleanup.stderr.strip())
        if source_reserved:
            inspected = run("docker", "volume", "inspect", source_volume,
                            capture=True, check=False)
            if inspected.returncode == 0:
                details = json.loads(inspected.stdout)[0]
                if (details.get("Labels") or {}).get("com.docker.compose.project") != project:
                    errors.append(f"refusing to remove unexpected volume {source_volume}")
                else:
                    removed = run("docker", "volume", "rm", source_volume,
                                  capture=True, check=False)
                    if removed.returncode:
                        errors.append(f"could not remove test volume {source_volume}: {removed.stderr.strip()}")
        if backup_created:
            removed = run("docker", "volume", "rm", backup, capture=True, check=False)
            if removed.returncode:
                errors.append(f"could not remove test volume {backup}: {removed.stderr.strip()}")
        if errors:
            raise RuntimeError("; ".join(errors))


if __name__ == "__main__":
    main()
