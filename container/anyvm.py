#!/usr/bin/python3
import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request


ROOT = Path("/opt/balena-anyvm")
DATA = Path("/data")
STOP = threading.Event()
ARCHITECTURES = {"x86_64": ("x86_64", "amd64"), "aarch64": ("aarch64", "arm64")}
GUEST_NAMES = {
    "freebsd": "FreeBSD",
    "hardenedbsd": "HardenedBSD",
    "hyprbsd": "HyprBSD",
    "opnsense": "OPNsense",
    "ghostbsd": "GhostBSD",
    "midnightbsd": "MidnightBSD",
    "nextbsd": "NextBSD",
    "openbsd": "OpenBSD",
    "netbsd": "NetBSD",
    "dragonflybsd": "DragonFlyBSD",
    "solaris": "Solaris",
    "omnios": "OmniOS",
    "openindiana": "OpenIndiana",
    "tribblix": "Tribblix",
    "haiku": "Haiku",
    "ubuntu": "Ubuntu",
    "debian": "Debian",
    "rockylinux": "Rocky Linux",
    "almalinux": "AlmaLinux",
    "openeuler": "openEuler",
    "alpine": "Alpine",
    "blissos": "BlissOS",
    "hurd": "GNU Hurd",
    "plan9": "Plan 9",
    "libernt": "LiberNT",
    "redox": "Redox",
}
GUESTS = tuple(GUEST_NAMES)
ARM64_GUESTS = frozenset((
    "freebsd", "nextbsd", "openbsd", "netbsd", "ubuntu", "debian",
    "rockylinux", "almalinux", "openeuler", "alpine", "libernt",
))
GUEST_ARCHITECTURES = {
    guest: ("x86_64", "aarch64") if guest in ARM64_GUESTS else ("x86_64",)
    for guest in GUESTS
}
EMULATED_GUEST_ARCHITECTURES = dict(GUEST_ARCHITECTURES)
for guest in ("freebsd", "openbsd", "netbsd", "debian", "openeuler", "alpine"):
    EMULATED_GUEST_ARCHITECTURES[guest] += ("riscv64",)
EMULATED_GUEST_ARCHITECTURES["freebsd"] += ("powerpc64",)
for guest in ("debian", "rockylinux", "almalinux"):
    EMULATED_GUEST_ARCHITECTURES[guest] += ("ppc64le",)
