#!/usr/bin/env python3
"""Disposable guest readiness and hello-world example; not a production server."""
import argparse
from http.server import BaseHTTPRequestHandler, HTTPServer
import json


def create_server(address, guest_os, architecture):
    readiness = json.dumps({
        "status": "ready",
        "guest_os": guest_os,
        "architecture": architecture,
    }).encode("utf-8")

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/":
                content_type = "application/json; charset=utf-8"
                body = readiness
            elif self.path == "/hello":
                content_type = "text/plain; charset=utf-8"
                body = b"Hello from AnyVM on balena!\n"
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

    return HTTPServer(address, Handler)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--guest-os", required=True, help="exact readiness name from the adapter catalog")
    parser.add_argument("--architecture", required=True, choices=("amd64", "arm64", "riscv64", "powerpc64", "ppc64le"))
    parser.add_argument("--bind", default="127.0.0.1", help="guest listen address (default: loopback)")
    parser.add_argument("--port", type=int, default=8080)
    args = parser.parse_args()
    if not args.guest_os.strip():
        parser.error("--guest-os must not be empty")
    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")
    with create_server((args.bind, args.port), args.guest_os, args.architecture) as server:
        print("Example HTTP server listening on {}:{}".format(args.bind, args.port), flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
