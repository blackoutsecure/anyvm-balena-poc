"""Acquire stock guest disks from the builders pinned by the shipped AnyVM."""
import ast
from functools import partial
import hashlib
import json
from pathlib import Path
import re
import resource
import shutil
import subprocess
import tempfile
import time
import urllib.parse
import urllib.request

from anyvm_catalog import EMULATED_RELEASES


MAX_IMAGE_BYTES = 64 * 1024**3
RELEASE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")


class HTTPSRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        if urllib.parse.urlsplit(new_url).scheme != "https":
            raise ValueError("guest download refused a non-HTTPS redirect")
        return super().redirect_request(request, response, code, message, headers, new_url)


def open_url(url):
    request = urllib.request.Request(url, headers={"User-Agent": "balena-anyvm"})
    return urllib.request.build_opener(HTTPSRedirect()).open(request, timeout=30)


def read_json(url, *, sha256=None):
    with open_url(url) as response:
        content = response.read(8 * 1024**2 + 1)
    if len(content) > 8 * 1024**2:
        raise ValueError("builder metadata exceeds 8 MiB")
    if sha256 is not None and hashlib.sha256(content).hexdigest() != sha256:
        raise ValueError("builder index checksum mismatch")
    return json.loads(content)


def builder_version(upstream, guest):
    # Read a literal from checksum-pinned source without importing or executing it.
    for node in ast.parse(upstream.read_text()).body:
        if isinstance(node, ast.Assign) and any(
                isinstance(target, ast.Name) and target.id == "DEFAULT_BUILDER_VERSIONS"
                for target in node.targets):
            version = ast.literal_eval(node.value).get(guest)
            if isinstance(version, str) and re.fullmatch(r"[0-9]+(?:\.[0-9]+){2}", version):
                return version
    raise ValueError(f"{guest} has no builder pin in the shipped AnyVM")


def checked_asset(asset, prefix):
    name = asset.get("name", "")
    digest = asset.get("digest", "")
    size = asset.get("size")
    if (not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,159}", name)
            or asset.get("browser_download_url") != prefix + name
            or not isinstance(digest, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest)
            or type(size) is not int or not 1 <= size <= MAX_IMAGE_BYTES):
        raise ValueError(f"builder asset has no valid URL, size or published SHA-256: {name}")
    return {"name": name, "url": prefix + name, "size": size, "sha256": digest[7:]}


def version_key(value):
    return [(1, int(part)) if part.isdigit() else (0, part.lower())
            for part in re.split(r"([0-9]+)", value)]


def select_image(cfg, upstream):
    guest, arch = cfg["os"], cfg["arch"]
    builder = builder_version(upstream, guest)
    repository = f"anyvm-org/{guest}-builder"
    prefix = f"https://github.com/{repository}/releases/download/v{builder}/"
    release = read_json(f"https://api.github.com/repos/{repository}/releases/tags/v{builder}")
    if not isinstance(release, dict) or release.get("tag_name") != f"v{builder}":
        raise ValueError("builder release does not match the pinned tag")
    assets = release.get("assets")
    if not isinstance(assets, list) or not all(isinstance(asset, dict) for asset in assets):
        raise ValueError("invalid builder asset list")
    if not all(isinstance(asset.get("name"), str) for asset in assets):
        raise ValueError("builder assets must have string names")
    by_name = {asset["name"]: asset for asset in assets}
    if len(by_name) != len(assets):
        raise ValueError("builder release has duplicate asset names")
    if "releases.json" not in by_name:
        raise ValueError("the pinned builder has no image index; use a custom image")
    index_asset = checked_asset(by_name["releases.json"], prefix)
    index = read_json(index_asset["url"], sha256=index_asset["sha256"])
    if not isinstance(index, dict) or index.get("os") != guest or not isinstance(index.get("releases"), list):
        raise ValueError("invalid builder image index")
    candidates = []
    for entry in index["releases"]:
        if not isinstance(entry, dict):
            raise ValueError("invalid builder image entry")
        version, tag = entry.get("release", ""), entry.get("tag", "")
        if (entry.get("build") is not True or entry.get("arch") != arch
                or not isinstance(version, str) or not RELEASE.fullmatch(version)
                or not isinstance(tag, str) or not RELEASE.fullmatch(tag)):
            continue
        if cfg["release"]:
            if version != cfg["release"]:
                continue
        floor = EMULATED_RELEASES.get((guest, arch))
        if floor and version != floor and not version.startswith(floor + "."):
            continue
        expected_tag = version + (f"-{arch}" if arch != "x86_64" else "")
        if tag != expected_tag:
            continue
        for extension in (".zst", ".xz"):
            name = f"{guest}-{tag}.qcow2{extension}"
            if name in by_name:
                candidates.append((entry.get("desktop") is False, version_key(version), version, name))
                break
    if not candidates:
        raise ValueError(f"no stock image for {guest}/{arch}/{cfg['release'] or 'default'} "
                         f"in pinned builder v{builder}; choose another release or a custom image")
    _, _, version, name = max(candidates)
    parts = [by_name[name]]
    for number in range(1, 10):
        part = by_name.get(f"{name}.{number}")
        if part is None:
            if any(f"{name}.{later}" in by_name for later in range(number + 1, 10)):
                raise ValueError("builder image has a missing archive part")
            break
        parts.append(part)
    else:
        raise ValueError("builder image exceeds the supported archive part count")
    checked = [checked_asset(asset, prefix) for asset in parts]
    if sum(asset["size"] for asset in checked) > MAX_IMAGE_BYTES:
        raise ValueError("compressed stock image exceeds 64 GiB")
    return {"os": guest, "arch": arch, "release": version, "builder": builder, "assets": checked}


