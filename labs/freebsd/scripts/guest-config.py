#!/usr/bin/env python3
"""Render only approved provisioning metadata and an explicit guest mTLS identity."""
import base64
import json
import os
from pathlib import Path
import re
import ssl
import stat
import sys
from urllib.parse import urlsplit

lib = Path(__file__).resolve().parent / "lib"
if not (lib / "balena.py").is_file():
    lib = lib.parents[3] / "scripts/lib"
sys.path.insert(0, str(lib))
from balena import context


def configuration(environment):
    directory = environment.get("POC_HW_GUEST_TLS_DIR", "")
    url = environment.get("POC_HW_URL", "")
    if not directory and not url:
        return None
    parsed = urlsplit(url)
    if (not directory or parsed.scheme != "https" or not parsed.hostname
            or parsed.username or parsed.password or parsed.path not in ("", "/")
            or parsed.query or parsed.fragment
            or not re.fullmatch(r"https://[A-Za-z0-9.:-]+/?", url)):
        raise ValueError("POC_HW_URL and POC_HW_GUEST_TLS_DIR require a plain HTTPS host[:port] and a TLS directory")
    if parsed.port is not None and not 1024 <= parsed.port <= 65535:
        raise ValueError("guest hardware port must be in 1024..65535")
    files = {}
    for name in ("ca.pem", "client.crt", "client.key"):
        path = Path(directory) / name
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or not 1 <= info.st_size <= 65536:
            raise ValueError(f"guest TLS {name} must be a regular file of at most 64 KiB")
        if name == "client.key" and info.st_mode & 0o077:
            raise ValueError("guest private key must not be group/world accessible")
        files[name] = path.read_bytes()
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    tls.load_verify_locations(cafile=str(Path(directory) / "ca.pem"))
    tls.load_cert_chain(str(Path(directory) / "client.crt"), str(Path(directory) / "client.key"))
    files["url"] = (url.rstrip("/") + "\n").encode()
    return files


def render(output, snapshot_path, new_overlay, environment):
    credentials = configuration(environment)
    with Path(output).open("a") as seed:
        client = Path(__file__).resolve().parents[1] / "config/cloud-init/hardware-client.sh"
        seed.write("\ncat > /usr/local/bin/freebsd-poc-hardware <<'POC_HARDWARE_CLIENT'\n"
                   + client.read_text() + "\nPOC_HARDWARE_CLIENT\n"
                   + "chmod 0755 /usr/local/bin/freebsd-poc-hardware\n")
        if credentials:
            directory = "/usr/local/etc/freebsd-poc/hardware"
            seed.write(f"\ninstall -d -m 0700 {directory}\n")
            for name, value in credentials.items():
                seed.write(f"base64 -d > {directory}/{name} <<'POC_CLIENT_IDENTITY'\n"
                           + base64.b64encode(value).decode() + "\nPOC_CLIENT_IDENTITY\n"
                           + f"chmod 0600 {directory}/{name}\n")
        if environment.get("POC_GUEST_METADATA", "0") == "1":
            snapshot = json.dumps(context(environment), sort_keys=True, ensure_ascii=True) + "\n"
            if new_overlay:
                Path(snapshot_path).write_text(snapshot)
            seed.write("\ncat > /var/db/freebsd-balena-poc/balena.json <<'BALENA_CONTEXT_JSON'\n"
                       + snapshot + "BALENA_CONTEXT_JSON\n"
                       + "chmod 0644 /var/db/freebsd-balena-poc/balena.json\n")
        elif new_overlay:
            Path(snapshot_path).unlink(missing_ok=True)


def main():
    try:
        if sys.argv[1:] == ["check"]:
            configuration(os.environ)
        elif len(sys.argv) == 5 and sys.argv[1] == "render" and sys.argv[4] in ("0", "1"):
            render(sys.argv[2], sys.argv[3], sys.argv[4] == "1", os.environ)
        else:
            raise ValueError("use check or render USER_DATA SNAPSHOT_PATH NEW_OVERLAY")
        return 0
    except (OSError, ValueError, ssl.SSLError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 64


if __name__ == "__main__":
    raise SystemExit(main())
