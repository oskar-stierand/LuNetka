"""The Synology package (deploy/synology): what build.py puts into the .spk."""
from __future__ import annotations

import importlib.util
import io
import json
import tarfile
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("synology_build", ROOT / "deploy" / "synology" / "build.py")
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)


@pytest.fixture(scope="module")
def spk(tmp_path_factory):
    path = build.build("1.2.3", tmp_path_factory.mktemp("spk"))
    with tarfile.open(path) as tar:
        return {m.name: (m, tar.extractfile(m).read() if m.isfile() else b"") for m in tar.getmembers()}


def info(spk) -> dict:
    lines = spk["INFO"][1].decode().splitlines()
    return {k: v.strip('"') for k, v in (line.split("=", 1) for line in lines)}


def test_layout_is_what_dsm_expects(spk):
    assert set(spk) >= {"INFO", "package.tgz", "PACKAGE_ICON.PNG", "PACKAGE_ICON_256.PNG",
                        "conf/privilege", "conf/resource", "scripts/start-stop-status"}
    for name in build.SCRIPTS:
        member = spk[f"scripts/{name}"][0]
        assert member.mode == 0o755 and spk[f"scripts/{name}"][1].startswith(b"#!/bin/sh\n")
    assert all(m.uid == 0 and m.gid == 0 for m, _ in spk.values())
    assert not any(n.startswith(".") or "/." in n for n in spk)       # no macOS leftovers


def test_info_carries_the_version_and_the_container_manager_dependency(spk):
    i = info(spk)
    assert i["package"] == "lunetka" and i["displayname"] == "LuNetka"
    assert i["version"] == "1.2.3-1002003"
    assert i["arch"] == "noarch" and i["thirdparty"] == "yes"
    assert i["install_dep_packages"].startswith("ContainerManager>=")     # the docker-project worker
    assert i["adminport"] == "8467" and int(i["extractsize"]) > 0
    assert "@" not in spk["INFO"][1].decode().replace("ContainerManager>=", "")
    assert build.build_number("0.9.22") < build.build_number("0.10.0") < build.build_number("1.0.0")
    with pytest.raises(SystemExit):
        build.build_number("1.2")


def test_project_runs_the_released_image_on_the_host_network(spk):
    resource = json.loads(spk["conf/resource"][1])
    project, = resource["docker-project"]["projects"]
    assert json.loads(spk["conf/privilege"][1])["defaults"]["run-as"] == "package"
    with tarfile.open(fileobj=io.BytesIO(spk["package.tgz"][1])) as inner:
        names = inner.getnames()
        compose = yaml.safe_load(inner.extractfile(f"{project['path']}/compose.yaml").read())
        ui = json.loads(inner.extractfile("ui/config").read())
    service = compose["services"]["lunetka"]
    assert service["image"] == "ghcr.io/oskar-stierand/lunetka:1.2.3"      # pinned to the package's version
    assert service["network_mode"] == "host" and "ports" not in service
    assert service["environment"]["LUNETKA_PORT"] == "8467"
    assert service["volumes"] == ["/var/packages/lunetka/var/data:/data"]
    assert "privileged" not in service and "cap_add" not in service
    # the DSM menu entry is the one INFO names, and its icons are in the package
    app, = ui[".url"]
    assert app == info(spk)["dsmappname"] and ui[".url"][app]["port"] == "8467"
    for size in (16, 24, 32, 48, 64, 72, 256):
        assert "ui/" + ui[".url"][app]["icon"].format(size) in names
