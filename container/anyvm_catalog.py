"""Pinned adapter capabilities; upstream remains responsible for guest defaults."""

UPSTREAM_VERSION = "0.7.9"
ARCHITECTURES = {"x86_64": ("x86_64", "amd64"), "aarch64": ("aarch64", "arm64")}
ARCH_ALIASES = {alias: arch for arch, aliases in ARCHITECTURES.items() for alias in aliases}
READINESS_HOST_PORT = 18080
FIRMWARE = {
    "aarch64": ("/usr/share/AAVMF/AAVMF_CODE.fd", "/usr/share/AAVMF/AAVMF_VARS.fd"),
    "riscv64": ("/usr/share/qemu-efi-riscv64/RISCV_VIRT_CODE.fd",
                "/usr/share/qemu-efi-riscv64/RISCV_VIRT_VARS.fd"),
}
QEMU_BINARIES = {
    "x86_64": "qemu-system-x86_64", "i386": "qemu-system-i386",
    "aarch64": "qemu-system-aarch64", "riscv64": "qemu-system-riscv64",
    "powerpc64": "qemu-system-ppc64", "ppc64le": "qemu-system-ppc64",
}
GUEST_ARCH_NAMES = {
    "x86_64": "amd64", "i386": "i386", "aarch64": "arm64",
    "riscv64": "riscv64", "powerpc64": "powerpc64", "ppc64le": "ppc64le",
}

# Identity, native-KVM candidates, additional explicitly emulated candidates.
CATALOG = {
    "freebsd": ("FreeBSD", ("x86_64", "aarch64"), ("riscv64", "powerpc64")),
    "hardenedbsd": ("HardenedBSD", ("x86_64",), ()),
    "hyprbsd": ("HyprBSD", ("x86_64",), ()),
    "opnsense": ("OPNsense", ("x86_64",), ()),
    "ghostbsd": ("GhostBSD", ("x86_64",), ()),
    "midnightbsd": ("MidnightBSD", ("x86_64",), ()),
    "nextbsd": ("NextBSD", ("x86_64", "aarch64"), ()),
    "openbsd": ("OpenBSD", ("x86_64", "aarch64"), ("riscv64",)),
    "netbsd": ("NetBSD", ("x86_64", "aarch64"), ("riscv64",)),
    "dragonflybsd": ("DragonFlyBSD", ("x86_64",), ()),
    "solaris": ("Solaris", ("x86_64",), ()),
    "omnios": ("OmniOS", ("x86_64",), ()),
    "openindiana": ("OpenIndiana", ("x86_64",), ()),
    "tribblix": ("Tribblix", ("x86_64",), ()),
    "haiku": ("Haiku", ("x86_64",), ()),
    "ubuntu": ("Ubuntu", ("x86_64", "aarch64"), ()),
    "debian": ("Debian", ("x86_64", "aarch64"), ("riscv64", "ppc64le")),
    "rockylinux": ("Rocky Linux", ("x86_64", "aarch64"), ("ppc64le",)),
    "almalinux": ("AlmaLinux", ("x86_64", "aarch64"), ("ppc64le",)),
    "openeuler": ("openEuler", ("x86_64", "aarch64"), ("riscv64",)),
    "alpine": ("Alpine", ("x86_64", "aarch64"), ("riscv64",)),
    "blissos": ("BlissOS", ("x86_64",), ()),
    "hurd": ("GNU Hurd", ("x86_64",), ("i386",)),
    "plan9": ("Plan 9", ("x86_64",), ()),
    "reactos": ("ReactOS", (), ("i386",)),
    "libernt": ("LiberNT", ("x86_64", "aarch64"), ()),
    "riscos": ("RISC OS", (), ()),
    "redox": ("Redox", ("x86_64",), ()),
}
GUEST_NAMES = {guest: item[0] for guest, item in CATALOG.items()}
GUESTS = tuple(CATALOG)
GUEST_ARCHITECTURES = {guest: item[1] for guest, item in CATALOG.items()}
EMULATED_GUEST_ARCHITECTURES = {guest: item[1] + item[2] for guest, item in CATALOG.items()}
EMULATED_RELEASES = {
    ("debian", "riscv64"): "13",
    ("rockylinux", "ppc64le"): "10",
    ("almalinux", "ppc64le"): "10",
    ("alpine", "riscv64"): "3.24",
}
BLOCKED_GUESTS = {"riscos": "Requires a separately pinned patched QEMU and ROM; not bundled"}
CPU_TYPES = {"x86_64": ("max", "qemu64"), "aarch64": ("max", "cortex-a72", "neoverse-n1")}
NETWORK_CARDS = {
    "x86_64": ("e1000", "e1000e", "virtio-net-pci"),
    "aarch64": ("e1000", "virtio-net-pci"),
}
DISK_INTERFACES = {"x86_64": ("virtio", "ide", "sata", "nvme"), "aarch64": ("virtio", "nvme")}
CLI_VALUES = (
    ("cpu_type", "ANYVM_CPU_TYPE", "--cpu-type", CPU_TYPES),
    ("network_card", "ANYVM_NETWORK_CARD", "--nc", NETWORK_CARDS),
    ("disk_interface", "ANYVM_DISK_INTERFACE", "--disktype", DISK_INTERFACES),
)
CLI_SWITCHES = (("debug", "ANYVM_DEBUG", "--debug"), ("enable_ipv6", "ANYVM_ENABLE_IPV6", "--enable-ipv6"))

