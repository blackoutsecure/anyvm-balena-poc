#!/usr/bin/env bash
set -eu

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

python3 - "$ROOT" <<'PY'
import http.server
import json
import os
import pathlib
import subprocess
import sys
import threading

body = b""

class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass

server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
thread = threading.Thread(target=server.serve_forever, daemon=True)
thread.start()
environment = {
    **os.environ,
    "POC_VM_HEALTH_PORT": str(server.server_port),
    "http_proxy": "http://127.0.0.1:1",
    "ALL_PROXY": "http://127.0.0.1:1",
    "NO_PROXY": "",
    "no_proxy": "",
}
ready = {"status": "ready", "guest_os": "FreeBSD", "architecture": "amd64",
         "network_egress": "fail"}
try:
    for value, valid in (
        (ready, True),
        ({**ready, "status": "starting"}, False),
        ({**ready, "guest_os": "Linux"}, False),
        ({**ready, "architecture": "arm64"}, False),
        ([], False),
        ("invalid JSON", False),
    ):
        body = (value if isinstance(value, str) else json.dumps(value)).encode()
        result = subprocess.run(
            [str(pathlib.Path(sys.argv[1]) / "scripts/health-check.sh")],
            env=environment, capture_output=True, text=True,
        )
        if (result.returncode == 0) != valid:
            raise SystemExit(f"unexpected health result: {value}: {result}")
        if valid and json.loads(result.stdout) != value:
            raise SystemExit("health response shape was not preserved")
        if not valid and not result.stderr.strip():
            raise SystemExit("health failure must include a diagnostic")
finally:
    server.shutdown()
    server.server_close()
    thread.join()
print('{"test":"health-smoke","status":"pass","proxy":"bypassed","optional_egress":"not-liveness"}')
PY
