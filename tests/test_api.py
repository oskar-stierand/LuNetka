import yaml
from fastapi.testclient import TestClient

from backend import main
from backend.main import create_app
from backend.store import Store

from .test_config import minimal


def client(tmp_path, config=None):
    if config is not None:
        (tmp_path / "config.yaml").write_text(yaml.safe_dump(config))
    return TestClient(create_app(Store(tmp_path), start_polling=False))


def test_first_run_reports_setup(tmp_path):
    with client(tmp_path) as c:
        body = c.get("/api/config").json()
        assert body["state"] == "setup" and body["view"] is None
        assert c.get("/api/healthz").json()["state"] == "setup"


def test_ready_config_and_view(tmp_path):
    d = minimal()
    d["nodes"][2]["monitor"] = {"type": "http", "url": "http://user:pw@nas/health"}
    with client(tmp_path, d) as c:
        body = c.get("/api/config").json()
        assert body["state"] == "ready"
        assert body["view"]["sites"][0]["levels"] == [["net"], ["router"], ["nas"]]
        nas = next(n for n in body["config"]["nodes"] if n["id"] == "nas")
        assert nas["monitor"] == {"type": "http"}  # monitor details never reach the browser


def test_error_state_lists_issues(tmp_path):
    d = minimal()
    d["nodes"][2]["parent"] = "ghost"
    with client(tmp_path, d) as c:
        body = c.get("/api/config").json()
        assert body["state"] == "error"
        assert body["issues"][0]["code"] == "parent_not_found"


def test_status_after_poll(tmp_path):
    import asyncio

    import httpx

    from backend import pollers

    with client(tmp_path, minimal()) as c:
        rt = c.app.state.runtime
        tcp = httpx.AsyncClient()
        rt.loaded.config.nodes[1].monitor.port = 1  # TCP to a closed port → fast "down"
        rt.loaded.config.nodes[1].monitor.timeout = 0.5
        rt.loaded.config.nodes[1].address = "127.0.0.1"
        asyncio.run(rt.poll_once(pollers.PollContext(client=tcp, insecure_client=tcp)))
        st = c.get("/api/status").json()
        assert st["router"]["state"] == "down" and st["net"]["state"] == "static"
        assert c.get("/api/healthz").json()["last_poll_age_s"] is not None


def test_healthz_reports_stuck_polling(tmp_path):
    """A loaded config with no finished cycle for long → 503, so the Docker
    healthcheck (`curl -f`) marks the container unhealthy."""
    import time

    with client(tmp_path, minimal()) as c:
        rt = c.app.state.runtime
        limit = max(main.STALE_MIN_S, main.STALE_FACTOR * rt.loaded.config.refresh_seconds)
        r = c.get("/api/healthz")
        assert r.status_code == 200 and r.json()["ok"] and r.json()["stale_after_s"] == limit
        rt.started = time.time() - limit - 1           # never polled since start-up
        assert c.get("/api/healthz").status_code == 503
        rt.last_poll = time.time() - 5                 # a fresh cycle
        assert c.get("/api/healthz").status_code == 200
        rt.last_poll = time.time() - limit - 1         # the loop stopped
        r = c.get("/api/healthz")
        assert r.status_code == 503 and r.json()["ok"] is False and r.json()["last_poll_age_s"] > limit


def test_healthz_in_setup_is_never_stale(tmp_path):
    from backend import main as m
    with TestClient(m.create_app(Store(tmp_path / "data"), start_polling=False)) as c:
        c.app.state.runtime.started -= 10_000
        assert c.get("/api/healthz").status_code == 200


def test_frontend_cache_headers(tmp_path, monkeypatch):
    from backend import main
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html>")
    (dist / "assets" / "app-abc123.js").write_text("//")
    monkeypatch.setattr(main, "FRONTEND_DIST", dist)
    with TestClient(main.create_app(Store(tmp_path / "data"), start_polling=False)) as c:
        assert c.get("/").headers["cache-control"] == "no-cache"
        assert "immutable" in c.get("/assets/app-abc123.js").headers["cache-control"]
        assert c.get("/api/healthz").status_code == 200  # API still wins over the static mount
