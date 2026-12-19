"""Demo mode (backend/demo): the fictional network, the simulated poller and
history, the in-app /api/demo/* endpoints and the LUNETKA_DEMO=1 server."""
from __future__ import annotations

import asyncio
import ipaddress
import re
import socket
from pathlib import Path

import httpx
import pytest
import yaml
from fastapi.testclient import TestClient

from backend import assistant, discovery, linkspeed, pollers, presence
from backend.demo import CONFIG_PATH, DemoRuntime, load_config
from backend.history import RANGES
from backend.main import create_app
from backend.store import Secrets, Store

ROOT = Path(__file__).resolve().parent.parent
T0 = 1_797_400_000          # a fixed moment (2026-12-15, a Tuesday, mid-afternoon in the demo's time)
CSRF = {"X-LuNetka": "1"}


def clock(t: float = T0):
    return lambda: t


@pytest.fixture
def no_network(monkeypatch):
    """Every way LuNetka reaches the network or runs a tool fails the test."""
    calls: list[str] = []

    def trap(name):
        def fail(*a, **k):
            calls.append(name)
            raise AssertionError(f"demo touched the network: {name}")

        async def afail(*a, **k):
            fail()
        return fail, afail

    for mod, attr, is_async in [
        (pollers, "_icmp_ping", True), (pollers, "_tcp_ping", True), (pollers, "_tailscale_status", True),
        (pollers, "_localapi_status", True), (discovery, "unifi_request", True), (discovery, "udp_exchange", True),
        (presence, "local_networks", True), (asyncio, "create_subprocess_exec", True),
        (httpx.AsyncClient, "send", True), (socket.socket, "connect", False), (socket, "create_connection", False),
        (linkspeed.LinkSpeed, "refresh", True),
    ]:
        fail, afail = trap(f"{getattr(mod, '__name__', mod)}.{attr}")
        monkeypatch.setattr(mod, attr, afail if is_async else fail)
    return calls


def snapshot(d: Path) -> dict:
    return {str(p.relative_to(d)): (p.read_bytes(), p.stat().st_mtime_ns) for p in sorted(d.rglob("*")) if p.is_file()}


# ------------------------------------------------------------------ the config
def test_demo_config_validates_and_matches_the_example():
    cfg = load_config()
    assert cfg.title and len(cfg.sites) == 3 and len(cfg.nodes) >= 20
    example = yaml.safe_load((ROOT / "config.example.yaml").read_text(encoding="utf-8"))
    assert example == yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8"))
    # what it is meant to show off
    types = {n.monitor.type for n in cfg.nodes if n.monitor}
    assert {"ping", "http", "tailscale", "unifi"} <= types
    assert any(n.ports and n.ports.wan for n in cfg.nodes)
    assert any(n.link and n.link.socket for n in cfg.nodes)
    assert cfg.alerts.exclude and all(x in cfg.node_map() for x in cfg.alerts.exclude)
    assert any(n.type == "tailscale" for n in cfg.nodes)