EMULATED_RELEASES = {
    ("debian", "riscv64"): "13",
    ("rockylinux", "ppc64le"): "10",
    ("almalinux", "ppc64le"): "10",
    ("alpine", "riscv64"): "3.24",
}
GUEST_ARCH_NAMES = {
    "x86_64": "amd64", "aarch64": "arm64", "riscv64": "riscv64",
    "powerpc64": "powerpc64", "ppc64le": "ppc64le",
}
QEMU_BINARIES = {
    "x86_64": "qemu-system-x86_64", "aarch64": "qemu-system-aarch64",
    "riscv64": "qemu-system-riscv64", "powerpc64": "qemu-system-ppc64",
    "ppc64le": "qemu-system-ppc64",
}
READINESS_HOST_PORT = 18080
ARM_FIRMWARE = "/usr/share/AAVMF/AAVMF_CODE.fd"
ARM_VARS = "/usr/share/AAVMF/AAVMF_VARS.fd"
RISCV_FIRMWARE = "/usr/share/qemu-efi-riscv64/RISCV_VIRT_CODE.fd"
RISCV_VARS = "/usr/share/qemu-efi-riscv64/RISCV_VIRT_VARS.fd"
CPU_TYPES = {
    "x86_64": ("max", "qemu64"),
    "aarch64": ("max", "cortex-a72", "neoverse-n1"),
}
NETWORK_CARDS = {
    "x86_64": ("e1000", "e1000e", "virtio-net-pci"),
    "aarch64": ("e1000", "virtio-net-pci"),
}
DISK_INTERFACES = {
    "x86_64": ("virtio", "ide", "sata", "nvme"),
    "aarch64": ("virtio", "nvme"),
}
SUPPORTED_VARIABLES = frozenset((
    "ANYVM_ENABLE_EXPERIMENTAL", "ANYVM_OS", "ANYVM_RELEASE", "ANYVM_GUEST_ARCH",
    "ANYVM_ACCELERATION", "ANYVM_ARM_GIC", "ANYVM_BASE_URL", "ANYVM_BASE_SHA512",
    "ANYVM_BASE_SIZE", "ANYVM_MEMORY_MB", "ANYVM_CPUS", "ANYVM_STOP_TIMEOUT",
    "ANYVM_READINESS_PORT", "ANYVM_READINESS_TIMEOUT", "ANYVM_FORWARD_BIND",
    "ANYVM_FORWARD_PORTS", "ANYVM_CPU_TYPE", "ANYVM_NETWORK_CARD",
    "ANYVM_DISK_INTERFACE", "ANYVM_ENABLE_IPV6", "ANYVM_DEBUG", "ANYVM_VER",
))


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
    if env.get("ANYVM_VER", "0.7.9") != "0.7.9":
        raise ValueError("ANYVM_VER is pinned to 0.7.9; change and review the build, not a service variable")
    guest = env.get("ANYVM_OS", "freebsd")
    release = env.get("ANYVM_RELEASE", "")
    digest = env.get("ANYVM_BASE_SHA512", "")
    url = env.get("ANYVM_BASE_URL", "")
    arch = env.get("ANYVM_GUEST_ARCH")
    if arch is None:
        machine = platform.machine()
        arch = next((name for name, aliases in ARCHITECTURES.items() if machine in aliases), "")
    acceleration = env.get("ANYVM_ACCELERATION", "kvm")
    if acceleration not in ("kvm", "tcg"):
        raise ValueError("ANYVM_ACCELERATION must be kvm or explicitly opt-in tcg")
    gic = env.get("ANYVM_ARM_GIC", "3" if arch == "aarch64" and acceleration == "tcg" else "host")
    parsed = urllib.parse.urlsplit(url)
    if guest not in GUESTS:
        raise ValueError("ANYVM_OS must be one of: " + ", ".join(GUESTS))
    if arch not in QEMU_BINARIES:
        raise ValueError("ANYVM_GUEST_ARCH must be one of: " + ", ".join(QEMU_BINARIES))
    catalog = GUEST_ARCHITECTURES if acceleration == "kvm" else EMULATED_GUEST_ARCHITECTURES
    if arch not in catalog[guest]:
        raise ValueError(f"{guest} is not mapped for {arch}; see the guest catalog")
    cpu_type = choice(env, "ANYVM_CPU_TYPE", ("",) + CPU_TYPES.get(arch, ()))
    if cpu_type and acceleration != "tcg":
        raise ValueError("ANYVM_CPU_TYPE overrides are TCG-only; native KVM retains upstream host compatibility guards")
    network_card = choice(env, "ANYVM_NETWORK_CARD", ("",) + NETWORK_CARDS.get(arch, ()))
    disk_interface = choice(env, "ANYVM_DISK_INTERFACE", ("",) + DISK_INTERFACES.get(arch, ()))
    if gic not in ("host", "2", "3"):
        raise ValueError("ANYVM_ARM_GIC must be host, 2 or 3")
    if arch != "aarch64" and gic != "host":
        raise ValueError("ANYVM_ARM_GIC is only applicable to aarch64")
    if arch == "aarch64" and acceleration == "tcg" and gic == "host":
        raise ValueError("TCG cannot use the host GIC; set ANYVM_ARM_GIC=2 or 3")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", release) or release == "latest":
        raise ValueError("ANYVM_RELEASE must identify a reviewed release, not latest")
    release_prefix = EMULATED_RELEASES.get((guest, arch))
    if release_prefix and release != release_prefix and not release.startswith(release_prefix + "."):
        raise ValueError(f"{guest}/{arch} is mapped only for release {release_prefix}")
    if not re.fullmatch(r"[0-9a-f]{128}", digest):
        raise ValueError("ANYVM_BASE_SHA512 must be a reviewed lowercase SHA-512")
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username
            or parsed.password or parsed.query or parsed.fragment
            or any(c.isspace() for c in url)):
        raise ValueError("ANYVM_BASE_URL must be HTTPS without credentials, query or fragment")
    forwards(env)
    return {
        "os": guest,
        "release": release,
        "arch": arch,
        "acceleration": acceleration,
        "cpu_type": cpu_type,
        "network_card": network_card,
        "disk_interface": disk_interface,
        "debug": boolean(env, "ANYVM_DEBUG"),
        "enable_ipv6": boolean(env, "ANYVM_ENABLE_IPV6"),
        "gic": gic,
        "sha512": digest,
        "size": integer(env, "ANYVM_BASE_SIZE", "", 1, 64 * 1024**3),
        "url": url,
        "memory": integer(env, "ANYVM_MEMORY_MB", 1024, 256, 2048 if acceleration == "tcg" else 16384),
        "cpus": integer(env, "ANYVM_CPUS", 1 if acceleration == "tcg" else 2, 1, 2 if acceleration == "tcg" else 16),
        "stop_timeout": integer(env, "ANYVM_STOP_TIMEOUT", 300, 1, 300),
        "readiness_port": integer(env, "ANYVM_READINESS_PORT", 8080, 1, 65535),
        "readiness_timeout": integer(env, "ANYVM_READINESS_TIMEOUT", 3600 if acceleration == "tcg" else 1200, 1, 86400),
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
    elif platform.system() != "Linux" or platform.machine() not in ARCHITECTURES["x86_64"]:
        raise PermissionError("experimental TCG overrides are mapped only on Linux x86_64 hosts")
    if not Path("/usr/bin", QEMU_BINARIES[cfg["arch"]]).is_file():
        raise PermissionError("the pinned image is missing the required guest emulator")


class HTTPSRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        if urllib.parse.urlsplit(new_url).scheme != "https":
            raise ValueError("guest download refused a non-HTTPS redirect")
        return super().redirect_request(request, response, code, message, headers, new_url)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        return None


def verify_base(path, cfg):
    if path.stat().st_size != cfg["size"]:
        raise ValueError("base image size mismatch; state was preserved")
    digest = hashlib.sha512()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    if digest.hexdigest() != cfg["sha512"]:
        raise ValueError("base image checksum mismatch; state was preserved")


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


def prepare(cfg, data=DATA):
    base, disk, identity = (data / name for name in ("base.qcow2", "disk.qcow2", "profile.json"))
    profile = {key: cfg[key] for key in ("os", "release", "sha512", "size")}
    if cfg.get("arch", "x86_64") == "aarch64":
        profile.update(arch="aarch64", gic=cfg["gic"])
    if cfg.get("acceleration", "kvm") == "tcg":
        profile.update(arch=cfg["arch"], acceleration="tcg")
    for key in ("cpu_type", "network_card", "disk_interface"):
        if cfg.get(key):
            profile[key] = cfg[key]
    if identity.exists():
        if json.loads(identity.read_text()) != profile:
            raise ValueError("profile changed; preserve this volume and use a separate reviewed volume")
    elif any(path.exists() for path in (base, disk)):
        raise ValueError("unidentified guest state was preserved; restore its profile before use")
    else:
        identity.write_text(json.dumps(profile, sort_keys=True) + "\n")
    if not base.exists():
        import shutil

        if shutil.disk_usage(data).free < cfg["size"] + 128 * 1024**2:
            raise ValueError("insufficient free space for the approved base image")
        partial = data / "base.qcow2.part"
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
        verify_base(partial, cfg)
        partial.rename(base)
    else:
        verify_base(base, cfg)
    base_info = image_info(base)
    if any(key in base_info for key in ("backing-filename", "full-backing-filename")):
        raise ValueError("base image must not depend on an external backing file")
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
        "-monitor": "tcp:127.0.0.1:",
        "-serial": "mon:stdio",
        "-chardev": "socket,id=serial0,",
        "-netdev": "user,id=net0,",
    }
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
        if option in ("-qmp", "-vnc", "-gdb", "-spice", "-incoming", "-daemonize",
                      "-net", "-nic", "-accel", "-M", "-s"):
            raise ValueError(f"unapproved upstream QEMU option: {option}")
        if option == "-display" and (index + 1 == len(args) or args[index + 1] != "none"):
            raise ValueError("only a headless display is allowed")
        if option in replacements:
            if (option in seen or index + 1 == len(args)
                    or not args[index + 1].startswith(expected[option])):
                raise ValueError("upstream QEMU control/network contract changed")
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
        raise ValueError(f"expected {'native KVM' if expected_acceleration == 'kvm' else 'explicit TCG'}, CPU, and the pinned AnyVM console contract")
    return result + ["-qmp", f"unix:{data}/qmp.sock,server=on,wait=off"]


