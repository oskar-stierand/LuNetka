"""A remote site that goes silent: an outage for a server that stays put, "unknown"
for a laptop that left; checks that work from anywhere keep their own result."""
import asyncio
import ipaddress
import json

import pytest

from backend import pollers, presence
from backend.pollers import result
from backend.schema import parse_config
from backend.store import Store, dump_config

I = ipaddress.IPv4Interface
LO = I("127.0.0.1/8")
SERVER = [I("192.168.0.10/24"), LO]          # the NAS at home, never in the cottage's network
CAFE = [I("172.16.1.5/22"), LO]
ON = result("online", "reachable", 20.0)
DOWN = result("down", "unreachable")
PING = {"type": "ping"}


def cfg(*extra):
    return parse_config({"version": 2, "sites": [{"id": "cottage", "name": "Cottage"}], "nodes": [
        {"id": "router", "name": "Router", "site": "cottage", "address": "192.168.254.1", "monitor": PING},
        {"id": "cam", "name": "Camera", "parent": "router", "address": "192.168.254.20", "monitor": PING},
        *({"parent": "router", "name": e["id"], **e} for e in extra)]})


def cycle(c, memory, nets, states, vpn=None):
    st = {n.id: dict(states.get(n.id, DOWN)) for n in c.nodes}

    async def ping(ip, timeout):
        return False, None

    asyncio.run(presence.apply(c, st, nets, ping=ping, memory=memory, vpn=vpn))
    return {k: v["state"] for k, v in st.items()}


def test_silent_remote_site_is_an_outage_for_a_server():
    c, m = cfg(), presence.Reached()
    assert cycle(c, m, SERVER, {"router": ON, "cam": ON}, vpn=True) == {"router": "online", "cam": "online"}
    assert cycle(c, m, SERVER, {}, vpn=True) == {"router": "down", "cam": "down"}
    # another network next to the old one (a new Docker app) is not a move
    assert cycle(c, m, [*SERVER, I("172.20.0.1/16")], {}, vpn=True)["router"] == "down"
    # a new address in the same network is not one either
    assert cycle(c, m, [I("192.168.0.77/24"), LO], {}, vpn=True)["router"] == "down"


def test_a_laptop_that_left_stays_silent():
    c, m = cfg(), presence.Reached()
    cycle(c, m, [I("192.168.254.50/24"), LO], {"router": ON})
    assert cycle(c, m, CAFE, {}) == {"router": "unknown", "cam": "unknown"}


def test_never_reached_is_unknown():
    assert cycle(cfg(), presence.Reached(), SERVER, {})["router"] == "unknown"


def test_tailscale_stopped_here_is_not_the_sites_outage():
    c, m = cfg({"id": "ts", "address": "100.70.1.1", "monitor": PING}), presence.Reached()
    cycle(c, m, SERVER, {"router": ON, "ts": ON}, vpn=True)
    assert set(cycle(c, m, SERVER, {}, vpn=False).values()) == {"unknown"}
    assert set(cycle(c, m, SERVER, {}, vpn=True).values()) == {"down"}
    # Tailscale no longer asked (its devices left the map): its absence means nothing
    assert cycle(c, m, SERVER, {}, vpn=None)["router"] == "down"


@pytest.mark.parametrize("node", [
    {"id": "x", "address": "8.8.4.4", "monitor": PING},
    {"id": "x", "address": "192.168.254.30", "monitor": {"type": "http", "url": "https://8.8.4.4/"}},
    {"id": "x", "address": "192.168.254.30", "monitor": {"type": "ping", "target": "100.70.1.1"}},
    {"id": "x", "address": "192.168.254.30", "tailscale": "100.70.1.1", "monitor": {"type": "tailscale"}},
    {"id": "x", "address": "192.168.254.30", "monitor": {"type": "home_assistant", "entity": "sensor.x"}},
])
def test_checks_that_work_from_anywhere(node):
    c = cfg(node)
    # an answer does not prove the local network is reachable: no false alerts away from home
    assert cycle(c, presence.Reached(), CAFE, {"x": ON}, vpn=True) == {
        "router": "unknown", "cam": "unknown", "x": "online"}
    # and a failure is a real finding wherever LuNetka is
    assert cycle(c, presence.Reached(), CAFE, {}, vpn=True)["x"] == "down"


