#!/usr/bin/python3
from contextlib import nullcontext
import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parent))
from anyvm_catalog import (
    ARCHITECTURES, BLOCKED_GUESTS, CLI_SWITCHES, CLI_VALUES,
    EMULATED_GUEST_ARCHITECTURES, EMULATED_RELEASES, FIRMWARE,
    GUEST_ARCHITECTURES, GUEST_ARCH_NAMES, GUEST_NAMES, GUESTS,
    QEMU_BINARIES, READINESS_HOST_PORT, SUPPORTED_VARIABLES, UPSTREAM_VERSION,
    canonical_arch,
)
from anyvm_images import HTTPSRedirect, acquire

ROOT = Path("/opt/balena-anyvm")
DATA = Path("/data")
TEMP_STATE = Path("/run/anyvm-state")
STOP = threading.Event()


def choice(env, name, allowed, default=""):
    value = env.get(name, default)
    if value not in allowed:
        choices = ", ".join(value or "(empty: automatic)" for value in allowed)
        raise ValueError(f"{name} must be one of: {choices}")
    return value


def boolean(env, name):
    return choice(env, name, ("0", "1"), "0") == "1"


def integer(env, name, default, minimum, maximum):
    value = env.get(name, str(default))
    if not re.fullmatch(r"[0-9]{1,12}", value):
        raise ValueError(f"{name} must be a decimal integer")
    number = int(value)
    if not minimum <= number <= maximum:
        raise ValueError(f"{name} must be in {minimum}..{maximum}")
    return number


def forwards(env):
    bind = env.get("ANYVM_FORWARD_BIND", "127.0.0.1")
    if bind not in ("127.0.0.1", "0.0.0.0"):
        raise ValueError("ANYVM_FORWARD_BIND must be 127.0.0.1 or 0.0.0.0")
    result = []
    seen = set()
    value = env.get("ANYVM_FORWARD_PORTS", "")
    for pair in value.split(",") if value else []:
        match = re.fullmatch(r"(?:(tcp|udp):)?([0-9]{1,5}):([0-9]{1,5})", pair)
        if not match:
            raise ValueError("ANYVM_FORWARD_PORTS must contain [tcp:|udp:]host:guest pairs")
        protocol = match[1] or "tcp"
        host, guest = int(match[2]), int(match[3])
        if not 1024 <= host <= 65535 or not 1 <= guest <= 65535 or (protocol, host) in seen:
            raise ValueError("ANYVM_FORWARD_PORTS contains invalid or duplicate ports")
        if guest in (22, 23):
            raise ValueError("SSH/telnet publication is not allowed in this lab profile")
        seen.add((protocol, host))
        result.append(f"hostfwd={protocol}:{bind}:{host}-:{guest}")
    readiness_port = integer(env, "ANYVM_READINESS_PORT", 8080, 1, 65535)
    if any(host == READINESS_HOST_PORT for _, host in seen):
        raise ValueError(f"host port {READINESS_HOST_PORT} is reserved for private guest readiness")
    result.append(
        f"hostfwd=tcp:127.0.0.1:{READINESS_HOST_PORT}-:{readiness_port}"
    )
    return result


