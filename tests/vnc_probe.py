#!/usr/bin/env python3
"""Check QEMU's private RFB display, optionally verifying a guest-drawn pattern."""
from pathlib import Path
import socket
import stat
import struct
import time


def check_frame(path, *, guest_pattern=False):
    info = path.lstat()
    if not stat.S_ISSOCK(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o700:
        raise AssertionError(f"{path} is not an owner-only Unix socket")
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(15)
        client.connect(str(path))
        with client.makefile("rb") as stream:
            def receive(size):
                result = stream.read(size)
                if len(result) != size:
                    raise AssertionError("VNC server closed before sending a complete frame")
                return result

            version = b"RFB 003.008\n"
            if receive(len(version)) != version:
                raise AssertionError("expected RFB 3.8")
            client.sendall(version)
            if 1 not in receive(receive(1)[0]):
                raise AssertionError("the private console did not offer RFB security type None")
            client.sendall(b"\x01")
            if receive(4) != b"\0" * 4:
                raise AssertionError("RFB security handshake failed")
            client.sendall(b"\x01")
            width, height, name_length = struct.unpack(">HH16xI", receive(24))
            if not (1 <= width <= 4096 and 1 <= height <= 4096 and name_length <= 4096):
                raise AssertionError(f"unexpected RFB desktop: {width}x{height}, name length {name_length}")
            receive(name_length)

            # Request 32-bit little-endian true color (B, G, R, padding) and raw rectangles.
            client.sendall(struct.pack(">B3xBBBBHHHBBB3x", 0, 32, 24, 0, 1, 255, 255, 255, 16, 8, 0))
            client.sendall(struct.pack(">BBHi", 2, 0, 1, 0))
            client.sendall(struct.pack(">BBHHHH", 3, 0, 0, 0, width, height))
            message, rectangles = struct.unpack(">BxH", receive(4))
            if message != 0 or not rectangles:
                raise AssertionError("VNC server did not send a framebuffer update")

            points = [(width * x // 4, height * y // 4) for y in (1, 3) for x in (1, 3)]
            colors = {}
            for _ in range(rectangles):
                x, y, w, h, encoding = struct.unpack(">HHHHi", receive(12))
                if encoding != 0 or not (0 < w <= width - x and 0 < h <= height - y):
                    raise AssertionError(f"unexpected RFB rectangle: {x},{y} {w}x{h}, encoding {encoding}")
                pixels = receive(w * h * 4)
                for px, py in points:
                    if x <= px < x + w and y <= py < y + h:
                        offset = ((py - y) * w + px - x) * 4
                        colors[px, py] = tuple(reversed(pixels[offset:offset + 3]))
            if any(point not in colors for point in points):
                raise AssertionError("the framebuffer update did not cover all sample points")
            if guest_pattern:
                # Check the active channels, not an exact VGA/EFI palette.
                actual = [colors[point] for point in points]
                expected = [(1, 0, 0), (0, 1, 0), (0, 0, 1), (0, 1, 1)]
                if any(not (channel >= 64 if active else channel < 48)
                       for rgb, mask in zip(actual, expected) for channel, active in zip(rgb, mask)):
                    raise AssertionError(
                        f"expected guest-drawn red, green, blue and cyan in {width}x{height}; got {actual}")


def main():
    deadline = time.monotonic() + 30
    while True:
        try:
            check_frame(Path("/data/vnc.sock"), guest_pattern=True)
            break
        except AssertionError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.25)
    print("PASS: Debian drew four color quadrants over the private VNC socket")


if __name__ == "__main__":
    main()
