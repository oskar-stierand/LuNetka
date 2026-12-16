import asyncio
import json
import re

import httpx
import pytest
import yaml

from backend import alerts as al
from backend.schema import LANGUAGES, ConfigError, parse_config
from backend.store import Secrets, Store, dump_config

from .test_admin_api import H, make, setup_admin
from .test_config import minimal

ON = {"state": "online", "reason": "reachable", "params": {}, "latency_ms": 1.0}
OFF = {"state": "down", "reason": "unreachable", "params": {}, "latency_ms": None}
UNK = {"state": "unknown", "reason": "integration_unreachable", "params": {}, "latency_ms": None}


def cfg_with(**alerts):
    data = minimal()
    data["nodes"].append({"id": "pc", "type": "desktop", "name": "PC", "parent": "router",
                          "address": "192.168.1.20", "monitor": {"type": "ping"}})
    data["alerts"] = alerts
    return parse_config(data)


def run(tracker, cfg, seq, node="router"):
    """Feed states for one node (others online); return (kind, node) per cycle."""
    out = []
    for i, st in enumerate(seq):
        status = {"router": ON, "pc": ON, "net": {"state": "static"}, "nas": {"state": "static"}}
        status[node] = st
        out.append([(e.kind, e.node) for e in tracker.update(cfg, status, now=1000 + 30 * i)])
    return out


# ------------------------------------------------------------------ state machine
def test_down_only_after_n_failures_and_recovery():
    t = al.Tracker()
    cfg = cfg_with(failures=3)
    res = run(t, cfg, [ON, OFF, OFF, OFF, OFF, ON, ON])
    assert res == [[], [], [], [("down", "router")], [], [("up", "router")], []]


def test_flapping_does_not_alert():
    t = al.Tracker()
    res = run(t, cfg_with(failures=3), [ON, OFF, OFF, ON, OFF, OFF, ON, OFF])
    assert all(r == [] for r in res)


def test_unknown_neither_counts_nor_resets():
    t = al.Tracker()
    res = run(t, cfg_with(failures=3), [ON, OFF, UNK, OFF, UNK, OFF])
    assert res[-1] == [("down", "router")] and sum(map(len, res)) == 1


def test_startup_baseline_is_silent():
    t = al.Tracker()
    # down from the very first poll: no "down", and the recovery is silent too
    res = run(t, cfg_with(failures=1), [OFF, OFF, OFF, ON, OFF])
    assert res == [[], [], [], [], [("down", "router")]]


def test_recovery_can_be_turned_off():
    t = al.Tracker()
    res = run(t, cfg_with(failures=1, recovery=False), [ON, OFF, ON])
    assert res == [[], [("down", "router")], []]


def test_static_and_excluded_nodes_never_alert():
    t = al.Tracker()
    cfg = cfg_with(failures=1, exclude=["pc", "gone"])
    res = run(t, cfg, [ON, OFF, OFF], node="pc")
    assert all(r == [] for r in res)
    assert set(t.tracks) == {"router"}


def test_changed_monitor_rebaselines_but_unchanged_nodes_keep_state():
    t = al.Tracker()
    cfg = cfg_with(failures=2)
    run(t, cfg, [ON, OFF])           # router: 1 failure so far
    data = cfg.model_dump(mode="json")
    data["nodes"][3]["address"] = "192.168.1.21"  # pc's check changed
    data["title"] = "Renamed"
    cfg2 = parse_config(data)
    both_down = {"router": OFF, "pc": OFF}
    assert [(e.kind, e.node) for e in t.update(cfg2, both_down, now=2000)] == [("down", "router")]
    assert t.update(cfg2, both_down, now=2030) == []   # pc was re-baselined as down: silent


def test_duration_and_grouped_messages():
    t = al.Tracker()
    cfg = cfg_with(failures=1)
    t.update(cfg, {"router": ON, "pc": ON}, now=0)
    ev = t.update(cfg, {"router": OFF, "pc": OFF}, now=60)
    msg = al.render(cfg, "down", ev)
    assert msg.title == "2 devices are down" and msg.body == "Router, PC"
    ev = t.update(cfg, {"router": ON, "pc": OFF}, now=60 + 3 * 3600 + 300)
    msg = al.render(cfg, "up", ev)
    assert msg.title == "Router is back online"
    assert msg.body == "Home · Down for 3 h 5 min"


def test_message_language():
    cfg = cfg_with(failures=1, language="cs")
    ev = [al.Event("down", "router", "Router", "home", OFF)]
    assert al.render(cfg, "down", ev).title == "Router nefunguje"
    cfg = parse_config({**minimal(), "language": "de"})
    assert al.render(cfg, "down", ev).title == "Router ist ausgefallen"