def config(env):
    if env.get("ANYVM_ENABLE_EXPERIMENTAL", "0") != "1":
        raise PermissionError("AnyVM lab is disabled; review the README before enabling it")
    unsupported = sorted(key for key in env if key.startswith("ANYVM_") and key not in SUPPORTED_VARIABLES)
    if unsupported:
        raise ValueError("unsupported adapter variables: " + ", ".join(unsupported) + "; see the option mapping in the README")
    if env.get("ANYVM_VER", UPSTREAM_VERSION) != UPSTREAM_VERSION:
        raise ValueError(f"ANYVM_VER is pinned to {UPSTREAM_VERSION}; change and review the build, not a service variable")
    guest = env.get("ANYVM_OS", "freebsd")
    release = env.get("ANYVM_RELEASE", "")
    digest = env.get("ANYVM_BASE_SHA512", "")
    url = env.get("ANYVM_BASE_URL", "")
    custom = any(env.get(name) for name in ("ANYVM_BASE_URL", "ANYVM_BASE_SHA512", "ANYVM_BASE_SIZE"))
    arch = canonical_arch(env.get("ANYVM_GUEST_ARCH", platform.machine()))
    acceleration = env.get("ANYVM_ACCELERATION", "kvm")
    if acceleration not in ("kvm", "tcg"):
        raise ValueError("ANYVM_ACCELERATION must be kvm or explicitly opt-in tcg")
    gic = env.get("ANYVM_ARM_GIC", "3" if arch == "aarch64" and acceleration == "tcg" else "host")
    parsed = urllib.parse.urlsplit(url)
    if guest not in GUESTS:
        raise ValueError("ANYVM_OS must be one of: " + ", ".join(GUESTS))
    if guest in BLOCKED_GUESTS:
        raise ValueError(f"{guest}: {BLOCKED_GUESTS[guest]}")
    if arch not in QEMU_BINARIES:
        raise ValueError("ANYVM_GUEST_ARCH must be one of: " + ", ".join(QEMU_BINARIES))
    catalog = GUEST_ARCHITECTURES if acceleration == "kvm" else EMULATED_GUEST_ARCHITECTURES
    if arch not in catalog[guest]:
        raise ValueError(f"{guest} is not mapped for {arch}; see the guest catalog")
    options = {key: choice(env, variable, ("",) + values.get(arch, ()))
               for key, variable, _, values in CLI_VALUES}
    if options["cpu_type"] and acceleration != "tcg":
        raise ValueError("ANYVM_CPU_TYPE overrides are TCG-only; native KVM retains upstream host compatibility guards")
    if gic not in ("host", "2", "3"):
        raise ValueError("ANYVM_ARM_GIC must be host, 2 or 3")
    if arch != "aarch64" and gic != "host":
        raise ValueError("ANYVM_ARM_GIC is only applicable to aarch64")
    if arch == "aarch64" and acceleration == "tcg" and gic == "host":
        raise ValueError("TCG cannot use the host GIC; set ANYVM_ARM_GIC=2 or 3")
    if (release or custom) and (
            not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", release) or release == "latest"):
        raise ValueError("ANYVM_RELEASE must identify a reviewed release, not latest")
    release_prefix = EMULATED_RELEASES.get((guest, arch))
    if release and release_prefix and release != release_prefix and not release.startswith(release_prefix + "."):
        raise ValueError(f"{guest}/{arch} is mapped only for release {release_prefix}")
    if custom and not re.fullmatch(r"[0-9a-f]{128}", digest):
        raise ValueError("ANYVM_BASE_SHA512 must be a reviewed lowercase SHA-512")
    if custom and (parsed.scheme != "https" or not parsed.hostname or parsed.username
            or parsed.password or parsed.query or parsed.fragment
            or any(c.isspace() for c in url)):
        raise ValueError("ANYVM_BASE_URL must be HTTPS without credentials, query or fragment")
    forwards(env)
    seed = env.get("ANYVM_SEED_PATH", "")
    seed_digest = env.get("ANYVM_SEED_SHA512", "")
    if seed or seed_digest:
        if (not seed.startswith("/run/anyvm-seed/") or ".." in Path(seed).parts
                or not re.fullmatch(r"/[A-Za-z0-9_./-]+", seed)
                or not re.fullmatch(r"[0-9a-f]{128}", seed_digest)):
            raise ValueError("ANYVM_SEED_PATH requires a plain path under /run/anyvm-seed/ and ANYVM_SEED_SHA512")
    return {
        "os": guest,
        "image_source": "custom" if custom else "stock",
        "release": release,
        "arch": arch,
        "acceleration": acceleration,
        "state_mode": choice(env, "ANYVM_STATE_MODE", ("persistent", "temporary"), "persistent"),
        **options,
        **{key: boolean(env, variable) for key, variable, _ in CLI_SWITCHES},
        "seed": seed,
        "seed_sha512": seed_digest,
        "gic": gic,
        "sha512": digest,
        "size": integer(env, "ANYVM_BASE_SIZE", "", 1, 64 * 1024**3) if custom else None,
        "url": url,
        "memory": integer(env, "ANYVM_MEMORY_MB", 1024, 256, 2048 if acceleration == "tcg" else 16384),
        "cpus": integer(env, "ANYVM_CPUS", 1 if acceleration == "tcg" else 2, 1, 2 if acceleration == "tcg" else 16),
        "stop_timeout": integer(env, "ANYVM_STOP_TIMEOUT", 300, 1, 300),
        "readiness_port": integer(env, "ANYVM_READINESS_PORT", 8080, 1, 65535),
        "readiness_timeout": integer(env, "ANYVM_READINESS_TIMEOUT", 3600 if acceleration == "tcg" else 1200, 1, 86400),
        "vnc": boolean(env, "ANYVM_VNC"),
    }


def require_kvm(arch="x86_64"):
    if platform.system() != "Linux" or platform.machine() not in ARCHITECTURES[arch]:
        raise PermissionError(f"AnyVM lab requires a native Linux {arch} KVM host and matching guest")
    try:
        with open("/dev/kvm", "rb+", buffering=0) as device:
            version = fcntl.ioctl(device, 0xAE00)
    except OSError as error:
        raise PermissionError(f"/dev/kvm is unavailable; check the exact device mapping and permissions: {error.strerror}") from error
    if version != 12:
        raise PermissionError("/dev/kvm did not report KVM API version 12")


def require_host(cfg):
    if cfg["acceleration"] == "kvm":
        require_kvm(cfg["arch"])
    elif (platform.system() != "Linux" or
          (canonical_arch(platform.machine()) != "x86_64"
           and not canonical_arch(platform.machine()) == cfg["arch"] == "aarch64")):
        raise PermissionError("TCG requires Linux x86_64 or a native Linux aarch64 guest/host pair")
    if not Path("/usr/bin", QEMU_BINARIES[cfg["arch"]]).is_file():
        raise PermissionError("the pinned image is missing the required guest emulator")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        return None


def sha512_file(path):
    digest = hashlib.sha512()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_base(path, cfg):
    if path.stat().st_size != cfg["size"]:
        raise ValueError("base image size mismatch; state was preserved")
    if sha512_file(path) != cfg["sha512"]:
        raise ValueError("base image checksum mismatch; state was preserved")


def verify_seed(cfg, root=Path("/run/anyvm-seed")):
    if not cfg.get("seed"):
        return
    path = Path(cfg["seed"])
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or not 1 <= info.st_size <= 16 * 1024**2
            or not path.resolve().is_relative_to(root.resolve())):
        raise ValueError("seed must be a regular file of at most 16 MiB under /run/anyvm-seed")
    if sha512_file(path) != cfg["seed_sha512"]:
        raise ValueError("seed checksum mismatch; state was preserved")


