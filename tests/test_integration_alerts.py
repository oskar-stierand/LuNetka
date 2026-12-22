"""An integration that fails: its devices are "unknown", and that they are not watched is
reported once per integration (backend/pollers.py, presence.py, alerts.py)."""
import asyncio
import ipaddress

import httpx
import pytest

from backend import alerts as al
from backend import netlog, pollers, presence
from backend.pollers import result
from backend.schema import parse_config
from backend.store import Secrets, Store, dump_config

I = ipaddress.IPv4Interface
HOME = [I("192.168.0.10/24"), I("127.0.0.1/8")]
CAFE = [I("172.16.1.5/22"), I("127.0.0.1/8")]
URLS = {"home_assistant": "http://192.168.0.5:8123", "truenas": "https://192.168.0.9"}

OK = result("online", "entity_state", entity="switch.a", value="on")
GONE = result("unknown", "integration_unreachable", integration="home_assistant")
DENIED = result("unknown", "integration_unauthorized", integration="home_assistant")
MISSING = result("unknown", "entity_not_found", entity="switch.a")
PING_OK, PING_DOWN = result("online", "reachable"), result("down", "unreachable")


def cfg(**alerts):
    ha = lambda e: {"type": "home_assistant", "entity": e}  # noqa: E731
    return parse_config({"version": 2, "alerts": {"failures": 2, **alerts},
                         "sites": [{"id": "home", "name": "Home"}], "nodes": [
        {"id": "ha", "name": "HA box", "site": "home", "address": "192.168.0.5", "monitor": {"type": "ping"}},
        {"id": "a", "name": "Plug", "parent": "ha", "monitor": ha("switch.a")},
        {"id": "b", "name": "Pump", "parent": "ha", "monitor": ha("switch.b")}]})


def feed(c, seq, tracker=None, **kw):
    """seq: (a, b[, ha]) per cycle → [(kind, reason)] per cycle."""
    t = tracker or al.Tracker()
    out = []
    for i, (a, b, *ha) in enumerate(seq):
        ev = t.update(c, {"a": a, "b": b, "ha": ha[0] if ha else PING_OK}, now=1000 + 30 * i,
                      hosts={"home_assistant": "ha"}, **kw)
        out.append([(e.kind, e.status["reason"]) for e in ev])
    return out


# ------------------------------------------------------------------ checks
def poll(monitor, reply):
    def handler(request):
        if isinstance(reply, Exception):
            raise reply
        return reply

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            c = parse_config({"version": 2, "sites": [{"id": "s", "name": "S"}],
                              "nodes": [{"id": "n", "name": "N", "site": "s", "monitor": monitor}]})
            r = await pollers.poll_node(c.nodes[0], pollers.PollContext(
                client=client, insecure_client=client,
                secrets=Secrets(ha_url="http://ha", ha_token="t", truenas_url="http://nas", truenas_key="k")))
            return r["state"], r["reason"]

    return asyncio.run(go())


@pytest.mark.parametrize("reply,want", [
    (httpx.Response(200, json={"state": "on"}), ("online", "entity_state")),
    (httpx.Response(200, json={"state": "unavailable"}), ("down", "entity_state")),
    (httpx.Response(401), ("unknown", "integration_unauthorized")),
    (httpx.Response(403), ("unknown", "integration_unauthorized")),
    (httpx.Response(404), ("unknown", "entity_not_found")),
    (httpx.Response(502), ("unknown", "integration_unreachable")),
    (httpx.Response(503), ("unknown", "integration_unreachable")),
    (httpx.Response(200, text="<html>login"), ("unknown", "integration_unreachable")),
    (httpx.Response(200, json=[1]), ("unknown", "integration_unreachable")),
    (httpx.ConnectError("no"), ("unknown", "integration_unreachable")),
])
def test_home_assistant_errors(reply, want):
    assert poll({"type": "home_assistant", "entity": "switch.a"}, reply) == want


@pytest.mark.parametrize("reply,want", [
    (httpx.Response(401), ("unknown", "integration_unauthorized")),
    (httpx.Response(503), ("down", "http_status")),
    (httpx.ConnectError("no"), ("down", "integration_unreachable")),  # the device is the service
])
def test_truenas_errors(reply, want):
    assert poll({"type": "truenas"}, reply) == want


