"""Devices that leave the network: a phone that is out is not an outage (backend/absence.py)."""
from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend import alerts, netlog, pollers
from backend.absence import ABSENT_AFTER, AbsenceBook, leaves, public_status, recorded
from backend.main import create_app
from backend.schema import LEAVING_TYPES, Node, parse_config
from backend.store import Store

MAC, T, DAY = "0a:11:22:33:44:55", 1_800_000_000.0, 86400
UP, DOWN = ("online", "reachable"), ("down", "unreachable")


def cfg(phone=None, **top):
    ping = {"type": "ping"}
    return parse_config({"version": 2, "refresh_seconds": 60, "sites": [{"id": "home", "name": "Home"}], "nodes": [
        {"id": "net", "type": "internet", "name": "Internet", "site": "home", "address": "8.8.8.8", "monitor": ping},
        {"id": "router", "type": "router", "name": "Router", "parent": "net", "address": "192.168.1.1", "monitor": ping},
        {"id": "ap", "type": "ap", "name": "AP", "parent": "router", "address": "192.168.1.2", "monitor": ping},
        {"id": "phone", "type": "phone", "name": "Phone", "parent": "ap", "address": "192.168.1.31", "mac": MAC,
         "monitor": ping, **(phone or {})},
        {"id": "nas", "type": "nas", "name": "NAS", "parent": "router", "address": "192.168.1.10", "monitor": ping}],
        **top})


class Clock:
    def __init__(self, book, c):
        self.book, self.c, self.now, self.log = book, c, T, []

    def run(self, seconds=60, lists=(), extra=None, **states):
        """Poll for `seconds`, every minute (days: every hour); the last status."""
        step = 60 if seconds < DAY else 3600
        c = self.c.model_copy(update={"refresh_seconds": step})
        end = self.now + seconds
        while self.now < end:
            self.now += step
            st = {n.id: pollers.result(*states.get(n.id, UP)) for n in self.c.nodes}
            for nid, x in (extra or {}).items():
                st[nid].update(x)
            self.log += self.book.update(c, st, {}, lists, self.now)
        return st


@pytest.fixture
def clock(tmp_path):
    k = Clock(AbsenceBook(tmp_path), cfg())
    k.run()
    return k


def test_who_leaves():
    n = lambda **k: Node(id="x", name="X", site="h", **({"type": "phone", "monitor": {"type": "ping"}} | k))  # noqa: E731
    assert leaves(n()) and leaves(n(type="laptop")) and not leaves(n(type="nas")) and leaves(n(type="nas", may_leave=True))
    assert not leaves(n(may_leave=False)) and not leaves(n(always_on=True)) and not leaves(n(monitor=None))
    js = (Path(__file__).parent.parent / "frontend/src/lib/wizard.js").read_text()
    assert re.findall(r"'(\w+)'", re.search(r"LEAVING_TYPES = \[(.*?)\]", js).group(1)) == list(LEAVING_TYPES)


def test_a_phone_that_left_is_not_an_outage(clock):
    left = clock.now
    st = clock.run(60, phone=DOWN, nas=DOWN)
    assert (st["phone"]["state"], st["phone"]["reason"]) == ("unknown", "not_answering") and "absent" not in st["phone"]
    assert st["nas"]["state"] == "down"
    st = clock.run(ABSENT_AFTER, phone=DOWN)
    assert (st["phone"]["state"], st["phone"]["reason"]) == ("unknown", "absent")
    assert st["phone"]["absent"] == {"last": left, "asked": None}
    assert "phone" not in recorded(st) and "nas" in recorded(st)
    assert clock.run(phone=UP)["phone"]["reason"] == "reachable" and clock.log == []


def test_no_alert_and_no_log_entry():
    c, tr = cfg(), alerts.Tracker(log_all=True)
    k, events = Clock(AbsenceBook(), c), []
    for state in (UP, *[DOWN] * 20, UP):
        events += tr.update(c, k.run(phone=state), k.now)
    assert events == [] and k.log == []


def test_an_answer_with_an_error_or_a_new_address_stays_an_outage(clock):
    for reason in ("http_status", "address_moved"):
        st = clock.run(3600, phone=("down", reason))
        assert (st["phone"]["state"], st["phone"]["reason"]) == ("down", reason)


def test_someone_else_at_the_address_then_absent(clock):
    st = clock.run(60, phone=("unknown", "other_device"))
    assert st["phone"]["reason"] == "other_device"
    assert clock.run(600, phone=("unknown", "other_device"))["phone"]["reason"] == "absent"


def test_away_from_the_site_does_not_count(clock):
    st = clock.run(DAY, phone=("unknown", "away_from_site"))
    assert st["phone"]["reason"] == "away_from_site"
    assert clock.run(60, phone=DOWN)["phone"]["reason"] == "not_answering"


def test_when_the_access_point_is_down_nobody_left(clock):
    st = clock.run(3600, phone=DOWN, ap=DOWN)
    assert (st["phone"]["reason"], st["phone"]["params"]) == ("parent_down", {"name": "AP"})
    # the phone gets time to connect again
    assert clock.run(60, phone=DOWN)["phone"]["reason"] == "not_answering"
    # a router that never answers a ping, but the NAS behind it does: not its fault
    assert clock.run(3600, phone=DOWN, router=DOWN)["phone"]["reason"] == "absent"
    # an internet outage does not explain a silent phone either
    assert clock.run(60, phone=DOWN, net=DOWN)["phone"]["reason"] == "absent"


