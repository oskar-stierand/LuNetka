"""LuNetka as a Home Assistant app (backend/hassio.py): Ingress login, the
Supervisor's Home Assistant API, the lan_access option and the install kind."""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from backend import hassio
from backend.main import create_app
from backend.store import Store

H = {"X-LuNetka": "1"}
PW = "a good password"
INGRESS = ("172.30.32.2", 40000)
USER = {"X-Remote-User-Id": "abc123", "X-Remote-User-Name": "oskar"}


@pytest.fixture
def ha(monkeypatch):
    monkeypatch.setenv("LUNETKA_INSTALL", "homeassistant")
    monkeypatch.setenv("SUPERVISOR_TOKEN", "sv-token")


def client(tmp_path, peer=("192.168.1.20", 50000)):
    return TestClient(create_app(Store(tmp_path), start_polling=False), client=peer)


# ------------------------------------------------------------------ detection
def test_inactive_outside_home_assistant(tmp_path, monkeypatch):
    monkeypatch.delenv("SUPERVISOR_TOKEN", raising=False)
    monkeypatch.setenv("LUNETKA_INSTALL", "docker")
    assert not hassio.active() and hassio.core_api() is None
    # a token alone does not override an explicit other install
    monkeypatch.setenv("SUPERVISOR_TOKEN", "x")
    assert not hassio.active()
    with client(tmp_path, INGRESS) as c:  # the headers mean nothing outside the app
        assert c.get("/api/auth", headers=USER).json()["logged_in"] is False


def test_supervisor_token_alone_means_home_assistant(tmp_path, monkeypatch):
    monkeypatch.delenv("LUNETKA_INSTALL", raising=False)
    monkeypatch.setenv("SUPERVISOR_TOKEN", "x")
    assert hassio.active()
    with client(tmp_path) as c:
        assert c.get("/api/auth").json()["install"] == "homeassistant"


# ------------------------------------------------------------------ Ingress login
def test_ingress_user_is_admin_without_password(tmp_path, ha):
    with client(tmp_path, INGRESS) as c:
        a = c.get("/api/auth", headers=USER).json()
        assert a["logged_in"] is True and a["ingress"] is True and a["password_set"] is False
        assert a["install"] == "homeassistant" and "session_expires" not in a
        assert c.get("/api/admin/config", headers=USER).status_code == 200
        # CSRF still applies to writes
        assert c.put("/api/admin/secrets", json={}, headers=USER).status_code == 403
        assert c.put("/api/admin/secrets", json={}, headers={**USER, **H}).status_code == 200


def test_ingress_needs_the_supervisor_and_a_user(tmp_path, ha):
    with client(tmp_path, INGRESS) as c:  # the Supervisor, but no authenticated user
        assert c.get("/api/auth").json()["logged_in"] is False
        assert c.get("/api/admin/config").status_code == 401
    with client(tmp_path) as c:  # a LAN client sending the headers itself
        assert c.get("/api/auth", headers=USER).json()["logged_in"] is False
        assert c.get("/api/admin/config", headers=USER).status_code == 401


def test_first_password_only_from_the_panel(tmp_path, ha):
    with client(tmp_path) as c:
        r = c.post("/api/setup/password", json={"password": PW}, headers=H)
        assert r.status_code == 403 and r.json()["detail"] == "set_password_in_home_assistant"
    with client(tmp_path, INGRESS) as c:
        # Settings → Access in the panel: no current password needed
        r = c.post("/api/admin/password", json={"new": PW}, headers={**USER, **H})
        assert r.status_code == 200, r.text
        assert c.get("/api/auth", headers=USER).json()["password_set"] is True
        # and it can be changed again without the old one (forgotten password)
        assert c.post("/api/admin/password", json={"new": PW + "2"}, headers={**USER, **H}).status_code == 200
    with client(tmp_path) as c:  # the LAN logs in with it
        assert c.post("/api/login", json={"password": PW + "2"}, headers=H).status_code == 200
        assert c.get("/api/admin/config").status_code == 200
        # outside the panel the current password is still required
        r = c.post("/api/admin/password", json={"new": "something else"}, headers=H)
        assert r.status_code == 401


# ------------------------------------------------------------------ LAN access option
def test_lan_access_off_answers_only_supervisor_and_loopback(tmp_path, ha):
    (tmp_path / "options.json").write_text(json.dumps({"lan_access": False}))
    with client(tmp_path) as c:
        r = c.get("/api/healthz")
        assert r.status_code == 403 and r.json() == {"error": "lan_access_disabled"}
    with client(tmp_path, INGRESS) as c:
        assert c.get("/api/auth", headers=USER).status_code == 200
    with client(tmp_path, ("127.0.0.1", 1)) as c:
        assert c.get("/api/healthz").status_code != 403
    with client(tmp_path, ("::1", 1)) as c:
        assert c.get("/api/healthz").status_code != 403


def test_lan_access_default_on(tmp_path, ha):
    (tmp_path / "options.json").write_text("not json")
    with client(tmp_path) as c:
        assert c.get("/api/auth").status_code == 200
    (tmp_path / "options.json").write_text(json.dumps({"lan_access": True}))
    with client(tmp_path) as c:
        assert c.get("/api/auth").status_code == 200


# ------------------------------------------------------------------ Home Assistant API
def test_supervisor_core_api_fills_missing_ha_credentials(tmp_path, ha, monkeypatch):
    monkeypatch.delenv("HA_URL", raising=False)
    monkeypatch.delenv("HA_TOKEN", raising=False)
    store = Store(tmp_path)
    s = store.load_secrets()
    assert (s.ha_url, s.ha_token) == ("http://supervisor/core", "sv-token")
    # the Settings form saving the URL it was shown keeps the Supervisor token
    store.save_secrets(store.load_secrets_file().__class__(ha_url="http://supervisor/core/"))
    assert store.load_secrets().ha_token == "sv-token"
    # an own Home Assistant (another instance, a token of its own) wins
    store.save_secrets(store.load_secrets_file().__class__(ha_url="http://ha.lan:8123", ha_token="own"))
    s = store.load_secrets()
    assert (s.ha_url, s.ha_token) == ("http://ha.lan:8123", "own")


def test_no_supervisor_fallback_outside_the_app(tmp_path, monkeypatch):
    monkeypatch.setenv("LUNETKA_INSTALL", "docker")
    monkeypatch.setenv("SUPERVISOR_TOKEN", "sv-token")
    monkeypatch.delenv("HA_URL", raising=False)
    monkeypatch.delenv("HA_TOKEN", raising=False)
    s = Store(tmp_path).load_secrets()
    assert s.ha_url is None and s.ha_token is None