def image_info(path):
    result = subprocess.run(
        ["/usr/bin/qemu-img", "info", "--output=json", str(path)],
        check=True, capture_output=True, text=True,
    )
    info = json.loads(result.stdout)
    if info.get("format") != "qcow2":
        raise ValueError("only reviewed qcow2 images are allowed")
    if info.get("format-specific", {}).get("data", {}).get("data-file"):
        raise ValueError("external qcow2 data files are not allowed")
    return info


def verify_standalone_base(path, cfg):
    verify_base(path, cfg)
    info = image_info(path)
    if any(key in info for key in ("backing-filename", "full-backing-filename")):
        raise ValueError("base image must not depend on an external backing file")


def require_tmpfs(path, mounts=Path("/proc/self/mountinfo")):
    if path.resolve() == path and path.is_mount():
        for line in mounts.read_text().splitlines():
            fields, _, filesystem = line.partition(" - ")
            if fields.split()[4:5] == [str(path)] and filesystem.split()[:1] == ["tmpfs"]:
                return
    raise PermissionError(f"temporary guest state requires an explicit tmpfs mount at {path}")


def prepare(cfg, data=DATA, *, base_dir=None):
    verify_seed(cfg)
    base = (base_dir or data) / "base.qcow2"
    disk, identity = data / "disk.qcow2", data / "profile.json"
    profile = {key: cfg[key] for key in ("os", "release", "sha512", "size")}
    if cfg.get("arch", "x86_64") == "aarch64":
        profile.update(arch="aarch64", gic=cfg["gic"])
    if cfg.get("acceleration", "kvm") == "tcg":
        profile.update(arch=cfg["arch"], acceleration="tcg")
    for key in ("cpu_type", "network_card", "disk_interface"):
        if cfg.get(key):
            profile[key] = cfg[key]
    if cfg.get("seed"):
        profile["seed_sha512"] = cfg["seed_sha512"]
    if identity.exists():
        if json.loads(identity.read_text()) != profile:
            raise ValueError("profile changed; preserve this volume and use a separate reviewed volume")
    elif disk.exists() or (base_dir is None and base.exists()):
        raise ValueError("unidentified guest state was preserved; restore its profile before use")
    else:
        identity.write_text(json.dumps(profile, sort_keys=True) + "\n")
    partial = base.with_suffix(".qcow2.part")
    if any(path.is_symlink() or (path.exists() and not path.is_file()) for path in (base, partial)):
        raise ValueError("base image and staging path must be regular files")
    if not base.exists():
        if shutil.disk_usage(base.parent).free < cfg["size"] + 128 * 1024**2:
            raise ValueError("insufficient free space for the approved base image")
        opener = urllib.request.build_opener(HTTPSRedirect())
        deadline = time.monotonic() + 600
        with opener.open(cfg["url"], timeout=30) as response, partial.open("wb") as stream:
            total = 0
            while True:
                if STOP.is_set():
                    raise InterruptedError("stopped during guest acquisition")
                if time.monotonic() > deadline:
                    raise TimeoutError("guest acquisition exceeded 600 seconds")
                chunk = response.read(min(1024 * 1024, cfg["size"] - total + 1))
                if not chunk:
                    break
                total += len(chunk)
                if total > cfg["size"]:
                    raise ValueError("guest download exceeded ANYVM_BASE_SIZE")
                stream.write(chunk)
        verify_standalone_base(partial, cfg)
        partial.rename(base)
    else:
        verify_standalone_base(base, cfg)
    if not disk.exists():
        subprocess.run(
            ["/usr/bin/qemu-img", "create", "-q", "-f", "qcow2",
             "-F", "qcow2", "-b", str(base), str(disk)],
            check=True,
        )
    if image_info(disk).get("full-backing-filename") != str(base):
        raise ValueError("overlay backing mismatch; guest state was preserved")
    subprocess.run(["/usr/bin/qemu-img", "check", "-q", str(disk)], check=True)
    return disk