def launch_command(cfg, disk):
    arch = cfg.get("arch", "x86_64")
    command = [
        "/usr/bin/python3", str(ROOT / "upstream.py"),
        "--os", cfg["os"], "--release", cfg["release"], "--arch", arch,
        "--qcow2", str(disk), "--data-dir", str(DATA / "runtime"),
        "--mem", str(cfg["memory"]), "--cpu", str(cfg["cpus"]),
        "--console", "--ssh-port", "off", "--loopback-only", "--vnc", "off", "--remote-vnc", "no",
    ]
    if arch == "aarch64":
        command.extend(["--firmware", ARM_FIRMWARE, "--firmware-vars", ARM_VARS])
    elif arch == "riscv64":
        command.extend(["--firmware", RISCV_FIRMWARE, "--firmware-vars", RISCV_VARS])
    if cfg.get("acceleration", "kvm") == "tcg":
        command.append("--tcg")
    else:
        command.append("--require-accel")
    for key, option in (("cpu_type", "--cpu-type"), ("network_card", "--nc"),
                        ("disk_interface", "--disktype")):
        if cfg.get(key):
            command.extend([option, cfg[key]])
    if cfg.get("debug"):
        command.append("--debug")
    if cfg.get("enable_ipv6"):
        command.append("--enable-ipv6")
    return command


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
    except json.JSONDecodeError as error:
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


