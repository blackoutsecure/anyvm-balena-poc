# Direct FreeBSD lab

This is the original x86-64 FreeBSD-on-balenaOS experiment. It is not the
default App and is not needed for FreeBSD or other guests on the
[generalized AnyVM adapter](../../README.md). Its historical Debian/QEMU pins
are independent of the root App's security updates; do not deploy this lab
to production or use it to establish current guest support.

The lab retains its image verification and provisioning scripts, private QMP
lifecycle, offline state backup/restore, optional mTLS hardware sidecar and
explicitly gated device tests. It reuses the repository's QMP client and
allowlisted balena identity helper. The root App does not start the lab,
install its provisioning code or expose its hardware service.

From the repository root:

```sh
make -C labs/freebsd test
make -C labs/freebsd build
docker compose -f labs/freebsd/docker-compose.yml config
```

The direct KVM profile requires a Linux AMD64 host with mapped `/dev/kvm`.
Use `docker-compose.portable.yml` for local TCG experiments only. The
hardware overlay is disabled unless separately provisioned, including the
read-only TLS material and an explicitly reviewed device mapping. See
[`config/operations.env.example`](config/operations.env.example) for its
settings; no credentials are bundled. Use a disposable target for device
restart drills. The lab's `device-check.py` does not apply to AnyVM guests.

To deploy this experiment independently, export it to a **separate** reviewed
source root; do not replace the canonical AnyVM App's Compose file:

```sh
ruby scripts/package-marketplace.rb --runtime freebsd \
  --repository https://github.com/example/freebsd-lab \
  --output .work/freebsd-lab
```

The lab's volume, guest profile and backing paths differ from AnyVM. Stop all
writers and take an off-device backup before migrating guest data. To reuse a
guest under AnyVM, prepare a **separate standalone qcow2** from a verified
stopped copy, configure its readiness service, review its size and SHA-512,
and boot it in a fresh AnyVM volume. Do not mount the old live overlay or
reuse its volume as AnyVM state.
