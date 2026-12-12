![BlackOut Secure AnyVM on balena](https://raw.githubusercontent.com/blackoutsecure/anyvm-balena-poc/42a9c89b331ab95a2031a344c40b63494d91e787/assets/marketplace-banner.png)

# AnyVM on balena

**Your reviewed guest image. Your configuration. One reusable VM service.**

Run a prepared Linux, BSD or other mapped AnyVM guest on a balena-managed
device. Supply an HTTPS qcow2 URL, its checksum and a guest profile; the
adapter downloads and verifies the image, creates its writable state, asks
AnyVM for the headless configuration, and runs QEMU with managed readiness
and shutdown.

Built by [BlackOut Secure](https://blackoutsecure.app), powered by
[AnyVM](https://anyvm.org/) and [balena](https://www.balena.io/).
Independent community preview; not an official or production-supported product.
Thanks to [Neil Pang](https://github.com/neilpang) for AnyVM and its headless
interface.

[![Deploy with balena](https://www.balena.io/deploy.svg)](https://dashboard.balena-cloud.com/deploy?repoUrl=https%3A%2F%2Fgithub.com%2Fblackoutsecure%2Fanyvm-balena-poc)
&nbsp; [Deploy for ARM64](https://dashboard.balena-cloud.com/deploy?repoUrl=https%3A%2F%2Fgithub.com%2Fblackoutsecure%2Fanyvm-balena-poc&defaultDeviceType=generic-aarch64)

**Start here:** [Quick start](#quick-start) · [Supported guests](#supported-guests)
· [Configuration](#configuration) · [Storage](#storage-and-upgrades)
· [Tests](#development-and-tests)

> **Bring a ready-to-boot image, not an installer.** No guest OS is bundled.
> This adapter does not install an ISO, discover a download, decompress an
> archive or install services inside a guest. An AnyVM catalog entry is a
> selectable configuration, not proof that its stock image meets this App's
> readiness and shutdown contract. The service stays disabled until you enable it.

## Quick start

### 1. Choose a device and prepare the guest

Start with **Debian 13/amd64 on a suitable generic-amd64 device**. ARM64 is
experimental; use a separate ARM64 fleet and an ARM64 QEMU-compatible guest,
not a board-specific Raspberry Pi disk.

You need:

- A 64-bit balenaOS device with usable `/dev/kvm`, matching host/guest
  architecture, reliable power and room for the guest plus balenaOS.
  The starter container cap is 2 GiB and two CPU equivalents; it is not a
  guarantee that a small Pi can run the default 1 GiB guest.
- An installed, reviewed **standalone qcow2** with no external backing/data
  files, hosted at an HTTPS URL without embedded credentials, query or fragment.
  Use trusted guest sources or the applicable
  [AnyVM builders](https://github.com/anyvm-org); verify provenance independently.
- Guest networking, the [readiness endpoint](#guest-readiness-and-shutdown)
  and working ACPI power-button shutdown configured to start at boot.
  Remove builder keys, default passwords and other shared credentials.

### 2. Generate your settings

On your workstation, install Python 3 and `qemu-img`, then:

```sh
git clone https://github.com/blackoutsecure/anyvm-balena-poc.git
cd anyvm-balena-poc

python3 scripts/anyvm-profile.py /path/to/guest.qcow2 \
  --url https://images.example.org/debian-13-amd64.qcow2 \
  --os debian --release 13 --arch amd64 > .env.anyvm
```

Replace the example URL with one serving **those exact, uncompressed bytes**.
The helper checks the local qcow2 structure, calculates its byte size and
SHA-512, validates the configuration and prints the service variables.
It does not upload the image, fetch the URL or verify its provenance.
`.env.anyvm` is ignored by Git and excluded from container builds.

For ARM64, use `--arch arm64` and a matching ARM64 image. To include optional
settings, append them to the same command:

```sh
python3 scripts/anyvm-profile.py /path/to/guest.qcow2 \
  --url https://images.example.org/debian-13-amd64.qcow2 \
  --os debian --release 13 --arch amd64 \
  --state-mode temporary \
  --set ANYVM_MEMORY_MB=768 --set ANYVM_CPUS=1 \
  --set ANYVM_FORWARD_PORTS=tcp:18081:8080 > .env.anyvm
```

`--set` accepts only supported adapter settings and validates the whole
profile. It rejects typos, duplicate/generated fields and raw QEMU arguments.
Use `--os`, `--release`, `--arch`, `--acceleration`, `--gic` and `--state-mode`
for their corresponding profile fields.

### 3. Deploy, configure, enable

Use the deploy button above, select the correct device type and a dedicated
fleet, then add your device. Alternatively, push this checkout to an existing
matching fleet with the [balena CLI](https://docs.balena.io/reference/balena-cli/):

```sh
balena push YOUR_ORG/YOUR_FLEET
```

In balenaCloud, add the values from `.env.anyvm` as **service variables for
`anyvm`**. Set `ANYVM_ENABLE_EXPERIMENTAL=1` **last**, after the other values
are saved. Use device-service variables when configuring just one device.
Fleet-service variables affect every device in that fleet. The CLI equivalent
for an individual setting is:

```sh
balena env set ANYVM_MEMORY_MB 768 --fleet YOUR_ORG/YOUR_FLEET --service anyvm
```

The `.env.anyvm` file is a convenient settings list, **not automatically
imported** by balena or Compose. Do not source untrusted environment files.
Avoid conflicting fleet-wide/device-wide `ANYVM_` variables.

Watch the `anyvm` service logs for **`AnyVM guest readiness verified`** and
check container health. First start downloads the base; later persistent starts
reuse and reverify it. A running process is not proof of guest readiness.

**Deploy links build repository source.** They do not pin the release currently
displayed on balenaHub. Older Ubuntu-based builds, including v0.1.6, predate
the QEMU security fix in this source. Validate the actual image you deploy.

## How it works

![AnyVM on balena architecture](assets/anyvm-balena-architecture.svg)

1. balena builds the architecture-specific container and supplies its variables,
   named data volume and explicitly mapped `/dev/kvm`.
2. The adapter validates the guest profile, locks the volume, downloads missing
   base bytes over HTTPS, and checks size, SHA-512 and qcow2 structure.
3. It creates a copy-on-write overlay and per-guest writable firmware, using
   either persistent storage or temporary memory-backed state.
4. Checksum-pinned **AnyVM v0.7.9** selects the guest defaults through its public
   headless `--dry-run` JSON interface. The adapter validates that command,
   keeps control private and supervises QEMU directly.
5. The guest must report the expected HTTP identity before the startup deadline.
   Service stop requests ACPI powerdown over a private QMP Unix socket.

No launcher interception, shell-evaluated arguments, guest SSH keys, remote
console tunnel, extra guest agent or automatic package installer is involved.
Serial output goes to service logs. Unexpected exits and forced shutdowns are
errors; `restart: "no"` avoids an automatic reboot loop.

## Supported guests

**Support here means a mapped configuration unless explicitly marked tested.**
Use an exact reviewed release, never `latest`. Inspect the authoritative
catalog and the AnyVM builder link for each selector:

```sh
python3 scripts/anyvm-profile.py --list
python3 scripts/anyvm-profile.py --list --json
python3 scripts/anyvm-profile.py --list --acceleration tcg --json
```

| Guest selectors | Native KVM guest architectures |
| --- | --- |
| `freebsd`, `nextbsd`, `openbsd`, `netbsd` | amd64, arm64 |
| `ubuntu`, `debian`, `rockylinux`, `almalinux`, `openeuler`, `alpine`, `libernt` | amd64, arm64 |
| `hardenedbsd`, `hyprbsd`, `opnsense`, `ghostbsd`, `midnightbsd`, `dragonflybsd` | amd64 |
| `solaris`, `omnios`, `openindiana`, `tribblix`, `haiku`, `blissos`, `hurd`, `plan9`, `redox` | amd64 |
| `reactos` | TCG-only i386 candidate |
| `riscos` | Blocked: needs a separately pinned patched emulator and ROM |

These are not universal boot guarantees. Desktop/menu-driven installers and
images without HTTP readiness or ACPI shutdown need guest-specific preparation.
Redox's upstream interactive video-menu handling and NetBSD's non-ACPI
`11.0-microvm` boot path are not reproduced here.

### What has actually passed

| Workload / environment | Evidence and limits |
| --- | --- |
| Debian 13, amd64 and arm64, native-architecture hosted runners with TCG | [Boot, readiness, clean stop, restart, independent restore and both storage modes passed](https://github.com/blackoutsecure/anyvm-balena-poc/actions/runs/48994756409) on the consolidated QEMU 10.0.13 source |
| Debian 13 state from the pinned v0.1.8 baseline, both architectures | [Offline upgrade drill passed](https://github.com/blackoutsecure/anyvm-balena-poc/actions/runs/48993008679): copies booted on the updated runtime; original volumes stayed unchanged |
| Debian 13/amd64 on one generic-amd64 balena device | KVM boot, readiness and clean restart passed with current graphics and the QEMU fix; before the final base-package refresh |
| Debian 13/arm64 on one Raspberry Pi 3 64-bit | Experimental KVM boot and restart passed with a 384 MiB guest, 640 MiB service cap and explicit undervoltage override; before the final base-package refresh |
| FreeBSD/amd64 on one generic-amd64 device | Earlier boot/persistence passed with older graphics and upstream; not requalified on the current stack |
| Other catalog entries / devices | Configuration and paused-emulator checks where covered, not accepted guest boots |

**No exact-device upgrade/restore certification or production support is
claimed.** Do not treat the Pi power override as a safe deployment baseline.

### Host architectures and selectable devices

The default App targets `generic-amd64`. The manifest also lists
`genericx86-64-ext` and `intel-nuc` as AMD64 candidates, plus
`generic-aarch64`, `raspberrypi4-64` and `jetson-tx2` as ARM64 candidates.
Only the device trials above establish hardware evidence; a selectable device
is not a KVM certification. Missing `/dev/kvm` can prevent the Compose service
from starting even while the VM is disabled.

balenaHub may filter its device list by the App's AMD64 default. Use the ARM64
deploy link and verify the actual fleet architecture and device type.
32-bit balena hosts are not supported. The container architecture is selected
by the fleet; `ANYVM_GUEST_ARCH` selects the guest, not the container or device.

**Explicit emulation:** `--acceleration tcg` opts into bounded software
emulation; there is no KVM-to-TCG fallback. Linux AMD64 hosts additionally map
selected i386, RISC-V and POWER guests; see the TCG catalog for exact combinations
and release restrictions. Linux ARM64 hosts only map native ARM64 guests.
For a host without KVM, also remove the `/dev/kvm` Compose mapping in your
reviewed deployment. TCG can be substantially slower; it is a test/compatibility
option, not a substitute for workload sizing.

## Configuration

Only the following `ANYVM_` names are accepted. Unknown names fail startup
instead of being silently ignored. Blank virtual-device overrides retain
AnyVM's guest defaults. The offline reference is shared with the runtime:

```sh
python3 scripts/anyvm-profile.py --variables
python3 scripts/anyvm-profile.py --variables --json
```

| Variable | Default when unset | Meaning |
| --- | --- | --- |
| `ANYVM_ENABLE_EXPERIMENTAL` | `0` | Set `1` only after configuring the guest |
| `ANYVM_OS` | `freebsd` | Catalog selector; set explicitly for your image |
| `ANYVM_RELEASE` | Required | Exact reviewed guest release; not `latest` |
| `ANYVM_GUEST_ARCH` | Native container architecture | `amd64` / `x86_64`, `arm64` / `aarch64`, or a mapped explicit TCG architecture |
| `ANYVM_BASE_URL` | Required | HTTPS URL of the standalone qcow2; no credentials, query or fragment |
| `ANYVM_BASE_SHA512` | Required | Lowercase SHA-512 of the exact downloaded bytes |
| `ANYVM_BASE_SIZE` | Required | Exact file size in bytes, 1 byte to 64 GiB |
| `ANYVM_ACCELERATION` | `kvm` | `kvm` or explicit `tcg`; native KVM requires matching architectures |
| `ANYVM_STATE_MODE` | `persistent` | `persistent` or `temporary` |
| `ANYVM_MEMORY_MB` | `1024` | Guest RAM: 256–16384 MiB; TCG maximum 2048; container cap is separate |
| `ANYVM_CPUS` | `2`; TCG `1` | Guest vCPUs: 1–16; TCG maximum 2; container quota is separate |
| `ANYVM_ARM_GIC` | `host`; ARM64 TCG `3` | ARM64 interrupt controller: `host`, `2`, `3`; TCG cannot use `host` |
| `ANYVM_READINESS_PORT` | `8080` | Guest HTTP readiness port, 1–65535 |
| `ANYVM_READINESS_TIMEOUT` | `1200`; TCG `3600` | Seconds to establish readiness, 1–86400 |
| `ANYVM_STOP_TIMEOUT` | `300` | ACPI shutdown deadline, 1–300 seconds; keep below Compose's 330-second stop grace |
| `ANYVM_FORWARD_PORTS` | Empty | Comma-separated `[tcp:\|udp:]host:guest`; host ports 1024–65535; TCP by default |
| `ANYVM_FORWARD_BIND` | `127.0.0.1` | Container loopback, or deliberate `0.0.0.0` for other services |
| `ANYVM_CPU_TYPE` | Empty | TCG-only virtual CPU override: amd64 `max`, `qemu64`; arm64 `max`, `cortex-a72`, `neoverse-n1` |
| `ANYVM_NETWORK_CARD` | Empty | amd64 `e1000`, `e1000e`, `virtio-net-pci`; arm64 `e1000`, `virtio-net-pci` |
| `ANYVM_DISK_INTERFACE` | Empty | amd64 `virtio`, `ide`, `sata`, `nvme`; arm64 `virtio`, `nvme` |
| `ANYVM_ENABLE_IPV6` | `0` | `1` enables virtual-network IPv6; does not configure the host/LAN |
| `ANYVM_DEBUG` | `0` | `1` includes upstream command-construction diagnostics |
| `ANYVM_SEED_PATH` | Empty | Optional provisioning disk under `/run/anyvm-seed/`, at most 16 MiB |
| `ANYVM_SEED_SHA512` | Empty | Required SHA-512 when a seed is attached |
| `ANYVM_VER` | `0.7.9` | Build pin, not a runtime upgrade setting |

The manifest leaves release/URL/checksum/size empty so there is no assumed
guest release or accidental download. Increasing guest RAM/CPUs does not increase
Compose's `mem_limit` or `cpu_quota`; adjust both deliberately and leave room
for QEMU, firmware, temporary writes and the host.
Explicit balena/Compose variables override runtime defaults: the starter App
sets two vCPUs and a 1200-second readiness timeout, including when you select
TCG. Override those values explicitly if your emulation profile needs otherwise.

### Guest readiness and shutdown

Configure a service **inside the image** that starts after networking and the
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
`--host` reports locally visible architecture and KVM access, not certification.

**No automatic environment or physical-device passthrough.** balena variables
configure the container; they do not become guest environment variables.
USB, GPU, GPIO, UART, PCI/VFIO, physical NICs, host mounts, raw QEMU arguments,
VNC, guest SSH, file sync and remote execution are not enabled by this adapter.
The only default host device is `/dev/kvm`. The optional authenticated hardware
sidecar belongs to the separate [historical FreeBSD lab](labs/freebsd/README.md),
not the generalized App.

## Storage and upgrades

| Mode | Guest writes | What survives a restart |
| --- | --- | --- |
| `persistent` | Copy-on-write disk and firmware in `anyvm-data:/data` | Guest changes and runtime records |
| `temporary` | Fresh overlay and firmware on `/run/anyvm-state` tmpfs | Only the separately verified base cache in `/data/temporary-base/`; any pre-existing persistent guest is preserved |

Temporary mode requires the supplied real tmpfs mount and fails closed without
it. Its 256 MiB budget includes firmware and all guest writes, counts toward
container memory, and can fill up. It is not secure erasure or a log-retention
policy. Using both modes can require two base-image copies on disk.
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
| [Preview checks](.github/workflows/ci.yml) | AMD64/ARM64 configuration, docs/profile tests, image builds, package floors, headless contract; legacy checks on AMD64 |
| [Guest acceptance](.github/workflows/guest-acceptance.yml) | Debian 13 on native AMD64/ARM64 hosted runners with TCG: readiness, clean stop, restart, stopped-volume restore and temporary state |
| Guest acceptance, manual `compare_with_v018=true` | Adds the pinned offline v0.1.8-to-current upgrade drill; never deploys that old runtime to a fleet |
| [balena sample](.github/workflows/balena-sample.yml) | Manual, guarded draft/device test against the two allowlisted BlackOut Secure POC fleets |
| [Runner image checks](.github/workflows/runner-checks.yml) | Manual AMD64/ARM64 runner-image smoke tests; no registration token, self-hosted job or fleet access |

Guest fixtures are disposable and prepare their own readiness/ACPI services.
Guest-tools dependencies (`guestfish`, a Linux kernel, OpenSSL and test
utilities) are test-only, not added to the App runtime.

For a local lifecycle drill on a matching Linux Docker host:

```sh
ARCH=amd64  # Use arm64 on a native ARM64 host
WORKDIR="$(mktemp -d)"
docker build -f tests/Dockerfile.guest-tools -t anyvm-acceptance-tools:local .
docker run --rm --mount "type=bind,src=$PWD,dst=/repo,readonly" \
  --mount "type=bind,src=$WORKDIR,dst=/out" \
  anyvm-acceptance-tools:local python3 /repo/tests/prepare_guest.py \
  --architecture "$ARCH" --output /out/guest.qcow2
python3 tests/sample_context.py --image "$WORKDIR/guest.qcow2" \
  --architecture "$ARCH" --acceleration tcg --local-host "$ARCH" \
  --run-id localexample01 --output "$WORKDIR/sample"
python3 tests/local_acceptance.py --context "$WORKDIR/sample" \
  --run-id localexample01 --timeout 1200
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
