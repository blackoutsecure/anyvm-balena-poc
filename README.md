![AnyVM on balena: community preview](https://raw.githubusercontent.com/blackoutsecure/anyvm-balena-poc/42a9c89b331ab95a2031a344c40b63494d91e787/assets/marketplace-banner.png)

# AnyVM on balena — Community Preview

**Community-contributed** by [BlackOut Secure](https://blackoutsecure.app)
for review by [AnyVM](https://anyvm.org/) and
[@neilpang](https://github.com/neilpang) (Xi'an, Shaanxi).
[Support upstream](https://github.com/vmactions/donate).

An independent proof of concept for running an operator-supplied
virtual machine with AnyVM on balenaOS: native KVM by default, with bounded
experimental TCG guest-architecture overrides on AMD64. This is a proposal, not an
official balena or AnyVM product, universal OS installer, or production-ready
appliance. Its public marketplace listing is an unsupported community preview;
a completed review or endorsement is not implied.

> **Security:** The v0.1.9 source candidate pins Debian Trixie QEMU
> `1:10.0.13+ds-0+deb13u1`, fixed for
> [CVE-2026-3886](https://security-tracker.debian.org/tracker/CVE-2026-3886).
> The selected balenaHub v0.1.6 release and other Ubuntu-based builds still
> contain [affected QEMU packages](https://ubuntu.com/security/CVE-2026-3886).
> The adapter replaces virtio graphics with standard VGA on x86 or `ramfb`
> on ARM64; this reduces exposure but does not patch older builds. Do not
> run guests on production or sensitive devices.

> **Compatibility:** QEMU and UEFI changes can affect existing guests. Back
> up the entire data volume and validate a copy before upgrading; the
> adapter does not migrate existing guest overlays or UEFI variables.

[![Deploy with balena](https://www.balena.io/deploy.svg)](https://dashboard.balena-cloud.com/deploy?repoUrl=https%3A%2F%2Fgithub.com%2Fblackoutsecure%2Fanyvm-balena-poc)

[Deploy for ARM64 (experimental)](https://dashboard.balena-cloud.com/deploy?repoUrl=https%3A%2F%2Fgithub.com%2Fblackoutsecure%2Fanyvm-balena-poc&defaultDeviceType=generic-aarch64)

Both links build the repository's current source for the selected balena fleet;
they do not install or include a guest. The ARM64 link requests Generic AARCH64
as the default device type; verify the selection and use a separate ARM64 fleet.
Review the instructions below before deploying. The service remains disabled
until configured. ARM64 remains experimental; the Raspberry Pi 3 KVM test
used a non-default low-memory profile and reported undervoltage. It does not
validate the listed ARM64 device types.

## Repository layout

This repository is the single maintained source for the generalized balena App.
The root `balena.yml`, `docker-compose.yml` and `Dockerfile.anyvm.template`
remain the balenaHub deployment entry point. Run a new workload by supplying
an approved guest image and readiness service, not by forking the runtime.

| Path | Purpose |
| --- | --- |
| `container/`, `scripts/anyvm-profile.py` | Shared catalog, image verification, guest configuration, storage and lifecycle |
| [`examples/anyvm-two-guests.yml`](examples/anyvm-two-guests.yml) | Two independently configured guests using the same image build and separate data volumes |
| [`scripts/package-marketplace.rb`](scripts/package-marketplace.rb) | Local, self-contained App or Block source export for an approved destination |
| [`labs/freebsd/`](labs/freebsd/README.md) | Original direct FreeBSD lab, including state tools and the optional authenticated hardware sidecar |
| [`pocs/balena-actions-runner/`](pocs/balena-actions-runner/README.md) | Opt-in runner/hosted balenaOS experiments; not deployed as part of the App |

The migration imports the reusable source and tests, not the former internal
repository's history, captured device evidence or private orchestration.
There is no change to fleet assignment, existing data volumes, image
redistribution terms or selected balenaHub release.

## How it works

![AnyVM on balena process: deploy the disabled app, supply a verified guest image, then boot and check readiness on the device.](assets/anyvm-balena-process.svg)

See [image-based operation](#image-based-operation-no-guest-os-installation)
for the guest and storage requirements, or
[build and deploy privately](#build-and-deploy-privately) for the setup steps.

## Architecture

![AnyVM on balena architecture: balenaCloud deploys the disabled-by-default container; the operator supplies a reviewed guest image; the adapter runs AnyVM and QEMU with persistent storage and KVM on the device.](assets/anyvm-balena-architecture.svg)

The adapter verifies the operator-supplied image and manages its persistent
overlay, guest-reported readiness, and private QMP shutdown. KVM is the default;
bounded TCG emulation is an explicit experimental option. The diagram does not
imply that balena variables or arbitrary hardware are passed into the guest.

## Marketplace assets

The AI-generated community-preview icon is not an official AnyVM or balena
logo. The manifest references its 512 × 512 PNG; the optional banner is for
the README or sharing and is not a balenaHub manifest asset. Both displayed
images use pinned repository revisions. When replacing either, publish the
new image first, then update its URL to that revision.

The root `balena.yml` follows balena's
[App configuration](https://docs.balena.io/learn/develop/apps#creating-apps):
`sw.application`, semantic version, repository and logo assets, device types,
and deploy-time environment defaults. It does not change host configuration
variables. Listed device types are experimental selections, not hardware
certifications; see [host architectures and selectable devices](#host-architectures-and-selectable-devices).
[The community App is listed on balenaHub](https://hub.balena.io/apps/2435655/anyvm-balena-poc);
its visibility is controlled in balenaCloud.
[balenaHub content follows the App's selected release](https://docs.balena.io/learn/develop/apps#release-management),
so changing this source manifest alone does not update an existing release.
Deploying from balenaHub instead builds the latest linked repository source
for the chosen fleet.

The public listing is still on [v0.1.6](https://dashboard.balena-cloud.com/apps/2435655/releases/4563656).
[v0.1.7](https://dashboard.balena-cloud.com/apps/2435655/releases/4577226) is a
built draft, not the selected public release. A source deployment from `main`
uses the source revision at deployment time. The v0.1.9 source candidate
keeps AnyVM's native headless interface and replaces the Ubuntu-based runtime.
It is not the selected balenaHub release.

* Icon: [PNG](logo.png) · [earlier vector concept](logo.svg)
* Banner: [PNG](assets/marketplace-banner.png) · [SVG source](assets/marketplace-banner.svg)

To edit the banner locally, keep its [background artwork](assets/marketplace-art.jpg)
in the same directory as the SVG.

## What works today

The Debian QEMU 10.0.13 candidate passed [boot, readiness, clean shutdown,
restart and independent volume restore](https://github.com/blackoutsecure/anyvm-balena-poc/actions/runs/48985055630)
for Debian 13 on native AMD64 and ARM64 hosted runners using TCG. The separate
[preview checks](https://github.com/blackoutsecure/anyvm-balena-poc/actions/runs/48985055671)
verified the architecture-specific packages and paused emulators, not KVM
or guest boot.

The QEMU 10.0.13 runtime also passed Debian 13/AMD64 boot, HTTP readiness and
a clean KVM restart on one disposable generic-amd64 device. The
[test draft](https://dashboard.balena-cloud.com/apps/2434042/releases/4577342)
was not promoted; the device's original release and pin were restored.
A Debian 13/ARM64 fixture passed the same boot and restart checks under KVM on
one Raspberry Pi 3 64-bit device using a
[separate draft](https://dashboard.balena-cloud.com/apps/2434371/releases/4577345).
The Pi used the test-only 384 MiB guest and 640 MiB container limits, with
the 256 MiB available-memory floor retained and an explicit undervoltage
override. This is not a safe power baseline or validation of stock limits.
These trials preceded the final base-package updates and did not test guest
volume upgrades or restores on hardware.

The Ubuntu-based v0.1.8 direct-launch candidate passed the Debian 13/ARM64 fixture
under native-ARM64-host TCG: HTTP identity/readiness, clean shutdown, a second
boot with a clean-stop marker, and an independent stopped-volume restore.
The later [offline upgrade drill](https://github.com/blackoutsecure/anyvm-balena-poc/actions/runs/48993008679)
booted verified copies of v0.1.8 Debian 13 guest state under QEMU 10.0.13 on
native AMD64 and ARM64 hosts using TCG. It verified clean shutdown, unchanged
source volumes and fresh temporary boots without modifying the persistent
guest files. These are container tests, not hardware upgrade or restore
acceptance.

The candidate also passed Debian 13/AMD64 boot, HTTP readiness and a managed
KVM service restart on the disposable generic-amd64 device. The guest reported
`previous_clean: true` after restart. Trial draft `4577320`
(`9f639bc3d3fa872458f47befb7c89043`) was not promoted; the original device
release and pin were restored. This native-device trial did not test volume
restore or other guests.

A local AMD64 TCG run inside an AMD64 container on the ARM64 Docker host
passed its first boot, clean stop and stopped-volume copy. Its next boot failed
the fixture's 30-second `systemctl`/logind probe and the outer readiness
deadline. That run does not establish a successful AMD64 TCG restart/restore;
the emulator command checks and physical KVM evidence are separate.

Version 0.1.7 integrates selected AnyVM v0.7.9 headless flags without
changing the adapter's storage, readiness, or shutdown contract. A disposable
Debian 13/amd64 fixture reached HTTP readiness before and after a managed
KVM service restart on one generic-amd64 device and reported a clean previous
shutdown. The matching Pi 3 trial stopped before deployment: available memory
was below the test-only 256 MiB preflight floor, even with the low-memory
profile and undervoltage override. That was a preflight rejection, not a guest
boot failure. Other physical results below used v0.7.8 unless stated otherwise.

Before version 0.1.5 changed graphics, one pre-provisioned FreeBSD/amd64 guest
booted and persisted through three service restarts on one disposable
generic-amd64 balena device. On the same device, a disposable Debian 13/amd64
fixture served the bundled hello-world example and reported a clean stop
across a service restart. On one Raspberry Pi 3 64-bit device, a separately
configured Debian 13/arm64 fixture also served hello-world and restarted after
a clean stop. These earlier device tests used KVM.

After the graphics change in version 0.1.5, a disposable Debian 13/amd64 guest
booted, served hello-world, and restarted cleanly with KVM on one
generic-amd64 device. The guarded test used non-final
[sample release 4563643](https://dashboard.balena-cloud.com/apps/2434042/releases/4563643),
temporarily pinned only that device, then confirmed its original release and
pin were restored. This validates the current graphics for that guest/device
pair only; it does not revalidate FreeBSD or other combinations.
On 2026-12-12, a further guarded Debian/amd64 run on that device passed
readiness and a clean restart with non-final
[sample release 4577158](https://dashboard.balena-cloud.com/apps/2434042/releases/4577158);
the device's original pinned release was restored.
On 2026-12-12, a test-only Debian/arm64 guest with the current graphics also
passed readiness and a clean restart under KVM on one Raspberry Pi 3 using
[non-final sample release 4577181](https://dashboard.balena-cloud.com/apps/2434371/releases/4577181);
the device's original pinned release was restored. The device reported
undervoltage, accepted explicitly for this test. This does not establish a
safe power baseline or validate the stock App resource limits.
Debian 13/amd64 and Debian 13/arm64 fixtures
[passed](https://github.com/blackoutsecure/anyvm-balena-poc/actions/runs/47884610228)
boot, readiness, clean shutdown, restart and isolated restore under TCG on an
AMD64 runner. Other guest/device combinations remain unvalidated. The runtime
requires a verified guest image and guest-provided readiness; compatibility
must be established per target.

This App is disabled by default. It uses AnyVM's custom qcow2/headless path,
not the upstream shared-key guest-image workflow. It requires no privileged
container, host networking, host ports or Supervisor API access. QMP is a
private Unix socket; guest application forwarding is opt-in. The pinned AnyVM
container still has third-party dependencies and requires vulnerability,
license and provenance review.

The adapter calls AnyVM v0.7.9's public `--dry-run` interface with `--serial off`,
`--mon off`, `--qmp`, `--ssh-port off`, `--loopback-only`, VNC disabled and
required acceleration in KVM mode. Upstream selects guest-specific machine,
disk, CPU and firmware defaults. The adapter validates that JSON command,
materializes private persistent firmware stores, applies its readiness/network
policy and starts the pinned system QEMU directly. There are no emulator-name
symlinks, executable interception or imports of private upstream functions.
The adapter still owns guest HTTP readiness and bounded QMP shutdown;
upstream `--supervise`/status are not a second lifecycle authority.

## Image-based operation: no guest OS installation

The recommended path is to boot an **already installed, operator-reviewed
qcow2**, not run an OS installer on each device. The adapter downloads and
verifies the base image once, then starts AnyVM with `--qcow2` pointing to a
copy-on-write overlay. Guest writes go into the overlay; the verified base
remains unchanged. The overlay persists by default or can be disposable in
[temporary mode](#operations-and-recovery). The guest still needs its own
updates and security maintenance.

No separate AnyVM or QEMU installation on balenaOS is required: the service
builds an architecture-specific Debian container with QEMU and a
checksum-verified AnyVM launcher. balena deploys that container, and the
adapter downloads the guest image on first use; this is not a zero-download or
zero-dependency setup. The guest must already provide the required readiness
service and configuration, or the operator must provision them beforehand.
The optional hello-world example is never installed automatically.

### Upstream reuse and dependency policy

The shared catalog, variable reference and virtual-device mappings live in
`container/anyvm_catalog.py`; the runtime and profile helper consume that module.
The parent project exporter includes the same sources and balena identity
allowlist, rather than maintaining a second capability table in each script.
All adapter code uses Python's standard library: no pip/npm runtime package,
guest agent or additional daemon is added.

[AnyVM](https://github.com/anyvm-org/anyvm) supplies guest-specific machine,
CPU, disk and firmware selection through its public
[CLI](https://anyvm.org/docs/cli.html). The catalog links existing upstream
OS-builder repositories; this App does not fork or reimplement them.
The image uses digest-pinned Debian Trixie slim. Its
[package installer](container/install-anyvm-packages.sh) pins and verifies the
QEMU and EDK II firmware package sources and versions, and requires APT 3.0.4+
for [CVE-2026-109518](https://security-tracker.debian.org/tracker/CVE-2026-109518).
It bootstraps the CA bundle from the signed Debian archive, then applies
available base-package updates and installs runtime packages over HTTPS,
with retries and redirects disabled. No packages are installed at runtime.
The shared runtime packages are CA certificates, Python 3, QEMU utilities and
ARM emulators, ARM64 UEFI, iPXE virtual NIC ROMs, and SeaBIOS for the `ramfb`
VGA ROM. AMD64 adds x86, POWER and RISC-V emulators and their firmware. ARM64
only supports native ARM64 guests. APT does not install recommended extras; the
App does not include the upstream SSH/sharing entrypoint or desktop helpers.
Transitive packages are not fully pinned. See
`/opt/balena-anyvm/installed-packages.txt` for the actual image inventory;
it is not an SBOM or a full dependency audit. Compared with the Ubuntu-based
v0.1.7 image, installed package counts fell from 191 to 148 on AMD64 and
from 191 to 142 on ARM64. Summed Debian `Installed-Size` fell from 1,068,700
to 901,482 KiB on AMD64 and from 1,089,139 to 708,301 KiB on ARM64; these
are package estimates, not transfer or guest disk sizes.

balena's [runtime contract](https://docs.balena.io/learn/develop/runtime/) and
[Compose reference](https://docs.balena.io/reference/supervisor/docker-compose/)
remain the host integration boundary. No blanket privilege, D-Bus mount,
Supervisor API label or arbitrary environment relay is added. Prefer a separate,
authenticated Linux hardware service for guest GPIO/I2C/SPI/UART use; a device
variable alone cannot grant physical hardware access.

AnyVM's [try without installing](https://anyvm.org/docs/#cloud) option launches
a remote Codespaces or Google Cloud Shell environment for experimentation; it
does not run the VM on the balena device or replace the device's QEMU/container
dependencies. Use it for upstream exploration, not as the adapter's device
runtime. A conventional OS installer remains useful for creating a custom
golden image, but is unnecessary on each device and is not automated here.

## Choose a target and prepare an image

1. Use a disposable device with working `/dev/kvm`, sufficient storage and
   memory, and Supervisor 14.10.11 or newer. One generic-amd64 device has run
   Debian 13 with KVM on the current graphics mode. FreeBSD on that device and
   every other listed device type still need validation on the current mode.
   Host and guest architectures must match in the default KVM mode. The profile
   never silently falls back to TCG; see
   [explicit emulation](#explicit-experimental-emulation) for the separately
   enabled bounded option.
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
   Do not report ready until the guest's ACPI power-button handler can accept
   shutdown requests; starting its service alone may not mean it is listening.
   A stop during guest startup can still arrive too early and time out. A guest
   without the readiness contract will not become ready.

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

The table covers the adapter's existing selectors from the
[AnyVM v0.7.9 catalog](https://github.com/anyvm-org/anyvm/blob/v0.7.9/README.md).
**Mapped** means the adapter accepts a native-architecture custom image and
the upstream QEMU command construction passed an isolated public-CLI test
with a simulated ordinary host;
it does **not** mean that OS booted, is functional or is vendor-supported on
balena. FreeBSD/amd64 and Debian 13/amd64 and Debian 13/arm64 fixtures have
booted on balena devices. Debian fixtures on one AMD64 device and one Pi 3
have been tested with the current graphics; the FreeBSD device result used
earlier graphics. The separate guest workflow tests Debian fixtures under TCG
on an AMD64 runner, not on ARM64 hardware. Other combinations require guest
and device acceptance. Even upstream-listed architectures may differ by
release; verify the particular image independently.

| `ANYVM_OS` | Readiness `guest_os` | Mapped native guest architectures | Notes |
| --- | --- | --- | --- |
| `freebsd` | `FreeBSD` | x86_64, aarch64 | One x86_64 guest tested with earlier graphics |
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
| `debian` | `Debian` | x86_64, aarch64 | Current graphics tested with one AMD64 device and one low-memory Pi 3; both passed TCG lifecycle on an AMD64 runner |
| `rockylinux` | `Rocky Linux` | x86_64, aarch64 | Experimental |
| `almalinux` | `AlmaLinux` | x86_64, aarch64 | Experimental |
| `openeuler` | `openEuler` | x86_64, aarch64 | Experimental |
| `alpine` | `Alpine` | x86_64, aarch64 | Experimental |
| `blissos` | `BlissOS` | x86_64 | No graphical console |
| `hurd` | `GNU Hurd` | x86_64 | i386 is additionally mapped in explicit TCG mode |
| `plan9` | `Plan 9` | x86_64 | Upstream telnet integration is not exposed |
| `reactos` | `ReactOS` | TCG i386 only | No native KVM mapping; own HTTP readiness service required |
| `libernt` | `LiberNT` | x86_64, aarch64 | Upstream guest-agent transport is not exposed; an automatic nested AMD Hyper-V TCG fallback is rejected unless TCG was explicitly selected |
| `riscos` | — | Not mapped | Upstream guest is armv7 on a fixed emulated board; this adapter uses native aarch64 `virt`, not that machine |
| `redox` | `Redox` | x86_64 | Upstream guest-agent transport is not exposed |

The table above is the **native KVM** catalog. Additional guest architectures
are selectable only in [explicit experimental emulation](#explicit-experimental-emulation).
The adapter still deliberately does not map armv7, s390x, sparc64 or
loongarch64.
Upstream guest-architecture availability is not a guarantee of matching
balena hardware, firmware or an acceptable image. The special transport notes
are limitations, not evidence that the required HTTP readiness service exists
for those guests.

For clarity, the upstream matrix additionally lists these combinations:
FreeBSD on riscv64 and powerpc64; OpenBSD and
NetBSD on riscv64 and sparc64; Ubuntu on riscv64, powerpc64 and s390x;
Debian on riscv64 (13 only) and ppc64le; Rocky Linux and AlmaLinux on ppc64le
(10 only) and s390x; openEuler on riscv64 and loongarch64; Alpine on riscv64
(3.24 only); Hurd and ReactOS on i386; and RISC OS on armv7. These are
upstream catalog entries, not tested capabilities of this App.

### Guest-specific compatibility notes

Review the upstream [guest notes](https://anyvm.org/docs/guests.html) and the
relevant builder's release information before preparing an image. Their boot,
desktop, SSH and sync results describe **upstream AnyVM**, not necessarily
this headless adapter. The live documentation may describe a newer launcher
than the pinned v0.7.9. In particular:

* **Shutdown on ACPI-disabled machines:** pinned AnyVM sets `acpi=off` for
  riscv64 guests, OpenBSD/aarch64 before 7.4 and NetBSD/aarch64 9.x. Its
  source warns that `system_powerdown` may not reach those guests. The adapter
  relies on that QMP request; graceful shutdown is **not established** for
  these profiles. A timeout is reported as failure and forced cleanup can
  leave guest state needing recovery. Do not use valuable state until the
  specific image/device has passed a shutdown and restore test.
* **Custom images differ from builder releases:** the `--qcow2` path skips
  upstream's downloaded guest profile, so profile-provided machine, disk and
  NIC settings are not automatically imported. AnyVM's built-in OS/release
  fallbacks still apply where coded, but review the exact image's boot mode,
  drivers, network and powerdown behavior. In pinned upstream, the automatic
  SeaBIOS adjustment for FreeBSD 10/11 is in the release-download path, not
  the custom-qcow2 path; do not assume those old images boot here.
* **RISC-V, POWER and ARM64:** upstream documents release-specific CPU,
  firmware and QEMU requirements. Leave adapter overrides empty unless the
  image needs a reviewed option; preserve automatic guest-specific defaults.
  The adapter fixes ARM64 and RISC-V firmware to files in the pinned container,
  rather than following an automatic upstream firmware download.
* **Desktop and special-transport guests:** HyprBSD, GhostBSD, BlissOS and
  similar graphical images have no exposed desktop here. Plan 9, LiberNT
  and Redox use upstream guest transports that this adapter does not expose.
  Redox's upstream boot-menu keypress automation is also unavailable here.
  No catalog entry guarantees a compatible HTTP readiness service.
* **Memory and CPU caps:** upstream may lower requested resources for some
  guests, including Hurd, LiberNT and POWER TCG. The container's separate
  memory/CPU caps still apply; leave room for QEMU and the host.

These are known review points, not a complete compatibility certification.
Avoid automatically enabling privileged mounts, guest credentials, desktops,
or downloaded QEMU/firmware merely because an upstream guest supports them.

## What is not integrated

* **Automatic guest provisioning:** the published community preview does not
  import AnyVM's catalog images, inject credentials, install an OS, or offer a
  native picker. Upstream shared credentials are not used.
* **Display and management:** VNC, graphical desktops, interactive serial,
  SSH/telnet publication and upstream special guest-agent transports are not
  exposed. Desktop-oriented guests are therefore headless experiments only.
* **Networking and hardware:** only QEMU user-mode networking and explicitly
  configured TCP/UDP forwards are provided; no bridged networking, multiple NICs,
  USB, GPU, physical NIC or other hardware passthrough is mapped.
  A firewall guest cannot manage a physical WAN/LAN using this profile.
* **Host and lifecycle integration:** no host reboot, disk reformat, automatic
  guest patching, backup, Supervisor API access, automatic injection of balena
  variables into a guest, or automatic update/reboot lock is implemented.
  Secrets and guest configuration must be provisioned by the operator.
* **Device compatibility and images:** the current graphics were tested with
  disposable Debian guests on one generic-amd64 device and one low-memory
  Raspberry Pi 3, which is not listed in the App. FreeBSD on the AMD64 device
  was tested with earlier graphics. Other selectable device types and
  guest/device pairs remain unvalidated. Neither listed nor other boards should be assumed
  compatible. A supplied image must satisfy the stated image, architecture,
  networking, readiness and shutdown contracts.

## Build and deploy privately

Review the source, then create a **private** fleet for a suitable selectable
device type and build this repository into it using the balena CLI:

```sh
balena push YOUR_ORG/YOUR_FLEET --draft --source .
```

In balenaCloud, add the helper's variables to the `anyvm` service for the
disposable device. Keep `ANYVM_ENABLE_EXPERIMENTAL=0` until the image and device
are reviewed; then set it to `1` and deploy the draft to that device. The
service fails closed without configuration or its explicitly selected host/guest
contract. Variables can
restart a service; use a maintenance window and preserve guest state.

The [two-guest example](examples/anyvm-two-guests.yml) uses the same adapter
for both services. To use it in a separate deployment, place it at that source
root as `docker-compose.yml` and change its build context from `..` to `.`.
Keep the volumes separate, set variables at service scope, and budget the
host for both guests. Neither is enabled by default. For native KVM, each
guest architecture must match the fleet's host architecture.

To export a local source package for a curated App or reusable Block:

```sh
ruby scripts/package-marketplace.rb --kind block --arch arm64 \
  --repository https://github.com/example/anyvm-block \
  --output .work/arm64-block
```

The exporter copies the canonical runtime and Compose contract without
uploading anything. Review the generated source before publishing it to the
separate destination. Consuming Apps should pin a reviewed Block image and
keep each guest's identity, volume and service settings explicit.

## balena service variables and AnyVM options

The mappings below target the pinned **AnyVM v0.7.9 launcher**
and all four published documentation pages:
[getting started](https://anyvm.org/docs/),
[CLI reference](https://anyvm.org/docs/cli.html),
[guest notes](https://anyvm.org/docs/guests.html), and
[troubleshooting](https://anyvm.org/docs/faq.html), plus its
[versioned README](https://github.com/anyvm-org/anyvm/blob/v0.7.9/README.md).
Live documentation can differ from the pinned code; the pinned launcher and
adapter checks govern this preview. This is a configuration/command review,
not acceptance of every guest or upstream feature on balena.

Set these as **service variables for `anyvm`** in balenaCloud. The manifest
pre-populates safe defaults, not a guest installer or unrestricted CLI form.
Only the listed mappings are supported. Once enabled, unknown `ANYVM_*` keys
fail configuration, including invented `ANYVM_ARGS`, `ANYVM_VNC` or
`ANYVM_QEMU_ARGS`; values are never interpreted as shell commands. Boolean
variables accept exactly `0` or `1`.

| Variable | Default | AnyVM counterpart / adapter behavior |
| --- | --- | --- |
| `ANYVM_ENABLE_EXPERIMENTAL` | `0` | Adapter gate; `1` enables reviewed configuration |
| `ANYVM_OS`, `ANYVM_RELEASE` | `freebsd`, `15.1` in the manifest | `--os`, `--release`; explicit reviewed image/release, not upstream automatic image selection |
| `ANYVM_GUEST_ARCH` | native container architecture | `--arch`; `amd64`/`x86_64` and `arm64`/`aarch64` aliases accepted; matching host in KVM mode |
| `ANYVM_ACCELERATION` | `kvm` | Enforced native KVM, or explicit bounded `--tcg`; ARM64 hosts stay native-guest-only; never silently falls back |
| `ANYVM_STATE_MODE` | `persistent` | `persistent` keeps guest state on `/data`; `temporary` starts fresh writable state on a separate tmpfs |
| `ANYVM_BASE_URL`, `ANYVM_BASE_SHA512`, `ANYVM_BASE_SIZE` | empty | Adapter acquisition/verification, then `--qcow2` with the owned overlay; HTTPS URL, lowercase SHA-512 and exact byte size required |
| `ANYVM_MEMORY_MB`, `ANYVM_CPUS` | `1024`, `2` | `--mem`, `--cpu`; 256–16384 MiB / 1–16 vCPUs for KVM. TCG defaults to one vCPU and caps at 2048 MiB / two vCPUs |
| `ANYVM_CPU_TYPE` | empty: upstream automatic choice | Bounded `--cpu-type`, **TCG only**: x86_64 `max` or `qemu64`; aarch64 `max`, `cortex-a72` or `neoverse-n1`. Other architectures retain upstream CPU fixes |
| `ANYVM_NETWORK_CARD` | empty: upstream guest default | Bounded `--nc`: x86_64 `e1000`, `e1000e` or `virtio-net-pci`; aarch64 `e1000` or `virtio-net-pci`. Other architectures retain upstream NIC/transport choices |
| `ANYVM_DISK_INTERFACE` | empty: upstream guest default | Bounded `--disktype`: x86_64 `virtio`, `ide`, `sata` or `nvme`; aarch64 `virtio` or `nvme`. Other architectures retain upstream disk/transport choices |
| `ANYVM_ENABLE_IPV6` | `0` | `--enable-ipv6` and explicit `ipv6=on/off` in the adapter-owned slirp network. This configures guest IPv6, not balena host/container IPv6 or IPv6 port publication |
| `ANYVM_DEBUG` | `0` | `--debug`; verbose upstream diagnostics in service logs. Review/redact host information, image paths and guest output before sharing |
| `ANYVM_READINESS_PORT`, `ANYVM_READINESS_TIMEOUT` | `8080`, `1200` | Adapter-only HTTP contract and deadline, not upstream SSH boot retry. Port 1–65535; deadline 1–86400 seconds. TCG runtime defaults to 3600 seconds unless explicitly set |
| `ANYVM_FORWARD_PORTS` | empty | Filtered equivalent of `-p`: comma-separated `host:guest`, `tcp:host:guest` or `udp:host:guest`. Host ports 1024–65535; guest ports 1–65535 except 22/23; host 18080 reserved. Duplicate protocol/host-port pairs are rejected |
| `ANYVM_FORWARD_BIND` | `127.0.0.1` | Restricted equivalent of `--public`: `127.0.0.1` or `0.0.0.0`, **inside the container**, not balenaOS. No host-network mode or automatic host port publication |
| `ANYVM_STOP_TIMEOUT` | `300` | Adapter private QMP powerdown deadline, 1–300 seconds; forced cleanup is reported as failure |
| `ANYVM_ARM_GIC` | `host` for KVM, `3` for TCG | Adapter machine normalization: ARM64 `host`, `2` or `3`; TCG rejects `host`. Not an upstream AnyVM flag |
| `ANYVM_SEED_PATH`, `ANYVM_SEED_SHA512` | empty; disabled | Restricted `--seed`: exact file under a separately read-only-mounted `/run/anyvm-seed/`, SHA-512 verified, at most 16 MiB; image must understand its format |

The shared catalog drives runtime validation and offline references:

```sh
python3 scripts/anyvm-profile.py --variables --json
python3 scripts/anyvm-profile.py --list --acceleration tcg --json
python3 scripts/anyvm-profile.py --host
python3 scripts/anyvm-profile.py --balena-context
```

`--host` reports container-visible architecture, device type and KVM access,
not a hardware certification or actual VM-creation probe. `--balena-context`
prints only allowlisted non-secret device/application/service identity. It
does not inject or transmit anything; API keys and Supervisor credentials
are excluded.

For guest provisioning, create a guest-compatible seed disk yourself and add
an explicit read-only Compose volume, for example
`anyvm-seed:/run/anyvm-seed:ro`, declare `anyvm-seed` in top-level `volumes`,
and populate that separate named volume before enabling the VM. Set both seed
variables to its file and reviewed digest. Keep the volume unchanged while the
VM is running. Seed support also depends on the selected virtual disk interface;
the pinned launcher rejects unsupported combinations. No seed files are
packaged by default, and the App does not generate NoCloud media or install a
guest agent. The seed digest is persistent profile
identity: replacing or removing it requires a separate data volume, not
deleting the original profile. Deliberately serialize `--balena-context`
output into that seed if the guest needs host identity; never relay host
credentials. Read-only seed attachment is not host-device passthrough.

Leave CPU/NIC/disk overrides empty unless an independently reviewed custom image
needs them. These select **virtual** hardware, not physical device passthrough;
the guest must have the corresponding drivers and boot/root configuration.
Adding, changing or removing an explicit override changes profile identity and
requires a separate reviewed volume; existing state is preserved. Native CPU
overrides are blocked to retain upstream nested-host compatibility safeguards.
In particular, an explicit upstream CPU model can defeat LiberNT's nested AMD
Hyper-V TCG fallback. Even allowed TCG models can break a guest: for example,
upstream avoids `max` for some OpenBSD/Ubuntu/openEuler ARM64 releases. Passing
a model's paused-QEMU check does not establish guest compatibility.

For application connectivity, examples of service-variable values are:

```text
ANYVM_DEBUG=1
ANYVM_FORWARD_PORTS=tcp:18081:8080,udp:1053:53
ANYVM_FORWARD_BIND=127.0.0.1
```

These do not install an HTTP or DNS service in the guest. TCP and UDP can share
the same numeric host port, but a protocol/port pair must be unique. Forwards
stay private by default. Setting the bind to `0.0.0.0` lets attached services
connect to them; those services must provide authentication and deliberately
configured exposure. UDP forwarding is not multicast bridging or physical
LAN/VPN passthrough. Guest IPv6 needs suitable container/host connectivity for
external reachability; the variable does not configure those networks.

Compose's 2 GiB and two-CPU-equivalent service caps are starter limits, not
hardware sizing. Reserve headroom for balenaOS and measure the actual workload.
The guest's readiness endpoint is forwarded to container loopback only; no
host port is published. Other services need explicit forwarding and their own
authenticated application protocol.

### Options deliberately not passed through

**Not supported by this profile is not the same as impossible on balena.**
balena can run additional services and explicitly mapped devices; this preview
does not enable them by setting a variable. The following covers the remaining
documented/pinned CLI options and environment-dependent behavior.

| AnyVM option / feature | Why it is fixed, restricted or not forwarded |
| --- | --- |
| `--builder`, omitted/automatic release selection | Adapter policy: reviewed qcow2 bytes and SHA-512 replace upstream catalog/key acquisition. A variable cannot change the pinned launcher, emulator or image provenance |
| Direct `--qcow2 <path>` | Restricted mapping above: the adapter supplies its owned, verified overlay. Arbitrary container/host file paths are not accepted |
| `--data-dir` / `--workingdir`, `--cache-dir` | Storage/lifecycle policy: the adapter owns storage paths, the volume lock and the verified base cache; arbitrary mounts and paths are not accepted |
| `--snapshot` | Use `ANYVM_STATE_MODE=temporary` for a disposable overlay and writable firmware on an explicit tmpfs; upstream snapshot or revert is not used |
| `--uefi`, `--firmware`, `--firmware-vars` | Boot/provenance policy: upstream guest defaults and pinned architecture firmware are retained. No arbitrary boot-code URL/path or user-supplied writable firmware store is accepted |
| Raw CPU features, native `--cpu-type`, `--enable-pmu` | Host/guest stability policy: retain reviewed CPU compatibility handling; no arbitrary feature flags or profiling guarantee. See the PMU caveat below |
| Other `--nc` / `--disktype` values or comma-appended device options | Bounded virtual-device mappings only. RISC-V/POWER defaults remain intact, including NetBSD/riscv64 MMIO transport; a generic PCI override can leave it without its disk/NIC |
| `--ssh-port` / `--sshport`, `--ssh-name`, `--host-ssh-port`, `--public-ssh`, `--accept-vm-ssh` | Security policy, not a balena prohibition: no guest SSH/telnet publication, shared-key workflow, SSH aliases, reverse-host SSH or host authorized-key changes |
| `--serial`, `--mon` | Management policy: serial output goes to service stdout; HMP/TCP management is removed and QMP stays on a private Unix socket. Serial is not a mapped physical UART or interactive guest shell |
| `--vnc`, `--vnc-password`, `--public-vnc`, `--vga`, `--res` / `--resolution` | Headless-profile policy: VNC is off and the adapter replaces upstream virtio graphics as described in the security warning. No authenticated desktop gateway or render-device wiring is implemented |
| `--remote-vnc`, `--remote-vnc-link-file` | Security/dependency policy: public tunnels and their helper executables are disabled; no automatic outbound console publication |
| `--console` / `-c`, `--detach` / `-d`, `--supervise`, `--status-file` | Lifecycle policy: public `--dry-run` supplies QEMU argv, then the adapter owns the direct child and private QMP. No competing supervisor, detached process or interactive stdin |
| `--boot-timeout-sec`, `--exec-timeout-sec` | Upstream SSH/telnet probes and remote execution are not run. Use the adapter readiness/stop deadlines; no automatic guest restart/retry is added |
| `--attach`, `--pull-files`, `--p9-port`, `--sync-exclude`, trailing `-- <cmd>` | Guest-control policy: no remote exec/agent channel or guest credentials are integrated. The App is a supervised long-lived VM, not upstream's command-and-exit CI workflow |
| `-v`, `--sync rsync/scp/tar` | Integration policy: possible in an appropriately designed balena service, but require guest exec/authentication and file-exchange semantics that this adapter does not provide. No directory or balena variable is automatically injected into the guest |
| `--sync sshfs` | Current-container constraint: no FUSE device/mount capabilities or reverse-SSH integration; all capabilities are dropped |
| `--sync nfs` / `mynfs` | Integration/dependency policy: the on-demand NFS server, authentication/mount workflow and NFSv3 portmapper are not integrated. On Linux the low-port/portmapper requirements can also conflict with the unprivileged profile |
| `--sync sys-nfs`, `--sync 9p` | Current-container/kernel constraints: no host NFS configuration, host networking, privileged kernel mounts or `SYS_ADMIN`. Kernel support/device availability would need an explicit per-device design; balena compatibility is not assumed |
| `--sync no/off`, `--sync-time [off]` | No shared folders or post-boot guest commands are run in the dry-run/direct-launch path. Provision guest time synchronization in the image; the VM still receives its upstream-selected virtual RTC |
| `--whpx`, macOS HVF | Host-platform limitation: balenaOS is Linux. Windows WHPX and macOS HVF are not Linux accelerators; use native KVM or mapped AMD64-host TCG |
| Physical USB/GPU/UART/NIC/VFIO passthrough, bridges, extra NICs or raw QEMU arguments | Not a documented generic AnyVM variable mechanism, and not implemented here. Explicit Compose devices, host drivers/IOMMU, privileges and reviewed QEMU wiring would be needed. `/dev/kvm` is the only mapped host device |
| `GITHUB_TOKEN` / `GH_TOKEN`, `ANYVM_INSTALLED`, `XDG_CACHE_HOME`, `HOME`, `PATH`, display/Windows/cloud-shell detection variables | Not forwarded from balena into the launcher. The adapter owns the environment and paths; no automatic GitHub credential, desktop/tunnel detection or runtime installation behavior is requested |
| `HTTP_PROXY`, `HTTPS_PROXY`, `NO_PROXY` and lowercase equivalents | Partial host-side behavior, not generic AnyVM forwarding: Python urllib can use HTTP(S) proxy settings for the adapter's HTTPS base download. Private readiness explicitly bypasses proxies. The child launcher does not inherit them; AnyVM's SOCKS5 / `ALL_PROXY` support is not mapped |
| `BALENA_*` / `RESIN_*`; `TZ` | No automatic guest environment, secret or timezone injection. The profile helper can explicitly serialize allowlisted non-secret identity for a guest-compatible seed; Supervisor credentials/API access remain excluded |
| `ANYVM_VER`, runtime package installation/update, `--help` / `-h` | Build/development concerns: `ANYVM_VER` is fixed to `0.7.9`; other values fail. Change/review the pinned build for updates. Help and upstream cloud trials are operator tools, not service-mode variables |

Two guest-specific caveats matter for this service profile. NetBSD's
`11.0-microvm` optimization has no ACPI and needs special kernel/boot wiring;
the adapter does not ingest that upstream image profile or kernel asset.
It is not a verified quick-boot alternative here. Redox's normal upstream
boot uses HMP keypress automation for a video-mode menu, while this adapter
removes HMP and skips upstream boot probes; that path is not reproduced.
Its IDE driver can also need unsafe flush handling. Neither guest's catalog
entry means those mechanisms or durable storage have been accepted.

**PMU caveat:** the AMD64 compatibility shim removes only upstream's
`pmu=off` from `-cpu host` because the earlier QEMU 8.2.2 exited on the tested
LBR-capable balena host. It leaves QEMU's PMU default; do not interpret the
blocked `--enable-pmu` option as enforced PMU isolation or verified profiling
support. Other upstream CPU features are preserved.

## Operations and recovery

Check balena service logs and container health for guest readiness; a running
QEMU process alone does not mean the guest is ready. `restart: "no"` prevents
automatic boot loops after a configuration error or unexpected guest exit.
Investigate errors before restarting. A service stop requests ACPI shutdown
and reports forced cleanup as failure.

| Mode | Durable data | Use |
| --- | --- | --- |
| `persistent` (default) | `/data` holds the verified base, overlay, guest profile, writable firmware and runtime records | Guests whose changes must survive restart or service replacement |
| `temporary` | `/data/temporary-base/` retains the independently verified base cache and download staging. Overlay, writable firmware and runtime files start fresh under `/run/anyvm-state` | Low-write disposable guests; restarting in `persistent` with the original profile resumes any existing durable guest |

Set `ANYVM_STATE_MODE` as an AnyVM service variable. Both modes keep the
`anyvm-data:/data` mapping and take the same ownership lock. The
[Supervisor Compose contract](https://docs.balena.io/reference/supervisor/docker-compose/)
supports the supplied `/run/anyvm-state` tmpfs. The adapter refuses temporary
mode if that mount is absent; the regular root filesystem is not a fallback.
The 256 MiB tmpfs includes ARM64 firmware and counts against service memory
as writes accumulate. A full tmpfs can cause guest I/O failure. Leave RAM
headroom beyond guest memory and QEMU overhead; do not assume it fits a Pi 3.
Allow disk space for a second copy of the base if both modes use the same
image. Tmpfs is not a secure-erasure guarantee and does not change service
log retention. Neither mode overwrites an existing base with different
bytes; use a separate volume or remove **only** the temporary cache offline
after backing up if switching its approved base.

Keep the volume name unchanged across deployments. balena
[named volumes](https://docs.balena.io/learn/develop/runtime/#storage)
persist on the same device/fleet across releases, but they are not synced or
backed up by balena. Moving fleets or purging device data can remove them.
Stop all writers before backing up **the whole volume** to protected
off-device storage; verify checksums and test the copy in a separate volume
mounted at `/data` so the overlay's backing path stays valid. Never overwrite
or rebase a live volume. Rolling back a release does not roll back the guest
disk. Backups may contain credentials. There is no automatic backup, migration,
rollback or guest update, and the App does not hold balena update/reboot locks.

## Architectures and device selection

balenaOS supports more than two CPU architectures. The
[balena device-type API](https://docs.balena.io/reference/api/resources/device_type)
links device types to CPU architectures, and the public
[`cpu_architecture` API](https://api.balena-cloud.com/v7/cpu_architecture)
lists the following. balena's
[base-image architecture guide](https://docs.balena.io/reference/base-images/balena-base-images#choose-the-right-device-architecture)
describes the Docker names. The AnyVM column reflects its
[v0.7.9 guest matrix](https://github.com/anyvm-org/anyvm/blob/v0.7.9/README.md),
not a claim that every guest boots here.

| balena architecture | Docker name | AnyVM relationship | This adapter |
| --- | --- | --- | --- |
| `amd64` | `linux/amd64` | `x86_64`; AnyVM also has some i386 guests | One Debian fixture tested with current graphics; FreeBSD tested with earlier graphics. Hurd/ReactOS i386 have command-only TCG coverage |
| `aarch64` | `linux/arm64` | `aarch64`; AnyVM also has a special armv7 RISC OS guest | Experimental; one Debian fixture tested on a low-memory Raspberry Pi 3 with current graphics. RISC OS not mapped |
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

### Host architectures and selectable devices

The manifest's `supportedDeviceTypes` names host device types, not guest
architectures or guaranteed hardware compatibility. It lists these
experimental candidates:

| balena device type | Host architecture | Hardware status |
| --- | --- | --- |
| `generic-amd64` (Generic x86_64 GPT, default) | `amd64` | One device tested with KVM before and after the graphics change; current-mode test used disposable Debian 13/amd64 |
| `genericx86-64-ext` (Generic x86_64 legacy MBR), `intel-nuc` | `amd64` | Not tested on these device types |
| `generic-aarch64`, `raspberrypi4-64`, `jetson-tx2` | `aarch64` | Not tested on these device types |

The public App was created with an AMD64 default device type. balenaHub
currently filters its **Supported Devices** display by that architecture, so
the ARM64 entries in the release contract do not appear in that list. To try
ARM64, use the [ARM64 deploy link](https://dashboard.balena-cloud.com/deploy?repoUrl=https%3A%2F%2Fgithub.com%2Fblackoutsecure%2Fanyvm-balena-poc&defaultDeviceType=generic-aarch64),
verify the selected ARM64 device type, and create or select a separate ARM64
fleet. balenaCloud builds the same repository source for that fleet.

The Deploy with balena dialog may also show unlisted types, including unsupported
32-bit devices; choose only a suitable listed candidate. The shared Compose
file and balena Dockerfile template choose the pinned Debian base for its
architecture. When `ANYVM_GUEST_ARCH` is unset, the adapter selects its native
container architecture, built for the selected balena fleet; it does not trust
a guest-architecture variable supplied by the image. The profile helper can set
the guest explicitly. An explicit mismatch fails the default native KVM check.
Use a reviewed qcow2 for that architecture and a separate data volume per
guest/profile. Each balenaCloud App or fleet has one default architecture; the
deploy button builds the repository for the chosen fleet rather than converting
an existing AMD64 App release into ARM64.

ARM64 remains **experimental**. Before version 0.1.5, one Raspberry Pi 3
64-bit device ran a test-only Debian fixture with KVM, a 384 MiB guest and a
640 MiB container limit; an earlier 256 MiB guest failed to load its
initramfs. That device reported undervoltage and less than 1 GiB RAM. During
one power-off, the guest kernel logged a virtio-GPU queue warning before
powering down; its cause is unconfirmed. A later test with current graphics
passed boot and clean restart under the same memory limits, while the Pi
reported undervoltage. Neither test validates the stock App's 1024 MiB guest
default, any listed ARM64 device type, other guests, or backup/restore on ARM64
hardware. Use a properly
powered device with sufficient resources. ARM64 requires a UEFI-bootable
guest, compatible KVM/vGIC and suitable firmware. A board-specific image is
not necessarily a QEMU `virt` guest. Verify the exact balenaOS version, board
and available memory before deployment. Stock balenaOS KVM support on
Raspberry Pi 4 and Jetson TX2 has not been established here. The default
Compose file maps `/dev/kvm`, so a missing device can prevent the service from
starting even while the VM is disabled. ARM64-host TCG is an explicit,
native-ARM64-guest-only experiment; 32-bit host paths are not mapped.

## Explicit experimental emulation

For guest architectures balena does not provide as native hosts, I recommend
an **AMD64 balena device with an explicitly selected TCG guest**, only for
disposable compatibility tests, legacy-software experiments and cross-platform
development. Prefer a native guest for latency-sensitive services, databases
or sustained edge workloads. Linux ARM64 hosts may explicitly emulate a native
ARM64 guest but do not inherit AMD64's cross-architecture coverage.

On a Linux AMD64 host, `ANYVM_ACCELERATION=tcg` permits:

| `ANYVM_GUEST_ARCH` | Selectable `ANYVM_OS` / release constraints | Readiness `architecture` |
| --- | --- | --- |
| `x86_64` | The native x86_64 catalog above, now deliberately software-emulated | `amd64` |
| `aarch64` | The native ARM64 catalog above, emulated on AMD64 | `arm64` |
| `riscv64` | FreeBSD, OpenBSD, NetBSD, openEuler; Debian **13**; Alpine **3.24** | `riscv64` |
| `powerpc64` | FreeBSD (big-endian) | `powerpc64` |
| `ppc64le` | Debian; Rocky Linux **10**; AlmaLinux **10** | `ppc64le` |
| `i386` | GNU Hurd, ReactOS | `i386` |

These are bounded adapter profiles, **not blanket guest support**.
The pinned launcher is checked for every mapped pair while network access is
disabled; private management and forwarding restrictions stay enforced.
Each mapped guest-architecture emulator also started paused and
answered private QMP checks; that separate check executes no guest instructions.
The adapter does not add arbitrary `--arch`, raw QEMU/AnyVM argument,
firmware URL or executable passthrough. s390x, sparc64, loongarch64, Ubuntu
riscv64/POWER and armv7 remain blocked: upstream's newer/patched QEMU,
firmware, release-specific or special transport requirements have not been
integrated with this adapter's pinned system-emulator policy. Emulation also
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
shutdown and restore before storing valuable data. Debian 13/amd64 and
Debian 13/arm64 fixtures passed that lifecycle for version 0.1.5 under TCG
on an AMD64 runner; other images and target devices still require their own
acceptance.

The default Compose file still maps `/dev/kvm` for native operation. On an
AMD64 host without that device, an explicitly TCG-only deployment must remove
**only** its `/dev/kvm` device mapping before building; keep the unprivileged,
private-network and storage protections. Merely changing a variable cannot
make Docker start a container with a nonexistent device mapping.

See [AnyVM release/architecture documentation](https://anyvm.org/docs/#release),
the [guest guide](https://anyvm.org/docs/guests.html) and the
[pinned host/guest matrix](https://github.com/anyvm-org/anyvm/blob/v0.7.9/README.md).

## Existing balena virtualization work

balenaHub already lists [balenaVirt](https://hub.balena.io/apps/1914813/balenaVirt),
an established QEMU/KVM App for virtualizing balenaOS. Its listing reports
version 0.0.5, last updated February 7, 2023, and supports Generic x86_64 GPT
and legacy-MBR devices. The linked
[source repository](https://github.com/balena-io-experimental/balena-virt)
describes NUC, Linux desktop and VPS workflows, including multiple balenaOS
guests. So this project is not the first balena VM App, nor is generic QEMU/KVM
support itself a novel proposal.

The potential distinction is AnyVM's guest catalog and image workflow:
this adapter launches an operator-supplied, verified qcow2 for supported
non-balena guest OSes (for example FreeBSD or Linux), while balenaVirt is
focused on balenaOS virtual devices. The adapter currently runs one guest,
does not inject balena credentials into it, and has limited
hardware evidence from one generic AMD64 device and one Raspberry Pi 3 ARM64
test fixture.
Image builds and CI alone are not proof of KVM or board support.

Position this as a complementary cross-OS backend, ideally integrated with
or interoperable with existing balenaVirt lifecycle and update-lock
conventions, rather than a replacement or a claim that balena lacks
virtualization. Coordinate with balenaVirt maintainers before proposing a
second public VM App; the useful product gap is reviewed, portable guest-OS
support with explicit host/guest compatibility and security boundaries.

## Proposal to balena and AnyVM

Propose a maintained cross-OS guest adapter or balenaVirt integration and
compatibility matrix to balena, reusing existing KVM device mapping and update
locks. In response to [anyvm-org/anyvm#95](https://github.com/anyvm-org/anyvm/issues/95),
AnyVM implemented opt-in service controls, now released in
[v0.7.9](https://github.com/anyvm-org/anyvm/releases/tag/v0.7.9): supplied-image
size and digest checks, required acceleration, loopback-only forwarding,
disabled SSH/VNC listeners, private Unix HMP/QMP, a read-only seed disk,
supervised shutdown, lifecycle status and JSON dry-run output. See the
[reviewed source revision](https://github.com/anyvm-org/anyvm/tree/81a148777f4dcfb630e0d34645621196b30faba1)
and its [passing headless workflow](https://github.com/anyvm-org/anyvm/actions/runs/47741897380).
The 61 upstream headless unit tests also passed in an isolated AMD64 container.
An isolated dry run with installed QEMU also checked private sockets, a
loopback forward, explicit TCG, checksum rejection and failure without required
KVM; it did not launch a guest. The adapter uses `--ssh-port off`,
`--loopback-only`, and `--require-accel` in its KVM path. Preview CI also
probes the SHA-256-pinned v0.7.9 launcher offline for a private
headless command and rejection of an incorrect image digest. It does not boot a
guest or replace the adapter.

Since v0.1.8, the adapter uses the tagged public interface without
intercepting executables. Preserve these App contracts when evaluating further
upstream features:

* Preserve verified HTTPS acquisition, persistent overlays, profile and volume
  protections; upstream checks apply to a supplied local image.
* Keep native KVM failure and explicitly opted-in, bounded TCG distinct, and
  test private management, forwards, shutdown and restart on each target.
* Retain guest-provided readiness: upstream `running` status is not guest
  readiness. This candidate uses `--dry-run` and directly supervises QEMU,
  with serial redirected to service stdout rather than an unbounded file.
* Keep `--seed` opt-in and checksum-verified, with no automatic forwarding
  of host environment or balena credentials.

Suggested ownership: balena maintains host/Supervisor interfaces; AnyVM owns
its launcher; the App publisher maintains recipes, guest readiness, patching
and vulnerability response; the operator owns credentials, workload access
and backups. These are proposals, not vendor commitments. Validate lifecycle,
update/reboot locks, restore, resource limits and each advertised OS/device
pair before publishing. The repository and logo must be accessible to any
intended deployment workflow; a Hub display version does not pin the source
fetched by a deploy button.

## Local checks

Run `make test` for the App and the unbundled FreeBSD lab. These checks need
Python 3, Ruby, OpenSSL and `jq`; the App's hosted guest acceptance additionally
requires Docker and runs only disposable fixtures.

```sh
python3 -m unittest discover -s tests
ruby tests/validate_manifest.rb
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
characteristics and inspect public JSON commands: they do not exercise KVM or prove a guest
can boot. Preview CI builds and runs this contract on native AMD64 and ARM64
GitHub runners, not on balena devices. The x86 check also simulates the
LiberNT nested AMD Hyper-V fallback and verifies that the adapter rejects an
unrequested TCG fallback, and checks the explicit AMD64-host TCG catalog
without booting guests.
The TCG check starts each guest-architecture emulator with `-S`, rejects
virtio graphics in its command and verifies its paused state over the private
QMP socket, then exits it cleanly. The ARM64 image also runs a paused-emulator
smoke check for its native-guest-only TCG option. These checks
cover the pinned executable, machine/CPU options and firmware wiring, not
guest boot, HTTP readiness, powerdown or restore.
The fixture also probes every allowed explicit CPU/NIC/disk value, guest IPv6,
TCP/UDP forward construction and diagnostics. New option combinations have
paused-emulator/command evidence only; they are not hardware or guest-service
acceptance.
The contract also checks release-dependent command construction for FreeBSD
10.4/15.1 and DragonFly BSD 6.4.0/6.4.1 on AMD64, and OpenBSD 7.3/7.4 and
NetBSD 9.4/10.1 on ARM64. These are targeted launcher branch checks, not OS
boot or release-support claims.

### Disposable guest acceptance

The [guest acceptance workflow](.github/workflows/guest-acceptance.yml) prepares
pinned, checksum-verified Debian 13 AMD64 and ARM64 cloud images with the
repository's optional Python hello-world service. It exercises boot, the
readiness and `/hello` responses, clean powerdown, restart, and a verified
stopped-volume restore. It also boots twice in temporary mode against the
restored volume and confirms the durable guest files did not change. Dispatch
with `compare_with_v018=true` to copy a stopped volume from the pinned Ubuntu
v0.1.8 source and boot the copy with the current Debian runtime. The baseline
is test-only and never deployed to a fleet. Both guests use offline Docker
containers and explicit TCG on the matching native runner architecture;
this does not establish hardware upgrade or restore support.

In [this run](https://github.com/blackoutsecure/anyvm-balena-poc/actions/runs/47884610228),
both fixtures passed the complete lifecycle with version 0.1.5's graphics. An
[earlier run](https://github.com/blackoutsecure/anyvm-balena-poc/actions/runs/47592469339)
passed before the graphics change. A
[preceding run](https://github.com/blackoutsecure/anyvm-balena-poc/actions/runs/47588113533)
timed out during ARM64 shutdown; a locally reproduced power-button readiness
race was addressed in the fixture.

The fixture is test-only: SSH is masked, the root password is locked, networking
and ports are confined to the container, and a unique volume is used for each
run. Its observer checks readiness, `/hello` and persistent guest state, and
waits for nonblocking log output to become writable rather than losing the
observer to log backpressure. A permanently blocked log sink stalls observation,
so a runner waiting for a marker will time out. The runtime's separate health
check verifies only the readiness response. The fixture withholds readiness
until Debian's login manager is watching its ACPI power-button inputs, avoiding
shutdown requests before the handler is ready. Other guests must establish
their own powerdown readiness. A temporary self-signed localhost certificate
exercises the normal HTTPS image-verification path; its private key is not a
production credential. The test-only guest preparation container uses
`guestfish`, a Linux kernel, Python and QEMU utilities; none are new
dependencies of the production adapter.
The runner also needs Docker Compose, Python 3 and OpenSSL. The fleet workflow
downloads balena CLI 25.2.46 over HTTPS and verifies its pinned SHA-256.

To reproduce the guest test on a Linux Docker host, set `ARCH` to the host's
`amd64` or `arm64` architecture. Use a temporary directory the Docker daemon
can mount:

```sh
ARCH=amd64
WORKDIR="$(mktemp -d)"
docker build -f tests/Dockerfile.guest-tools -t anyvm-acceptance-tools:local .
docker run --rm --mount "type=bind,src=$PWD,dst=/repo,readonly" \
  --mount "type=bind,src=$WORKDIR,dst=/out" \
  anyvm-acceptance-tools:local python3 /repo/tests/prepare_guest.py \
  --architecture "$ARCH" --output /out/guest.qcow2
python3 tests/sample_context.py --image "$WORKDIR/guest.qcow2" \
  --architecture "$ARCH" --acceleration tcg --local-host "$ARCH" --run-id localexample01 \
  --output "$WORKDIR/sample"
python3 tests/local_acceptance.py --context "$WORKDIR/sample" \
  --run-id localexample01 --timeout 1200
```

The harness removes its own containers, image tag and test volumes; the
temporary directory and locally built guest-tools image remain for deliberate
cleanup. The guest image, certificate and key in that directory are for this
test only.

### Private balena fleet sample

The manually dispatched
[balena hello-world sample workflow](.github/workflows/balena-sample.yml)
targets the two BlackOut Secure proof-of-concept fleets. Add a scoped balenaCloud
API key with access to the chosen fleet, and to the chosen device if testing
one, as the GitHub Actions repository secret `BALENA_API_TOKEN`. Enter the key
directly in GitHub's secret settings, never in chat or workflow inputs.

The draft-only path was exercised on 2026-12-07 against the AMD64 POC fleet:
[release 4563638](https://dashboard.balena-cloud.com/apps/2434042/releases/4563638)
was built successfully with a checksum-pinned Debian 13 guest fixture and no
device changes. A subsequent guarded device test used
[release 4563643](https://dashboard.balena-cloud.com/apps/2434042/releases/4563643):
the guest passed readiness and a clean service restart under KVM, and the
workflow restored the device's original pinned release. Neither draft was
finalized or deployed fleet-wide.

Select a fleet and keep **draft-only** to build a non-final release without
changing any device. **test-device** additionally requires a full device UUID
and temporarily replaces that device's workload. It checks fleet membership,
online/update state, power warnings, available resource telemetry and
conflicting inherited `ANYVM_`/`SAMPLE_` variables, then repeats the checks
after the build. A reported undervoltage fails preflight by default. For a
specific disposable device test, `--allow-undervoltage` or the workflow's
`allow_undervoltage` input explicitly accepts the risk of unreliable results
and data corruption; it does not waive other checks. The device must have
`/dev/kvm`, at least 2 GiB total memory,
1.5 GiB available memory and 4 GiB free storage for the standard sample.
For an explicitly selected device test on the ARM64 Pi 3 POC fleet, the
experimental `--pi3-low-memory` flag (or workflow input) uses a 384 MiB guest
and 640 MiB container. Both source creation and device-test commands must use
the flag. This mode requires at least 900 MiB total and 256 MiB currently
available memory; it may still exhaust memory after replacing the workload.
These relaxed checks and the previous Pi 3 success are not a safe resource
baseline. Use a properly powered device meeting the standard workflow
thresholds for routine testing. A different fleet or device type also requires
an explicit update to the workflow and test-runner allowlists.

For a device test the workflow prints a `RESTORE_PLAN`, pins only the selected
device to the draft, checks hello-world readiness and a clean service restart,
then restores the original release and pin/tracking policy. It never finalizes
the release or touches existing named volumes; the sample's uniquely named
volume remains on the device for the operator to inspect or remove deliberately.
If it observes that the fleet target changed during an originally unpinned test,
it restores and pins the original release instead of silently following the
changed target. If it observes another pin change before rollback, it refuses
to overwrite it. Do not change the device or fleet target concurrently: these
checks cannot eliminate races with other operators.
The release check retries an interrupted status read within its deadline;
it does not repeat the pin or restart command.

Cancellation, lost connectivity or runner termination can interrupt rollback.
Record the printed original commit and policy before testing. If recovery is
necessary, inspect the device and use
`balena device pin <full-uuid> <original-commit>` for a previously pinned
device, or `balena device track-fleet <full-uuid>` for one that previously
tracked an unchanged fleet target; verify that its original service is healthy.
Do not remove unrelated volumes. A sample release is for an isolated test,
not a production guest.

The image includes the AnyVM v0.7.9 MIT notice and the Debian packages'
individual notices under `/usr/share/doc`. Before redistribution, review the
complete inventory, applicable source obligations and SBOM. The adapter code
does not yet have a declared redistribution license.