def test_every_language_has_every_template():
    assert set(al.TEXTS) == set(LANGUAGES)
    ph = lambda s: sorted(re.findall(r"\{(\w+)\}", s))  # noqa: E731
    for lang, tx in al.TEXTS.items():
        assert tx.keys() == al.TEXTS["en"].keys(), lang
        for k, v in tx.items():
            assert ph(v) == ph(al.TEXTS["en"][k]), (lang, k)


def test_format_duration():
    assert [al.format_duration(s) for s in (5, 59, 60, 3599, 3600, 7260, 86400, 90000)] == [
        "5 s", "59 s", "1 min", "59 min", "1 h", "2 h 1 min", "1 d", "1 d 1 h"]


# ------------------------------------------------------------------ schema
def test_alert_settings_schema():
    cfg = parse_config(minimal())
    assert cfg.alerts.channels == [] and cfg.alerts.failures == 3
    assert "alerts" not in dump_config(cfg)          # old configs stay as they were
    cfg = cfg_with(channels=["ntfy"], failures=5)
    assert yaml.safe_load(dump_config(cfg))["alerts"] == {"channels": ["ntfy"], "failures": 5}
    with pytest.raises(ConfigError) as e:
        cfg_with(channels=["home_assistant"])
    assert [i["code"] for i in e.value.issues] == ["alert_ha_service_missing"]
    with pytest.raises(ConfigError):
        cfg_with(channels=["sms"])
    with pytest.raises(ConfigError):
        cfg_with(failures=0)
    assert cfg_with(channels=["home_assistant"], ha_service="notify.mobile_app_x").alerts.ha_service


# ------------------------------------------------------------------ channels
def capture():
    sent = []

    def handler(request: httpx.Request):
        sent.append(request)
        return httpx.Response(200, json={"ok": True})
    return sent, (lambda verify: httpx.AsyncClient(transport=httpx.MockTransport(handler)))


SECRETS = Secrets(ha_url="http://ha:8123/", ha_token="ha-tok", alerts={
    "ntfy": {"url": "https://ntfy.example/alerts-xyz", "token": "tk_1"},
    "telegram": {"bot_token": "123:ABC", "chat_id": "-100"},
    "webhook": {"url": "https://hooks.example/h/secret"},
})


def test_channel_payloads():
    sent, factory = capture()
    cfg = cfg_with(failures=1, channels=["ntfy", "telegram", "home_assistant", "webhook"],
                   ha_service="notify.mobile_app_x")
    msg = al.render(cfg, "down", [al.Event("down", "router", "Router", "home", OFF)])

    async def go():
        async with factory(True) as client:
            return [await al.send(ch, msg, cfg, SECRETS, client) for ch in cfg.alerts.channels]
    results = asyncio.run(go())
    assert [r["reason"] for r in results] == ["alert_sent"] * 4
    ntfy, tg, ha, hook = sent
    assert str(ntfy.url) == "https://ntfy.example/" and ntfy.headers["authorization"] == "Bearer tk_1"
    assert json.loads(ntfy.content) == {"topic": "alerts-xyz", "title": "Router is down", "message": "Home",
                                        "tags": ["red_circle"], "priority": 4}
    assert str(tg.url) == "https://api.telegram.org/bot123:ABC/sendMessage"
    assert json.loads(tg.content) == {"chat_id": "-100", "text": "Router is down\nHome"}
    assert str(ha.url) == "http://ha:8123/api/services/notify/mobile_app_x"
    assert ha.headers["authorization"] == "Bearer ha-tok"
    assert json.loads(ha.content) == {"title": "Router is down", "message": "Home"}
    body = json.loads(hook.content)
    assert body["event"] == "down" and body["nodes"][0]["id"] == "router" and body["nodes"][0]["state"] == "down"


@pytest.mark.parametrize("code,reason", [(401, "alert_unauthorized"), (400, "alert_rejected"), (None, "alert_unreachable")])
def test_channel_errors(code, reason):
    def handler(request):
        if code is None:
            raise httpx.ConnectError("nope")
        return httpx.Response(code)
    cfg = cfg_with(channels=["webhook"])

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await al.send("webhook", al.render_test(cfg), cfg, SECRETS, client)
    assert asyncio.run(go())["reason"] == reason


def test_not_configured_channel():
    cfg = cfg_with(channels=["telegram"])

    async def go():
        async with httpx.AsyncClient() as client:
            return await al.send("telegram", al.render_test(cfg), cfg, Secrets(), client)
    assert asyncio.run(go()) == {"state": "unknown", "reason": "alert_not_configured", "latency_ms": None, "params": {}}


def test_ntfy_target():
    assert al._ntfy_target("ntfy.sh/topic") == ("https://ntfy.sh/", "topic")
    assert al._ntfy_target("https://my.host/ntfy/topic/") == ("https://my.host/ntfy", "topic")
    assert al._ntfy_target("https://ntfy.sh") is None