# Default and contract are also the offline CLI's variable reference.
VARIABLES = {
    "ANYVM_ENABLE_EXPERIMENTAL": ("0", "1 explicitly enables the adapter"),
    "ANYVM_OS": ("freebsd", "Select an OS; stock images come from its pinned AnyVM builder"),
    "ANYVM_RELEASE": ("", "Automatic from the pinned builder; required for custom images"),
    "ANYVM_GUEST_ARCH": ("native", "Upstream arch or amd64/arm64 alias"),
    "ANYVM_ACCELERATION": ("kvm", "kvm or explicit tcg; no automatic fallback"),
    "ANYVM_ARM_GIC": ("host / 3 for TCG", "ARM64 only: host, 2, 3"),
    "ANYVM_STATE_MODE": ("persistent", "persistent or temporary; temporary writes require /run/anyvm-state tmpfs"),
    "ANYVM_BASE_URL": ("", "Optional custom HTTPS qcow2; requires release, SHA-512 and size"),
    "ANYVM_BASE_SHA512": ("", "Required lowercase SHA-512 when using a custom URL"),
    "ANYVM_BASE_SIZE": ("", "Required custom-image byte count, 1..68719476736"),
    "ANYVM_MEMORY_MB": ("1024", "256..16384; TCG maximum 2048; container limit is separate"),
    "ANYVM_CPUS": ("2 / 1 for TCG", "1..16; TCG maximum 2; container quota is separate"),
    "ANYVM_STOP_TIMEOUT": ("300", "1..300 seconds; shorter than Compose stop grace"),
    "ANYVM_READINESS_PORT": ("8080", "Guest HTTP identity service, 1..65535"),
    "ANYVM_READINESS_TIMEOUT": ("1200 / 3600 for TCG", "1..86400 seconds"),
    "ANYVM_FORWARD_BIND": ("127.0.0.1", "127.0.0.1 or explicitly exposed 0.0.0.0"),
    "ANYVM_FORWARD_PORTS": ("", "[tcp:|udp:]host:guest pairs; host 18080 and guest 22/23 reserved"),
    "ANYVM_VNC": ("0", "1 enables an unauthenticated VNC console on the private /data/vnc.sock Unix socket"),
    "ANYVM_CPU_TYPE": ("", "TCG-only allowlisted model; empty retains upstream default"),
    "ANYVM_NETWORK_CARD": ("", "Allowlisted virtual NIC; empty retains upstream default"),
    "ANYVM_DISK_INTERFACE": ("", "Allowlisted virtual disk interface; empty retains upstream default"),
    "ANYVM_ENABLE_IPV6": ("0", "0 or 1"),
    "ANYVM_DEBUG": ("0", "0 or 1; upstream diagnostics"),
    "ANYVM_SEED_PATH": ("", "Optional absolute read-only provisioning disk under /run/anyvm-seed/"),
    "ANYVM_SEED_SHA512": ("", "Required exact SHA-512 when ANYVM_SEED_PATH is set; maximum 16 MiB"),
    "ANYVM_VER": (UPSTREAM_VERSION, "Build-pinned; not a runtime upgrade control"),
}
SUPPORTED_VARIABLES = frozenset(VARIABLES)


def canonical_arch(value):
    return ARCH_ALIASES.get(value, value)


def catalog(acceleration):
    arches = GUEST_ARCHITECTURES if acceleration == "kvm" else EMULATED_GUEST_ARCHITECTURES
    return {
        guest: {
            "identity": GUEST_NAMES[guest], "architectures": arches[guest],
            "builder": f"https://github.com/anyvm-org/{guest}-builder",
            "blocked": BLOCKED_GUESTS.get(guest, ""),
        }
        for guest in GUESTS
    }