def test_a_client_list_shows_it_is_here(clock):
    left = clock.now
    row = lambda kind="uplink": [{"kind": kind, "mac": MAC, "ip": None}]  # noqa: E731
    # read too soon after the last answer: the list may not know yet
    assert clock.run(600, phone=DOWN, lists=[(left + 60, row())])["phone"]["reason"] == "absent"
    # a router's ARP table remembers for hours
    assert clock.run(60, phone=DOWN, lists=[(clock.now, row("arp"))])["phone"]["reason"] == "absent"
    read = clock.now
    st = clock.run(60, phone=DOWN, lists=[(read, row())])["phone"]
    assert (st["state"], st["reason"], st["latency_ms"]) == ("online", "in_client_list", None)
    assert clock.book.records["phone"].last == read


def test_one_question_after_two_weeks(clock, tmp_path):
    assert clock.run(13 * DAY, phone=DOWN)["phone"]["reason"] == "absent" and not clock.log
    st = clock.run(2 * DAY, phone=DOWN)["phone"]
    assert st["reason"] == "absent_long" and st["state"] == "unknown"
    assert [(e["kind"], e["node"], e["params"]["days"]) for e in clock.log] == [("absent_long", "phone", 14)]
    assert clock.log[0]["params"]["asked"] == st["absent"]["asked"]
    # after a restart the question still waits; "keep" is valid until the phone comes back
    clock.book = AbsenceBook(tmp_path)
    assert clock.book.waiting("phone") and clock.book.keep("phone") and not clock.book.keep("phone")
    st = clock.run(30 * DAY, phone=DOWN)["phone"]
    assert st["reason"] == "absent_long" and st["absent"]["asked"] is None and len(clock.log) == 1
    clock.run()
    clock.run(15 * DAY, phone=DOWN)
    assert len(clock.log) == 2


def test_the_limit_can_be_set_and_only_watched_time_counts(tmp_path):
    k = Clock(AbsenceBook(tmp_path), cfg(absent_days=2))
    k.run(3600)
    k.run(DAY, phone=DOWN)
    k.now += 30 * DAY   # this machine was off
    k.run(DAY // 2, phone=DOWN)
    assert not k.log
    k.run(DAY, phone=DOWN)
    assert k.log[0]["params"]["days"] == 2


def test_a_phone_online_in_tailscale_is_not_asked_about(clock):
    ts = {"phone": {"tailscale": {"state": "online"}}}
    assert clock.run(20 * DAY, phone=DOWN, extra=ts)["phone"]["reason"] == "absent" and not clock.log


def test_visitors_do_not_see_how_long(clock):
    st = clock.run(15 * DAY, phone=DOWN)
    seen = public_status(st)
    assert seen["phone"]["reason"] == "absent" and "absent" not in seen["phone"]
    assert "absent" in st["phone"] and seen["nas"] == st["nas"]


def test_a_broken_file_is_ignored(tmp_path):
    (tmp_path / "absence.json").write_text(json.dumps({"nodes": {"phone": {"last": "x", "gone": None, "absent": 1, "z": 1}, "a": 3}}))
    assert AbsenceBook(tmp_path).records["phone"].last is None
    (tmp_path / "absence.json").write_text("{")
    assert AbsenceBook(tmp_path).records == {}


def test_api(tmp_path, monkeypatch):
    store = Store(tmp_path)
    c0 = cfg()
    c0.nodes.append(Node(id="watch", type="other", name="Watch", parent="phone"))
    store.save(c0)
    book = AbsenceBook(tmp_path)
    k = Clock(book, c0)
    k.run()
    k.run(15 * DAY, phone=DOWN)
    book.save()
    with TestClient(create_app(store, start_polling=False)) as c:
        rt = c.app.state.runtime

        async def detail(host, timeout):
            return host != "192.168.1.31", 1.0, False

        async def none():
            return {}
        monkeypatch.setattr(pollers, "_icmp_ping_detail", detail)
        rt.read_arp = none
        rt.addresses.enabled = False
        poll = lambda: asyncio.run(rt.poll_once(pollers.PollContext(client=None, insecure_client=None)))  # noqa: E731
        poll()
        st = c.get("/api/status").json()["phone"]
        if st["reason"] == "away_from_site":
            pytest.skip("this machine has no network")
        assert st["reason"] == "absent" and "absent" not in st
        url = "/api/admin/absent/"
        assert c.post(url + "phone", json={"action": "keep"}).status_code == 401
        c.post("/api/setup/password", json={"password": "correct horse"}, headers={"X-LuNetka": "1"})
        h = {"X-LuNetka": "1"}
        assert c.get("/api/status").json()["phone"]["absent"]["asked"]
        assert c.post(url + "none", json={"action": "keep"}, headers=h).status_code == 404
        assert c.post(url + "phone", json={"action": "x"}, headers=h).status_code == 400
        assert c.post(url + "nas", json={"action": "remove"}, headers=h).status_code == 409
        assert c.post(url + "phone", json={"action": "remove"}, headers=h).status_code == 200
        nodes = {n["id"]: n for n in c.get("/api/admin/config").json()["config"]["nodes"]}
        assert "phone" not in nodes and nodes["watch"]["parent"] == "ap"
        poll()
        assert "phone" not in rt.absence.records and "phone" not in c.get("/api/status").json()
        assert "node_removed" in [e["kind"] for e in c.get("/api/admin/changes").json()["entries"]]
        assert "absent_long" in netlog.KINDS