def supervise(command, env, timeout, data=DATA, stop=STOP,
              ready_check=None, ready_timeout=0):
    (data / "qmp.sock").unlink(missing_ok=True)
    (data / "qemu-exit.json").unlink(missing_ok=True)
    process = subprocess.Popen(command, env=env, stdin=subprocess.DEVNULL)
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
                    qmp("system_powerdown" if want_stop else "query-status", data)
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
        status = data / "qemu-exit.json"
        if not status.exists() or json.loads(status.read_text()) != {"returncode": 0}:
            raise RuntimeError("QEMU did not exit cleanly or its exit status is missing")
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


def main():
    os.umask(0o077)
    try:
        executable = Path(sys.argv[0]).name
        if executable in QEMU_BINARIES.values():
            arch = os.environ.get("ANYVM_GUEST_ARCH", executable.removeprefix("qemu-system-"))
            if QEMU_BINARIES.get(arch) != executable:
                raise ValueError("guest architecture does not match the intercepted QEMU binary")
            args = sys.argv[1:]
            if args in (["--version"], ["-version"], ["-accel", "help"]):
                os.execv(f"/usr/bin/{executable}", [executable] + args)
            args = normalize_qemu(args, os.environ, arch=arch)
            (DATA / "qemu-command.json").write_text(json.dumps(args) + "\n")
            result = subprocess.run([f"/usr/bin/{executable}"] + args, check=False)
            (DATA / "qemu-exit.json").write_text(json.dumps({"returncode": result.returncode}) + "\n")
            return result.returncode
        cfg = config(os.environ)
        signal.signal(signal.SIGTERM, lambda *_: STOP.set())
        signal.signal(signal.SIGINT, lambda *_: STOP.set())
        require_host(cfg)
        if cfg["arch"] == "aarch64" and not all(Path(p).is_file() for p in (ARM_FIRMWARE, ARM_VARS)):
            raise PermissionError("pinned ARM UEFI CODE/VARS firmware is missing")
        if cfg["arch"] == "riscv64" and not all(Path(p).is_file() for p in (RISCV_FIRMWARE, RISCV_VARS)):
            raise PermissionError("pinned RISC-V UEFI CODE/VARS firmware is missing")
        DATA.mkdir(mode=0o700, exist_ok=True)
        DATA.chmod(0o700)
        with (DATA / "owner.lock").open("a") as owner:
            fcntl.flock(owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
            disk = prepare(cfg)
            if STOP.is_set():
                raise InterruptedError("stopped before VM launch")
            (DATA / "home").mkdir(exist_ok=True)
            env = {
                "PATH": f"{ROOT}/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
                "HOME": str(DATA / "home"),
                "LANG": "C.UTF-8",
                "ANYVM_FORWARD_BIND": os.environ.get("ANYVM_FORWARD_BIND", "127.0.0.1"),
                "ANYVM_FORWARD_PORTS": os.environ.get("ANYVM_FORWARD_PORTS", ""),
                "ANYVM_ARM_GIC": cfg["gic"],
                "ANYVM_ACCELERATION": cfg["acceleration"],
                "ANYVM_GUEST_ARCH": cfg["arch"],
                "ANYVM_READINESS_PORT": str(cfg["readiness_port"]),
                "ANYVM_ENABLE_IPV6": "1" if cfg["enable_ipv6"] else "0",
            }
            return supervise(
                launch_command(cfg, disk), env, cfg["stop_timeout"],
                ready_check=lambda: guest_readiness(cfg),
                ready_timeout=cfg["readiness_timeout"],
            )
    except PermissionError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 78
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 70


if __name__ == "__main__":
    raise SystemExit(main())
