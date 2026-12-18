"""The `unifi` check: schema, poller (against a fake UDP responder that sends the
real nanoHD reply), reboot detection, reboot alerts and the history's "last reboot"."""
import asyncio
import json
from pathlib import Path

import httpx
import pytest

from backend import alerts as al
from backend import discovery, pollers
from backend.history import History
from backend.reboots import SLACK_S, RebootWatch
from backend.schema import ConfigError, parse_config
from backend.store import Secrets

NANOHD = bytes.fromhex((Path(__file__).parent / "fixtures" / "unifi_uap_nanohd.hex").read_text().strip())
NANOHD_UPTIME = 2891313  # seconds in the captured reply (~33.5 days)


def config(monitor=None, address="192.168.50.11", **alerts):
    return parse_config({
        "version": 2, "sites": [{"id": "s", "name": "Cottage"}],
        "nodes": [{"id": "ap", "type": "ap", "name": "Cabin AP nanoHD", "site": "s", "address": address,
                   "monitor": monitor or {"type": "unifi"}}],
        "alerts": alerts})


# ------------------------------------------------------------------ schema
def test_schema_unifi_monitor():
    m = config().nodes[0].monitor
    assert (m.type, m.target, m.timeout) == ("unifi", None, 2)
    m = config({"type": "unifi", "target": "10.0.0.2", "timeout": 1.5}).nodes[0].monitor
    assert (m.target, m.timeout) == ("10.0.0.2", 1.5)
    with pytest.raises(ConfigError) as e:
        config({"type": "unifi"}, address=None)
    assert e.value.issues[0]["code"] == "monitor_needs_target"
    assert config({"type": "unifi", "target": "10.0.0.2"}, address=None).nodes[0].monitor.target
    for bad in ({"type": "unifi", "timeout": 0}, {"type": "unifi", "timeout": 31}, {"type": "unifi", "port": 1}):
        with pytest.raises(ConfigError):
            config(bad)


def test_schema_reboot_alert_setting():
    assert config().alerts.reboot is True
    assert config(reboot=False).alerts.reboot is False


# ------------------------------------------------------------------ poller
def fake_responder(reply: bytes | None):
    """A UDP server on localhost that answers every packet with `reply` (None = silent)."""
    got = []

    class Responder(asyncio.DatagramProtocol):
        def connection_made(self, t):
            self.t = t

        def datagram_received(self, data, addr):
            got.append(data)
            if reply is not None:
                self.t.sendto(reply, addr)
    return Responder, got


def poll(monkeypatch, reply, monitor=None):
    async def main():
        proto, got = fake_responder(reply)
        t, _ = await asyncio.get_running_loop().create_datagram_endpoint(proto, local_addr=("127.0.0.1", 0))
        monkeypatch.setattr(discovery, "UNIFI_PORT", t.get_extra_info("sockname")[1])
        try:
            n = config(monitor or {"type": "unifi", "timeout": 0.4}, address="127.0.0.1").nodes[0]
            client = httpx.AsyncClient()
            async with client:
                res = await pollers.poll_node(n, pollers.PollContext(client=client, insecure_client=client))
        finally:
            t.close()
        return res, got
    return asyncio.run(main())


def test_poller_reply_is_online_with_data(monkeypatch):
    res, got = poll(monkeypatch, NANOHD)
    assert got == [discovery.UNIFI_PROBE]
    assert (res["state"], res["reason"]) == ("online", "unifi_up")
    assert res["params"] == {"model": "UAP-nanoHD", "short_model": "U7NHD", "hostname": "Cabin AP nanoHD",
                             "firmware": "BZ.mt7621_6.7.57+15670.260722.0519", "uptime": NANOHD_UPTIME}
    assert isinstance(res["latency_ms"], float) and 0 <= res["latency_ms"] < 400


def test_poller_no_reply_is_down(monkeypatch):
    res, got = poll(monkeypatch, None)
    assert (res["state"], res["reason"], res["latency_ms"]) == ("down", "unifi_no_reply", None)
    assert len(got) == 2  # one resend within the timeout


