import yaml
from fastapi.testclient import TestClient

from backend.main import create_app
from backend.store import Store

from .test_config import minimal

H = {"X-LuNetka": "1"}
PW = "a good password"


def make(tmp_path, config=None):
    if config is not None:
        (tmp_path / "config.yaml").write_text(yaml.safe_dump(config))
    return TestClient(create_app(Store(tmp_path), start_polling=False))


def setup_admin(c):
    r = c.post("/api/setup/password", json={"password": PW}, headers=H)
    assert r.status_code == 200, r.text
    return r


# ------------------------------------------------------------------ setup + login
def test_first_run_password_flow(tmp_path):
    with make(tmp_path) as c:
        assert c.get("/api/auth").json() == {"password_set": False, "logged_in": False, "min_password": 8,
                                          "assistant": False, "demo": False}
        setup_admin(c)
        assert c.get("/api/auth").json()["logged_in"] is True
        # only once
        assert c.post("/api/setup/password", json={"password": "another one"}, headers=H).status_code == 409


def test_setup_password_too_short(tmp_path):
    with make(tmp_path) as c:
        r = c.post("/api/setup/password", json={"password": "short"}, headers=H)
        assert r.status_code == 422 and r.json()["issues"][0]["code"] == "password_too_short"


def test_mutations_require_csrf_header(tmp_path):
    with make(tmp_path) as c:
        assert c.post("/api/setup/password", json={"password": PW}).status_code == 403
        setup_admin(c)
        assert c.put("/api/admin/config", json=minimal()).status_code == 403
        assert c.put("/api/admin/config", json=minimal(), headers=H).status_code == 200


def test_admin_requires_login(tmp_path):
    with make(tmp_path) as c:
        assert c.get("/api/admin/config").status_code == 401
        assert c.put("/api/admin/config", json=minimal(), headers=H).status_code == 401


def test_login_logout_and_throttle(tmp_path):
    with make(tmp_path) as c:
        setup_admin(c)
        c.post("/api/logout", headers=H)
        c.cookies.clear()
        assert c.get("/api/auth").json()["logged_in"] is False
        for _ in range(5):
            assert c.post("/api/login", json={"password": "wrong"}, headers=H).status_code == 401
        r = c.post("/api/login", json={"password": PW}, headers=H)
        assert r.status_code == 429 and r.json()["error"] == "too_many_attempts"


def test_login_success(tmp_path):
    with make(tmp_path) as c:
        setup_admin(c)
        c.cookies.clear()
        assert c.post("/api/login", json={"password": PW}, headers=H).status_code == 200
        assert c.get("/api/admin/config").status_code == 200


# ------------------------------------------------------------------ config
def test_save_config_reloads_map(tmp_path):
    with make(tmp_path) as c:
        setup_admin(c)
        assert c.get("/api/config").json()["state"] == "setup"
        r = c.put("/api/admin/config", json=minimal(title="Saved"), headers=H)
        assert r.status_code == 200 and r.json()["yaml"].startswith("version: 2")
        body = c.get("/api/config").json()
        assert body["state"] == "ready" and body["config"]["title"] == "Saved"
        assert (tmp_path / "config.yaml").exists()
        full = c.get("/api/admin/config").json()["config"]
        assert next(n for n in full["nodes"] if n["id"] == "router")["monitor"]["type"] == "ping"


def test_invalid_config_is_rejected_and_not_written(tmp_path):
    with make(tmp_path) as c:
        setup_admin(c)
        d = minimal()
        d["nodes"][2]["parent"] = "ghost"
        r = c.put("/api/admin/config", json=d, headers=H)
        assert r.status_code == 422 and r.json()["issues"][0]["code"] == "parent_not_found"
        assert not (tmp_path / "config.yaml").exists()


def test_v1_import_via_put(tmp_path):
    from .test_config import FIXTURES
    with make(tmp_path) as c:
        setup_admin(c)
        raw = yaml.safe_load((FIXTURES / "config_v1.yaml").read_text())
        assert c.put("/api/admin/config", json=raw, headers=H).status_code == 200
        assert c.get("/api/config").json()["state"] == "ready"


# ------------------------------------------------------------------ check
def test_check_runs_monitor_once(tmp_path):
    with make(tmp_path) as c:
        setup_admin(c)
        node = {"name": "Closed port", "address": "127.0.0.1",
                "monitor": {"type": "ping", "port": 1, "timeout": 0.5}}
        r = c.post("/api/admin/check", json={"node": node}, headers=H)
        assert r.status_code == 200 and (r.json()["state"], r.json()["reason"]) == ("down", "unreachable")


def test_check_validates(tmp_path):
    with make(tmp_path) as c:
        setup_admin(c)
        r = c.post("/api/admin/check", json={"node": {"name": "x", "monitor": {"type": "ping"}}}, headers=H)
        assert r.status_code == 422 and r.json()["issues"][0]["code"] == "monitor_needs_target"


# ------------------------------------------------------------------ secrets + integrations
def test_secrets_are_masked_and_merge(tmp_path, monkeypatch):
    for k in ("HA_URL", "HA_TOKEN", "TRUENAS_URL", "TRUENAS_KEY"):
        monkeypatch.delenv(k, raising=False)
    with make(tmp_path) as c:
        setup_admin(c)
        r = c.put("/api/admin/secrets", headers=H,
                  json={"home_assistant": {"url": "http://ha:8123", "token": "secret-token"}})
        assert r.json()["home_assistant"] == {"url": "http://ha:8123", "token_set": True}
        assert "secret-token" not in c.get("/api/admin/secrets").text
        # url changes, token kept when omitted
        c.put("/api/admin/secrets", headers=H, json={"home_assistant": {"url": "http://ha2"}})
        assert c.get("/api/admin/secrets").json()["home_assistant"] == {"url": "http://ha2", "token_set": True}
        # empty string clears
        c.put("/api/admin/secrets", headers=H, json={"home_assistant": {"token": ""}})
        assert c.get("/api/admin/secrets").json()["home_assistant"]["token_set"] is False


def test_integration_test_without_credentials(tmp_path, monkeypatch):
    monkeypatch.delenv("TRUENAS_URL", raising=False)
    monkeypatch.delenv("TRUENAS_KEY", raising=False)
    with make(tmp_path) as c:
        setup_admin(c)
        r = c.post("/api/admin/integrations/test", headers=H, json={"integration": "truenas"})
        assert r.json()["reason"] == "integration_not_configured"
        r = c.post("/api/admin/integrations/test", headers=H,
                   json={"integration": "truenas", "url": "http://127.0.0.1:1", "token": "k"})
        assert r.json()["reason"] == "integration_unreachable"


# ------------------------------------------------------------------ password change
def test_password_change(tmp_path):
    with make(tmp_path) as c:
        setup_admin(c)
        old_cookie = c.cookies.get("lunetka_session")
        assert c.post("/api/admin/password", headers=H,
                      json={"current": "wrong", "new": "new password!"}).status_code == 401
        assert c.post("/api/admin/password", headers=H,
                      json={"current": PW, "new": "new password!"}).status_code == 200
        assert c.get("/api/admin/config").status_code == 200  # this browser got a fresh session
        c.cookies.clear()  # with httpx2 (pulled in by `anthropic`) set() would add a second cookie
        c.cookies.set("lunetka_session", old_cookie)
        assert c.get("/api/admin/config").status_code == 401  # old sessions are gone
