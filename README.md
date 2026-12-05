![AnyVM on balena: community preview](https://raw.githubusercontent.com/blackoutsecure/anyvm-balena-poc/42a9c89b331ab95a2031a344c40b63494d91e787/assets/marketplace-banner.png)

# AnyVM on balena — Community Preview

**Community-contributed** by [BlackOut Secure](https://blackoutsecure.app)
for review by [AnyVM](https://anyvm.org/) and
[@neilpang](https://github.com/neilpang) (Xi'an, Shaanxi).
[Support upstream](https://github.com/vmactions/donate).

An independent proof of concept for running an operator-supplied
virtual machine with AnyVM on balenaOS: native KVM by default, with bounded
experimental TCG guest-architecture overrides on AMD64. This is a proposal, not an
official balena or AnyVM product, supported marketplace listing, universal OS
installer, or production-ready appliance. A completed review or endorsement is
not implied.

[![Deploy with balena](https://www.balena.io/deploy.svg)](https://dashboard.balena-cloud.com/deploy?repoUrl=https%3A%2F%2Fgithub.com%2Fblackoutsecure%2Fanyvm-balena-poc)

The button uses the repository's current source and creates a balena
application; it does not install or include a guest. Review the instructions
below before deploying. The service remains disabled until configured.

## Marketplace assets

The project icon is an original community-preview design, not an official
AnyVM or balena logo. The manifest references the 512 × 512 PNG; the optional
banner is for the README or sharing and is not a balenaHub manifest asset.
Both displayed images use pinned repository revisions. When replacing either,
publish the new image first, then update its URL to that revision.

* Icon: [PNG](logo.png) · [editable SVG](logo.svg)
* Banner: [PNG](assets/marketplace-banner.png) · [SVG source](assets/marketplace-banner.svg)

To edit the banner locally, keep its [background artwork](assets/marketplace-art.jpg)
in the same directory as the SVG.

## What works today

One pre-provisioned FreeBSD/amd64 guest booted and persisted through three
service restarts on one disposable generic-amd64 balena device. The runtime
defaults to native KVM and requires a verified guest image and guest-provided readiness. ARM64
builds, but has not booted a guest on hardware; other guest selectors are not
validated. Emulation has command-construction and paused-emulator evidence,
not guest boot or lifecycle acceptance. Hardware and software compatibility
must be established per target.

This App is disabled by default. It uses AnyVM's custom qcow2/console path,
not the upstream shared-key guest-image workflow. It requires no privileged
container, host networking, host ports or Supervisor API access. QMP is a
private Unix socket; guest application forwarding is opt-in. The pinned AnyVM
container still has third-party dependencies and requires vulnerability,
license and provenance review.

The adapter intercepts the pinned launcher's QEMU command to enforce these
boundaries; it is an interim compatibility layer, not a new AnyVM API. A native
AnyVM headless appliance mode exposing verified-image, private-management,
required-KVM and graceful-shutdown controls could replace that interception.
The balena App would then retain only device mapping, configuration, persistent
storage and deployment wiring.

## Image-based operation: no guest OS installation

The recommended path is to boot an **already installed, operator-reviewed
qcow2**, not run an OS installer on each device. The adapter downloads and
verifies the base image once, then starts AnyVM with `--qcow2` pointing to a
persistent copy-on-write overlay. Guest writes go into the overlay; the verified
base remains unchanged. The entire `anyvm-data` volume is required for backup
and restore, and the overlay can grow as the guest writes data. The guest still
needs its own updates and security maintenance.

No separate AnyVM or QEMU installation on balenaOS is required: the service
uses an architecture-specific pinned AnyVM container image with QEMU and a
checksum-verified AnyVM launcher. balena still builds and deploys that container,
and downloads the guest image on first use; this is not a zero-download or
zero-dependency setup. The guest must already provide the required readiness
service and configuration, or the operator must provision them beforehand.
The optional hello-world example is never installed automatically.

AnyVM's [try without installing](https://anyvm.org/docs/#cloud) option launches
a remote Codespaces or Google Cloud Shell environment for experimentation; it
does not run the VM on the balena device or replace the device's QEMU/container
dependencies. Use it for upstream exploration, not as the adapter's device
runtime. A conventional OS installer remains useful for creating a custom
golden image, but is unnecessary on each device and is not automated here.

## Choose a target and prepare an image

1. Use a disposable generic-amd64 device with working `/dev/kvm`, sufficient
   storage and memory, and Supervisor 14.10.11 or newer. Generic-aarch64 is
   also selectable but has not been validated on hardware. Host and guest
   architectures must match in the default KVM mode. The profile never silently
   falls back to TCG; see [explicit emulation](#explicit-experimental-emulation)
   for the separately enabled AMD64 option.
2. Obtain and independently approve a standalone, pre-provisioned qcow2 image.
   No guest image or credentials are bundled. Confirm its license, provenance,
   updates, unique credentials, ACPI shutdown, serial console, supported virtual
   NIC/disk and DHCP. Remove any shared keys.
3. Configure the guest to serve an HTTP readiness response on its virtual
   network interface, normally port 8080. For the tested guest it must include:

   ```json
   {"status":"ready","guest_os":"FreeBSD","architecture":"amd64"}
   ```

   For another selector, use the exact `guest_os` name in the catalog below;
   `architecture` must match the selected guest: `amd64`, `arm64`, `riscv64`,
   `powerpc64` or `ppc64le`.
   This is a contract for a service **you add to the image**, not an AnyVM
   built-in. Readiness is guest-reported, not authenticated workload health.
   A guest without this contract will not become ready.

   For a minimal, optional example using Python 3 rather than an OS-specific
   web server, see [examples/hello-world](examples/hello-world/README.md). It
   is not installed automatically and requires a compatible Python runtime in
   the guest; it is not verified across the guest catalog.
4. Host the exact reviewed qcow2 bytes at an HTTPS URL without embedded
   credentials, query parameters, or fragments. On a machine with Python 3 and
   `qemu-img`, generate the non-secret service variables:

   ```sh
   python3 scripts/anyvm-profile.py /path/to/approved.qcow2 \
     --url https://images.example.org/approved.qcow2 \
     --os freebsd --release 15.1 --arch x86_64
   ```

   The helper does not upload the image or establish its provenance. Verify
   the expected SHA-512 independently. Do not source its output as shell code.

## Guest catalog and selection

Run `python3 scripts/anyvm-profile.py --list` to see the selectable
`ANYVM_OS` values, exact readiness names and mapped architectures. Select one
with `--os` and `--arch` when generating the variables above, or set those
variables explicitly. The deploy dialog pre-populates variables from
`balena.yml`; it is not an OS dropdown or guest installer. Availability of a
selector does not supply or verify an image, release, firmware, drivers, guest
service, security updates, or device compatibility.

The table covers every selector in the pinned
[AnyVM v0.7.8 catalog](https://github.com/anyvm-org/anyvm/blob/v0.7.8/README.md).
**Mapped** means the adapter accepts a native-architecture custom image and
the upstream QEMU command construction passed an isolated interception test
with a simulated ordinary host;
it does **not** mean that OS booted, is functional or is vendor-supported on
balena. Only the single FreeBSD/amd64 combination described above was actually
booted. All other combinations, including every ARM64 combination, require
guest and device acceptance. Even upstream-listed architectures may differ by
release; verify the particular image independently.

| `ANYVM_OS` | Readiness `guest_os` | Mapped native guest architectures | Notes |
| --- | --- | --- | --- |
| `freebsd` | `FreeBSD` | x86_64, aarch64 | One x86_64 guest tested |
| `hardenedbsd` | `HardenedBSD` | x86_64 | Experimental |
| `hyprbsd` | `HyprBSD` | x86_64 | No graphical console |
| `opnsense` | `OPNsense` | x86_64 | No WAN/LAN or firewall passthrough |
| `ghostbsd` | `GhostBSD` | x86_64 | No graphical console |
| `midnightbsd` | `MidnightBSD` | x86_64 | Experimental |
| `nextbsd` | `NextBSD` | x86_64, aarch64 | Experimental |
| `openbsd` | `OpenBSD` | x86_64, aarch64 | Experimental |
| `netbsd` | `NetBSD` | x86_64, aarch64 | Experimental |
| `dragonflybsd` | `DragonFlyBSD` | x86_64 | Experimental |
| `solaris` | `Solaris` | x86_64 | Verify image licensing |
| `omnios` | `OmniOS` | x86_64 | Experimental |
| `openindiana` | `OpenIndiana` | x86_64 | Experimental |
| `tribblix` | `Tribblix` | x86_64 | Experimental |
| `haiku` | `Haiku` | x86_64 | No graphical console |
| `ubuntu` | `Ubuntu` | x86_64, aarch64 | Experimental |
| `debian` | `Debian` | x86_64, aarch64 | Experimental |
| `rockylinux` | `Rocky Linux` | x86_64, aarch64 | Experimental |
| `almalinux` | `AlmaLinux` | x86_64, aarch64 | Experimental |
| `openeuler` | `openEuler` | x86_64, aarch64 | Experimental |
| `alpine` | `Alpine` | x86_64, aarch64 | Experimental |
| `blissos` | `BlissOS` | x86_64 | No graphical console |
| `hurd` | `GNU Hurd` | x86_64 | Its upstream i386 image is not mapped |
| `plan9` | `Plan 9` | x86_64 | Upstream telnet integration is not exposed |
| `reactos` | — | Not mapped | Upstream image is i386; no reviewed i386 adapter profile |
| `libernt` | `LiberNT` | x86_64, aarch64 | Upstream guest-agent transport is not exposed; an automatic nested AMD Hyper-V TCG fallback is rejected unless TCG was explicitly selected |
| `riscos` | — | Not mapped | Upstream guest is armv7 on a fixed emulated board; this adapter uses native aarch64 `virt`, not that machine |
| `redox` | `Redox` | x86_64 | Upstream guest-agent transport is not exposed |

The table above is the **native KVM** catalog. Additional guest architectures
are selectable only in [explicit experimental emulation](#explicit-experimental-emulation).
The adapter still deliberately does not map i386, armv7, s390x, sparc64 or
loongarch64.
Upstream guest-architecture availability is not a guarantee of matching
balena hardware, firmware or an acceptable image. The special transport notes
are limitations, not evidence that the required HTTP readiness service exists
for those guests.

For clarity, the upstream v0.7.8 matrix additionally lists these combinations:
FreeBSD on riscv64 and powerpc64; OpenBSD and
NetBSD on riscv64 and sparc64; Ubuntu on riscv64, powerpc64 and s390x;
Debian on riscv64 (13 only) and ppc64le; Rocky Linux and AlmaLinux on ppc64le
(10 only) and s390x; openEuler on riscv64 and loongarch64; Alpine on riscv64
(3.24 only); Hurd and ReactOS on i386; and RISC OS on armv7. These are
upstream catalog entries, not tested capabilities of this App.

## What is not integrated

* **Marketplace publication and automatic guest provisioning:** this public
  repository is a deployable proposal, not a published balenaHub listing.
  It does not import AnyVM's catalog images, inject credentials, install an OS,
  or offer a native picker. Upstream shared credentials are not used.
* **Display and management:** VNC, graphical desktops, interactive serial,
  SSH/telnet publication and upstream special guest-agent transports are not
  exposed. Desktop-oriented guests are therefore headless experiments only.
* **Networking and hardware:** only QEMU user-mode networking and explicitly
  configured TCP forwards are provided; no bridged networking, multiple NICs,
  UDP forwards, USB, GPU, physical NIC or other hardware passthrough is mapped.
  A firewall guest cannot manage a physical WAN/LAN using this profile.
* **Host and lifecycle integration:** no host reboot, disk reformat, automatic
  guest patching, backup, Supervisor API access, automatic injection of balena
  variables into a guest, or automatic update/reboot lock is implemented.
  Secrets and guest configuration must be provisioned by the operator.
* **Other devices and images:** the manifest offers generic-amd64 and the
  unvalidated generic-aarch64 target. Other boards and device types must not be
  assumed compatible. A supplied image must satisfy the stated image,
  architecture, networking, readiness and shutdown contracts.

## Build and deploy privately

Review the source, then create a **private** generic-amd64 fleet (or an
experimental generic-aarch64 fleet) and build this repository into it using
the balena CLI:

```sh
balena push YOUR_ORG/YOUR_FLEET --draft --source .
```

In balenaCloud, add the helper's variables to the `anyvm` service for the
disposable device. Keep `ANYVM_ENABLE_EXPERIMENTAL=0` until the image and device
are reviewed; then set it to `1` and deploy the draft to that device. The
service fails closed without configuration or its explicitly selected host/guest
contract. Variables can
restart a service; use a maintenance window and preserve guest state.

| Variable | Default | Purpose |
| --- | --- | --- |
| `ANYVM_ENABLE_EXPERIMENTAL` | `0` | Set `1` to enable this experimental service |
| `ANYVM_OS`, `ANYVM_RELEASE` | `freebsd`, `15.1` in the manifest | Select an explicit guest and release; a selector is not an installer |
| `ANYVM_GUEST_ARCH` | native container architecture | Optional reviewed guest architecture; must match the host in KVM mode. See the explicit TCG matrix below |
| `ANYVM_ACCELERATION` | `kvm` | `kvm` requires native acceleration; `tcg` explicitly enables bounded AMD64-host emulation. No automatic fallback |
| `ANYVM_BASE_URL`, `ANYVM_BASE_SHA512`, `ANYVM_BASE_SIZE` | empty | Reviewed HTTPS image URL, lowercase SHA-512 and exact byte size |
| `ANYVM_MEMORY_MB`, `ANYVM_CPUS` | `1024`, `2` | Guest allocation; separate from container limits. TCG runtime defaults to one vCPU and caps allocations at two vCPUs / 2048 MiB |
| `ANYVM_READINESS_PORT`, `ANYVM_READINESS_TIMEOUT` | `8080`, `1200` | Guest readiness port and startup deadline in seconds. TCG runtime defaults to 3600 seconds unless explicitly set |
| `ANYVM_FORWARD_PORTS`, `ANYVM_FORWARD_BIND` | empty, `127.0.0.1` | Optional TCP `host:guest` pairs; SSH/telnet forwarding is refused. Binding `0.0.0.0` exposes the application to attached services, which must authenticate it |
| `ANYVM_STOP_TIMEOUT` | `300` | Maximum ACPI shutdown wait in seconds |
| `ANYVM_ARM_GIC` | `host` for KVM, `3` for TCG | ARM64 only: `host`, `2` or `3`; TCG rejects `host`. Compatibility must be tested |

Compose's 2 GiB and two-CPU-equivalent service caps are starter limits, not
hardware sizing. Reserve headroom for balenaOS and measure the actual workload.
The guest's readiness endpoint is forwarded to container loopback only; no
host port is published. Other services need explicit forwarding and their own
authenticated application protocol.

## Operations and recovery

Check balena service logs and container health for guest readiness; a running
QEMU process alone does not mean the guest is ready. `restart: "no"` prevents
automatic boot loops after a configuration error or unexpected guest exit.
Investigate errors before restarting. A service stop requests ACPI shutdown
and reports forced cleanup as failure.

Guest state, including the verified base, writable overlay, profile identity
and ARM firmware variables, belongs to the `anyvm-data` volume. Use a separate
volume per guest/profile. Stop the service and ensure no process owns the
volume before backing up **the whole volume** to protected off-device storage;
verify checksums and test a restore into a new isolated volume. Do not rebase,
repair, delete or overwrite a live volume. Backups can contain credentials and
must be protected. There is no automatic backup, migration, rollback or guest
update mechanism. App-update and host-reboot locks are not automatically held;
forced updates and power loss require a recovery plan.

## Architectures and device selection

balenaOS supports more than two CPU architectures. The
[balena device-type API](https://docs.balena.io/reference/api/resources/device_type)
links device types to CPU architectures, and the public
[`cpu_architecture` API](https://api.balena-cloud.com/v7/cpu_architecture)
lists the following. balena's
[base-image architecture guide](https://docs.balena.io/reference/base-images/balena-base-images#choose-the-right-device-architecture)
describes the Docker names. The AnyVM column reflects its
[v0.7.8 guest matrix](https://github.com/anyvm-org/anyvm/blob/v0.7.8/README.md),
not a claim that every guest boots here.

| balena architecture | Docker name | AnyVM relationship | This adapter |
| --- | --- | --- | --- |
| `amd64` | `linux/amd64` | `x86_64`; AnyVM also has some i386 guests | Native `x86_64` mapped; one FreeBSD guest tested. i386 guests not mapped |
| `aarch64` | `linux/arm64` | `aarch64`; AnyVM also has a special armv7 RISC OS guest | Native `aarch64` mapped experimentally; no hardware boot test. RISC OS not mapped |
| `armv7hf` | `linux/arm/v7` | AnyVM's armv7 RISC OS uses a special fixed emulated board; this does not establish support for 32-bit balena hosts | Not mapped: no 32-bit host image/profile or native KVM contract |
| `rpi` | `linux/arm/v6` | No matching native ARMv6 guest in the pinned AnyVM catalog | Not mapped: no 32-bit host image/profile or native KVM contract |
| `i386` | `linux/386` | AnyVM has i386 guests, but its documented KVM host matrix targets 64-bit hosts | Not mapped: no 32-bit host image/profile or native KVM contract |
| `i386-nlp` | 32-bit x86 variant | Legacy API device architecture; not a separate AnyVM guest architecture | Not mapped: no 32-bit host image/profile or native KVM contract |

The CLI command `balena device-type list --json` lists currently supported
device types; `--all` includes historical types. Architecture availability does
not imply a particular device supports KVM. A balenaOS device image, container
image, and VM qcow2 are different artifacts: choosing a device type does not
provide a guest image.

AnyVM's `--arch` selects the **guest** architecture. Upstream can run
non-native guests with QEMU's TCG software emulation where its host matrix and
required QEMU/firmware permit it; its
[documentation](https://anyvm.org/docs/#release) estimates roughly 10–50 times
slower than hardware acceleration. That is an upstream estimate, not a
measurement on balena devices. Prefer native KVM for deployed workloads.
TCG is an explicit lab/testing option, not an automatic substitute for missing
KVM or a way to change the architecture of the balenaOS/container image.

The same Deploy with balena button offers `generic-amd64` by default and
`generic-aarch64` as an experimental choice. Select a matching device type;
the shared Compose file and balena Dockerfile template choose the pinned
AnyVM container for its architecture. When `ANYVM_GUEST_ARCH` is unset, the
adapter selects its native container architecture, built for the selected
balena fleet; it does not trust a guest-architecture variable supplied by the
image. The profile helper can set the guest explicitly. An explicit mismatch
fails the default native KVM check. Use a reviewed
qcow2 for that architecture and a separate data volume per guest/profile.
Each balenaCloud App or fleet has one default architecture; the deploy button
builds the repository for the chosen fleet rather than converting an existing
AMD64 App release into ARM64. The ARM64 build has passed a cloud draft build,
but deployment and guest behavior are not yet verified.

ARM64 remains **unvalidated on hardware**. It requires an ARM64 UEFI-bootable
guest, compatible KVM/vGIC, suitable firmware, and sufficient resources. A
board-specific image is not necessarily a QEMU `virt` guest. Generic device
selection does not guarantee `/dev/kvm` or hardware compatibility; do not
assume any Raspberry Pi, Jetson, or other device is supported without an
actual boot and lifecycle test. ARM64-host TCG and 32-bit host paths are not mapped.

## Explicit experimental emulation

For guest architectures balena does not provide as native hosts, I recommend
an **AMD64 balena device with an explicitly selected TCG guest**, only for
disposable compatibility tests, legacy-software experiments and cross-platform
development. Prefer a native guest for latency-sensitive services, databases
or sustained edge workloads. Linux ARM64 hosts remain native-only: the pinned
AnyVM host matrix does not establish the same cross-architecture coverage there.

On a Linux AMD64 host, `ANYVM_ACCELERATION=tcg` permits:

| `ANYVM_GUEST_ARCH` | Selectable `ANYVM_OS` / release constraints | Readiness `architecture` |
| --- | --- | --- |
| `x86_64` | The native x86_64 catalog above, now deliberately software-emulated | `amd64` |
| `aarch64` | The native ARM64 catalog above, emulated on AMD64 | `arm64` |
| `riscv64` | FreeBSD, OpenBSD, NetBSD, openEuler; Debian **13**; Alpine **3.24** | `riscv64` |
| `powerpc64` | FreeBSD (big-endian) | `powerpc64` |
| `ppc64le` | Debian; Rocky Linux **10**; AlmaLinux **10** | `ppc64le` |

These are bounded adapter profiles, **not boot-verified guest support**.
The pinned launcher is checked for every mapped pair while network access is
disabled; private management and forwarding restrictions stay enforced.
Each of the five allowed guest-architecture emulators also started paused and
answered private QMP checks; no guest instructions or boot were exercised.
The adapter does not add arbitrary `--arch`, raw QEMU/AnyVM argument,
firmware URL or executable passthrough. s390x, sparc64, loongarch64, Ubuntu
riscv64/POWER, i386 and armv7 remain blocked: upstream's newer/patched QEMU,
firmware, release-specific or special transport requirements have not been
integrated with this adapter's pinned executable interception. Emulation also
does not add support for `armv7hf`, `rpi`, `i386` or `i386-nlp` **balena hosts**.

For example, first review a FreeBSD/riscv64 qcow2 and use a **new isolated
volume**, then generate its variables:

```sh
python3 scripts/anyvm-profile.py /path/to/approved-riscv64.qcow2 \
  --url https://images.example.org/approved-riscv64.qcow2 \
  --os freebsd --release 15.1 --arch riscv64 --acceleration tcg
```

Set `ANYVM_CPUS=1` and `ANYVM_READINESS_TIMEOUT=3600` explicitly: the deploy
manifest already supplies `2` and `1200`, which otherwise override TCG's
runtime defaults. `python3 scripts/anyvm-profile.py --list --acceleration tcg`
lists the emulated catalog. Supply an image, drivers, serial console, readiness
service and working guest shutdown for that exact architecture/release; the
override does not translate an existing qcow2 or inject software into it.

Changing architecture, acceleration mode or ARM GIC changes persistent profile
identity. The adapter refuses to reuse the old profile and preserves its disk.
Stop first, back up the entire old volume, and select a separate reviewed volume;
do not delete `profile.json` to force reuse. Returning to native KVM requires
returning to its original matching guest and volume.

TCG is slower and CPU-intensive; the one-vCPU default and two-vCPU/2048-MiB
caps bound the lab profile but do not guarantee usable performance. Increase
readiness time deliberately if necessary; container health can remain unhealthy
past its 20-minute start period until the guest is ready. The existing shutdown
deadline remains 300 seconds. Unsupported guest powerdown or missed deadlines
are reported as failures; forced cleanup can require disk recovery. Test
shutdown and restore before storing valuable data. No new guest has been
accepted through boot, HTTP readiness and lifecycle testing in TCG.

The default Compose file still maps `/dev/kvm` for native operation. On an
AMD64 host without that device, an explicitly TCG-only deployment must remove
**only** its `/dev/kvm` device mapping before building; keep the unprivileged,
private-network and storage protections. Merely changing a variable cannot
make Docker start a container with a nonexistent device mapping.

See [AnyVM release/architecture documentation](https://anyvm.org/docs/#release),
the [guest guide](https://anyvm.org/docs/guests.html) and the
[pinned host/guest matrix](https://github.com/anyvm-org/anyvm/blob/v0.7.8/README.md).

## Proposal to balena and AnyVM

Propose a maintained community App and compatibility matrix to balena,
reusing existing KVM device mapping and update locks. Ask AnyVM for an optional
headless appliance profile with verified supplied images, unique credentials,
private management, required-KVM failure and graceful service shutdown.
AnyVM already supports GUI ACPI; the proposed work is reliable service
lifecycle integration, not basic ACPI support.

Suggested ownership: balena maintains host/Supervisor interfaces; AnyVM owns
its launcher; the App publisher maintains recipes, guest readiness, patching
and vulnerability response; the operator owns credentials, workload access
and backups. These are proposals, not vendor commitments. Validate lifecycle,
update/reboot locks, restore, resource limits and each advertised OS/device
pair before publishing. The repository and logo must be accessible to any
intended deployment workflow; a Hub display version does not pin the source
fetched by a deploy button.

## Local checks

```sh
python3 -m unittest discover -s tests
docker compose -f docker-compose.yml config
balena build . --deviceType generic-amd64 --arch amd64 --projectName anyvm-amd64
docker run --rm -i --network none --entrypoint python3 \
  anyvm-amd64_anyvm:latest - < tests/upstream_contract.py
```

For the same no-boot contract check on ARM64, use
`balena build . --deviceType generic-aarch64 --arch aarch64 --projectName anyvm-arm64`
and run the fixture in `anyvm-arm64_anyvm:latest` on an ARM64 host or an
appropriately configured emulator. Check each resulting image's architecture
with `docker image inspect`. These checks simulate host
characteristics and intercept QEMU: they do not exercise KVM or prove a guest
can boot. The x86 check also simulates the LiberNT nested AMD Hyper-V fallback
and verifies that the adapter rejects an unrequested TCG fallback. It also
checks the explicit AMD64-host TCG catalog without booting guests.
The TCG check starts each guest-architecture emulator with `-S`, verifies its
paused state over the private QMP socket, then exits it cleanly. This checks
the pinned executable, machine/CPU options and firmware wiring, not guest
boot, HTTP readiness, powerdown or restore.

The bundled runtime uses AnyVM v0.7.8 and an architecture-specific pinned
upstream container. Review all licenses and generate an SBOM before
redistribution; this preview does not declare a new project license.
