"""Packaging invariants: the listen port comes from LUNETKA_PORT, and the built
frontend uses relative URLs so it works behind a reverse proxy under a subpath."""
from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.main import FRONTEND_DIST, create_app
from backend.store import Store

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PORT = "8467"


def _dockerfile() -> str:
    return (ROOT / "Dockerfile").read_text()


def test_dockerfile_port_comes_from_env():
    df = _dockerfile()
    assert f"LUNETKA_PORT={DEFAULT_PORT}" in df
    assert f"EXPOSE {DEFAULT_PORT}" in df
    cmd = [line for line in df.splitlines() if line.startswith("CMD ")]
    assert len(cmd) == 1
    # shell form with exec: variables expand and the server stays PID 1
    assert cmd[0].startswith("CMD exec python -m backend.serve ")
    assert '--port "$LUNETKA_PORT"' in cmd[0] and '--host "$LUNETKA_HOST"' in cmd[0]
    health = df.split("HEALTHCHECK", 1)[1]
    assert "${LUNETKA_PORT}/api/healthz" in health.split("\n\n", 1)[0]
    code = "\n".join(l for l in df.splitlines() if not l.lstrip().startswith("#"))
    assert "8080" not in code


def test_compose_and_vite_use_the_new_default():
    compose = (ROOT / "docker-compose.yml").read_text()
    assert f'"{DEFAULT_PORT}:{DEFAULT_PORT}"' in compose
    vite = (ROOT / "frontend" / "vite.config.js").read_text()
    assert f"127.0.0.1:{DEFAULT_PORT}" in vite
    assert re.search(r"base:\s*'\./'", vite), "assets must be relative for subpath proxies"


def test_api_client_uses_relative_urls():
    api = (ROOT / "frontend" / "src" / "lib" / "api.js").read_text()
    assert "path.replace(/^\\//, '')" in api
    assert "exportUrl: 'api/" in api


@pytest.mark.skipif(not (FRONTEND_DIST / "index.html").is_file(), reason="frontend not built")
def test_built_index_has_no_absolute_urls():
    html = (FRONTEND_DIST / "index.html").read_text()
    assert not re.search(r'(src|href)="/', html), html
    assert './assets/' in html


def test_app_works_with_a_stripped_prefix(tmp_path):
    """A proxy at /lunetka strips the prefix; the backend sees plain /api paths and
    must not emit absolute redirects or prefix-dependent cookies."""
    app = create_app(Store(tmp_path), start_polling=False)
    with TestClient(app) as c:
        headers = {"X-Forwarded-Prefix": "/lunetka", "X-LuNetka": "1"}
        r = c.post("/api/setup/password", json={"password": "proxytest-1"}, headers=headers)
        assert r.status_code == 200
        cookie = r.headers["set-cookie"].lower()
        assert "path=/" in cookie and "samesite=strict" in cookie and "httponly" in cookie
        assert c.get("/api/auth", headers=headers).json()["logged_in"] is True


def test_truenas_custom_app_yaml():
    """The YAML pasted into TrueNAS → Install via YAML: the published image, host
    network, /data on a dataset, and the Tailscale socket where the poller looks."""
    import yaml

    from backend import pollers

    doc = yaml.safe_load((ROOT / "deploy" / "truenas-custom-app.yaml").read_text())
    (svc,) = doc["services"].values()
    assert svc["image"].startswith("ghcr.io/") and svc["image"] == svc["image"].lower()
    assert svc["network_mode"] == "host" and "ports" not in svc
    # TrueNAS never re-pulls `latest` for a Custom App without it (seen on the
    # user's NAS: 0.3.1 kept running after 0.4.0 was published)
    assert svc["pull_policy"] == "always"
    assert svc["environment"]["LUNETKA_PORT"] == DEFAULT_PORT
    targets = {v.split(":")[1] for v in svc["volumes"]}
    assert "/data" in targets
    sock_dir = pollers.TAILSCALE_SOCKETS[0].rsplit("/", 1)[0]
    assert sock_dir in targets