def test_no_network_here_says_nothing_about_a_public_address():
    c = cfg({"id": "x", "address": "8.8.4.4", "monitor": PING})
    for nets in ([LO], [LO, I("169.254.3.4/16")], [LO, I("100.70.30.4/32")]):
        assert cycle(c, presence.Reached(), nets, {}, vpn=True)["x"] == "unknown"


@pytest.mark.parametrize("address,way", [
    ("192.168.1.1", "local"), ("fd12::1", "local"), ("fe80::1%en0", "local"), ("nas.local", "local"),
    ("NAS.lan.", "local"), ("100.70.1.1", "tailnet"), ("nas.tail1.ts.net", "tailnet"),
    ("fd7a:115c:a1e0::5", "tailnet"), ("8.8.4.4", "public"), ("2606:4700::1", "public"),
    ("nas", "name"), ("home.example.com", "name"),
])
def test_route(address, way):
    assert presence.route(cfg({"id": "x", "address": address, "monitor": PING}).node_map()["x"]) == way


def test_memory_file(tmp_path, monkeypatch):
    c, m = cfg(), presence.Reached(tmp_path)
    writes = []
    real = presence._atomic_write
    monkeypatch.setattr(presence, "_atomic_write", lambda *a: (writes.append(1), real(*a)))
    for _ in range(3):
        cycle(c, m, SERVER, {"router": ON}, vpn=True)
    assert len(writes) == 1  # only a change is written
    assert json.loads((tmp_path / "reached.json").read_text())["sites"] == {"cottage": ["192.168.0.0/24", "tailscale"]}
    assert cycle(c, presence.Reached(tmp_path), SERVER, {}, vpn=True)["router"] == "down"  # after a restart
    # a removed site is forgotten
    other = parse_config({"version": 2, "sites": [{"id": "new", "name": "New"}], "nodes": []})
    m.update(other, set(), SERVER, True)
    assert json.loads((tmp_path / "reached.json").read_text())["sites"] == {}


@pytest.mark.parametrize("text", ["", "{", "[]", '{"sites": []}', '{"sites": {"cottage": "x"}}', '{"sites": {"cottage": [1]}}'])
def test_broken_memory_file(tmp_path, text):
    (tmp_path / "reached.json").write_text(text)
    assert presence.Reached(tmp_path).sites == {}


def test_poll_loop_alerts_on_a_silent_site_after_a_restart(tmp_path, monkeypatch):
    """The whole cycle: Runtime keeps the memory in DATA_DIR and the alerts see "down"."""
    import httpx

    from backend.main import Runtime

    store = Store(tmp_path, tmp_path / "none.yaml")
    (tmp_path / "config.yaml").write_text(dump_config(cfg()))
    answer = {"r": ON}

    async def poll_node(n, ctx):
        return dict(answer["r"])

    async def nets():
        return SERVER

    async def no_arp():
        return {}

    monkeypatch.setattr(pollers, "poll_node", poll_node)
    monkeypatch.setattr(presence, "local_networks", nets)

    def poll():
        rt = Runtime(store, linkspeed_enabled=False)
        rt.read_arp = no_arp
        rt.reload()
        seen = []

        async def observe(c, status, **_):
            seen.append({k: v["state"] for k, v in status.items()})

        rt.alerts.observe = observe

        async def go():
            async with httpx.AsyncClient() as client:
                await rt.poll_once(pollers.PollContext(client=client, insecure_client=client))

        asyncio.run(go())
        return seen[0]

    assert poll() == {"router": "online", "cam": "online"}
    answer["r"] = DOWN
    assert poll() == {"router": "down", "cam": "down"}
