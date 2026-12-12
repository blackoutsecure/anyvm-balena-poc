#!/usr/bin/env python3
import argparse
import hashlib
import os
import re
import stat
import zipfile
from pathlib import Path


def extract_candidate(archive: Path, destination: Path, expected_sha256: str) -> None:
    if not re.fullmatch(r"[0-9a-f]{64}", expected_sha256):
        raise ValueError("expected SHA-256 must be 64 lowercase hexadecimal characters")

    with zipfile.ZipFile(archive) as source:
        members = source.infolist()
        if len(members) != 1 or members[0].filename != "balena.img":
            raise ValueError("candidate artifact must contain exactly one file named balena.img")
        member = members[0]
        mode = member.external_attr >> 16
        if (
            member.is_dir()
            or stat.S_IFMT(mode) not in (0, stat.S_IFREG)
            or not 0 < member.file_size <= 32 * 1024**3
        ):
            raise ValueError("candidate image must be a nonempty regular file no larger than 32 GiB")
        digest = hashlib.sha256()
        created = False
        verified = False
        try:
            with source.open(member) as image, destination.open("xb") as target:
                created = True
                while True:
                    chunk = image.read(1024 * 1024)
                    if not chunk:
                        break
                    digest.update(chunk)
                    target.write(chunk)
            if digest.hexdigest() != expected_sha256:
                raise ValueError("candidate image SHA-256 does not match the expected value")
            verified = True
        finally:
            if created and not verified:
                os.unlink(destination)


def main() -> None:
    parser = argparse.ArgumentParser(description="Extract and verify a single candidate disk image")
    parser.add_argument("archive", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("sha256")
    args = parser.parse_args()
    extract_candidate(args.archive, args.destination, args.sha256)


if __name__ == "__main__":
    main()
