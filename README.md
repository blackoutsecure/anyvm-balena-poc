![BlackOut Secure AnyVM on balena](https://raw.githubusercontent.com/blackoutsecure/anyvm-balena-poc/42a9c89b331ab95a2031a344c40b63494d91e787/assets/marketplace-banner.png)

# AnyVM on balena

**Pick an OS. Deploy with balena. Run your VM.**

Run a supported AnyVM OS on a balena-managed device by setting `ANYVM_OS`.
The adapter downloads and verifies the image from AnyVM's pinned builder,
selects the device's architecture and starts the VM. No image preparation,
download URL or checksum entry needed.

Built by [BlackOut Secure](https://blackoutsecure.app), powered by
[AnyVM](https://anyvm.org/) and [balena](https://www.balena.io/).
Independent community preview; not an official or production-supported product.
Thanks to [Neil Pang](https://github.com/neilpang) for AnyVM and its headless
interface.

[![Deploy with balena](https://assets.balena.io/2027/deploy.svg)](https://dashboard.balena-cloud.com/deploy?repoUrl=https%3A%2F%2Fgithub.com%2Fblackoutsecure%2Fanyvm-balena-poc)
&nbsp; [Deploy for ARM64](https://dashboard.balena-cloud.com/deploy?repoUrl=https%3A%2F%2Fgithub.com%2Fblackoutsecure%2Fanyvm-balena-poc&defaultDeviceType=generic-aarch64)

**Start here:** [Quick start](#quick-start) · [Custom images](#bring-your-own-image)
· [Supported guests](#supported-guests) · [Configuration](#configuration)
· [Display and GPU](#display-and-gpu) · [Storage](#storage-and-upgrades)
· [Tests](#development-and-tests)

## Quick start

1. Click **Deploy with balena** above and add a supported device with
   working `/dev/kvm`. Use the **ARM64** link for an ARM64 fleet.
2. In balenaCloud, set these **`anyvm` service variables**:

```env
ANYVM_OS=debian
ANYVM_ENABLE_EXPERIMENTAL=1
```

**That's it.** First start downloads the OS; later starts reuse its verified
image and saved disk. Watch boot output in the service logs.
Leave `ANYVM_RELEASE` and `ANYVM_BASE_*` empty, and leave `ANYVM_GUEST_ARCH`
unset for automatic selection. Set the enable variable last.

Want FreeBSD or Ubuntu instead? Use `ANYVM_OS=freebsd` or `ANYVM_OS=ubuntu`
on a **fresh VM volume**. Choose from [Supported guests](#supported-guests).
The selected OS must support your device's architecture.

Optional: set `ANYVM_VNC=1` for the [private display console](#display-and-gpu),
or `ANYVM_MEMORY_MB=768` for a smaller VM. Defaults are 1 GiB guest RAM and
persistent storage; leave room for QEMU and balenaOS too.

Stock-image health means **QEMU is running**, not that an application inside
the OS is ready. Images retain their upstream configuration and credentials;
keep them isolated. [Custom images](#bring-your-own-image) can add your software
and application readiness checks.

## Bring your own image

Use your own preinstalled OS and software instead of an AnyVM builder image. The
image must match an OS, release, guest architecture and acceleration mode
accepted in [Supported guests](#supported-guests). A custom image does not
add an unsupported OS or architecture to the adapter.

### 1. Prepare the guest

Start with a trusted, installed image for the selected OS and guest
architecture. Prepare it using your own VM or image-building process; this App
does not install an ISO, inject files or install guest services. Check that:

- The image boots headlessly with the selected AnyVM/QEMU firmware and virtual
  disk and network devices. A physical-device image is not necessarily a
  compatible virtual-machine image.
- Networking starts automatically, and the guest handles an ACPI power-button
  request by shutting down cleanly.
- A service starts after networking and shutdown handling are ready. It returns
  the exact [readiness JSON](#guest-readiness-and-shutdown) on the guest
  network interface. For a disposable test, see the
  [optional hello-world service](examples/hello-world/README.md); install and
  configure it yourself, or provide an equivalent for your guest OS.
- Default passwords, shared builder keys and unnecessary credentials are
  removed. The image and later backups may contain sensitive data.

Test boot, the readiness endpoint, clean shutdown and reboot in your
preparation environment. Shut down the guest before copying or checking its
disk; do not modify an image while it is being used.

### 2. Check the disk format

The adapter needs a **standalone qcow2** file, without an external backing or
data file, from 1 byte to 64 GiB. Custom URLs must serve uncompressed qcow2;
the automatic stock-image path handles its own archives. With `qemu-img`
installed on your workstation, inspect and
check the stopped, trusted image:

```sh
qemu-img info --output=json /path/to/guest.qcow2
qemu-img check /path/to/guest.qcow2
```

The format must be `qcow2` and the metadata must not name a backing file or
external data file. If you have a trusted **raw disk image**, you can convert
it to a new standalone qcow2 before checking it:

```sh
qemu-img convert -f raw -O qcow2 /path/to/guest.raw /path/to/guest.qcow2
```

Choose a new output path and keep the original. Conversion changes the disk
format; it does not install an OS or make a hardware-specific image bootable.

### 3. Host the exact file

Upload the checked qcow2 to an HTTPS location reachable from the balena device.
Use a URL without embedded credentials, query parameters or a fragment; the
server must return the actual qcow2 bytes, not a login page or archive. HTTPS
redirects must remain HTTPS. The adapter does not supply custom authentication
headers; use network-level access controls where appropriate, and do not publish
an image containing secrets.

Keep the hosted file unchanged. Confirm that a downloaded copy has the same
bytes as the local file, for example with
`cmp /path/to/guest.qcow2 /path/to/downloaded.qcow2`. The adapter verifies the
size and SHA-512 before using it; an inaccessible URL, different bytes or an
oversized file fails startup.

### 4. Generate and apply the settings

From this repository on your workstation, use the same local file you uploaded:

```sh
python3 scripts/anyvm-profile.py /path/to/guest.qcow2 \
  --url https://images.example.org/guest.qcow2 \
  --os debian --release 13 --arch amd64 > .env.anyvm
```

Replace the path, URL, OS, release and architecture with your reviewed image's
values. For example, use `--arch aarch64` for a matching 64-bit ARM guest.
The helper checks the qcow2 metadata, calculates `ANYVM_BASE_SIZE` and
`ANYVM_BASE_SHA512`, and generates the other service variables. It does not
upload the file, check the URL, install services or prove that the image boots.

Deploy to a matching device as in [Quick start](#quick-start).
Copy the generated values into the `anyvm` service variables; `.env.anyvm` is
not imported automatically. **Apply `ANYVM_ENABLE_EXPERIMENTAL=1` last**, even
though the helper includes it in the output. For software emulation, follow
the [TCG setup](#host-architectures-and-selectable-devices) and generate the
profile with `--acceleration tcg`.

Optional settings can be added to the same command, for example
`--set ANYVM_MEMORY_MB=768 --set ANYVM_CPUS=1`. The helper validates the
complete custom profile and prints variables; it does not upload the image.

### 5. Verify and update safely

Check the service logs for `AnyVM guest readiness verified`, then exercise your
guest workload and clean shutdown on the exact device. A valid checksum or
accepted profile alone does not prove a successful boot or hardware support.

An updated image has a new checksum and is a new profile. Back up the stopped
existing volume and use a separate volume for the new profile; do not overwrite
or delete existing state to bypass the profile guard. See
[Storage and upgrades](#storage-and-upgrades) for backup and restore guidance.

## How it works

![AnyVM on balena architecture](assets/anyvm-balena-architecture.svg)

1. balena builds the architecture-specific container and supplies its variables,
   named data volume and explicitly mapped `/dev/kvm`.
2. The adapter locks the volume and resolves the OS from the builder version
   pinned in AnyVM v0.7.9. It checks GitHub's published archive size and SHA-256,
   extracts the qcow2, and records its SHA-512. Custom URLs use your supplied
   size and SHA-512 instead.
3. It creates a copy-on-write overlay and per-guest writable firmware, using
   either persistent storage or temporary memory-backed state.
4. Checksum-pinned **AnyVM v0.7.9** selects the guest defaults through its public
   headless `--dry-run` JSON interface. The adapter validates that command,
   keeps control private and supervises QEMU directly.
5. Stock images use private QMP health checks. Custom images must report their
   HTTP readiness identity. Service stop requests ACPI powerdown over QMP.

Automatic selection prefers the newest non-desktop release for the exact
architecture, or a desktop release when no non-desktop image exists. Missing
images, missing published checksums, rate limits and download errors stop
startup; there is no cross-architecture fallback. The selected image is
cached with its metadata and never silently replaced on restart.

No launcher interception, shell-evaluated arguments, guest SSH keys, automatic
console tunnel, extra guest agent or automatic package installer is involved.
Serial output goes to service logs. Unexpected exits and forced shutdowns are
errors; `restart: "no"` avoids an automatic reboot loop.

## Supported guests

1. Pick your balena device architecture: **`amd64`** or **`aarch64`**.
2. Find your OS below and set `ANYVM_OS` to the value in the first column.
3. If its device column shows ✅, the configuration is mapped for KVM.
   The last column lists extra guest architectures available through slower
   software emulation on an `amd64` host.

**✅ marks a supported configuration; ❌ means it is not mapped.**
See [tested combinations](#what-has-actually-passed) for boot results.
Stock-image availability depends on the pinned builder's published assets.
Only custom images need your own [readiness service](#guest-readiness-and-shutdown).
The guest name links to AnyVM's documentation and is the exact `guest_os`
readiness value; **builder** links to its AnyVM GitHub repository.

| ANYVM_OS | AnyVM GUEST | balena `amd64` KVM[^arch-amd64] | balena `aarch64` KVM[^arch-arm64] | Extra emulated guests[^arch-tcg] |
| --- | --- | --- | --- | --- |
| `freebsd` | [`FreeBSD`](https://anyvm.org/docs/guests.html#freebsd) · [builder](https://github.com/anyvm-org/freebsd-builder) | ✅ | ✅ | `riscv64`, `powerpc64` |
| `hardenedbsd` | [`HardenedBSD`](https://anyvm.org/docs/guests.html#hardenedbsd) · [builder](https://github.com/anyvm-org/hardenedbsd-builder) | ✅ | ❌ | — |
| `hyprbsd`[^os-desktop] | [`HyprBSD`](https://anyvm.org/docs/guests.html#hyprbsd) · [builder](https://github.com/anyvm-org/hyprbsd-builder) | ✅ | ❌ | — |
| `openbsd` | [`OpenBSD`](https://anyvm.org/docs/guests.html#openbsd) · [builder](https://github.com/anyvm-org/openbsd-builder) | ✅ | ✅ | `riscv64` |
| `netbsd`[^os-netbsd] | [`NetBSD`](https://anyvm.org/docs/guests.html#netbsd) · [builder](https://github.com/anyvm-org/netbsd-builder) | ✅ | ✅ | `riscv64` |
| `dragonflybsd` | [`DragonFlyBSD`](https://anyvm.org/docs/guests.html#dragonflybsd) · [builder](https://github.com/anyvm-org/dragonflybsd-builder) | ✅ | ❌ | — |
| `midnightbsd` | [`MidnightBSD`](https://anyvm.org/docs/guests.html#midnightbsd) · [builder](https://github.com/anyvm-org/midnightbsd-builder) | ✅ | ❌ | — |
| `ghostbsd`[^os-desktop] | [`GhostBSD`](https://anyvm.org/docs/guests.html#ghostbsd) · [builder](https://github.com/anyvm-org/ghostbsd-builder) | ✅ | ❌ | — |
| `nextbsd`[^os-nextbsd] | [`NextBSD`](https://anyvm.org/docs/guests.html#nextbsd) · [builder](https://github.com/anyvm-org/nextbsd-builder) | ✅ | ✅ | — |
| `opnsense`[^os-opnsense] | [`OPNsense`](https://anyvm.org/docs/guests.html#opnsense) · [builder](https://github.com/anyvm-org/opnsense-builder) | ✅ | ❌ | — |
| `solaris` | [`Solaris`](https://anyvm.org/docs/guests.html#solaris) · [builder](https://github.com/anyvm-org/solaris-builder) | ✅ | ❌ | — |
| `omnios` | [`OmniOS`](https://anyvm.org/docs/guests.html#omnios) · [builder](https://github.com/anyvm-org/omnios-builder) | ✅ | ❌ | — |
| `openindiana` | [`OpenIndiana`](https://anyvm.org/docs/guests.html#openindiana) · [builder](https://github.com/anyvm-org/openindiana-builder) | ✅ | ❌ | — |
| `tribblix` | [`Tribblix`](https://anyvm.org/docs/guests.html#tribblix) · [builder](https://github.com/anyvm-org/tribblix-builder) | ✅ | ❌ | — |
| `ubuntu` | [`Ubuntu`](https://anyvm.org/docs/guests.html#ubuntu) · [builder](https://github.com/anyvm-org/ubuntu-builder) | ✅ | ✅ | — |
| `debian`[^os-debian] | [`Debian`](https://anyvm.org/docs/guests.html#debian) · [builder](https://github.com/anyvm-org/debian-builder) | ✅ | ✅ | `riscv64`, `ppc64le` |
| `openeuler` | [`openEuler`](https://anyvm.org/docs/guests.html#openeuler) · [builder](https://github.com/anyvm-org/openeuler-builder) | ✅ | ✅ | `riscv64` |
| `rockylinux`[^os-power] | [`Rocky Linux`](https://anyvm.org/docs/guests.html#rockylinux) · [builder](https://github.com/anyvm-org/rockylinux-builder) | ✅ | ✅ | `ppc64le` |
| `almalinux`[^os-power] | [`AlmaLinux`](https://anyvm.org/docs/guests.html#almalinux) · [builder](https://github.com/anyvm-org/almalinux-builder) | ✅ | ✅ | `ppc64le` |
| `alpine`[^os-alpine] | [`Alpine`](https://anyvm.org/docs/guests.html#alpine) · [builder](https://github.com/anyvm-org/alpine-builder) | ✅ | ✅ | `riscv64` |
| `blissos`[^os-desktop] | [`BlissOS`](https://anyvm.org/docs/guests.html#blissos) · [builder](https://github.com/anyvm-org/blissos-builder) | ✅ | ❌ | — |
| `haiku`[^os-desktop] | [`Haiku`](https://anyvm.org/docs/guests.html#haiku) · [builder](https://github.com/anyvm-org/haiku-builder) | ✅ | ❌ | — |
| `hurd` | [`GNU Hurd`](https://anyvm.org/docs/guests.html#hurd) · [builder](https://github.com/anyvm-org/hurd-builder) | ✅ | ❌ | `i386` |
| `plan9` | [`Plan 9`](https://anyvm.org/docs/guests.html#plan9) · [builder](https://github.com/anyvm-org/plan9-builder) | ✅ | ❌ | — |
| `reactos`[^os-reactos] | [`ReactOS`](https://anyvm.org/docs/guests.html#reactos) · [builder](https://github.com/anyvm-org/reactos-builder) | ❌ | ❌ | `i386` |
| `libernt` | [`LiberNT`](https://anyvm.org/docs/guests.html#libernt) · [builder](https://github.com/anyvm-org/libernt-builder) | ✅ | ✅ | — |
| `riscos`[^os-riscos] | [`RISC OS`](https://anyvm.org/docs/guests.html#riscos) · [builder](https://github.com/anyvm-org/riscos-builder) | ❌ | ❌ | — |
| `redox`[^os-redox] | [`Redox`](https://anyvm.org/docs/guests.html#redox) · [builder](https://github.com/anyvm-org/redox-builder) | ✅ | ❌ | — |

[^arch-amd64]: balena calls the host architecture `amd64`; AnyVM calls it
    `x86_64`. Both names select the same 64-bit guest architecture here.
[^arch-arm64]: balena calls the host architecture `aarch64`; AnyVM also uses
    `aarch64`. The adapter accepts `arm64` as an equivalent guest setting.
[^arch-tcg]: Extra guest architectures are AnyVM names, **not balena device
    architectures**. Set `ANYVM_ACCELERATION=tcg` and `ANYVM_GUEST_ARCH` to
    the listed value on an `amd64` host. TCG can also run the matching native
    guest; an `aarch64` host only permits `aarch64` TCG guests. See
    [TCG setup](#host-architectures-and-selectable-devices). `powerpc64` and
    `ppc64le` are distinct guest architectures, not interchangeable aliases.
[^os-desktop]: These guests are desktop-oriented; enable the optional VNC
    console for display access. It uses virtual graphics, not GPU passthrough.
[^os-netbsd]: The non-ACPI `11.0-microvm` path is not reproduced; verify
    shutdown for the selected image.
[^os-nextbsd]: A rolling-preview OS; the selected builder image is frozen
    in the volume rather than refreshed on each restart.
[^os-opnsense]: Networking is user-mode NAT, not a physical NIC or bridge; this
    is not a physical firewall deployment.
[^os-debian]: `riscv64` accepts release `13` and dotted versions such as `13.1`.
[^os-power]: `ppc64le` is restricted to release `10` and its dotted versions.
[^os-alpine]: `riscv64` is restricted to release `3.24` and its dotted versions.
[^os-reactos]: `i386` requires TCG; use VNC for its graphical console.
[^os-riscos]: Blocked: the required patched emulator and ROM are not bundled.
[^os-redox]: AnyVM's interactive video-menu handling is not reproduced;
    verify headless boot, readiness and shutdown.

AnyVM's [upstream coverage](https://anyvm.org/#coverage) is broader and may
describe a newer version than this App's pinned v0.7.9. Other upstream
architectures, including `sparc64`, `s390x`, `loongarch64`, `alpha`, `armv7`
and 32-bit `powerpc`, are not mapped here; NetBSD `i386` is not mapped either.
Use `python3 scripts/anyvm-profile.py --list --json` for the adapter catalog,
or add `--acceleration tcg` for its emulated guest mappings.

### What has actually passed

| Workload / environment | Evidence and limits |
| --- | --- |
| Debian 13, amd64 and arm64, native-architecture hosted runners with TCG | [Boot, readiness, clean stop, restart, independent restore and both storage modes passed](https://github.com/blackoutsecure/anyvm-balena-poc/actions/runs/48994756409) on the consolidated QEMU 10.0.13 source |
| Debian 13 state from the pinned v0.1.8 baseline, both architectures | [Offline upgrade drill passed](https://github.com/blackoutsecure/anyvm-balena-poc/actions/runs/48993008679): copies booted on the updated runtime; original volumes stayed unchanged |
| FreeBSD 15.1, amd64, local Docker with TCG | Prepared qcow2 downloaded over HTTPS; readiness, clean shutdown and persistent restart passed |
| Guest coverage matrix | Configuration checks and paused TCG emulator checks; not guest boots |

Physical-device KVM testing is separate from these checks.

### Host architectures and selectable devices

The following are the device types listed in this App's `balena.yml`, using
names, machine names and architectures from
[balena's supported-device table](https://docs.balena.io/reference/hardware/devices).
Choose the device type when creating the fleet or adding a device; it is not
selected by an `ANYVM_` service variable.

| balena device name | Machine name | balena architecture | KVM guest setting |
| --- | --- | --- | --- |
| Generic x86_64 (GPT) | `generic-amd64` | `amd64` | `ANYVM_GUEST_ARCH=amd64` |
| Generic x86_64 (legacy MBR) | `genericx86-64-ext` | `amd64` | `ANYVM_GUEST_ARCH=amd64` |
| Intel NUC | `intel-nuc` | `amd64` | `ANYVM_GUEST_ARCH=amd64` |
| Generic AARCH64 | `generic-aarch64` | `aarch64` | `ANYVM_GUEST_ARCH=aarch64` |
| Raspberry Pi 4 (using 64bit OS) | `raspberrypi4-64` | `aarch64` | `ANYVM_GUEST_ARCH=aarch64` |
| Nvidia Jetson TX2 | `jetson-tx2` | `aarch64` | `ANYVM_GUEST_ARCH=aarch64` |

Use the table together with the guest selector table above: for KVM, the
selected OS must also list that guest architecture. Every device needs a
usable `/dev/kvm`, sufficient RAM and storage, and a compatible VM
image. Check CPU virtualization/firmware, available memory, power and storage
on the exact device. ARM devices are experimental; Jetson GPU passthrough is
not provided. The 2 GiB container limit is not a hardware requirement or fit
guarantee. Missing `/dev/kvm` can prevent the Compose service from starting
even while the VM is disabled.

balenaHub may filter its device list by the App's AMD64 default. Use the ARM64
deploy link and verify the actual fleet architecture and device type.
32-bit balena hosts are not supported. The container architecture is selected
by the fleet; `ANYVM_GUEST_ARCH` selects the guest, not the container or device.

**Explicit emulation:** `ANYVM_ACCELERATION=tcg` opts into bounded software
emulation; there is no KVM-to-TCG fallback. Linux AMD64 hosts additionally map
selected i386, RISC-V and POWER guests; see the TCG catalog for exact combinations
and release restrictions. Linux ARM64 hosts only map native ARM64 guests.
For a host without KVM, also remove the `/dev/kvm` Compose mapping in your
reviewed deployment. TCG can be substantially slower; it is a test/compatibility
option, not a substitute for workload sizing.

## Configuration

Set these as service variables for `anyvm`. Unknown `ANYVM_` names fail
startup. The [profile helper](#4-generate-and-apply-the-settings) generates
custom-image settings. `ANYVM_OS`, `ANYVM_RELEASE` and `ANYVM_GUEST_ARCH`
become AnyVM's `--os`, `--release` and `--arch` arguments.

### Choose the guest

| Variable | Default when unset | Meaning |
| --- | --- | --- |
| `ANYVM_ENABLE_EXPERIMENTAL` | `0` | Set `1` to start the selected OS |
| `ANYVM_OS` | `freebsd` | Exact [guest selector](#supported-guests); passed to AnyVM as `--os` |
| `ANYVM_RELEASE` | Automatic | Release from the pinned builder; optionally choose an exact published release; required for a custom URL |
| `ANYVM_GUEST_ARCH` | Native container architecture | Match the balena device: `amd64` or `aarch64`; use a listed extra architecture for TCG |
| `ANYVM_BASE_URL` | Empty | Optional custom standalone qcow2 URL; HTTPS without credentials, query or fragment |
| `ANYVM_BASE_SHA512` | Empty | Required only with a custom URL; lowercase SHA-512 of its exact bytes |
| `ANYVM_BASE_SIZE` | Empty | Required only with a custom URL; exact byte size, 1 byte to 64 GiB |
| `ANYVM_ACCELERATION` | `kvm` | `kvm` or explicit `tcg`; native KVM requires matching architectures |

### Optional settings

| Variable | Default when unset | Meaning |
| --- | --- | --- |
| `ANYVM_STATE_MODE` | `persistent` | `persistent` or `temporary` |
| `ANYVM_MEMORY_MB` | `1024` | Guest RAM: 256–16384 MiB; TCG maximum 2048; container cap is separate |
| `ANYVM_CPUS` | `2`; TCG `1` | Guest vCPUs: 1–16; TCG maximum 2; container quota is separate |
| `ANYVM_READINESS_PORT` | `8080` | Custom-image guest HTTP readiness port, 1–65535 |
| `ANYVM_READINESS_TIMEOUT` | `1200`; TCG `3600` | Custom-image readiness deadline in seconds, 1–86400 |
| `ANYVM_STOP_TIMEOUT` | `300` | ACPI shutdown deadline, 1–300 seconds; keep below Compose's 330-second stop grace |
| `ANYVM_FORWARD_PORTS` | Empty | Comma-separated `[tcp:\|udp:]host:guest`; host ports 1024–65535; TCP by default |
| `ANYVM_FORWARD_BIND` | `127.0.0.1` | Container loopback, or deliberate `0.0.0.0` for other services |
| `ANYVM_VNC` | `0` | `1` enables the private [VNC console](#display-and-gpu) |

### Advanced settings

Leave virtual-device overrides empty to use AnyVM's guest defaults.

| Variable | Default when unset | Meaning |
| --- | --- | --- |
| `ANYVM_ARM_GIC` | `host`; ARM64 TCG `3` | ARM64 interrupt controller: `host`, `2`, `3`; TCG cannot use `host` |
| `ANYVM_CPU_TYPE` | Empty | TCG-only virtual CPU override: amd64 `max`, `qemu64`; arm64 `max`, `cortex-a72`, `neoverse-n1` |
| `ANYVM_NETWORK_CARD` | Empty | amd64 `e1000`, `e1000e`, `virtio-net-pci`; arm64 `e1000`, `virtio-net-pci` |
| `ANYVM_DISK_INTERFACE` | Empty | amd64 `virtio`, `ide`, `sata`, `nvme`; arm64 `virtio`, `nvme` |
| `ANYVM_ENABLE_IPV6` | `0` | `1` enables virtual-network IPv6; does not configure the host/LAN |
| `ANYVM_DEBUG` | `0` | `1` includes upstream command-construction diagnostics |
| `ANYVM_SEED_PATH` | Empty | Optional provisioning disk under `/run/anyvm-seed/`, at most 16 MiB |
| `ANYVM_SEED_SHA512` | Empty | Required SHA-512 when a seed is attached |
| `ANYVM_VER` | `0.7.9` | Build pin, not a runtime upgrade setting |

For the complete offline variable reference, run
`python3 scripts/anyvm-profile.py --variables` (add `--json` for JSON).

The manifest leaves release/URL/checksum/size empty for stock-image selection.
Setting any custom-image field requires the complete custom-image profile.
Increasing guest RAM/CPUs does not increase
Compose's `mem_limit` or `cpu_quota`; adjust both deliberately and leave room
for QEMU, firmware, temporary writes and the host.
Explicit balena/Compose variables override runtime defaults: the starter App
sets two vCPUs and a 1200-second readiness timeout, including when you select
TCG. Override those values explicitly if your emulation profile needs otherwise.

### Guest readiness and shutdown

For **custom images**, configure a service **inside the image** that starts after networking and the
ACPI shutdown handler are ready. It must return HTTP 200 at `/` on the selected
guest port with a JSON body of at most 4096 bytes:

```json
{"status":"ready","guest_os":"Debian","architecture":"amd64"}
```

Use the catalog's exact `identity` name and the guest architecture (`amd64`,
`arm64`, `i386`, `riscv64`, `powerpc64` or `ppc64le`). The endpoint must be
reachable through the guest's virtual NIC, not only guest loopback.
Readiness is a guest-supplied signal, not OS attestation or continuous
application monitoring. The Docker healthcheck rechecks it.

The optional [hello-world server](examples/hello-world/README.md) provides
readiness and `/hello` using Python's standard library. The adapter does not
install it; guests without Python need an equivalent service. Use it only in
isolated test guests. Test clean ACPI powerdown before sealing your image.

### Networking and additional services

QEMU user-mode networking supplies the virtual guest network. No incoming
application ports are published by default. Container port `18080` is reserved
for private readiness; guest SSH/telnet ports `22` and `23` cannot be forwarded.

For example, `ANYVM_FORWARD_PORTS=tcp:18081:8080,udp:1053:53` forwards two
already-running guest services. With the default bind, only the AnyVM
container can reach them. To allow another Compose service to connect, set
`ANYVM_FORWARD_BIND=0.0.0.0`; that service can then use `anyvm:18081`.
LAN access additionally requires a deliberate Compose `ports` mapping and
appropriate authentication, encryption and firewalling. A variable does not
install a service, expose it on the device host, or configure a physical bridge.

### Display and GPU

Set the `anyvm` service variable `ANYVM_VNC=1` to enable QEMU's virtual
display at `/data/vnc.sock`. It is off by default, uses no TCP port, and
works with persistent or temporary guest state. It shows the selected
image's virtual screen; it does not install a desktop or accelerate graphics.

The socket has **no VNC authentication or encryption**: access grants control
of the guest screen and keyboard. It is protected by the private `/data`
directory and is intended only for trusted host administrators. Never publish
it or proxy it to an untrusted network. For example, an administrator can:

1. Use `balena device ssh DEVICE_UUID` to access the host, find the `anyvm`
   container with `balena-engine ps`, then inspect its `/data` mount:
   `balena-engine inspect CONTAINER_ID --format '{{range .Mounts}}{{if eq .Destination "/data"}}{{.Source}}{{end}}{{end}}'`.
   Append `/vnc.sock` to the resulting host path.
2. On the workstation, run `balena device tunnel DEVICE_UUID -p 22222:4321`.
   In another terminal, with an authorized host SSH account and key, run
   `ssh -N -p 4321 -L 127.0.0.1:5900:HOST_SOCKET_PATH USERNAME@127.0.0.1`,
   replacing `HOST_SOCKET_PATH` with the path from step 1. This requires host
   permission to access the socket and SSH stream-local forwarding support.
3. Connect a local VNC client to `127.0.0.1:5900`. Close both tunnels when done.
   The local workstation must also be trusted: local processes can connect to
   that port. The balena dashboard terminal is not a VNC viewer.

See [balena SSH and tunneling](https://docs.balena.io/learn/manage/ssh-access)
and [QEMU VNC security](https://www.qemu.org/docs/master/system/vnc-security.html).
Cloudlink is for administration, not a high-availability application path.
The [Guest acceptance workflow](.github/workflows/guest-acceptance.yml) boots
Debian 13 under TCG on AMD64 and ARM64 GitHub-hosted runners. It checks that
the booted guest draws the expected colors through the private VNC socket in
both storage modes. This tests virtual display output, not desktop sessions,
physical devices or GPU acceleration.

balena's [NVIDIA example](https://blog.balena.io/how-to-use-nvidia-gpu-on-x86-device-balenaOS/)
provides a GPU to **containers**, using host-kernel-specific drivers and
privileged setup. It does not pass a GPU to a VM. Raspberry Pi
[`gpu_mem`](https://docs.balena.io/reference/os/advanced#gpu-memory) configures
host GPU memory, not guest access. This adapter does **not** implement GPU,
PCI/VFIO or GPU-accelerated graphics passthrough; those need compatible hardware,
IOMMU isolation, host driver binding and device-specific qualification.

### Provisioning seeds, balena identity and hardware

An optional, guest-compatible seed disk can carry initial configuration.
Create it yourself, mount it read-only below `/run/anyvm-seed/`, and set both
seed variables. For a populated named volume, add
`anyvm-seed:/run/anyvm-seed:ro` and declare `anyvm-seed` in Compose. Keep it
unchanged while running. The selected virtual disk interface must support
upstream seed attachment. This is not a cloud-init generator or a secret store.

`python3 scripts/anyvm-profile.py --balena-context` prints only available
allowlisted identity: `BALENA_DEVICE_UUID`, `BALENA_DEVICE_NAME_AT_INIT`,
`BALENA_DEVICE_TYPE`, `BALENA_APP_ID`, `BALENA_APP_NAME`, `BALENA_SERVICE_NAME`
and `BALENA_RELEASE_HASH`. Run it in the intended environment; local output
does not discover remote devices. You may explicitly put this JSON into a
guest-compatible seed. API/Supervisor keys and arbitrary variables are excluded.
`--host` reports locally visible architecture and KVM access.

**No automatic environment or physical-device passthrough.** balena variables
configure the container; they do not become guest environment variables.
USB, GPU, GPIO, UART, PCI/VFIO, physical NICs, host mounts, raw QEMU arguments,
guest SSH, file sync and remote execution are not enabled by this adapter.
The only default host device is `/dev/kvm`. The optional authenticated hardware
sidecar belongs to the separate [historical FreeBSD lab](labs/freebsd/README.md),
not the generalized App.

## Storage and upgrades

| Mode | Guest writes | What survives a restart |
| --- | --- | --- |
| `persistent` | Copy-on-write disk and firmware in `anyvm-data:/data` | Guest changes and runtime records |
| `temporary` | Fresh overlay and firmware on `/run/anyvm-state` tmpfs | Verified base cache; any pre-existing persistent guest is preserved |

Stock images and their frozen selection live in `/data/stock-image/`.
Custom temporary images use `/data/temporary-base/`.

Temporary mode requires the supplied real tmpfs mount and fails closed without
it. Its 256 MiB budget includes firmware and all guest writes, counts toward
container memory, and can fill up. It is not secure erasure or a log-retention
policy. Custom images can require two base-image copies when using both modes;
stock images share one immutable cache.
Both modes lock the same volume against concurrent ownership.

**One volume per guest/profile.** Changing OS, release, base bytes, guest
architecture, acceleration, ARM GIC, seed digest or explicit virtual-device
overrides can change persistent identity. The adapter refuses incompatible
state rather than silently replacing, rebasing or adopting it. Use a fresh
volume for a new profile; do not delete the old profile to bypass the guard.
Changing only CPU/RAM limits does not migrate or resize the guest filesystem.

balena [named volumes](https://docs.balena.io/learn/develop/runtime/#storage)
persist across normal same-device/fleet release updates, not every fleet move
or purge. They are **not backups**. Stop all writers, back up the **whole
volume** off-device, verify checksums and test an independent restore at
`/data`; the overlay uses absolute backing paths. Backups can contain secrets.
Never copy a live writable disk as a consistent backup.

Before upgrading QEMU/firmware, boot a stopped-volume copy and verify readiness,
clean shutdown, restart, restore and release rollback on your exact device.
Keep the original volume untouched. A release rollback does not roll back
guest writes. There is no automatic backup, guest OS update, disk migration,
release rollback or Supervisor update/reboot lock.

For failures, inspect the service logs first. Check required variables and
host KVM for startup errors; check the guest endpoint and ACPI handler for
readiness/shutdown timeouts. Preserve the volume on profile, checksum,
overlay or firmware errors. Correct the cause before a deliberate restart.

## Reuse as an App, Block or multi-guest service

The root is the maintained **AnyVM App**. Its root README is also the linked
marketplace source documentation; `balena.yml` supplies the marketplace
description and post-provisioning quick start.

### Reference the adapter from another repository

For a new downstream App, use a Git submodule to reference a reviewed adapter
commit without copying its runtime. Run these commands from the downstream
repository root, replacing the placeholder with the full commit SHA you reviewed:

```sh
git submodule add https://github.com/blackoutsecure/anyvm-balena-poc.git anyvm-adapter
git -C anyvm-adapter checkout --detach REVIEWED_FULL_COMMIT_SHA
cp anyvm-adapter/examples/downstream-app.compose.yml docker-compose.yml
git add .gitmodules anyvm-adapter docker-compose.yml
```

The sample is for a new App; merge its service into an existing Compose file
instead of overwriting one. Commit the submodule pointer in the downstream
repository. On another workstation, clone with `--recurse-submodules` or run
`git submodule update --init --recursive` before `balena push`. The
[balena CLI supports submodules with `balena push`](https://github.com/balena-io/docs/blob/main/pages/learn/deploy/deployment.md);
do not assume that a deploy button or another build system initializes them.
The sample builds the pinned source; it is not a published Block image.

Set `ANYVM_OS=debian` and `ANYVM_ENABLE_EXPERIMENTAL=1` as in the quick start.
For a custom image, use `python3 anyvm-adapter/scripts/anyvm-profile.py ...`.
Select a matching fleet and device with usable KVM. Keep the
volume, tmpfs, device, resource and shutdown settings when integrating; adjust
resource limits for the chosen guest and host.
Upgrading the submodule requires the same stopped-volume backup and
device-specific upgrade checks described above.

### Multiple guests and marketplace exports

Use [the two-guest example](examples/anyvm-two-guests.yml) to run independent
guests from the same runtime. Give each service its own variables, volume and
resource budget. To deploy that example, place its contents in the root
`docker-compose.yml` and change the shared `build.context` from `..` to `.`;
merely pushing the unmodified repository still deploys the single-guest App.
Do not share a writable guest volume.

For a curated App or reusable Block, export the canonical runtime instead of
copying/forking its implementation:

```sh
ruby scripts/package-marketplace.rb --kind app --arch amd64 \
  --repository https://github.com/YOUR_ORG/YOUR_APP --output .work/my-app

ruby scripts/package-marketplace.rb --kind block --arch arm64 \
  --repository https://github.com/YOUR_ORG/YOUR_BLOCK --output .work/my-block
```

Exports are local, self-contained source bundles, not uploads, accepted
releases or automatic publication. Publish only reviewed files in the chosen
repository. A Block needs a separate source, an accepted immutable image
reference and explicit service configuration in its consumer App.
`--runtime freebsd` exports the isolated legacy lab, not a second maintained
AnyVM runtime. Its old volumes are not interchangeable with AnyVM volumes.

**Marketplace model:** one shared AnyVM Block plus curated OS/workload Apps
that supply reviewed image metadata, guest provisioning and resource defaults.
This keeps lifecycle code shared while making a reviewed workload easy to
configure. It is an integration proposal, not an official AnyVM/balena
marketplace feature or certification.

## Development and tests

The runtime uses Python's standard library, pinned AnyVM, QEMU, UEFI/BIOS
firmware and CA certificates; no pip, Node or Ruby dependencies run in the VM
service. [The package policy](container/install-anyvm-packages.sh) is the
dependency/version source of truth. The image records its complete installed
package inventory at `/opt/balena-anyvm/installed-packages.txt`.

Local checks need Python 3, Ruby with its standard YAML library, Bash, Make and
Docker Compose. `qemu-img` additionally enables real qcow2 profile tests.

```sh
make test                 # Unit/contract tests, manifest and isolated legacy checks
make check                # Also validate Compose examples and runner configuration
actionlint                # Optional, when installed: lint GitHub workflows
```

| Workflow | What it does |
| --- | --- |
| [Preview checks](.github/workflows/ci.yml) | Push/PR/manual/weekly checks: catalog-generated AMD64/ARM64 host matrix, every mapped OS/guest-architecture/acceleration contract, paused TCG and private VNC framebuffer checks, image builds, package floors and balena device-metadata coverage; JSON/log artifacts and job summaries |
| Preview checks, upstream drift | Compare the live AnyVM coverage matrix, release version and asset digest against reviewed pins/snapshot; changes fail for review, never silently expand support |
| [Guest acceptance](.github/workflows/guest-acceptance.yml) | Relevant push/PR changes, manual and weekly: Debian 13 on native AMD64/ARM64 hosted runners with TCG; selector-only stock boot/restart and custom-image VNC graphics, readiness, clean stop, restore and temporary state |
| Guest acceptance, manual `compare_with_v018=true` | Adds the pinned offline v0.1.8-to-current upgrade drill; never deploys that old runtime to a fleet |
| [balena sample](.github/workflows/balena-sample.yml) | Manual, guarded draft/device test against the two allowlisted BlackOut Secure POC fleets |
| [Runner image checks](.github/workflows/runner-checks.yml) | Runner-source/workflow push/PR changes, manual and weekly AMD64/ARM64 image smoke tests; no registration token, self-hosted job or fleet access |

### Coverage levels and upstream changes

The contract matrix is generated from `container/anyvm_catalog.py`. Each native
host build checks every allowed OS/guest-architecture tuple: KVM command
construction uses simulated host facts, and every TCG tuple additionally starts
QEMU paused and exercises private QMP. One paused VM per mapped guest
architecture also checks that the VNC Unix socket returns a framebuffer.
Those checks use synthetic releases with separate release-specific regression
cases; they do not boot a guest. Guest acceptance checks the actual Debian
console's four-color test pattern instead of accepting a blank framebuffer.

The CI plan requires every `balena.yml` device type to have an explicit host
architecture mapping. Adding a device or host architecture without reviewing
its runner mapping fails the plan.

`tests/upstream-coverage.json` records the reviewed upstream website matrix.
The drift job parses remote data without executing downloaded code and fails
on added/removed OS/architecture cells, architecture-column changes, a new
upstream release or a changed published launcher digest. Upstream's folded
32-bit architecture families are not separate adapter support claims.
The weekly schedule also reruns image builds, guest acceptance and optional
runner-image checks. An authorized upstream integration can send a repository
dispatch with event type `anyvm-updated`; no webhook is installed automatically.

When drift fails, review the upstream release and builder notes, update the
adapter mappings and tests where implementable, qualify prepared guest images,
then update the reviewed pins/snapshot and documentation. Do not refresh the
snapshot merely to suppress a failure. Scheduled boot/restore checks use the
Debian fixture. Other guests need their own reviewed readiness/shutdown
fixtures. No scheduled job deploys to a fleet.

Guest fixtures are disposable and prepare their own readiness/ACPI services.
Guest-tools dependencies (`guestfish`, a Linux kernel, OpenSSL and test
utilities) are test-only, not added to the App runtime.

For a local lifecycle and VNC graphics drill on a matching Linux Docker host:

```sh
ARCH=amd64  # Use arm64 on a native ARM64 host
WORKDIR="$(mktemp -d)"
docker build -f tests/Dockerfile.guest-tools -t anyvm-acceptance-tools:local .
docker run --rm --mount "type=bind,src=$PWD,dst=/repo,readonly" \
  --mount "type=bind,src=$WORKDIR,dst=/out" \
  anyvm-acceptance-tools:local python3 /repo/tests/prepare_guest.py \
  --architecture "$ARCH" --output /out/guest.qcow2 --graphics
python3 tests/sample_context.py --image "$WORKDIR/guest.qcow2" \
  --architecture "$ARCH" --acceleration tcg --local-host "$ARCH" \
  --run-id localexample01 --output "$WORKDIR/sample"
python3 tests/local_acceptance.py --context "$WORKDIR/sample" \
  --run-id localexample01 --timeout 1200 --graphics
```

The Docker daemon must be able to mount those paths. The harness cleans up
its own containers, test volumes and runtime image; the temporary directory
and guest-tools image remain for deliberate cleanup. Test certificates are
local fixtures, not production credentials.

### Fleet and runner safety

The balena sample requires a scoped `BALENA_API_TOKEN` repository secret.
Enter it directly in GitHub settings, never workflow inputs or committed files.
Keep `draft-only` unless deliberately testing a disposable device.
`test-device` requires its full UUID, checks membership/resources/power and
conflicting variables, temporarily pins only that device, then attempts to
restore its original release and pin/tracking policy. No release is finalized.
The unique test volume remains for inspection; existing guest volumes are
not adopted. Cancellation or lost connectivity can interrupt rollback: retain
the printed `RESTORE_PLAN`, verify recovery, and avoid concurrent pin changes.

Standard preflight requires 2 GiB total RAM, 1.5 GiB available and 4 GiB free
storage. The explicit ARM64 Pi 3 test-only profile uses a 384 MiB guest and
640 MiB service cap, still requiring 900 MiB total and 256 MiB available RAM.
An explicit undervoltage override accepts data-corruption risk; it does not
waive memory/storage checks or establish reliable results.

The [optional runner experiment](pocs/balena-actions-runner/README.md) is not
started or registered by the VM App. Do not give untrusted
PRs a physical-device runner, durable secrets or a production Docker socket.

## Repository map

| Path | Purpose |
| --- | --- |
| `container/` | Shared adapter, guest catalog and package policy |
| `scripts/` | Profile helper, health/QMP utilities, identity allowlist and exporter |
| `docker-compose.yml`, `Dockerfile.anyvm.template`, `balena.yml` | Canonical deployment and marketplace contract |
| `examples/` | Optional guest readiness server and multi-guest Compose |
| `tests/`, `.github/workflows/` | Unit, upstream, storage, lifecycle and guarded fleet checks |
| `labs/freebsd/` | Preserved direct-FreeBSD research; separate from the default App |
| `pocs/balena-actions-runner/` | Isolated runner and balenaOS candidate experiments |

`blackoutsecure/anyvm-balena-poc` is the canonical repository. The consolidation
retained reusable source/tests, not the former internal repository's private
history, captured device evidence or private orchestration.
`.editorconfig` defines formatting; environment files, private keys, guest
disks and local build/test output are excluded from Git/container contexts.

## Security, licensing and release status

The current source pins Debian Trixie QEMU `1:10.0.13+ds-0+deb13u1`, containing
the Debian fix for [CVE-2026-3886](https://security-tracker.debian.org/tracker/CVE-2026-3886).
It also uses reviewed headless graphics substitutions: standard VGA on x86,
`ramfb` on ARM64. That workaround alone does not patch older QEMU builds.
The AMD64 CPU compatibility shim removes upstream `pmu=off` from `-cpu host`;
it does not enforce PMU isolation.

The service drops all Linux capabilities, uses a read-only root filesystem,
private management, explicit devices and bounded resources. This is **not**
a complete dependency audit or isolation guarantee for hostile images.
Use trusted images on isolated devices; maintain guest security separately.
Before a supported release, qualify the exact devices/guest releases and
upgrade/restore paths, review all shipped dependencies and settle redistribution
licensing. Current tests do not remove those gates.

AnyVM's MIT notice ships in the image; Debian/QEMU/firmware have their own
licenses and source obligations under `/usr/share/doc`. **This adapter has
no declared redistribution license** (`NOASSERTION`); upstream licensing does
not license this repository, branding or guest images. No guest redistribution
permission or official endorsement is implied.

References: [AnyVM docs](https://anyvm.org/docs/) ·
[headless discussion](https://github.com/anyvm-org/anyvm/issues/95) ·
[balena docs](https://docs.balena.io/) ·
[Supervisor Compose support](https://docs.balena.io/reference/supervisor/docker-compose/)