# ------------------------------------------------------------------ one report per integration
def test_reported_once_and_back():
    assert feed(cfg(), [(OK, OK), (GONE, GONE), (GONE, GONE), (GONE, GONE), (OK, OK), (OK, OK)]) == [
        [], [], [("integration_down", "integration_unreachable")], [], [("integration_up", None)], []]


def test_a_short_restart_and_a_partial_timeout_are_quiet():
    assert not any(feed(cfg(), [(OK, OK), (GONE, GONE), (OK, OK), (GONE, GONE), (GONE, OK), (GONE, GONE)]))


def test_no_silent_baseline_and_a_new_reason_is_news():
    assert feed(cfg(), [(DENIED, DENIED)] * 3) == [[], [("integration_down", "integration_unauthorized")], []]
    assert feed(cfg(), [(GONE, GONE)] * 2 + [(DENIED, DENIED)] * 2) == [
        [], [("integration_down", "integration_unreachable")], [], [("integration_down", "integration_unauthorized")]]


def test_recovery_off_and_excluded_devices():
    assert feed(cfg(recovery=False), [(GONE, GONE), (GONE, GONE), (OK, OK)])[2] == []
    assert not any(feed(cfg(exclude=["a", "b"]), [(GONE, GONE)] * 4))
    t = al.Tracker()
    c = cfg(exclude=["b"])
    t.update(c, {"a": GONE, "b": GONE, "ha": PING_OK})
    assert [d.node for d in t.update(c, {"a": GONE, "b": GONE, "ha": PING_OK})[0].devices] == ["a"]


def test_its_own_device_being_down_is_the_only_message():
    # the whole machine is off: one "down"; it boots and Home Assistant starts later: still quiet
    res = feed(cfg(), [(OK, OK), *[(GONE, GONE, PING_DOWN)] * 4, (GONE, GONE), (OK, OK)])
    assert res == [[], [], [("down", "unreachable")], [], [], [("up", "reachable")], []]
    # the machine is back but Home Assistant is not
    res = feed(cfg(), [(OK, OK), *[(GONE, GONE, PING_DOWN)] * 2, (GONE, GONE), (GONE, GONE)])
    assert res[-1] == [("integration_down", "integration_unreachable")]
    # a device left out of the alerts cannot stand in for the message
    res = feed(cfg(exclude=["ha"]), [(OK, OK), *[(GONE, GONE, PING_DOWN)] * 2])
    assert res[-1] == [("integration_down", "integration_unreachable")]


def test_out_of_reach_is_quiet_but_a_refused_key_is_not():
    assert not any(feed(cfg(), [(GONE, GONE)] * 4, away={"home_assistant"}))
    assert feed(cfg(), [(DENIED, DENIED)] * 2, away={"home_assistant"})[1]


def test_missing_entity():
    assert feed(cfg(), [(OK, OK), (MISSING, OK), (MISSING, OK), (MISSING, OK), (OK, OK)]) == [
        [], [], [("unwatched", "entity_not_found")], [], []]
    assert not any(feed(cfg(), [(MISSING, OK)] * 4))  # so when LuNetka started


# ------------------------------------------------------------------ out of reach or an outage?
def test_services_away():
    m = presence.Reached()
    away = lambda nets, url=URLS["home_assistant"], vpn=None: presence.services_away(  # noqa: E731
        {"home_assistant": url}, nets, m, vpn)
    assert away(HOME) == set() and away(None) == set()          # in its network / cannot be told
    assert away(CAFE) == {"home_assistant"}                     # never reached from there
    m.update(cfg(), {"@home_assistant"}, CAFE, None)
    assert away(CAFE) == set() and away([I("10.0.0.2/24")]) == {"home_assistant"}
    assert away(CAFE, "http://100.70.1.1:8123", True) == set()
    assert away(CAFE, "http://100.70.1.1:8123", False) == {"home_assistant"}
    assert away(CAFE, "https://8.8.4.4") == set() and away([I("127.0.0.1/8")], "https://8.8.4.4")
    assert away(CAFE, None) == set()


def test_service_host():
    assert presence.service_hosts(cfg(), URLS) == {"home_assistant": "ha"}
    assert presence.service_hosts(cfg(), {"home_assistant": "http://supervisor/core"}) == {}


