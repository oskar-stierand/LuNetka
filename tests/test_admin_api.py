import re
import time

import yaml
from fastapi.testclient import TestClient

from backend.auth import RESET_FILE, SHORT_SESSION_SECONDS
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
                                          "assistant": False, "demo": False, "install": "manual"}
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


def test_auth_reports_session_expiry(tmp_path):
    with make(tmp_path) as c:
        setup_admin(c)
        a = c.get("/api/auth").json()
        assert a["logged_in"] and a["session_expires"] > time.time() + 29 * 24 * 3600
        c.cookies.clear()
        assert "session_expires" not in c.get("/api/auth").json()


def test_login_remember_sets_persistent_cookie_only_when_asked(tmp_path):
    with make(tmp_path) as c:
        setup_admin(c)
        c.cookies.clear()
        r = c.post("/api/login", json={"password": PW}, headers=H)
        assert "max-age=" in r.headers["set-cookie"].lower()
        c.cookies.clear()
        r = c.post("/api/login", json={"password": PW, "remember": False}, headers=H)
        assert "max-age=" not in r.headers["set-cookie"].lower() and "expires=" not in r.headers["set-cookie"].lower()
        expires = c.get("/api/auth").json()["session_expires"]
        assert expires <= time.time() + SHORT_SESSION_SECONDS + 5


def test_install_kind_from_env(tmp_path, monkeypatch):
    monkeypatch.setenv("LUNETKA_INSTALL", "truenas")
    with make(tmp_path) as c:
        assert c.get("/api/auth").json()["install"] == "truenas"
    monkeypatch.setenv("LUNETKA_INSTALL", "bogus")
    with make(tmp_path) as c:
        assert c.get("/api/auth").json()["install"] in ("docker", "manual")


# ------------------------------------------------------------------ forgotten password
def _code_from(tmp_path):
    text = (tmp_path / RESET_FILE).read_text()
    return re.search(r"reset code: (\w{4}-\w{4})", text).group(1)


def test_password_reset_flow(tmp_path, capsys):
    with make(tmp_path) as c:
        setup_admin(c)
        other = c.cookies.get("lunetka_session")
        c.cookies.clear()
        assert c.post("/api/password-reset").status_code == 403  # CSRF header
        r = c.post("/api/password-reset", headers=H)
        assert r.status_code == 200 and r.json()["file"] == RESET_FILE
        code = _code_from(tmp_path)
        assert code in capsys.readouterr().err  # the server log has it too
        assert code not in r.text  # never in the answer to the browser
        # too short: the code stays usable
        r = c.post("/api/password-reset/confirm", json={"code": code, "password": "short"}, headers=H)
        assert r.status_code == 422 and r.json()["issues"][0]["code"] == "password_too_short"
        r = c.post("/api/password-reset/confirm", json={"code": code.lower().replace("-", " "),
                                                         "password": "brand new pass"}, headers=H)
        assert r.status_code == 200
        assert c.get("/api/admin/config").status_code == 200  # logged in
        assert not (tmp_path / RESET_FILE).exists()
        # used once
        r = c.post("/api/password-reset/confirm", json={"code": code, "password": "another pass"}, headers=H)
        assert r.status_code == 401 and r.json()["error"] == "reset_code_invalid"
        # the new password works, the old one and the old browser do not
        c.cookies.clear()
        assert c.post("/api/login", json={"password": PW}, headers=H).status_code == 401
        assert c.post("/api/login", json={"password": "brand new pass"}, headers=H).status_code == 200
        c.cookies.clear()
        c.cookies.set("lunetka_session", other)
        assert c.get("/api/admin/config").status_code == 401


def test_password_reset_wrong_codes_and_limits(tmp_path):
    with make(tmp_path) as c:
        # no password yet: nothing to reset
        assert c.post("/api/password-reset", headers=H).status_code == 409
        setup_admin(c)
        c.cookies.clear()
        c.post("/api/password-reset", headers=H)
        code = _code_from(tmp_path)
        # a second request within a minute keeps the first code
        c.post("/api/password-reset", headers=H)
        assert _code_from(tmp_path) == code
        for _ in range(5):
            r = c.post("/api/password-reset/confirm", json={"code": "AAAA-AAAA", "password": "brand new pass"},
                       headers=H)
            assert r.status_code == 401
        r = c.post("/api/password-reset/confirm", json={"code": code, "password": "brand new pass"}, headers=H)
        assert r.status_code == 429  # throttled per client
        assert c.post("/api/login", json={"password": PW}, headers=H).status_code == 200


def test_password_reset_off_in_demo(tmp_path, monkeypatch):
    monkeypatch.setenv("LUNETKA_DEMO", "1")
    with make(tmp_path) as c:
        assert c.post("/api/password-reset", headers=H).status_code == 403


def test_logout_other_browsers(tmp_path):
    with make(tmp_path) as c:
        setup_admin(c)
        first = c.cookies.get("lunetka_session")
        c.cookies.clear()
        c.post("/api/login", json={"password": PW}, headers=H)
        expires = c.get("/api/auth").json()["session_expires"]
        assert c.post("/api/admin/logout-others").status_code == 403  # CSRF header
        assert c.post("/api/admin/logout-others", headers=H).status_code == 200
        assert c.get("/api/auth").json()["session_expires"] == expires  # this one stays, not extended
        assert c.post("/api/login", json={"password": PW}, headers=H).status_code == 200  # password unchanged
        c.cookies.clear()
        c.cookies.set("lunetka_session", first)
        assert c.get("/api/admin/config").status_code == 401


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
