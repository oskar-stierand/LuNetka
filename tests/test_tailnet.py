import asyncio

import pytest

from backend import pollers, tailnet
from backend.main import Runtime
from backend.schema import parse_config

from .test_admin_api import H, make, setup_admin

STATUS = {
    "Self": {"HostName": "MacBook", "DNSName": "mac.tail.ts.net.", "TailscaleIPs": ["100.70.30.4"], "OS": "macOS"},
    "Peer": {
        "ha": {"HostName": "homeassistant", "DNSName": "homeassistant.tail.ts.net.", "TailscaleIPs": ["100.70.20.2"],
               "OS": "linux", "Online": True, "Relay": "fra"},
        "nas": {"HostName": "truenas", "DNSName": "truenas.tail.ts.net.", "TailscaleIPs": ["100.70.10.10"],
                "OS": "linux", "Online": True, "Relay": "fra", "CurAddr": "192.168.0.210:41641"},
        "phone": {"HostName": "localhost", "DNSName": "phone-sam.tail.ts.net.", "TailscaleIPs": ["100.70.30.5"],
                  "OS": "iOS", "Online": False},
    },
}


def ts_cache():
    ts = pollers.TailscaleCache()
    ts.load_status(STATUS)
    return ts


def config(**extra_nodes):
    nodes = [
        {"id": "net", "type": "internet", "name": "Internet", "site": "home"},
        {"id": "r", "type": "router", "name": "Router", "parent": "net", "address": "192.168.0.1"},
        {"id": "nas", "type": "nas", "name": "True NAS", "parent": "r", "address": "192.168.0.210"},
        {"id": "net2", "type": "internet", "name": "Internet", "site": "cottage"},
        {"id": "ha", "type": "pi", "name": "Home Assistant", "parent": "net2", "address": "100.70.20.2",
         "monitor": {"type": "tailscale"}},
        {"id": "tailnet", "type": "tailscale", "name": "Tailscale", "site": "ts"},
        {"id": "ts-ha", "type": "pi", "name": "homeassistant", "parent": "tailnet", "address": "100.70.20.2",
         "monitor": {"type": "tailscale"}},
        {"id": "ts-phone", "type": "phone", "name": "phone-sam", "parent": "tailnet", "address": "100.70.30.5",
         "monitor": {"type": "tailscale"}},
    ]
    for n in nodes:
        n.update(extra_nodes.get(n["id"], {}))
    return parse_config({"version": 2, "sites": [{"id": "home", "name": "Home"}, {"id": "cottage", "name": "Cottage"},
                                                  {"id": "ts", "name": "Tailscale", "position": "bottom"}],
                         "nodes": nodes})


@pytest.mark.parametrize("addr,expected", [
    ("100.70.20.2", True), ("100.63.0.1", False), ("fd7a:115c:a1e0::1", True), ("nas.tail1234.ts.net", True),
    ("192.168.0.1", False), ("", False), (None, False), ("nas.local", False),
])
def test_looks_tailscale(addr, expected):
    assert tailnet.looks_tailscale(addr) is expected


def test_needs_tailscale():
    plain = parse_config({"version": 2, "sites": [{"id": "s", "name": "S"}],
                          "nodes": [{"id": "a", "name": "A", "site": "s", "address": "192.168.0.2"}]})
    assert not tailnet.needs_tailscale(plain)
    assert tailnet.needs_tailscale(config())


def test_tailnet_group():
    assert tailnet.tailnet_group(config()) == {"tailnet", "ts-ha", "ts-phone"}


def test_device_lookup_by_any_key():
    ts = ts_cache()
    for key in ("100.70.20.2", "homeassistant", "homeassistant.tail.ts.net", "HomeAssistant.tail.ts.net."):
        assert ts.device(key)["name"] == "homeassistant"
    assert ts.device("phone-sam")["name"] == "localhost"  # MagicDNS short name
    assert ts.device("192.168.0.210") is None


def test_overlay_auto_by_address_and_explicit():
    ts = ts_cache()
    ov = tailnet.overlay(config(), ts)
    # HA in the cottage: its address is its Tailscale IP → sure match; the group copy is not overlaid
    assert set(ov) == {"ha"}
    assert ov["ha"] | {"updated": None} == {
        "state": "online", "reason": "tailscale_relay", "params": {"relay": "fra"}, "latency_ms": None,
        "updated": None, "ip": "100.70.20.2", "via": "tailnet", "how": "address"}
    # the NAS has a LAN address; with an explicit Tailscale identity it joins the overlay
    ov = tailnet.overlay(config(nas={"tailscale": "100.70.10.10"}), ts)
    assert ov["nas"]["reason"] == "tailscale_direct" and ov["nas"]["how"] == "explicit"
    assert ov["nas"]["ip"] == "100.70.10.10"


def test_overlay_explicit_unknown_peer():
    ov = tailnet.overlay(config(nas={"tailscale": "nope"}), ts_cache())
    assert ov["nas"]["reason"] == "peer_not_found" and ov["nas"]["ip"] == "nope"


def test_matches():
    m = {x["node"]: x for x in tailnet.matches(config(), ts_cache())}
    # sure match + the duplicate card in the Tailscale group
    assert m["ha"]["match"] == "address" and m["ha"]["linked"] and m["ha"]["duplicate"] == "ts-ha"
    assert m["ha"]["peer"] == {"name": "homeassistant", "ip": "100.70.20.2",
                               "dns": "homeassistant.tail.ts.net", "online": True}
    # "True NAS" ~ "truenas": only suggested
    assert m["nas"]["match"] == "name" and not m["nas"]["linked"] and m["nas"]["duplicate"] is None
    assert set(m) == {"ha", "nas"}  # the phone only exists in the Tailscale group
    m = {x["node"]: x for x in tailnet.matches(config(nas={"tailscale": "truenas"}), ts_cache())}
    assert m["nas"]["match"] == "explicit" and m["nas"]["linked"]