def test_poller_garbage_reply_is_down(monkeypatch):
    res, _ = poll(monkeypatch, b"\x02\x08\x00\x00hello")
    assert (res["state"], res["reason"]) == ("down", "unifi_no_reply")


def test_poller_uses_target_over_address(monkeypatch):
    res, got = poll(monkeypatch, NANOHD, {"type": "unifi", "target": "127.0.0.1", "timeout": 0.4})
    assert res["state"] == "online" and got


def test_scan_result_carries_firmware_and_uptime():
    assert discovery.unifi_summary(discovery.parse_unifi_reply(NANOHD)) == {
        "model": "UAP-nanoHD", "short_model": "U7NHD", "hostname": "Cabin AP nanoHD",
        "firmware": "BZ.mt7621_6.7.57+15670.260722.0519", "uptime": NANOHD_UPTIME}


# ------------------------------------------------------------------ reboot detection
def up(uptime):
    return {"state": "online", "reason": "unifi_up", "latency_ms": 3.0, "params": {"uptime": uptime}}


DOWN = {"state": "down", "reason": "unifi_no_reply", "latency_ms": None, "params": {}}
UNKNOWN = {"state": "unknown", "reason": "poll_error", "latency_ms": None, "params": {"error": "x"}}


def watch_run(seq, cfg=None, step=30.0, start_uptime=None):
    """Feed one status per cycle, `step` seconds apart; return the reboots per cycle."""
    cfg = cfg or config()
    w = RebootWatch()
    out = []
    for i, st in enumerate(seq):
        status = {"ap": dict(st)}
        found = w.update(cfg, status, now=1_800_000_000 + step * i, clock=100.0 + step * i)
        out.append(found)
        if found:
            assert status["ap"]["reboot"] == {k: v for k, v in found[0].items() if k != "node"}
        else:
            assert "reboot" not in status["ap"]
    return out


def test_reboot_uptime_drop_is_found():
    out = watch_run([up(1000), up(1030), up(45)])
    assert out[:2] == [[], []]
    # booted 45 s before the third check; it had been running 1060 - 45 s
    assert out[2] == [{"node": "ap", "at": 1_800_000_000 + 60 - 45, "previous_uptime": 1060 - 45}]


def test_growing_uptime_is_no_reboot():
    assert watch_run([up(NANOHD_UPTIME + 30 * i) for i in range(6)]) == [[]] * 6


def test_first_reply_is_only_a_baseline():
    assert watch_run([up(5)]) == [[]]


def test_clock_jitter_is_tolerated():
    # replies a few seconds early or late, the device's clock a bit slow over an hour
    seq = [up(1000), up(1030 - 4), up(1060 + 3), up(1090 - 25)]
    assert watch_run(seq) == [[]] * 4
    # but an uptime that went back by more than the slack is a reboot
    assert watch_run([up(1000), up(1030 - int(SLACK_S) - 1)])[1]
    # over a long gap, 1 % drift is fine too
    assert watch_run([up(10_000), up(10_000 + 86400 - 600)], step=86400) == [[], []]
    # uptime counted in whole seconds, the check exactly on time: equal is fine
    assert watch_run([up(100), up(130), up(160)]) == [[]] * 3


def test_short_gap_then_low_uptime_is_a_reboot():
    # one or two lost replies (fewer than alerts.failures = 3): never announced as down,
    # so the reboot is the only event
    out = watch_run([up(5000), DOWN, DOWN, up(20)])
    assert out[3] and out[3][0]["previous_uptime"] == 5000 + 90 - 20


