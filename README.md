# AnyVM on balena — Community Preview

An independent BlackOut Secure proof of concept for running an operator-supplied
virtual machine with AnyVM and KVM on balenaOS. This is a proposal, not an
official balena or AnyVM product, supported marketplace listing, universal OS
installer, or production-ready appliance.

[![Deploy with balena](https://www.balena.io/deploy.svg)](https://dashboard.balena-cloud.com/deploy?repoUrl=https%3A%2F%2Fgithub.com%2Fblackoutsecure%2Fanyvm-balena-poc)

The button uses the repository's current source and creates a balena
application; it does not install or include a guest. Review the instructions
below before deploying. The service remains disabled until configured.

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
   storage and memory, and Supervisor 14.10.11 or newer. Host and guest
   architectures must match. The default profile does not fall back to TCG.
2. Obtain and independently approve a standalone, pre-provisioned qcow2 image.
   No guest image or credentials are bundled. Confirm its license, provenance,
   updates, unique credentials, ACPI shutdown, serial console, supported virtual
   NIC/disk and DHCP. Remove any shared keys.
3. Configure the guest to serve an HTTP readiness response on its virtual
   network interface, normally port 8080. For the tested guest it must include:

   ```json
   {"status":"ready","guest_os":"FreeBSD","architecture":"amd64"}
   ```

   For another selector, the OS must match the selector's canonical name
   (`OpenBSD`, `NetBSD`, `Alpine`, `Debian`, or `Ubuntu`) and architecture
   must be `amd64` or `arm64`. Readiness is guest-reported, not authenticated
   workload health. A guest without this contract will not become ready.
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

## Build and deploy privately

Review the source, then create a **private** generic-amd64 balena fleet and
build this repository into it using the balena CLI:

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
| `ANYVM_GUEST_ARCH` | `x86_64` | Must match the host; `aarch64` is experimental |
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

## ARM64 and other devices

`docker-compose.arm64.yml` is an **unvalidated** native ARM64 profile. It
requires an ARM64 UEFI-bootable guest, compatible KVM/vGIC, suitable firmware,
and sufficient resources. A board-specific image is not necessarily a QEMU
`virt` guest. For a separate ARM64 App source, place that file at the source
root as `docker-compose.yml` and change `balena.yml`'s default and supported
device types to `generic-aarch64`; review the description too. Use a new
volume. Do not merge the two Compose files or assume any Raspberry Pi, Jetson,
or other device is supported without an actual boot and lifecycle test.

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
docker compose -f docker-compose.arm64.yml config
docker buildx build --platform linux/amd64 -f Dockerfile.anyvm -t anyvm-balena:preview --load .
```

The bundled runtime uses AnyVM v0.7.8 and an architecture-specific pinned
upstream container. Review all licenses and generate an SBOM before
redistribution; this preview does not declare a new project license.
