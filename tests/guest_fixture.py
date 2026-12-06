#!/usr/bin/env python3
"""Disposable Debian guest fixture; never install this in a production image."""
import argparse
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import signal
import threading

from server import create_server


STATE = Path("/var/lib/anyvm-acceptance/state.json")


def save(state):
    STATE.parent.mkdir(parents=True, exist_ok=True)
    temporary = STATE.with_suffix(".tmp")
    with temporary.open("w") as stream:
        json.dump(state, stream)
        stream.flush()
        os.fsync(stream.fileno())
    temporary.replace(STATE)
    directory = os.open(STATE.parent, os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--architecture", choices=("amd64", "arm64"), required=True)
    args = parser.parse_args()
    previous = json.loads(STATE.read_text()) if STATE.exists() else {}
    state = {
        "boot": previous.get("boot", 0) + 1,
        "previous_clean": previous.get("clean"),
        "clean": False,
    }
    save(state)

    class StateHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != "/state":
                self.send_error(404)
                return
            body = json.dumps(state).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    stopped = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stopped.set())
    signal.signal(signal.SIGINT, lambda *_: stopped.set())
    with create_server(("0.0.0.0", 8080), "Debian", args.architecture) as hello:
        with HTTPServer(("0.0.0.0", 8081), StateHandler) as status:
            servers = (hello, status)
            threads = [threading.Thread(target=server.serve_forever, daemon=True)
                       for server in servers]
            for thread in threads:
                thread.start()
            print(f"Disposable hello-world fixture started: {state}", flush=True)
            stopped.wait()
            for server in servers:
                server.shutdown()
            for thread in threads:
                thread.join()
            state["clean"] = True
            save(state)
            print("Disposable hello-world fixture stopped cleanly", flush=True)


if __name__ == "__main__":
    main()