def normalize_qemu(args, env, data=DATA, arch="x86_64"):
    replacements = {
        "-monitor": ["-monitor", "none"],
        "-serial": ["-serial", "stdio"],
        "-chardev": [],
        "-netdev": ["-netdev", ",".join([
            "user,id=net0", "ipv6=on" if boolean(env, "ANYVM_ENABLE_IPV6") else "ipv6=off",
        ] + forwards(env))],
    }
    expected = {
        "-monitor": "none",
        "-serial": "chardev:serial0",
        "-chardev": "file,id=serial0,path=",
        "-netdev": "user,id=net0,",
        "-qmp": f"unix:{data}/qmp.sock,server=on,wait=off",
    }
    replacements["-qmp"] = ["-qmp", expected["-qmp"]]
    seen = set()
    result = []
    acceleration = None
    expected_acceleration = env.get("ANYVM_ACCELERATION", "kvm")
    if expected_acceleration not in ("kvm", "tcg"):
        raise ValueError("unapproved acceleration mode")
    cpu_seen = False
    machine_seen = False
    index = 0
    while index < len(args):
        option = args[index]
        if option in ("-vnc", "-gdb", "-spice", "-incoming", "-daemonize",
                      "-net", "-nic", "-accel", "-M", "-s"):
            raise ValueError(f"unapproved upstream QEMU option: {option}")
        if option == "-display" and (index + 1 == len(args) or args[index + 1] != "none"):
            raise ValueError("only a headless display is allowed")
        if option in replacements:
            if (option in seen or index + 1 == len(args)
                    or (not args[index + 1].startswith(expected[option]) if option in ("-chardev", "-netdev")
                        else args[index + 1] != expected[option])):
                raise ValueError("upstream QEMU control/network contract changed")
            if option == "-netdev" and "hostfwd=" in args[index + 1]:
                raise ValueError("upstream must not add implicit network forwards")
            seen.add(option)
            result.extend(replacements[option])
            index += 2
            continue
        if option in ("-vga", "-device", "-global"):
            if index + 1 == len(args):
                raise ValueError(f"upstream QEMU option {option} requires a value")
            value = args[index + 1]
            virtio_gpu = any(name in value.lower() for name in ("virtio-gpu", "virtio-vga"))
            if option == "-vga" and value.lower().startswith("virtio"):
                if arch != "x86_64" or value != "virtio":
                    raise ValueError("unexpected upstream virtio graphics mode")
                value = "std"
            elif option == "-device" and virtio_gpu:
                if arch != "aarch64" or value != "virtio-gpu-pci":
                    raise ValueError("unexpected upstream virtio graphics device")
                value = "ramfb"
            elif option == "-global" and virtio_gpu:
                if arch == "x86_64" and re.fullmatch(r"virtio-vga\.(xres|yres)=[0-9]+", value):
                    value = "VGA." + value.removeprefix("virtio-vga.")
                elif arch == "aarch64" and re.fullmatch(r"virtio-gpu-pci\.(xres|yres)=[0-9]+", value):
                    index += 2
                    continue
                else:
                    raise ValueError("unexpected upstream virtio graphics property")
            result.extend([option, value])
            index += 2
            continue
        if option == "-cpu":
            if cpu_seen or index + 1 == len(args):
                raise ValueError("upstream CPU contract is missing or duplicated")
            cpu_seen = True
            cpu = args[index + 1].split(",")
            if arch == "x86_64" and cpu[0] == "host":
                # QEMU 8.2.2 exits on the tested balena host when AnyVM forces
                # PMU off while the host exposes LBR; retain QEMU's default.
                cpu = [feature for feature in cpu if feature != "pmu=off"]
            result.extend([option, ",".join(cpu)])
            index += 2
            continue
        if option == "-machine" and index + 1 < len(args):
            if machine_seen:
                raise ValueError("multiple QEMU machine settings are not allowed")
            machine_seen = True
            machine = args[index + 1].split(",")
            accelerators = [value for value in machine if value.startswith("accel=")]
            if len(accelerators) != 1:
                raise ValueError("expected exactly one explicit QEMU accelerator")
            acceleration = accelerators[0].removeprefix("accel=")
            if arch == "aarch64":
                gic = env.get("ANYVM_ARM_GIC", "3" if expected_acceleration == "tcg" else "host")
                if (gic not in ("host", "2", "3") or machine.count("gic-version=3") != 1
                        or (expected_acceleration == "tcg" and gic == "host")):
                    raise ValueError("upstream ARM machine contract changed or invalid GIC")
                machine[machine.index("gic-version=3")] = f"gic-version={gic}"
                result.extend([option, ",".join(machine)])
                index += 2
                continue
        result.append(option)
        index += 1
    if seen != set(replacements) or acceleration != expected_acceleration or not cpu_seen:
        raise ValueError(f"expected {'native KVM' if expected_acceleration == 'kvm' else 'explicit TCG'}, CPU, and the pinned AnyVM headless contract")
    return result


