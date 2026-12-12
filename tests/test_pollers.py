import asyncio

import httpx

from backend import pollers
from backend.schema import parse_config
from backend.store import Secrets


def node(monitor, address="10.0.0.5"):
    cfg = parse_config({"version": 2, "sites": [{"id": "s", "name": "S"}],
                        "nodes": [{"id": "n", "name": "N", "site": "s",
                                   "address": address, "monitor": monitor}]})
    return cfg.nodes[0]


def ctx(handler=None, secrets=None, tailscale=None):
    transport = httpx.MockTransport(handler or (lambda r: httpx.Response(200)))
    client = httpx.AsyncClient(transport=transport)
    return pollers.PollContext(client=client, insecure_client=client,
                               secrets=secrets or Secrets(), tailscale=tailscale)


def run(n, c):
    return asyncio.run(pollers.poll_node(n, c))


def test_static_node():
    cfg = parse_config({"version": 2, "sites": [{"id": "s", "name": "S"}],
                        "nodes": [{"id": "n", "name": "N", "site": "s"}]})
    r = run(cfg.nodes[0], ctx())
    assert (r["state"], r["reason"]) == ("static", "static") and "updated" in r


def test_http_online_and_down():
    r = run(node({"type": "http", "url": "http://x/"}), ctx(lambda q: httpx.Response(204)))
    assert (r["state"], r["reason"], r["params"]) == ("online", "http_status", {"status": 204})
    r = run(node({"type": "http", "url": "http://x/"}), ctx(lambda q: httpx.Response(503)))
    assert r["state"] == "down"


def test_http_unreachable():
    def boom(q):
        raise httpx.ConnectError("no route")
    r = run(node({"type": "http", "url": "http://x/"}), ctx(boom))
    assert (r["state"], r["reason"]) == ("down", "unreachable")


def test_home_assistant_needs_credentials():
    r = run(node({"type": "home_assistant", "entity": "sensor.x"}), ctx())
    assert r["reason"] == "integration_not_configured"
    assert r["params"] == {"integration": "home_assistant"}


def test_home_assistant_entity_state():
    seen = {}

    def handler(q):
        seen["auth"] = q.headers["authorization"]
        seen["url"] = str(q.url)
        return httpx.Response(200, json={"state": "off"})
    s = Secrets(ha_url="http://ha:8123/", ha_token="tok")
    r = run(node({"type": "home_assistant", "entity": "switch.pump"}), ctx(handler, s))
    assert seen == {"auth": "Bearer tok", "url": "http://ha:8123/api/states/switch.pump"}
    assert (r["state"], r["reason"], r["params"]) == (
        "down", "entity_state", {"entity": "switch.pump", "value": "off"})


def test_truenas_up():
    s = Secrets(truenas_url="https://nas", truenas_key="k")
    r = run(node({"type": "truenas", "verify_tls": False}),
            ctx(lambda q: httpx.Response(200, json={"version": "TrueNAS-25.10.8"}), s))
    assert (r["state"], r["reason"], r["params"]) == ("online", "truenas_up", {"version": "TrueNAS-25.10.8"})


def test_tailscale_lookup():
    ts = pollers.TailscaleCache()
    ts.load_status({
        "Self": {"HostName": "nas", "TailscaleIPs": ["100.1.1.1"]},
        "Peer": {
            "a": {"HostName": "Laptop", "DNSName": "laptop.tail.ts.net.", "Online": True,
                  "Relay": "fra", "TailscaleIPs": ["100.1.1.2"]},
            "b": {"HostName": "phone", "Online": True, "Relay": "", "CurAddr": "1.2.3.4:41641",
                  "TailscaleIPs": ["100.1.1.3"]},
            "c": {"HostName": "old", "Online": False, "TailscaleIPs": ["100.1.1.4"]},
        },
    })
    c = ctx(tailscale=ts)
    mon = {"type": "tailscale"}
    assert run(node(mon, "100.1.1.1"), c)["reason"] == "tailscale_direct"
    r = run(node(mon, "laptop"), c)
    assert (r["reason"], r["params"]) == ("tailscale_relay", {"relay": "fra"})
    assert run(node(mon, "laptop.tail.ts.net"), c)["state"] == "online"
    assert run(node(mon, "100.1.1.3"), c)["reason"] == "tailscale_direct"
    assert run(node(mon, "100.1.1.4"), c)["state"] == "down"
    assert run(node(mon, "100.9.9.9"), c)["reason"] == "peer_not_found"


def test_tailscale_unavailable():
    ts = pollers.TailscaleCache()
    ts.available, ts.error = False, ("tailscale_cli_missing", {})
    r = run(node({"type": "tailscale"}), ctx(tailscale=ts))
    assert (r["state"], r["reason"]) == ("unknown", "tailscale_cli_missing")


def test_tcp_ping_to_closed_port_is_down():
    r = run(node({"type": "ping", "port": 1, "timeout": 0.5}, "127.0.0.1"), ctx())
    assert (r["state"], r["reason"]) == ("down", "unreachable")


def test_crashing_poller_is_contained(monkeypatch):
    async def broken(*a):
        raise RuntimeError("kaboom")
    monkeypatch.setitem(pollers.POLLERS, "http", broken)
    r = run(node({"type": "http", "url": "http://x/"}), ctx())
    assert (r["state"], r["reason"], r["params"]) == ("unknown", "poll_error", {"error": "kaboom"})


def test_ping_timeout_units(monkeypatch):
    monkeypatch.setattr(pollers.sys, "platform", "linux")
    assert pollers._ping_cmd("h", 2) == ["ping", "-c", "1", "-W", "2", "h"]
    monkeypatch.setattr(pollers.sys, "platform", "darwin")
    assert pollers._ping_cmd("h", 2) == ["ping", "-c", "1", "-W", "2000", "h"]