def test_truenas_that_is_off():
    c = parse_config({"version": 2, "sites": [{"id": "home", "name": "Home"}], "nodes": [
        {"id": "nas", "name": "NAS", "site": "home", "address": "192.168.0.9", "monitor": {"type": "truenas"}}]})
    off = result("down", "integration_unreachable", integration="truenas")

    def state(nets, st, memory=None):
        s = {"nas": dict(st)}
        asyncio.run(presence.apply(c, s, nets, memory=memory, urls=URLS))
        return s["nas"]["state"]

    assert state(HOME, off) == "down"
    assert state(CAFE, off) == "unknown"   # a laptop on the road
    m = presence.Reached()
    state(CAFE, result("online", "truenas_up"), m)
    assert state(CAFE, off, m) == "down"   # a server that reached it from there


# ------------------------------------------------------------------ messages, log, the whole cycle
def test_messages_and_payload():
    c = cfg(language="cs")
    t = al.Tracker()
    t.update(c, {"a": GONE, "b": GONE, "ha": PING_OK}, now=1000)
    down = t.update(c, {"a": GONE, "b": GONE, "ha": PING_OK}, now=1030)
    up = t.update(c, {"a": OK, "b": OK, "ha": PING_OK}, now=1120)
    m = al.render(c, "integration_down", down)
    assert (m.title, m.body) == ("Home Assistant neodpovídá", "Nehlídaná zařízení: 2 (Plug, Pump)")
    p = m.webhook_payload()
    assert p["event"] == "integration_down" and [n["id"] for n in p["nodes"]] == ["a", "b"]
    assert p["integration"] == {"id": "home_assistant", "reason": "integration_unreachable", "duration_s": None}
    m = al.render(c, "integration_up", up)
    assert (m.title, m.body) == ("Home Assistant zase odpovídá", "Výpadek trval 2 min")
    gone = al.Event("unwatched", "a", "Plug", "home", MISSING)
    m = al.render(c, "unwatched", [gone])
    assert (m.title, m.body) == ("Plug se nehlídá", "Home · Home Assistant nemá entitu switch.a")
    assert [(e["kind"], e["node"], e["params"]) for e in netlog.state_entries([*down, *up, gone])] == [
        ("integration_down", None, {"integration": "home_assistant", "reason": "integration_unreachable", "count": 2}),
        ("integration_up", None, {"integration": "home_assistant", "duration_s": 120}),
        ("unwatched", "a", {"name": "Plug", "reason": "entity_not_found", "entity": "switch.a"})]


def test_poll_loop_sends_one_message(tmp_path, monkeypatch):
    from backend.main import Runtime

    store = Store(tmp_path, tmp_path / "none.yaml")
    (tmp_path / "config.yaml").write_text(dump_config(cfg(channels=["webhook"])))
    store.save_secrets(Secrets(ha_url=URLS["home_assistant"], ha_token="t", alerts={"webhook": {"url": "http://hook"}}))
    sent, now = [], {"ha": OK}

    async def poll_node(n, ctx):
        return dict(PING_OK if n.id == "ha" else now["ha"])

    async def nets():
        return CAFE  # not in its network: only the memory tells an outage from being away

    async def no_arp():
        return {}

    def hook(request):
        import json
        sent.append(json.loads(request.content))
        return httpx.Response(200)

    monkeypatch.setattr(pollers, "poll_node", poll_node)
    monkeypatch.setattr(presence, "local_networks", nets)
    rt = Runtime(store, linkspeed_enabled=False)
    rt.read_arp = no_arp
    rt.alerts.client_factory = lambda verify: httpx.AsyncClient(transport=httpx.MockTransport(hook))
    rt.reload()

    async def go():
        async with httpx.AsyncClient() as client:
            for st in (OK, GONE, GONE, GONE, OK):
                now["ha"] = st
                await rt.poll_once(pollers.PollContext(client=client, insecure_client=client))
                await rt.alerts.drain()

    asyncio.run(go())
    rt.history.flush()
    assert [m["event"] for m in sent] == ["integration_down", "integration_up"]
    assert [e["kind"] for e in reversed(rt.history.changes()["entries"])] == ["integration_down", "integration_up"]
    rt.history.close()
