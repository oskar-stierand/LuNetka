#!/usr/bin/env python3
"""Build the Synology package: deploy/synology/package/ -> lunetka-<version>.spk.

    python3 deploy/synology/build.py [--version 0.9.22] [--out dist]

An .spk is a plain tar of INFO, package.tgz (the `target/` folder), scripts/,
conf/ and the two icons. This does what Synology's pkgscripts-ng does
(pkg_make_package + pkg_make_spk) without its toolkit, and the same on macOS
and Linux: owner root, fixed modes, no extended attributes.

The version defaults to the one in frontend/package.json. It is put into INFO
(`version="X.Y.Z-BUILD"`, BUILD = X*1000000 + Y*1000 + Z, so it grows with
every release) and into the image tag of target/app/compose.yaml.
"""
from __future__ import annotations

import argparse
import io
import json
import re
import tarfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
SRC = HERE / "package"
RELEASE = re.compile(r"^(\d{1,3})\.(\d{1,3})\.(\d{1,3})$")
SCRIPTS = ("preinst", "postinst", "preuninst", "postuninst", "preupgrade", "postupgrade",
           "start-stop-status")
TEMPLATED = {"target/app/compose.yaml"}


def build_number(version: str) -> int:
    m = RELEASE.match(version)
    if not m:
        raise SystemExit(f"not a released version: {version!r} (expected X.Y.Z)")
    major, minor, patch = (int(g) for g in m.groups())
    return major * 1_000_000 + minor * 1000 + patch


def fill(text: str, version: str) -> str:
    return text.replace("@VERSION@", version).replace("@BUILD@", str(build_number(version)))


def add(tar: tarfile.TarFile, name: str, data: bytes, mode: int) -> None:
    info = tarfile.TarInfo(name)
    info.size, info.mode, info.mtime = len(data), mode, 0
    info.uid = info.gid = 0
    info.uname = info.gname = "root"
    tar.addfile(info, io.BytesIO(data))


def add_dir(tar: tarfile.TarFile, name: str) -> None:
    info = tarfile.TarInfo(name)
    info.type, info.mode, info.mtime = tarfile.DIRTYPE, 0o755, 0
    info.uid = info.gid = 0
    info.uname = info.gname = "root"
    tar.addfile(info)


def files(folder: Path) -> list[Path]:
    return sorted(p for p in folder.rglob("*") if p.is_file() and not p.name.startswith("."))


def inner_tarball(version: str) -> tuple[bytes, int]:
    """package.tgz: the content of target/. Also its unpacked size in kB (INFO's extractsize)."""
    target = SRC / "target"
    buf, size, dirs = io.BytesIO(), 0, set()
    with tarfile.open(fileobj=buf, mode="w:gz", format=tarfile.GNU_FORMAT) as tar:
        for path in files(target):
            rel = path.relative_to(target)
            for parent in reversed(rel.parents[:-1]):
                if parent not in dirs:
                    dirs.add(parent)
                    add_dir(tar, parent.as_posix())
            data = path.read_bytes()
            if f"target/{rel.as_posix()}" in TEMPLATED:
                data = fill(data.decode(), version).encode()
            size += len(data)
            add(tar, rel.as_posix(), data, 0o644)
    return buf.getvalue(), max(1, -(-size // 1024))


def build(version: str, out: Path) -> Path:
    package, extractsize = inner_tarball(version)
    info = fill((SRC / "INFO.in").read_text(), version) + f'extractsize="{extractsize}"\n'
    out.mkdir(parents=True, exist_ok=True)
    spk = out / f"lunetka-{version}.spk"
    with tarfile.open(spk, mode="w", format=tarfile.GNU_FORMAT) as tar:
        add(tar, "INFO", info.encode(), 0o644)
        add(tar, "package.tgz", package, 0o644)
        for icon in ("PACKAGE_ICON.PNG", "PACKAGE_ICON_256.PNG"):
            add(tar, icon, (SRC / icon).read_bytes(), 0o644)
        add_dir(tar, "conf")
        for name in ("privilege", "resource"):
            add(tar, f"conf/{name}", (SRC / "conf" / name).read_bytes(), 0o644)
        add_dir(tar, "scripts")
        for name in SCRIPTS:
            add(tar, f"scripts/{name}", (SRC / "scripts" / name).read_bytes(), 0o755)
    return spk


def default_version() -> str:
    return json.loads((ROOT / "frontend" / "package.json").read_text())["version"]


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--version", default=None, help="X.Y.Z; default: frontend/package.json")
    ap.add_argument("--out", default=str(HERE / "dist"), help="output folder")
    args = ap.parse_args()
    print(build(args.version or default_version(), Path(args.out)))