def test_release_workflow_publishes_multiarch_after_tests():
    import yaml

    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "release.yml").read_text())
    assert wf["jobs"]["image"]["needs"] == "test"
    push = next(s for s in wf["jobs"]["image"]["steps"] if s.get("uses", "").startswith("docker/build-push"))
    assert push["with"]["push"] is True
    assert {"linux/amd64", "linux/arm64"} <= set(push["with"]["platforms"].split(","))
    ci = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text())
    assert "workflow_call" in ci[True]  # YAML reads the key `on` as True
    # every push to main is tested: by release.yml (ci.yml itself runs for pull requests)
    assert wf["jobs"]["test"]["uses"] == "./.github/workflows/ci.yml"
    assert wf[True]["push"]["branches"] == ["main"] and "paths" not in wf[True]["push"]
    assert "pull_request" in ci[True] and "push" not in ci[True]


def test_mac_workflow_builds_releases_and_mac_changes():
    import yaml

    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "macos.yml").read_text())
    push = wf[True]["push"]
    assert push["tags"] == ["v*.*.*"] and push["branches"] == ["main"]
    assert {"macos/**", "requirements.txt"} <= set(push["paths"])
    assert "workflow_dispatch" in wf[True] and wf["jobs"]["app"]["needs"] == "test"


# ------------------------------------------------------------------ Home Assistant app
HA_APP = ROOT / "homeassistant" / "lunetka"


def _ha_config() -> dict:
    import yaml
    return yaml.safe_load((HA_APP / "config.yaml").read_text())


def test_home_assistant_app_matches_the_image_and_backend():
    import yaml
    from backend import hassio
    cfg = _ha_config()
    for key in ("name", "version", "slug", "description", "arch"):  # required by the Supervisor
        assert cfg.get(key), key
    assert set(cfg["arch"]) == {"amd64", "aarch64"}
    # the same image as TrueNAS, without a tag (the Supervisor adds `version`)
    ix = yaml.safe_load((ROOT / "deploy/truenas-catalog/lunetka/ix_values.yaml").read_text())
    assert cfg["image"] == ix["images"]["image"]["repository"] and ":" not in cfg["image"].split("/")[-1]
    assert re.fullmatch(r"\d+\.\d+\.\d+", cfg["version"])
    # Ingress reaches the port the image listens on
    assert cfg["ingress"] is True and str(cfg["ingress_port"]) == DEFAULT_PORT
    assert cfg["host_network"] is True and cfg["privileged"] == ["NET_RAW"]
    assert cfg["homeassistant_api"] is True and "webui" not in cfg and "ports" not in cfg
    env = cfg["environment"]
    assert env["LUNETKA_INSTALL"] == "homeassistant"
    assert env["FORWARDED_ALLOW_IPS"] == "", "Ingress login trusts the TCP peer"
    from backend.main import INSTALLS
    assert "homeassistant" in INSTALLS
    # every option has a schema entry and the backend reads it
    assert set(cfg["options"]) == set(cfg["schema"]) == {"lan_access"}
    assert hassio.INGRESS_PEER == "172.30.32.2"


def test_home_assistant_app_files():
    import struct
    import yaml
    cfg = _ha_config()
    for name in ("README.md", "DOCS.md", "CHANGELOG.md"):
        assert (HA_APP / name).is_file(), name
    for name, size in (("icon.png", (128, 128)), ("logo.png", (250, 100))):  # the sizes HA recommends
        head = (HA_APP / name).read_bytes()[:24]
        assert head[:8] == b"\x89PNG\r\n\x1a\n" and struct.unpack(">II", head[16:24]) == size, name
    assert f"## {cfg['version']}" in (HA_APP / "CHANGELOG.md").read_text()
    assert yaml.safe_load((ROOT / "homeassistant" / "repository.yaml").read_text())["name"]
    for lang in ("en", "cs", "ko", "nl", "pt-BR", "zh-Hant"):
        tr = yaml.safe_load((HA_APP / "translations" / f"{lang}.yaml").read_text())
        assert set(tr["configuration"]) == set(cfg["schema"]), lang