def test_tailscale_monitor_uses_tailscale_field():
    cfg = parse_config({"version": 2, "sites": [{"id": "s", "name": "S"}],
                        "nodes": [{"id": "a", "name": "A", "site": "s", "tailscale": "100.70.20.2",
                                   "monitor": {"type": "tailscale"}}]})
    ctx = pollers.PollContext(client=None, insecure_client=None, tailscale=ts_cache())
    assert asyncio.run(pollers.poll_node(cfg.nodes[0], ctx))["reason"] == "tailscale_relay"


def test_poll_once_adds_vpn_state(tmp_path, monkeypatch):
    from backend.store import Store

    async def fake_refresh(self):
        self.load_status(STATUS)

    monkeypatch.setattr(pollers.TailscaleCache, "refresh", fake_refresh)

    async def fake_ping(host, timeout):
        return True, 1.0

    monkeypatch.setattr(pollers, "_icmp_ping", fake_ping)
    rt = Runtime(Store(tmp_path))
    from backend.store import LoadResult
    rt.loaded = LoadResult("ready", config(nas={"tailscale": "truenas", "monitor": {"type": "ping"}}))
    ctx = pollers.PollContext(client=None, insecure_client=None)
    asyncio.run(rt.poll_once(ctx))
    assert rt.status["nas"]["reason"] == "reachable"
    assert rt.status["nas"]["tailscale"]["reason"] == "tailscale_direct"
    assert "tailscale" in rt.status["ha"] and "tailscale" not in rt.status["ts-ha"]


def test_matches_api(tmp_path, monkeypatch):
    async def fake_refresh(self):
        self.load_status(STATUS)

    monkeypatch.setattr(pollers.TailscaleCache, "refresh", fake_refresh)
    with make(tmp_path, config().model_dump(mode="json", exclude_none=True)) as c:
        assert c.get("/api/admin/tailscale/matches").status_code == 401
        setup_admin(c)
        r = c.get("/api/admin/tailscale/matches").json()
        assert r["available"] and {m["node"] for m in r["matches"]} == {"ha", "nas"}
        # the field round-trips through the admin API
        cfg = c.get("/api/admin/config").json()["config"]
        next(n for n in cfg["nodes"] if n["id"] == "nas")["tailscale"] = "100.70.10.10"
        assert c.put("/api/admin/config", json=cfg, headers=H).status_code == 200
        assert next(n for n in c.get("/api/config").json()["config"]["nodes"] if n["id"] == "nas")["tailscale"]


def test_missing_field_names_the_device():
    from backend.schema import ConfigError
    with pytest.raises(ConfigError) as e:
        parse_config({"version": 2, "sites": [{"id": "s", "name": "S"}],
                      "nodes": [{"id": "cam", "name": "Kamera", "site": "s", "monitor": {"type": "home_assistant"}}]})
    assert e.value.issues == [{"code": "field_required", "path": "nodes.0.monitor.home_assistant.entity",
                               "params": {"node": "Kamera", "field": "entity"}}]


def test_ha_entities_api(tmp_path, monkeypatch):
    import httpx

    class FakeClient:
        def __init__(self, **kw): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def get(self, url, **kw):
            assert url == "http://ha:8123/api/states"
            return httpx.Response(200, json=[
                {"entity_id": "switch.b", "state": "on", "attributes": {"friendly_name": "B"}},
                {"entity_id": "binary_sensor.a", "state": "off", "attributes": {}}])

    with make(tmp_path, config().model_dump(mode="json", exclude_none=True)) as c:
        setup_admin(c)
        url = "/api/admin/integrations/home_assistant/entities"
        assert c.get(url).json() == {"available": False, "reason": "integration_not_configured", "entities": []}
        c.put("/api/admin/secrets", json={"home_assistant": {"url": "http://ha:8123", "token": "t"}}, headers=H)
        monkeypatch.setattr(httpx, "AsyncClient", FakeClient)
        r = c.get(url).json()
        assert r["available"] and [e["id"] for e in r["entities"]] == ["binary_sensor.a", "switch.b"]
        assert r["entities"][1] == {"id": "switch.b", "name": "B", "state": "on"}


def test_site_width_api(tmp_path):
    with make(tmp_path, config().model_dump(mode="json", exclude_none=True)) as c:
        url = "/api/admin/sites/home/width"
        assert c.put(url, json={"width": 640}, headers=H).status_code == 401
        setup_admin(c)
        assert c.put(url, json={"width": 640}, headers=H).json() == {"ok": True}
        view = c.get("/api/config").json()["view"]
        assert next(s for s in view["sites"] if s["id"] == "home")["width"] == 640
        assert c.put(url, json={"width": 50}, headers=H).status_code == 200  # clamped to 200
        assert next(s for s in c.get("/api/config").json()["config"]["sites"] if s["id"] == "home")["width"] == 200
        c.put(url, json={"width": None}, headers=H)
        assert "width" not in next(s for s in c.get("/api/config").json()["view"]["sites"] if s["id"] == "home")
        assert c.put("/api/admin/sites/nope/width", json={"width": 300}, headers=H).status_code == 404