def launch_command(cfg, disk, data=DATA):
    arch = cfg.get("arch", "x86_64")
    command = [
        "/usr/bin/python3", str(ROOT / "upstream.py"),
        "--os", cfg["os"], "--release", cfg["release"], "--arch", arch,
        "--qcow2", str(disk), "--data-dir", str(data / "runtime"),
        "--mem", str(cfg["memory"]), "--cpu", str(cfg["cpus"]),
        "--ssh-port", "off", "--loopback-only", "--vnc", "off", "--remote-vnc", "no",
        "--serial", "off", "--mon", "off", "--qmp", str(data / "qmp.sock"), "--dry-run",
    ]
    if arch in FIRMWARE:
        code, variables = FIRMWARE[arch]
        command.extend(["--firmware", code, "--firmware-vars", variables])
    if arch in ("x86_64", "i386"):
        command.extend(["--vga", "std"])
    if cfg.get("seed"):
        command.extend(["--seed", cfg["seed"]])
    if cfg.get("acceleration", "kvm") == "tcg":
        command.append("--tcg")
    else:
        command.append("--require-accel")
    for key, _, option, _ in CLI_VALUES:
        if cfg.get(key):
            command.extend([option, cfg[key]])
    command.extend(option for key, _, option in CLI_SWITCHES if cfg.get(key))
    return command