def download_archive(assets, target, stop):
    deadline = time.monotonic() + 1800
    with target.open("xb") as stream:
        for asset in assets:
            checksum = hashlib.sha256()
            total = 0
            with open_url(asset["url"]) as response:
                while True:
                    if stop.is_set():
                        raise InterruptedError("stopped during stock-image acquisition")
                    if time.monotonic() > deadline:
                        raise TimeoutError("stock-image acquisition exceeded 1800 seconds")
                    chunk = response.read(min(1024**2, asset["size"] - total + 1))
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > asset["size"]:
                        raise ValueError("stock-image archive exceeded its published size")
                    checksum.update(chunk)
                    stream.write(chunk)
            if total != asset["size"] or checksum.hexdigest() != asset["sha256"]:
                raise ValueError(f"stock-image size or checksum mismatch: {asset['name']}")


def limit_output(size):
    resource.setrlimit(resource.RLIMIT_FSIZE, (size, size))


def acquire(cfg, cache, upstream, stop):
    if cache.is_symlink() or (cache.exists() and not cache.is_dir()):
        raise ValueError("stock-image cache must be a private directory")
    if not cache.exists():
        if (cache.parent / "profile.json").exists() or (cache.parent / "disk.qcow2").exists():
            raise ValueError("existing guest state was preserved; use a separate volume for a stock image")
        selected = select_image(cfg, upstream)
        print(f"Downloading AnyVM {selected['os']} {selected['release']} "
              f"({selected['arch']}, builder v{selected['builder']})", flush=True)
        with tempfile.TemporaryDirectory(dir=cache.parent, prefix=".stock-") as directory:
            directory = Path(directory)
            archive, base = directory / "archive", directory / "base.qcow2"
            download_archive(selected["assets"], archive, stop)
            limit = min(MAX_IMAGE_BYTES, shutil.disk_usage(directory).free - 128 * 1024**2)
            if limit <= 0:
                raise ValueError("insufficient free space to extract the stock image")
            name = selected["assets"][0]["name"]
            command = (["zstd", "--decompress", "--stdout", "--memory=256MB"] if name.endswith(".zst")
                       else ["xz", "--decompress", "--stdout", "--memlimit-decompress=256MiB"])
            with base.open("xb") as stream:
                try:
                    subprocess.run(command + [str(archive)], stdout=stream, stderr=subprocess.PIPE,
                                   text=True, timeout=600, check=True, preexec_fn=partial(limit_output, limit))
                except subprocess.CalledProcessError as error:
                    raise RuntimeError("stock-image decompression failed: " + error.stderr.strip()) from error
            if stop.is_set():
                raise InterruptedError("stopped during stock-image extraction")
            checksum = hashlib.sha512()
            with base.open("rb") as stream:
                for chunk in iter(lambda: stream.read(1024**2), b""):
                    checksum.update(chunk)
            selected.update(size=base.stat().st_size, sha512=checksum.hexdigest())
            archive.unlink()
            (directory / "image.json").write_text(json.dumps(selected, sort_keys=True) + "\n")
            directory.rename(cache)
    selected = json.loads((cache / "image.json").read_text())
    if (not isinstance(selected, dict) or selected.get("os") != cfg["os"] or selected.get("arch") != cfg["arch"]
            or not isinstance(selected.get("release"), str) or not RELEASE.fullmatch(selected["release"])
            or (cfg["release"] and cfg["release"] != selected["release"])):
        raise ValueError("stock-image selection changed; preserve this volume and use a separate volume")
    if (not isinstance(selected.get("sha512"), str) or not re.fullmatch(r"[0-9a-f]{128}", selected["sha512"])
            or type(selected.get("size")) is not int or not 1 <= selected["size"] <= MAX_IMAGE_BYTES
            or not (cache / "base.qcow2").is_file() or (cache / "base.qcow2").is_symlink()):
        raise ValueError("stock-image cache metadata or base is invalid; state was preserved")
    return dict(cfg, release=selected["release"], sha512=selected["sha512"], size=selected["size"])