def test_down_then_up_with_low_uptime_is_a_recovery_not_a_reboot():
    # down for alerts.failures checks: the Tracker sends "back online"; no reboot as well
    assert watch_run([up(5000), DOWN, DOWN, DOWN, up(20)]) == [[]] * 5
    # with failures = 5 the same gap is short again
    out = watch_run([up(5000), DOWN, DOWN, DOWN, up(20)], cfg=config(failures=5))
    assert out[4]
    # after the recovery the new uptime is the baseline: no reboot later on
    assert watch_run([up(5000), DOWN, DOWN, DOWN, up(20), up(50), up(80)]) == [[]] * 7


def test_unknown_results_carry_no_information():
    assert watch_run([up(1000), UNKNOWN, up(1060)]) == [[]] * 3
    assert watch_run([up(1000), UNKNOWN, up(10)])[2]


def test_wall_clock_jump_does_not_fake_a_reboot():
    cfg = config()
    w = RebootWatch()
    w.update(cfg, {"ap": up(1000)}, now=2_000_000_000, clock=50.0)
    assert w.update(cfg, {"ap": up(1030)}, now=2_000_000_000 + 7200, clock=80.0) == []


def test_changed_target_rebaselines():
    w = RebootWatch()
    w.update(config(), {"ap": up(100_000)}, now=1, clock=1)
    other = config({"type": "unifi", "target": "192.168.50.12"})
    assert w.update(other, {"ap": up(50)}, now=31, clock=31) == []


def test_other_monitors_are_ignored():
    cfg = config({"type": "ping"})
    w = RebootWatch()
    w.update(cfg, {"ap": up(1000)}, now=1, clock=1)
    assert w.update(cfg, {"ap": up(5)}, now=31, clock=31) == [] and not w.seen


# ------------------------------------------------------------------ alerts
def tracker_run(cfg, seq):
    """RebootWatch and Tracker together, as in the poll loop; returns event kinds per cycle."""
    w, tr, out = RebootWatch(), al.Tracker(), []
    for i, st in enumerate(seq):
        status = {"ap": dict(st)}
        w.update(cfg, status, now=1000 + 30 * i, clock=1000 + 30 * i)
        out.append([e.kind for e in tr.update(cfg, status, now=1000 + 30 * i)])
    return out


def test_reboot_alert_and_its_switch():
    seq = [up(5000), up(5030), up(10)]
    assert tracker_run(config(), seq) == [[], [], ["reboot"]]
    assert tracker_run(config(reboot=False), seq) == [[], [], []]


def test_outage_is_reported_once_as_down_and_back():
    seq = [up(5000), DOWN, DOWN, DOWN, up(20)]
    assert tracker_run(config(), seq) == [[], [], [], ["down"], ["up"]]
    # a short gap is not announced as down: only the reboot
    assert tracker_run(config(), [up(5000), DOWN, up(20)]) == [[], [], ["reboot"]]


def test_excluded_devices_do_not_alert_reboots():
    assert tracker_run(config(exclude=["ap"]), [up(5000), up(10)]) == [[], []]


def reboot_event(name="Cabin AP nanoHD"):
    st = {**up(10), "reboot": {"at": 1_800_000_050, "previous_uptime": 2_891_340}}
    return al.Event("reboot", "ap", name, "s", st, previous_uptime_s=2_891_340, rebooted_at=1_800_000_050)


def test_reboot_message_text():
    cfg = config()
    msg = al.render(cfg, "reboot", [reboot_event()])
    assert (msg.event, msg.title, msg.body) == ("reboot", "Cabin AP nanoHD restarted",
                                               "Cottage · Had been running for 33 d 11 h")
    many = al.render(cfg, "reboot", [reboot_event("A"), reboot_event("B")])
    assert (many.title, many.body) == ("2 devices restarted", "A, B")
    cs = al.render(parse_config({**config().model_dump(mode="json"), "language": "cs"}), "reboot", [reboot_event()])
    assert cs.title == "Cabin AP nanoHD – restart" and "33 d 11 h" in cs.body