def prepare_firmware(args, cfg, data):
    """Dry runs describe per-VM flash files without creating them."""
    runtime = data / "runtime"
    firmware = FIRMWARE.get(cfg["arch"])
    if runtime.is_symlink() or not runtime.resolve().is_relative_to(data.resolve()):
        raise ValueError("firmware runtime directory must remain inside this guest's data")
    for index, option in enumerate(args[:-1]):
        if option != "-drive" or not args[index + 1].startswith("if=pflash,"):
            continue
        fields = dict(item.split("=", 1) for item in args[index + 1].split(","))
        path = Path(fields["file"])
        if fields.get("readonly") == "on":
            if firmware:
                args[index + 1] = args[index + 1].replace(str(path), firmware[0])
            continue
        if not path.resolve().is_relative_to(runtime.resolve()):
            raise ValueError("writable firmware must remain inside this guest's runtime directory")
        template = Path(firmware[1]) if firmware else None
        if path.exists() or path.is_symlink():
            info = path.lstat()
            if not stat.S_ISREG(info.st_mode):
                raise ValueError("existing firmware variables must be a regular file")
            if template and info.st_size != template.stat().st_size:
                raise ValueError("existing firmware variables do not match the pinned flash size; "
                                 "state was preserved")
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".firmware-", delete=False) as target:
                temporary = Path(target.name)
                if template:
                    with template.open("rb") as source:
                        shutil.copyfileobj(source, target)
                else:
                    target.truncate(4 * 1024**2)
                target.flush()
                os.fsync(target.fileno())
            os.link(temporary, path)
        finally:
            if temporary is not None:
                temporary.unlink()
    return args


def add_vnc(args, enabled, socket_path):
    if enabled:
        return args + ["-vnc", f"unix:{socket_path}"]
    return args


def remove_vnc_socket(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return
    if not stat.S_ISSOCK(info.st_mode):
        raise ValueError(f"refusing to remove non-socket VNC path: {path}")
    path.unlink()


def qemu_command(cfg, disk, env, data=DATA):
    result = subprocess.run(launch_command(cfg, disk, data), env=env, cwd=data,
                            capture_output=True, text=True, timeout=60)
    if result.returncode:
        raise RuntimeError("AnyVM command construction failed: "
                           + (result.stderr or result.stdout).strip())
    lines = result.stdout.splitlines()
    if not lines:
        raise ValueError("AnyVM dry run returned no command")
    payload = json.loads(lines[-1])
    command = payload.get("qemu") if isinstance(payload, dict) else None
    if (not isinstance(command, list) or not command
            or not all(isinstance(value, str) and "\0" not in value for value in command)
            or command[0] != f"/usr/bin/{QEMU_BINARIES[cfg['arch']]}"):
        raise ValueError("AnyVM dry run did not select the pinned system emulator")
    if cfg["debug"]:
        print("\n".join(lines[:-1]), flush=True)
    args = prepare_firmware(normalize_qemu(command[1:], env, data, cfg["arch"]), cfg, data)
    args = add_vnc(args, cfg["vnc"], DATA / "vnc.sock")
    if STOP.is_set():
        raise InterruptedError("stopped during AnyVM command construction")
    (data / "qemu-command.json").write_text(json.dumps(args) + "\n")
    return [command[0]] + args


def qmp(command, data=DATA):
    result = subprocess.run(
        ["/usr/bin/python3", str(ROOT / "qmp-command.py"),
         "--socket", str(data / "qmp.sock"), "--timeout", "1", command],
        capture_output=True, text=True, timeout=3,
    )
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or "QMP request failed")
    return json.loads(result.stdout)


