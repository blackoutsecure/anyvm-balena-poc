#!/usr/bin/env python3
import argparse
import json
import os
import pathlib
import socket
import sys
import time
from typing import Any


def receive_reply(stream: Any, timeout: float, reply_id: int) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        line = stream.readline()
        if not line:
            raise RuntimeError("QMP connection closed before a reply")
        message = json.loads(line)
        if message.get("id") == reply_id:
            return message
    raise TimeoutError("QMP reply timed out")


def main() -> int:
    parser = argparse.ArgumentParser(description="Send one QMP command")
    parser.add_argument("--socket", required=True, type=pathlib.Path)
    parser.add_argument("--timeout", default=10.0, type=float)
    parser.add_argument("command", choices=("system_powerdown", "quit", "query-status"))
    args = parser.parse_args()

    try:
        # Connect relative to the parent for long worktree paths on macOS/Linux.
        os.chdir(args.socket.parent)
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(args.timeout)
            sock.connect(args.socket.name)
            stream = sock.makefile("rwb", buffering=0)
            greeting = json.loads(stream.readline())
            if "QMP" not in greeting:
                raise RuntimeError("server did not return a QMP greeting")

            request_id = 1
            stream.write(
                json.dumps(
                    {"execute": "qmp_capabilities", "id": request_id},
                    separators=(",", ":"),
                ).encode()
                + b"\r\n"
            )
            reply = receive_reply(stream, args.timeout, request_id)
            if "error" in reply:
                raise RuntimeError(f"QMP capabilities failed: {reply['error']}")

            request_id += 1
            stream.write(
                json.dumps(
                    {"execute": args.command, "id": request_id},
                    separators=(",", ":"),
                ).encode()
                + b"\r\n"
            )
            reply = receive_reply(stream, args.timeout, request_id)
            if "error" in reply:
                raise RuntimeError(f"QMP command failed: {reply['error']}")
            print(json.dumps(reply, sort_keys=True))
    except (OSError, RuntimeError, TimeoutError, ValueError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
