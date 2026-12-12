#!/usr/bin/env python3
"""Opt-in mTLS read-only metadata and single character-stream service."""
import base64
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import select
import ssl
import stat
import sys

lib = Path(__file__).resolve().parent / "lib"
if not (lib / "balena.py").is_file():
    lib = lib.parents[3] / "scripts/lib"
sys.path.insert(0, str(lib))
from balena import context


def integer(environment, name, default, low, high):
    value = environment.get(name, str(default))
    if not value.isascii() or not value.isdecimal() or not low <= int(value) <= high:
        raise ValueError(f"{name} must be in {low}..{high}")
    return int(value)


def configuration(environment):
    if environment.get("POC_HW_ENABLE", "0") != "1":
        raise ValueError("hardware sidecar disabled; enable only with reviewed mTLS credentials")
    metadata = environment.get("POC_HW_METADATA", "0")
    if metadata not in ("0", "1"):
        raise ValueError("POC_HW_METADATA must be 0 or 1")
    device = environment.get("POC_HW_DEVICE", "")
    if device and (not device.startswith("/dev/") or ".." in Path(device).parts):
        raise ValueError("POC_HW_DEVICE must name an exact /dev/ character stream")
    return {
        "port": integer(environment, "POC_HW_PORT", 8443, 1024, 65535),
        "timeout": integer(environment, "POC_HW_TIMEOUT", 3, 1, 10),
        "max_bytes": integer(environment, "POC_HW_MAX_BYTES", 1024, 1, 4096),
        "metadata": context(environment) if metadata == "1" else None,
        "device": device,
        "ca": environment.get("POC_HW_CA_FILE", "/run/hardware-tls/ca.pem"),
        "cert": environment.get("POC_HW_CERT_FILE", "/run/hardware-tls/server.crt"),
        "key": environment.get("POC_HW_KEY_FILE", "/run/hardware-tls/server.key"),
    }


def tls_context(cfg):
    key = Path(cfg["key"])
    if key.stat().st_mode & 0o077:
        raise ValueError("sidecar private key must not be group/world accessible")
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.minimum_version = ssl.TLSVersion.TLSv1_2
    tls.verify_mode = ssl.CERT_REQUIRED
    tls.load_verify_locations(cafile=cfg["ca"])
    tls.load_cert_chain(cfg["cert"], cfg["key"])
    return tls


def read_device(cfg):
    descriptor = os.open(cfg["device"], os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    try:
        if not stat.S_ISCHR(os.fstat(descriptor).st_mode):
            raise ValueError("configured stream is not a character device")
        ready, _, _ = select.select([descriptor], [], [], cfg["timeout"])
        if not ready:
            raise TimeoutError("hardware read timed out")
        data = os.read(descriptor, cfg["max_bytes"])
        if not data:
            raise OSError("hardware stream reached EOF")
        return base64.b64encode(data).decode("ascii")
    finally:
        os.close(descriptor)


class Server(HTTPServer):
    request_queue_size = 8
    allow_reuse_address = True

    def __init__(self, address, cfg):
        self.cfg = cfg
        self.tls = tls_context(cfg)
        super().__init__(address, Handler)

    def get_request(self):
        connection, address = super().get_request()
        connection.settimeout(self.cfg["timeout"])
        try:
            return self.tls.wrap_socket(connection, server_side=True), address
        except (OSError, ssl.SSLError):
            connection.close()
            raise


class Handler(BaseHTTPRequestHandler):
    server_version = "HardwareBoundary"
    sys_version = ""

    def log_message(self, _format, *_args):
        pass

    def reply(self, status, value):
        data = json.dumps(value, ensure_ascii=True, sort_keys=True).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(data)
        self.close_connection = True

    def do_GET(self):
        if self.headers.get("Transfer-Encoding") or self.headers.get("Content-Length", "0") != "0":
            self.reply(400, {"error": "request bodies are not accepted"})
            return
        cfg = self.server.cfg
        if self.path == "/v1/metadata" and cfg["metadata"] is not None:
            self.reply(200, {"schema": 1, "metadata": cfg["metadata"]})
        elif self.path == "/v1/stream" and cfg["device"]:
            try:
                data = read_device(cfg)
            except (OSError, ValueError) as error:
                print(f"ERROR: hardware read failed ({type(error).__name__})",
                      file=sys.stderr, flush=True)
                self.reply(503, {"error": "hardware stream unavailable"})
                return
            self.reply(200, {"schema": 1, "encoding": "base64", "data": data})
        else:
            self.reply(404, {"error": "endpoint not enabled"})


def main():
    try:
        cfg = configuration(os.environ)
        with Server(("0.0.0.0", cfg["port"]), cfg) as server:
            print("Hardware boundary: mTLS required; read-only endpoints only", flush=True)
            server.serve_forever()
    except (OSError, ValueError, ssl.SSLError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 78
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