def guest_readiness(cfg):
    try:
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), NoRedirect()
        )
        with opener.open(
            f"http://127.0.0.1:{READINESS_HOST_PORT}/", timeout=2
        ) as response:
            if response.status != 200:
                return False, f"guest readiness returned HTTP {response.status}"
            body = response.read(4097)
    except (OSError, urllib.error.URLError, TimeoutError) as error:
        return False, f"{type(error).__name__}: {error}"
    if len(body) > 4096:
        return False, "guest readiness response exceeds 4096 bytes"
    try:
        payload = json.loads(body)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        return False, f"invalid guest readiness JSON: {error}"
    expected = {
        "status": "ready",
        "guest_os": GUEST_NAMES[cfg["os"]],
        "architecture": GUEST_ARCH_NAMES[cfg["arch"]],
    }
    if not isinstance(payload, dict) or any(
        payload.get(key) != value for key, value in expected.items()
    ):
        return False, "guest readiness identity or status does not match the selected profile"
    return True, "ready"


def health(cfg):
    if cfg["image_source"] == "custom":
        return guest_readiness(cfg)
    state = json.loads((DATA / "active-state.json").read_text())
    if not isinstance(state, dict) or not isinstance(state.get("directory"), str):
        raise ValueError("invalid active VM state metadata")
    directory = Path(state["directory"])
    if (directory != DATA and directory.parent != TEMP_STATE) or directory.resolve() != directory:
        raise ValueError("invalid active VM state directory")
    status = qmp("query-status", directory)
    if status.get("return", {}).get("status") != "running":
        return False, "QEMU is not running"
    return True, "QEMU is running; guest/application readiness is not checked"


def supervise(command, env, timeout, data=DATA, stop=STOP,
              ready_check=None, ready_timeout=0):
    (data / "qmp.sock").unlink(missing_ok=True)
    (data / "qemu-exit.json").unlink(missing_ok=True)
    process = subprocess.Popen(command, env=env, cwd=data, stdin=subprocess.DEVNULL)
    start_deadline = time.monotonic() + 60
    ready_deadline = time.monotonic() + ready_timeout
    next_ready_check = 0
    stop_deadline = None
    requested = False
    control_ready = False
    last_error = "no private QMP socket"
    last_ready_error = "guest readiness was not observed"
    guest_is_ready = ready_check is None
    clean = False
    try:
        while process.poll() is None:
            now = time.monotonic()
            if stop.is_set() and stop_deadline is None:
                stop_deadline = now + timeout
            if not control_ready or (stop.is_set() and not requested):
                want_stop = stop.is_set()
                try:
                    status = qmp("system_powerdown" if want_stop else "query-status", data)
                    if (not control_ready and ready_check is None and not want_stop and isinstance(status, dict)
                            and status.get("return", {}).get("status") == "running"):
                        print("AnyVM VM is running; guest/application readiness is not checked", flush=True)
                    control_ready = True
                    requested = want_stop
                    if requested:
                        last_error = "guest did not exit after ACPI powerdown"
                except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
                    last_error = str(error)
            if (ready_check is not None and not guest_is_ready and not stop.is_set()
                    and now >= next_ready_check):
                guest_is_ready, last_ready_error = ready_check()
                next_ready_check = now + 2
                if guest_is_ready:
                    print("AnyVM guest readiness verified")
            if (not control_ready and now >= start_deadline) or (
                    stop_deadline is not None and now >= stop_deadline):
                raise RuntimeError("VM control/shutdown deadline exceeded: " + last_error)
            if (ready_check is not None and not guest_is_ready and not stop.is_set()
                    and now >= ready_deadline):
                raise RuntimeError("guest readiness deadline exceeded: " + last_ready_error)
            time.sleep(0.1)
        if not requested or process.returncode:
            raise RuntimeError(f"unexpected AnyVM exit ({process.returncode}); guest readiness was not established")
        clean = True
        return 0
    finally:
        if not clean:
            try:
                qmp("quit", data)
            except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
                print(f"ERROR: forced QMP stop failed: {error}", file=sys.stderr)
        if process.poll() is None:
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
        if process.returncode is not None:
            (data / "qemu-exit.json").write_text(json.dumps({"returncode": process.returncode}) + "\n")