def test_home_assistant_add_buttons_match_the_branch():
    """The My Home Assistant buttons name the app as the Supervisor will: the first
    8 characters of the SHA-1 of the lowercased repository URL, then the slug."""
    import hashlib
    from urllib.parse import parse_qs, urlparse
    repo = "https://github.com/oskar-stierand/LuNetka#home-assistant"
    app = hashlib.sha1(repo.lower().encode()).hexdigest()[:8] + "_" + _ha_config()["slug"]
    import html
    for path in ("README.md", "homeassistant/README.md", "tools/website/page.html"):
        text = html.unescape((ROOT / path).read_text())
        links = re.findall(r"https://my\.home-assistant\.io/redirect/supervisor_app/\?[^)\s\"]+", text)
        assert links, path
        for link in links:
            q = parse_qs(urlparse(link).query)
            assert q["app"] == [app] and q["repository_url"] == [repo], (path, link)
    # the website's own address field (website/assets/site.js) builds the same link
    page = html.unescape((ROOT / "tools/website/page.html").read_text())
    assert f'data-app="{app}"' in page and f'data-repo="{repo}"' in page
    assert f'<code id="ha-repo">{repo}</code>' in page
    lint = (ROOT / "homeassistant/.github/workflows/lint.yaml").read_text()
    assert "frenck/action-app-linter@" in lint and "path: ./lunetka" in lint


def test_unraid_template():
    """deploy/unraid: the Community Applications template matches the image."""
    import xml.etree.ElementTree as ET

    root = ET.parse(ROOT / "deploy" / "unraid" / "templates" / "lunetka.xml").getroot()
    assert root.tag == "Container" and root.get("version") == "2"
    text = {child.tag: (child.text or "").strip() for child in root if child.tag != "Config"}
    assert text["Repository"] == "ghcr.io/oskar-stierand/lunetka:latest"
    assert text["Network"] == "host" and text["Privileged"] == "false"
    assert text["WebUI"] == f"http://[IP]:[PORT:{DEFAULT_PORT}]/"
    assert text["Support"] and text["Project"] and text["Overview"]
    # only hosts Community Applications accepts for pictures
    for tag in ("Icon", "Screenshot"):
        for el in root.findall(tag):
            assert el.text.startswith("https://raw.githubusercontent.com/oskar-stierand/LuNetka/main/")
            assert (ROOT / el.text.split("/main/", 1)[1]).is_file(), el.text
    allowed = {"Network:Management", "Tools:Utilities"}
    assert set(text["Category"].split()) <= allowed
    configs = root.findall("Config")
    nine = {"Name", "Target", "Default", "Mode", "Description", "Type", "Display", "Required", "Mask"}
    assert all(set(c.attrib) == nine for c in configs)   # the portal wants all nine on each entry
    by_target = {c.get("Target"): c for c in configs}
    assert by_target["/data"].get("Type") == "Path" and by_target["/data"].get("Required") == "true"
    assert by_target["LUNETKA_PORT"].get("Default") == DEFAULT_PORT
    assert (by_target["PUID"].get("Default"), by_target["PGID"].get("Default")) == ("99", "100")
    # what the template relies on exists in the image
    entry = (ROOT / "deploy" / "docker-entrypoint.sh").read_text()
    assert "${PUID:-568}" in entry and "${PGID:-568}" in entry
    profile = ET.parse(ROOT / "deploy" / "unraid" / "ca_profile.xml").getroot()
    assert profile.tag == "CommunityApplications" and (profile.findtext("Profile") or "").strip()
