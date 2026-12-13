#!/usr/bin/env python3
"""Disposable Debian guest fixture; never install this in a production image."""
import argparse
import fcntl
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import signal
import subprocess
import termios
import threading
import time

from server import create_server


STATE = Path("/var/lib/anyvm-acceptance/state.json")
VT_ACTIVATE = 0x5606
VT_WAITACTIVE = 0x5607


def draw_test_pattern(console):
    rows, columns = termios.tcgetwinsize(console)
    if rows < 8 or columns < 8:
        raise RuntimeError(f"guest has no usable video console: {columns}x{rows}")
    left = " " * (columns // 2)
    right = " " * (columns - len(left) - 1)
    pattern = ["\x1b[0m\x1b[2J\x1b[?25l"]
    for row in range(1, rows + 1):
        first, second = (41, 42) if row <= rows // 2 else (44, 46)
        pattern.append(f"\x1b[{row};1H\x1b[{first}m{left}\x1b[{second}m{right}")
    console.write("".join(pattern) + "\x1b[0m")
    console.flush()


def show_test_pattern(stopped):
    # Use a VT without a login prompt so getty cannot overwrite the test pattern.
    with open("/dev/tty8", "w", encoding="ascii") as console:
        fcntl.ioctl(console, VT_ACTIVATE, 8)
        fcntl.ioctl(console, VT_WAITACTIVE, 8)
        while not stopped.is_set():
            # The kernel can switch framebuffer modes after VT activation.
            draw_test_pattern(console)
            stopped.wait(1)


def power_button_watched(input_root=Path("/sys/class/input"), proc_root=Path("/proc")):
    buttons = set()
    for event in input_root.glob("event*"):
        try:
            if (event / "device/name").read_text().strip() == "Power Button":
                buttons.add(f"/dev/input/{event.name}")
        except FileNotFoundError:
            continue
    if not buttons:
        return False
    result = subprocess.run(
        ["/usr/bin/systemctl", "show", "systemd-logind.service",
         "--property=MainPID", "--value"],
        capture_output=True, text=True, check=True, timeout=30,
    )
    pid = int(result.stdout.strip())
    if pid <= 0:
        return False
    def watching():
        watched = set()
        try:
            for descriptor in (proc_root / str(pid) / "fd").iterdir():
                try:
                    watched.add(os.readlink(descriptor))
                except FileNotFoundError:
                    continue
        except FileNotFoundError:
            return False
        return buttons.issubset(watched)

    if not watching():
        return False
    # A logind D-Bus reply waits for any in-progress input setup to finish.
    subprocess.run(
        ["/usr/bin/loginctl", "show-seat", "seat0"],
        capture_output=True, text=True, check=True, timeout=30,
    )
    return watching()


def wait_for_power_button(timeout=300):
    deadline = time.monotonic() + timeout
    while not power_button_watched():
        if time.monotonic() >= deadline:
            raise TimeoutError("systemd-logind did not start watching the guest power button")
        time.sleep(1)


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
    parser.add_argument("--graphics", action="store_true")
    args = parser.parse_args()
    # logind can start before it opens the ACPI power-button input.
    wait_for_power_button()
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
    if args.graphics:
        threading.Thread(target=show_test_pattern, args=(stopped,), daemon=True).start()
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