def test_demo_config_is_fictional():
    """No real people, places, hosts or addresses: LAN addresses are RFC 1918,
    the rest is the Tailscale range."""
    text = CONFIG_PATH.read_text(encoding="utf-8") + (ROOT / "config.example.yaml").read_text(encoding="utf-8")
    for word in ("192.168.0.",
                 "tail.ts.net",
                 "tail1234"):
        assert word not in text.lower(), word
    ts = ipaddress.ip_network("100.64.0.0/10")
    for ip in re.findall(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", text):
        a = ipaddress.ip_address(ip)
        assert a.is_private or a in ts, ip


# ------------------------------------------------------------------ the simulation
def test_poller_states_cover_the_showcase(no_network):
    rt = DemoRuntime(clock(T0))
    st = rt.status
    cfg = rt.loaded.config
    assert set(st) == {n.id for n in cfg.nodes}
    states = [s["state"] for s in st.values() if s["state"] != "static"]
    assert states.count("online") > len(states) * 0.6       # most devices online
    assert st["thermostat"]["state"] == "unknown"
    assert st["phone-sam"]["reason"] == "tailscale_relay"
    assert st["vps"]["reason"] == "tailscale_direct"
    assert st["nas"]["tailscale"]["reason"] == "tailscale_self"
    assert st["router"]["reason"] == "unifi_up" and {"firmware", "uptime", "model"} <= set(st["router"]["params"])
    assert st["router"]["link"]["negotiated"]["source"] == "upnp_wan" and "traffic" in st["router"]["link"]
    assert st["tv"]["link"]["negotiated"]["mbit"] == 100
    assert all(s["latency_ms"] is None or s["latency_ms"] > 0 for s in st.values())
    assert no_network == []


def test_poller_is_deterministic_and_jitters():
    a, b = DemoRuntime(clock(T0)).status, DemoRuntime(clock(T0)).status
    assert a == b
    later = DemoRuntime(clock(T0 + 15)).status
    assert any(a[k]["latency_ms"] != later[k]["latency_ms"] for k in a if a[k]["state"] == "online")


def test_garden_camera_flaps_now_and_then():
    rt = DemoRuntime()
    states = [rt.model.state("garden-cam", T0 + i * 60) for i in range(24 * 60)]
    assert 0 < states.count("down") < len(states) * 0.1


def test_history_matches_the_api_shape_and_feeds_the_review(no_network):
    rt = DemoRuntime(clock(T0))
    for rng in RANGES:
        q = rt.history.query("garden-cam", rng, now=T0)
        assert q["range"] == rng and q["points"]
        assert set(q["uptime"]) == set(RANGES) and all(v is not None for v in q["uptime"].values())
        assert 90 < q["uptime"]["7d"] < 99.5
    assert rt.history.query("ap", "24h", now=T0)["last_reboot"]["at"] <= T0
    assert rt.history.query("thermostat", "24h", now=T0)["uptime"]["24h"] is None   # unknown only
    assert rt.history.query("inet-home", "24h", now=T0)["points"] == []           # static: no history
    assert rt.history.query("router", "30d", now=T0)["uptime"]["30d"] > 99
    codes = {f["code"] for f in rt.review()["findings"]}
    assert {"frequent_outages", "flapping", "tailscale_relayed", "slow_link_label", "wifi_stationary",
            "unmonitored", "single_point_of_failure"} <= codes
    assert no_network == []


def test_assistant_tools_see_only_demo_data(no_network):
    rt = DemoRuntime(clock(T0))
    ai = assistant.Assistant(rt, lambda: assistant.Settings(enabled=False), ping=rt.ping)

    async def go():
        peers, _ = await ai.run_tool("get_tailscale_peers", {})
        ping, _ = await ai.run_tool("ping", {"node": "router"})
        status, _ = await ai.run_tool("get_status", {"node": "phone-sam"})
        rev, _ = await ai.run_tool("get_review", {})
        return peers, ping, status, rev

    peers, ping, status, rev = asyncio.run(go())
    assert peers["available"] and {d["name"] for d in peers["devices"]} >= {"nas", "phone-sam"}
    assert ping["reachable"] is True and ping["host"] == "192.168.1.1"
    assert status["status"]["phone-sam"]["reason"] == "tailscale_relay"
    assert rev["findings"]
    assert no_network == []


# ------------------------------------------------------------------ in the app (/api/demo/*)
def test_in_app_demo_never_touches_the_data_dir(tmp_path, no_network, monkeypatch):
    # the real runtime beside the demo looks up this host's addresses when it is built
    monkeypatch.setattr(linkspeed, "host_addresses", lambda: set())
    data = tmp_path / "data"
    data.mkdir()
    with TestClient(create_app(Store(data), start_polling=False, demo=DemoRuntime(clock(T0)))) as c:
        assert c.get("/api/config").json()["state"] == "setup"         # the user's own: still empty
        cfg = c.get("/api/demo/config").json()
        assert cfg["state"] == "ready" and cfg["demo"] is True and cfg["view"]["sites"]
        assert c.get("/api/demo/status").json()["router"]["state"] == "online"
        assert c.get("/api/demo/history/garden-cam?range=7d").json()["points"]
        assert c.get("/api/demo/history/nope").status_code == 404
        assert c.get("/api/demo/review").json()["findings"]
        assert c.get("/api/status").json() == {}
    assert list(data.iterdir()) == []
    assert no_network == []


def test_in_app_demo_leaves_an_existing_config_byte_identical(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    (data / "config.yaml").write_text("version: 2\ntitle: Mine\nsites: [{id: a, name: A}]\n"
                                      "nodes: [{id: r, type: router, name: R, site: a, address: 10.9.9.9}]\n")
    Store(data).save_secrets(Secrets(metrics_enabled=True))
    before = snapshot(data)
    with TestClient(create_app(Store(data), start_polling=False, demo=DemoRuntime(clock(T0)))) as c:
        for path in ("/api/demo/config", "/api/demo/status", "/api/demo/review",
                     "/api/demo/history/nas?range=30d"):
            assert c.get(path).status_code == 200
        assert c.get("/api/config").json()["config"]["title"] == "Mine"
        metrics = c.get("/metrics").text       # the real runtime only: no demo device in it
        assert "lunetka_" in metrics and "garden-cam" not in metrics and "phone-sam" not in metrics
    assert snapshot(data) == before


def test_demo_runtime_has_no_alerts_or_storage():
    rt = DemoRuntime()
    assert not hasattr(rt, "alerts") and not hasattr(rt, "store") and not hasattr(rt, "linkspeed")


# ------------------------------------------------------------------ LUNETKA_DEMO=1
def test_demo_server_is_read_only(tmp_path, monkeypatch, no_network):
    monkeypatch.setenv("LUNETKA_DEMO", "1")
    data = tmp_path / "data"
    data.mkdir()
    with TestClient(create_app(Store(data), demo=DemoRuntime(clock(T0)))) as c:
        auth = c.get("/api/auth").json()
        assert auth["demo"] is True and auth["logged_in"] is False and auth["assistant"] is False
        cfg = c.get("/api/config").json()
        assert cfg["demo"] is True and cfg["config"]["title"] == load_config().title
        assert c.get("/api/status").json()["thermostat"]["state"] == "unknown"
        assert c.get("/api/history/router?range=24h").json()["points"]
        assert c.get("/api/healthz").json()["ok"] is True
        # nothing can be changed, measured or logged into
        assert c.put("/api/admin/config", json=load_config().model_dump(mode="json"), headers=CSRF).status_code == 403
        assert c.put("/api/admin/secrets", json={}, headers=CSRF).status_code == 403
        assert c.get("/api/admin/config").status_code == 403
        assert c.post("/api/admin/discover/lan", json={"subnet": "192.168.1.0/24"}, headers=CSRF).status_code == 403
        assert c.post("/api/admin/check", json={"node": {"type": "nas", "address": "10.0.0.1",
                                                         "monitor": {"type": "ping"}}}, headers=CSRF).status_code == 403
        assert c.post("/api/setup/password", json={"password": "longenough1"}, headers=CSRF).status_code == 403
        assert c.post("/api/login", json={"password": "longenough1"}, headers=CSRF).status_code == 403
        assert c.put("/api/admin/sites/home/width", json={"width": 900}, headers=CSRF).status_code == 403
        assert c.post("/api/speedtest", headers=CSRF).status_code == 403
        assert c.get("/api/speedtest/whoami").status_code == 403
        assert c.get("/metrics").status_code == 404
        # the AI is off without a key; the chat says so instead of failing
        r = c.post("/api/admin/assistant/chat", json={"message": "hi"}, headers=CSRF)
        assert r.status_code == 200 and "assistant_off" in r.text
    assert list(data.iterdir()) == []
    assert no_network == []


def test_demo_server_assistant_with_a_key(tmp_path, monkeypatch):
    monkeypatch.setenv("LUNETKA_DEMO", "1")
    monkeypatch.setenv("LUNETKA_DEMO_AI_KEY", "sk-test")
    with TestClient(create_app(Store(tmp_path), demo=DemoRuntime(clock(T0)))) as c:
        assert c.get("/api/auth").json()["assistant"] is True
        assert c.app.state.assistant.runtime is c.app.state.demo
        # still needs the CSRF header
        assert c.post("/api/admin/assistant/chat", json={"message": "hi"}).status_code == 403


def test_demo_env_values(monkeypatch, tmp_path):
    for value, demo in (("", False), ("0", False), ("1", True), ("true", True)):
        monkeypatch.setenv("LUNETKA_DEMO", value)
        with TestClient(create_app(Store(tmp_path), start_polling=False)) as c:
            assert c.get("/api/auth").json()["demo"] is demo
