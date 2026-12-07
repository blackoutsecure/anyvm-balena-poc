#!/usr/bin/env python3
"""Test-only local image server and guest acceptance observer."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
import json
import os
from pathlib import Path
import select
import shutil
import ssl
import sys
import threading
import time
import urllib.error
import urllib.request


FIXTURE = Path("/opt/anyvm-acceptance")


def log(message):
    data = (message + "\n").encode("utf-8")
    fd = sys.stdout.fileno()
    while data:
        try:
            written = os.write(fd, data)
        except BlockingIOError:
            select.select([], [fd], [])
            continue
        if not written:
            raise OSError("sample log write returned no bytes")
        data = data[written:]


class ImageHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/guest.qcow2":
            self.send_error(404)
            return
        image = FIXTURE / "guest.qcow2"
        self.send_response(200)
        self.send_header("Content-Length", str(image.stat().st_size))
        self.end_headers()
        with image.open("rb") as stream:
            shutil.copyfileobj(stream, self.wfile, length=1024 * 1024)

    def log_message(self, *_):
        pass


def observe():
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    last = None
    last_published = 0.0
    last_error = None
    expected_arch = os.environ["SAMPLE_ARCHITECTURE"]
    while True:
        try:
            with opener.open("http://127.0.0.1:18081/", timeout=3) as response:
                readiness = json.load(response)
            with opener.open("http://127.0.0.1:18081/hello", timeout=3) as response:
                hello = response.read(128)
            with opener.open("http://127.0.0.1:18082/state", timeout=3) as response:
                state = json.load(response)
            if readiness != {"status": "ready", "guest_os": "Debian",
                             "architecture": expected_arch}:
                raise ValueError("unexpected readiness identity")
            if hello != b"Hello from AnyVM on balena!\n":
                raise ValueError("unexpected hello-world response")
            if not isinstance(state.get("boot"), int) or state["boot"] < 1:
                raise ValueError("invalid guest boot counter")
            marker = {"run": os.environ["SAMPLE_RUN_ID"], "architecture": expected_arch,
                      "boot": state["boot"], "previous_clean": state.get("previous_clean")}
            now = time.monotonic()
            if marker != last or now - last_published >= 30:
                log("SAMPLE_ACCEPTANCE " + json.dumps(marker, sort_keys=True))
                last = marker
                last_published = now
            last_error = None
        except (OSError, ValueError, urllib.error.URLError) as error:
            detail = f"{type(error).__name__}: {error}"
            if detail != last_error:
                log("SAMPLE_PROBE waiting: " + detail)
                last_error = detail
        time.sleep(5)


def main():
    server = ThreadingHTTPServer(("127.0.0.1", 18443), ImageHandler)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(FIXTURE / "localhost.crt", FIXTURE / "localhost.key")
    server.socket = context.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    threading.Thread(target=observe, daemon=True).start()
    spec = importlib.util.spec_from_file_location("runtime", "/opt/balena-anyvm/runtime.py")
    runtime = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runtime)
    return runtime.main()


if __name__ == "__main__":
    raise SystemExit(main())
