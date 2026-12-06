# Optional guest hello world

This disposable example serves the adapter's readiness JSON at `/` and a plain
text page at `/hello`. It uses only Python 3's standard library: no Apache,
package manager, guest image, credentials or automatic installer is included.
It is **not** installed or started by the adapter.

Python 3 and a working guest TCP stack are prerequisites, not capabilities
guaranteed for every AnyVM guest. Availability and startup procedures vary
by OS and release. Plan 9, Redox, LiberNT, and other specialized guests in
particular should not be assumed to have a compatible Python runtime or HTTP
stack. Where unavailable, provide an equivalent service yourself. This example
has not been validated inside every supported guest; see the main README for
the actual boot evidence.

## Prepare a disposable guest

1. Follow the main README's image and credential requirements. Provision Python
   3 through your guest's trusted package source if needed. Copy `server.py`
   into the guest through a secure, operator-controlled provisioning channel;
   the adapter does not expose SSH or inject files.
2. Choose the exact readiness name from `python3 scripts/anyvm-profile.py
   --list` on the operator's machine. Pick `amd64` for an `x86_64` guest or
   `arm64` for `aarch64`. For explicit AMD64-host TCG profiles, use `riscv64`,
   `powerpc64` or `ppc64le` as appropriate. This identifies the guest, not the
   balena host; a cross-architecture example still needs a compatible guest
   Python runtime. For example, in a FreeBSD/amd64 guest:

   ```sh
   python3 server.py --guest-os FreeBSD --architecture amd64 --bind 0.0.0.0
   ```

   Python may have a different command name on your OS. For boot-time
   readiness, configure the guest's own service manager to start this command
   after networking and only once the guest's ACPI shutdown handler is ready.
   Starting a handler service alone may not mean it is listening. Verify a
   clean shutdown and reboot before sealing the qcow2. The example does not
   check the handler, install or persist itself. The identity is operator-supplied;
   it is not an attestation of the guest OS or architecture.
3. From inside the guest, check `http://127.0.0.1:8080/` for the expected JSON
   and `http://127.0.0.1:8080/hello` for the message. Configure and verify the
   image according to the main README before enabling the adapter.
4. To inspect the page through the running adapter, set the service variable
   `ANYVM_FORWARD_PORTS=18081:8080`. Leave `ANYVM_FORWARD_BIND` unset:
   the forward remains on **container** loopback, not the device host or LAN.
   In an interactive `anyvm` service shell, run:

   ```sh
   python3 -c 'from urllib.request import urlopen; print(urlopen("http://127.0.0.1:18081/hello", timeout=5).read().decode())'
   ```

   `balena device ssh DEVICE_UUID anyvm` opens the service shell when supported
   by your balena CLI. The readiness check itself uses its own private forward;
   it does not require the optional page forward.

The program listens on guest loopback by default. `--bind 0.0.0.0` is necessary
for QEMU's virtual network to reach it, but exposes an **unauthenticated,
unencrypted** server on guest interfaces. Use only in an isolated disposable
guest; do not publish it to the LAN or internet, put secrets in it, or use it
as a production health service. Stop the process with Ctrl-C when run manually.

## Quick local smoke test

Run the command above with `--bind 127.0.0.1`, then visit the two URLs above
from the same computer. This tests the example only, not a VM, KVM or balena.
Repository tests also exercise both endpoints against the adapter's actual
readiness parser.
