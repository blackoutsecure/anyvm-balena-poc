![AnyVM on balena: community preview](https://raw.githubusercontent.com/blackoutsecure/anyvm-balena-poc/42a9c89b331ab95a2031a344c40b63494d91e787/assets/marketplace-banner.png)

# AnyVM on balena — Community Preview

**Community-contributed** by [BlackOut Secure](https://blackoutsecure.app)
for review by [AnyVM](https://anyvm.org/) and
[@neilpang](https://github.com/neilpang) (Xi'an, Shaanxi).
[Support upstream](https://github.com/vmactions/donate).

An independent proof of concept for running an operator-supplied
virtual machine with AnyVM and KVM on balenaOS. This is a proposal, not an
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
requires native KVM, a verified guest image and guest-provided readiness. ARM64
builds, but has not booted a guest on hardware; other guest selectors are not
validated. Hardware and software compatibility must be established per target.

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

## Choose a target and prepare an image

1. Use a disposable generic-amd64 device with working `/dev/kvm`, sufficient
   storage and memory, and Supervisor 14.10.11 or newer. Generic-aarch64 is
   also selectable but has not been validated on hardware. Host and guest
   architectures must match. The profile does not fall back to TCG.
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
   `architecture` must be `amd64` or `arm64` to match the selected guest.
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
| `reactos` | — | Not mapped | Upstream image is i386; this adapter only selects native x86_64 or aarch64 |
| `libernt` | `LiberNT` | x86_64, aarch64 | Upstream guest-agent transport is not exposed; nested AMD Hyper-V hosts where upstream selects TCG are rejected |
| `riscos` | — | Not mapped | Upstream guest is armv7 on a fixed emulated board; this adapter uses native aarch64 `virt`, not that machine |
| `redox` | `Redox` | x86_64 | Upstream guest-agent transport is not exposed |

This adapter deliberately does not map i386, armv7, riscv64, s390x,
powerpc64/ppc64le, sparc64 or loongarch64, nor cross-architecture emulation:
the enforced launcher and device profiles are native x86_64/aarch64 KVM only.
Upstream guest-architecture availability is not a guarantee of matching
balena hardware, firmware or an acceptable image. The special transport notes
are limitations, not evidence that the required HTTP readiness service exists
for those guests.

For clarity, the upstream v0.7.8 matrix additionally lists these combinations,
none of which this App maps: FreeBSD on riscv64 and powerpc64; OpenBSD and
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
service fails closed without configuration or native KVM. Variables can
restart a service; use a maintenance window and preserve guest state.

| Variable | Default | Purpose |
| --- | --- | --- |
| `ANYVM_ENABLE_EXPERIMENTAL` | `0` | Set `1` to enable this experimental service |
| `ANYVM_OS`, `ANYVM_RELEASE` | `freebsd`, `15.1` in the manifest | Select an explicit guest and release; a selector is not an installer |
| `ANYVM_GUEST_ARCH` | native container architecture | Optional explicit `x86_64` or `aarch64`; must match the host. ARM64 is experimental |
| `ANYVM_BASE_URL`, `ANYVM_BASE_SHA512`, `ANYVM_BASE_SIZE` | empty | Reviewed HTTPS image URL, lowercase SHA-512 and exact byte size |
| `ANYVM_MEMORY_MB`, `ANYVM_CPUS` | `1024`, `2` | Guest allocation; separate from container limits |
| `ANYVM_READINESS_PORT`, `ANYVM_READINESS_TIMEOUT` | `8080`, `1200` | Guest readiness port and startup deadline in seconds |
| `ANYVM_FORWARD_PORTS`, `ANYVM_FORWARD_BIND` | empty, `127.0.0.1` | Optional TCP `host:guest` pairs; SSH/telnet forwarding is refused. Binding `0.0.0.0` exposes the application to attached services, which must authenticate it |
| `ANYVM_STOP_TIMEOUT` | `300` | Maximum ACPI shutdown wait in seconds |
| `ANYVM_ARM_GIC` | `host` | ARM64 only: `host`, `2` or `3`; compatibility must be tested |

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
measurement on balena devices. For this preview, the adapter intentionally
requires native KVM and rejects TCG: cross-architecture emulation is an
unimplemented adapter option, **not** an AnyVM limitation. Adding it safely
would require separate profiles, QEMU/firmware, resource and timeout limits,
and per-guest/device validation.

The same Deploy with balena button offers `generic-amd64` by default and
`generic-aarch64` as an experimental choice. Select a matching device type;
the shared Compose file and balena Dockerfile template choose the pinned
AnyVM container for its architecture. When `ANYVM_GUEST_ARCH` is unset, the
adapter selects its native container architecture; the profile helper can set
it explicitly. An explicit mismatch fails the native KVM check. Use a reviewed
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
actual boot and lifecycle test. The 32-bit and cross-architecture paths are
not implemented.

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
and verifies that the adapter rejects TCG.

The bundled runtime uses AnyVM v0.7.8 and an architecture-specific pinned
upstream container. Review all licenses and generate an SBOM before
redistribution; this preview does not declare a new project license.