def test_observe_sends_in_background(tmp_path):
    store = Store(tmp_path)
    store.save_secrets(SECRETS)
    sent, factory = capture()
    a = al.Alerts(store, client_factory=factory)
    cfg = cfg_with(failures=2, channels=["ntfy", "webhook"])

    async def go():
        for st in (ON, OFF, OFF, OFF, ON):
            await a.observe(cfg, {"router": st, "pc": ON})
            await a.drain()
    asyncio.run(go())
    titles = [json.loads(r.content)["title"] for r in sent]
    assert titles == ["Router is down", "Router is down", "Router is back online", "Router is back online"]
    assert a.last["ntfy"]["reason"] == "alert_sent"


def test_observe_without_channels_sends_nothing(tmp_path):
    sent, factory = capture()
    a = al.Alerts(Store(tmp_path), client_factory=factory)
    cfg = cfg_with(failures=1)

    async def go():
        for st in (ON, OFF, ON):
            await a.observe(cfg, {"router": st, "pc": ON})
        await a.drain()
    asyncio.run(go())
    assert sent == []


# ------------------------------------------------------------------ admin API
def test_alert_secrets_masked_and_merged(tmp_path):
    with make(tmp_path, minimal()) as c:
        setup_admin(c)
        r = c.put("/api/admin/secrets", headers=H, json={"alerts": {
            "ntfy": {"url": "https://ntfy.sh/t1", "token": "tk_secret"},
            "telegram": {"bot_token": "123:SECRET", "chat_id": "42"},
            "webhook": {"url": "https://hooks.example/abc/SECRET"}}})
        assert r.status_code == 200
        view = c.get("/api/admin/secrets").json()
        assert "SECRET" not in json.dumps(view) and "tk_secret" not in json.dumps(view)
        assert view["alerts"] == {"ntfy": {"url": "https://ntfy.sh/t1", "token_set": True},
                                  "telegram": {"chat_id": "42", "bot_token_set": True},
                                  "webhook": {"url_set": True, "url_hint": "https://hooks.example/…"}}
        # other integrations are untouched, null keeps, "" clears
        c.put("/api/admin/secrets", headers=H, json={"home_assistant": {"url": "http://ha"}})
        c.put("/api/admin/secrets", headers=H, json={"alerts": {"ntfy": {"token": ""}, "telegram": {"chat_id": None}}})
        view = c.get("/api/admin/secrets").json()["alerts"]
        assert view["ntfy"] == {"url": "https://ntfy.sh/t1", "token_set": False}
        assert view["telegram"] == {"chat_id": "42", "bot_token_set": True}
        raw = yaml.safe_load((tmp_path / "secrets.yaml").read_text())
        assert raw["alerts"]["webhook"]["url"].endswith("SECRET") and raw["home_assistant"]["url"] == "http://ha"
        assert (tmp_path / "secrets.yaml").stat().st_mode & 0o777 == 0o600


def test_alert_test_endpoint_uses_typed_values(tmp_path, monkeypatch):
    sent, factory = capture()
    with make(tmp_path, minimal()) as c:
        setup_admin(c)
        c.app.state.runtime.alerts.client_factory = factory
        r = c.post("/api/admin/alerts/test", headers=H, json={"channel": "ntfy"})
        assert r.json()["reason"] == "alert_not_configured"
        r = c.post("/api/admin/alerts/test", headers=H, json={
            "channel": "ntfy", "alerts": {"language": "cs"},
            "secrets": {"ntfy": {"url": "https://ntfy.sh/typed", "token": ""}}})
        assert r.json()["reason"] == "alert_sent"
        body = json.loads(sent[0].content)
        assert body["topic"] == "typed" and body["title"] == "LuNetka – test"
        assert "authorization" not in sent[0].headers
        assert c.post("/api/admin/alerts/test", headers=H, json={"channel": "sms"}).status_code == 400
        r = c.post("/api/admin/alerts/test", headers=H, json={"channel": "ntfy", "alerts": {"failures": 0}})
        assert r.status_code == 422


def test_save_config_with_alerts(tmp_path):
    with make(tmp_path, minimal()) as c:
        setup_admin(c)
        data = minimal(alerts={"channels": ["webhook"], "failures": 4, "exclude": ["router"]})
        assert c.put("/api/admin/config", headers=H, json=data).status_code == 200
        assert c.get("/api/admin/config").json()["config"]["alerts"]["failures"] == 4
        r = c.put("/api/admin/config", headers=H, json=minimal(alerts={"channels": ["home_assistant"]}))
        assert r.status_code == 422 and r.json()["issues"][0]["code"] == "alert_ha_service_missing"
