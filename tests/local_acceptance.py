#!/usr/bin/env python3
"""Boot, stop, back up and restore a disposable sample VM with Docker."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import time
import uuid


def run(*command, capture=False, check=True, timeout=None):
    return subprocess.run(command, check=check, text=True, timeout=timeout,
                          capture_output=capture)


def inspect(container):
    return json.loads(run("docker", "inspect", container, capture=True).stdout)[0]


def container_logs(container, tail=None):
    command = ["docker", "logs"]
    if tail is not None:
        command.extend(["--tail", str(tail)])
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
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--timeout", type=int, default=1800)
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z0-9]{8,32}", args.run_id):
        parser.error("run ID must contain 8–32 lowercase letters or digits")
    context = args.context.resolve(strict=True)
    if (context / "restore.yml").exists():
        raise FileExistsError("refusing to overwrite an existing restore.yml")
    compose_file = context / "docker-compose.local.yml"
    project = "anyvmtest" + uuid.uuid4().hex[:12]
    backup = project + "backup"
    compose = ["docker", "compose", "-p", project, "-f", str(compose_file)]
    source_volume = project + "_anyvm-sample-" + args.run_id
    source_reserved = False
    backup_created = False
    print(f"ACCEPTANCE_PROJECT={project}", flush=True)

    def compose_run(*command, capture=False, check=True, timeout=None, restored=False):
        prefix = compose[:]
        if restored:
            prefix += ["-f", str(context / "restore.yml")]
        return run(*prefix, *command, capture=capture, check=check, timeout=timeout)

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
            logs = container_logs(container)
            found = marker(logs, args.run_id, boot)
            if found:
                if found["previous_clean"] != previous_clean:
                    raise RuntimeError(f"guest did not report the expected clean stop: {found}")
                run("docker", "exec", container, "/usr/bin/python3",
                    "/opt/balena-anyvm/health.py", capture=True)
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

    try:
        if run("docker", "volume", "inspect", source_volume, capture=True, check=False).returncode == 0:
            raise RuntimeError("refusing to reuse an existing sample volume")
        source_reserved = True
        compose_run("build", "--quiet", timeout=1800)
        compose_run("up", "-d", "--no-build", timeout=120)
        first = wait_for(1, None)
        first_info = inspect(first)
        mounts = [mount for mount in first_info["Mounts"] if mount["Destination"] == "/data"]
        if len(mounts) != 1 or mounts[0]["Type"] != "volume":
            raise RuntimeError("sample does not own one isolated data volume")
        if mounts[0]["Name"] != source_volume:
            raise RuntimeError("sample mounted an unexpected volume")
        image = first_info["Config"]["Image"]
        stop(first)
        if run("docker", "volume", "inspect", backup, capture=True, check=False).returncode == 0:
            raise RuntimeError("refusing to reuse an existing restore volume")
        run("docker", "volume", "create", backup, capture=True)
        backup_created = True
        run(
            "docker", "run", "--rm", "--network", "none", "--read-only",
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "--mount", f"type=volume,src={source_volume},dst=/source,readonly",
            "--mount", f"type=volume,src={backup},dst=/target",
            "--entrypoint", "/bin/bash", image, "-c",
            "set -euo pipefail; tar -C /source --exclude=./qmp.sock -cf - . | tar -C /target -xf -",
            timeout=600,
        )
        print("PASS: stopped volume copied to an isolated restore volume", flush=True)

        compose_run("up", "-d", "--no-build", timeout=120)
        second = wait_for(2, True)
        stop(second)
        (context / "restore.yml").write_text(
            "services:\n  anyvm-sample:\n    volumes:\n"
            "      - restored:/data\nvolumes:\n  restored:\n"
            f"    external: true\n    name: {backup}\n"
        )
        compose_run("up", "-d", "--no-build", "--force-recreate",
                    restored=True, timeout=120)
        restored = wait_for(2, True, restored=True)
        restored_mounts = [mount for mount in inspect(restored)["Mounts"]
                           if mount["Destination"] == "/data"]
        if len(restored_mounts) != 1 or restored_mounts[0]["Name"] != backup:
            raise RuntimeError("restored guest did not use the isolated backup volume")
        stop(restored, restored=True)
        print("PASS: backup restored independently with guest state and clean-shutdown marker",
              flush=True)
    finally:
        errors = []
        cleanup = compose_run("down", "-t", "330", "--rmi", "local",
                              restored=(context / "restore.yml").exists(),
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