def test_reboot_channel_payloads():
    sent = []

    def handler(request):
        sent.append(request)
        return httpx.Response(200)
    cfg = config(channels=["ntfy", "telegram", "home_assistant", "webhook"], ha_service="notify.mobile_app_x")
    secrets = Secrets(ha_url="http://ha:8123", ha_token="t", alerts={
        "ntfy": {"url": "https://ntfy.example/topic"}, "telegram": {"bot_token": "1:A", "chat_id": "5"},
        "webhook": {"url": "https://hooks.example/h"}})
    msg = al.render(cfg, "reboot", [reboot_event()])

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return [await al.send(ch, msg, cfg, secrets, client) for ch in cfg.alerts.channels]
    assert [r["reason"] for r in asyncio.run(go())] == ["alert_sent"] * 4
    ntfy, tg, ha, hook = (json.loads(r.content) for r in sent)
    text = ("Cabin AP nanoHD restarted", "Cottage · Had been running for 33 d 11 h")
    assert ntfy == {"topic": "topic", "title": text[0], "message": text[1],
                    "tags": ["arrows_counterclockwise"], "priority": 3}
    assert tg == {"chat_id": "5", "text": "\n".join(text)}
    assert ha == {"title": text[0], "message": text[1]}
    assert hook["event"] == "reboot" and hook["title"] == text[0]
    node = hook["nodes"][0]
    assert (node["id"], node["state"], node["reason"]) == ("ap", "online", "unifi_up")
    assert node["rebooted_at"] == 1_800_000_050 and node["previous_uptime_s"] == 2_891_340


def test_down_payload_has_no_reboot_fields():
    msg = al.render(config(), "down", [al.Event("down", "ap", "AP", "s", DOWN)])
    assert "rebooted_at" not in msg.webhook_payload()["nodes"][0]


def test_observe_sends_reboot_as_its_own_message(tmp_path):
    from backend.store import Store
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        return httpx.Response(200)
    store = Store(tmp_path)
    store.save_secrets(Secrets(alerts={"webhook": {"url": "https://hooks.example/h"}}))
    a = al.Alerts(store, client_factory=lambda v: httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    cfg = config(channels=["webhook"])

    async def go():
        await a.observe(cfg, {"ap": up(5000)})
        await a.observe(cfg, {"ap": {**up(10), "reboot": {"at": 5, "previous_uptime": 5020}}})
        await a.drain()
    asyncio.run(go())
    assert [m["event"] for m in sent] == ["reboot"]


# ------------------------------------------------------------------ history
def test_history_keeps_the_last_reboot(tmp_path):
    h = History(tmp_path)
    now = 1_800_000_000
    h.record({"ap": up(5000)}, now)
    h.record({"ap": {**up(10), "reboot": {"at": now + 20, "previous_uptime": 5020}}}, now + 30)
    h.record({"ap": {**up(10), "reboot": {"at": now + 100, "previous_uptime": 60}}}, now + 120)
    h.record({"ap": up(50)}, now + 150)
    h.flush()
    assert h.query("ap", "24h", now=now + 200)["last_reboot"] == {"at": now + 100, "previous_uptime": 60}
    assert h.query("other", "24h", now=now + 200)["last_reboot"] is None
    h.close()
    # kept as long as the hourly rows, then pruned
    h = History(tmp_path)
    h.prune(now + 91 * 86400)
    assert h.query("ap", "30d", now=now + 91 * 86400)["last_reboot"] is None
    h._close_writer()


def test_history_file_without_events_table(tmp_path):
    import sqlite3
    con = sqlite3.connect(tmp_path / "history.sqlite")
    con.executescript("CREATE TABLE nodes (id INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE);"
                      "CREATE TABLE samples (node INTEGER, ts INTEGER, state INTEGER, latency REAL);"
                      "CREATE TABLE hourly (node INTEGER, hour INTEGER, up INTEGER, down INTEGER, unknown INTEGER,"
                      " lat_sum REAL, lat_n INTEGER, lat_max REAL);"
                      "INSERT INTO nodes (key) VALUES ('ap');")
    con.close()
    assert History(tmp_path).query("ap", "24h")["last_reboot"] is None