def main():
    os.umask(0o077)
    try:
        cfg = config(os.environ)
        signal.signal(signal.SIGTERM, lambda *_: STOP.set())
        signal.signal(signal.SIGINT, lambda *_: STOP.set())
        require_host(cfg)
        if not all(Path(p).is_file() for p in FIRMWARE.get(cfg["arch"], ())):
            raise PermissionError("pinned UEFI CODE/VARS firmware is missing")
        temporary = cfg["state_mode"] == "temporary"
        if temporary:
            require_tmpfs(TEMP_STATE)
        DATA.mkdir(mode=0o700, exist_ok=True)
        DATA.chmod(0o700)
        with (DATA / "owner.lock").open("a") as owner:
            fcntl.flock(owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
            cache = None
            if temporary:
                cache = DATA / "temporary-base"
                if cache.is_symlink():
                    raise ValueError("temporary base cache must not be a symlink")
                cache.mkdir(mode=0o700, exist_ok=True)
            state = tempfile.TemporaryDirectory(dir=TEMP_STATE, prefix="vm-") if temporary else nullcontext(DATA)
            with state as directory:
                return run_guest(cfg, Path(directory), cache)
    except PermissionError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 78
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 70


def run_guest(cfg, data, base_dir):
    stock = cfg["image_source"] == "stock"
    if stock:
        base_dir = DATA / "stock-image"
        cfg = acquire(cfg, base_dir, ROOT / "upstream.py", STOP)
    disk = prepare(cfg, data, base_dir=base_dir)
    if STOP.is_set():
        raise InterruptedError("stopped before VM launch")
    (data / "home").mkdir(exist_ok=True)
    env = {
        "PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
        "HOME": str(data / "home"),
        "LANG": "C.UTF-8",
        "ANYVM_FORWARD_BIND": os.environ.get("ANYVM_FORWARD_BIND", "127.0.0.1"),
        "ANYVM_FORWARD_PORTS": os.environ.get("ANYVM_FORWARD_PORTS", ""),
        "ANYVM_ARM_GIC": cfg["gic"],
        "ANYVM_ACCELERATION": cfg["acceleration"],
        "ANYVM_GUEST_ARCH": cfg["arch"],
        "ANYVM_READINESS_PORT": str(cfg["readiness_port"]),
        "ANYVM_ENABLE_IPV6": "1" if cfg["enable_ipv6"] else "0",
    }
    vnc_socket = DATA / "vnc.sock"
    if cfg["vnc"]:
        remove_vnc_socket(vnc_socket)
    if stock:
        (DATA / "active-state.json").write_text(json.dumps({"directory": str(data)}) + "\n")
    try:
        return supervise(
            qemu_command(cfg, disk, env, data), env, cfg["stop_timeout"], data,
            ready_check=None if stock else lambda: guest_readiness(cfg),
            ready_timeout=cfg["readiness_timeout"],
        )
    finally:
        if stock:
            (DATA / "active-state.json").unlink(missing_ok=True)
        if cfg["vnc"]:
            remove_vnc_socket(vnc_socket)


if __name__ == "__main__":
    raise SystemExit(main())
