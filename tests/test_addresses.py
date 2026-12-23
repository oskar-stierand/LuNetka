"""Devices whose IP address changes: who answers at the address, where the device went
and what the user is asked (backend/addresses.py)."""
from __future__ import annotations

import asyncio
import ipaddress
import re
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend import addresses, clients, pollers
from backend.addresses import AddressBook, follows, sweep_targets, with_address
from backend.main import create_app
from backend.schema import DYNAMIC_IP_TYPES, Node, parse_config
from backend.store import Store

PHONE, NAS, OTHER, EXT = "0a:11:22:33:44:55", "24:5a:4c:1e:20:01", "d8:3a:dd:42:17:20", "b8:27:eb:00:00:01"
OLD, NEW, NASIP, NASNEW = "192.168.1.131", "192.168.1.145", "192.168.1.10", "192.168.1.77"
NETS = [ipaddress.IPv4Interface("192.168.1.5/24")]


def cfg(phone=None, nas=None, extra=()):
    ping = {"type": "ping"}
    return parse_config({"version": 2, "sites": [{"id": "home", "name": "Home"}], "nodes": [
        {"id": "router", "type": "router", "name": "Router", "site": "home", "address": "192.168.1.1", "monitor": ping},
        {"id": "phone", "type": "phone", "name": "Phone", "parent": "router", "address": OLD, "monitor": ping,
         **(phone or {})},
        {"id": "nas", "type": "nas", "name": "NAS", "parent": "router", "address": NASIP, "monitor": ping, **(nas or {})},
        *extra]})


class Lan:
    """A pretend network: {ip: mac} of what is there, and the ARP cache that learns from it."""

    def __init__(self, book, **hosts):
        self.book, self.hosts, self.arp, self.sweeps, self.log = book, {}, {}, 0, []
        book.ping, book.touch, book.on_log = self.ping, self.touch, self.log.extend

    async def ping(self, ip, timeout=2):
        self.arp.pop(ip, None)
        if ip in self.hosts:
            self.arp[ip] = self.hosts[ip]
        return ip in self.hosts, 1.0

    async def touch(self, targets):
        self.sweeps += 1
        self.arp.update({ip: m for ip, m in self.hosts.items() if ip in targets})

    async def read(self):
        return dict(self.arp)

    def cycle(self, c, sightings=(), nets=NETS):
        """One poll cycle without the parts that have nothing to do with addresses."""
        async def run():
            self.book.sync(c)
            eff = self.book.effective(c)
            st = {}
            for n in eff.nodes:
                up, _ = await self.ping(n.address)
                st[n.id] = pollers.result("online", "reachable", 1.0) if up else pollers.result("down", "unreachable")
            self.book.judge(eff, st, await self.read())
            missing = self.book.conclude(eff, st)
            if missing:
                await self.book.locate(eff, missing, self.read, list(sightings), nets)
            return st
        return asyncio.run(run())


@pytest.fixture
def lan(tmp_path):
    x = Lan(AddressBook(tmp_path))
    x.hosts = {"192.168.1.1": EXT, OLD: PHONE, NASIP: NAS}
    return x


def move(lan, old, new):
    lan.hosts[new] = lan.hosts.pop(old)


def test_a_phone_is_followed_and_the_config_stays(lan, tmp_path):
    c = cfg()
    lan.cycle(c)
    move(lan, OLD, NEW)
    assert lan.cycle(c)["phone"]["state"] == "down"
    lan.cycle(c)
    st = lan.cycle(c)["phone"]
    assert st["state"] == "online" and st["address"] == {"current": NEW, "configured": OLD, "at": st["address"]["at"]}
    assert c.node_map()["phone"].address == OLD
    assert [(e["kind"], e["params"]) for e in lan.log] == [
        ("address_followed", {"name": "Phone", "from": OLD, "to": NEW})]
    # after a restart it is still known where the phone is
    again = AddressBook(tmp_path)
    again.sync(c)
    assert again.effective(c).node_map()["phone"].address == NEW
    # back at the configured address: nothing special any more
    move(lan, NEW, OLD)
    for _ in range(3):
        st = lan.cycle(c)["phone"]
    assert st["state"] == "online" and "address" not in st


def test_another_device_gets_an_offer_once(lan):
    c = cfg()
    lan.cycle(c)
    move(lan, NASIP, NASNEW)
    for _ in range(5):
        st = lan.cycle(c)["nas"]
    assert (st["state"], st["reason"], st["params"]) == ("down", "address_moved", {"address": NASNEW})
    assert st["address"]["offer"]["address"] == NASNEW
    assert [e["kind"] for e in lan.log] == ["address_found"]
    # switched off at the new address: no longer "moved", but the offer stays
    del lan.hosts[NASNEW]
    for _ in range(2):
        st = lan.cycle(c)["nas"]
    assert st["reason"] == "unreachable" and st["address"]["offer"]["address"] == NASNEW
    # it came back to its address: the offer is over
    lan.hosts[NASIP] = NAS
    assert "address" not in lan.cycle(c)["nas"]


def test_dismissed_offer_does_not_come_back_but_another_address_does(lan):
    c = cfg()
    lan.cycle(c)
    move(lan, NASIP, NASNEW)
    for _ in range(3):
        lan.cycle(c)
    assert not lan.book.dismiss("nas", "192.168.1.99")
    assert lan.book.dismiss("nas", NASNEW)
    for _ in range(3):
        st = lan.cycle(c)["nas"]
    assert "address" not in st and st["reason"] == "unreachable"
    move(lan, NASNEW, "192.168.1.78")
    for _ in range(2):
        lan.book.records["nas"].swept = 0
        st = lan.cycle(c)["nas"]
    assert st["address"]["offer"]["address"] == "192.168.1.78"


def test_accept_changes_address_check_and_mac(lan):
    c = cfg(nas={"monitor": {"type": "http", "url": f"http://{NASIP}:5000/x"}})
    lan.cycle(c)
    move(lan, NASIP, NASNEW)
    for _ in range(3):
        lan.cycle(c)
    assert lan.book.accept(c, "nas", "192.168.1.99") is None
    new, entry = lan.book.accept(c, "nas", NASNEW)
    n = new.node_map()["nas"]
    assert (n.address, n.mac, n.monitor.url) == (NASNEW, NAS, f"http://{NASNEW}:5000/x")
    assert entry["kind"] == "address_updated"
    st = lan.cycle(new)["nas"]
    assert st["state"] == "online" and "address" not in st


def test_somebody_else_at_the_address_is_not_the_device(lan):
    c = cfg()
    lan.cycle(c)
    lan.hosts[OLD] = OTHER            # the phone left, DHCP gave its address to a tablet
    st = lan.cycle(c)["phone"]
    assert (st["state"], st["reason"]) == ("unknown", "other_device")
    assert st["address"]["other"]["mac"] == OTHER
    # "it is this device": the new MAC is learned
    assert lan.book.adopt(c, "phone", NAS) is None
    assert lan.book.adopt(c, "phone", OTHER) is c
    assert lan.cycle(c)["phone"]["state"] == "online"
    c2 = cfg(nas={"mac": NAS})        # …and written where the config holds one
    lan.cycle(c2)
    lan.hosts[NASIP] = PHONE
    lan.cycle(c2)
    assert lan.book.adopt(c2, "nas", PHONE).node_map()["nas"].mac == PHONE


def test_a_config_mac_never_seen_in_arp_proves_nothing(lan):
    c = cfg(nas={"mac": "24:5a:4c:00:00:99"})   # e.g. a chassis address from UniFi discovery
    assert lan.cycle(c)["nas"]["state"] == "online"
    # …but seen at another address it does
    lan.hosts[NASNEW] = "24:5a:4c:00:00:99"
    asyncio.run(lan.ping(NASNEW))
    assert lan.cycle(c)["nas"]["reason"] == "other_device"


def test_an_extender_answering_for_many_proves_nothing(lan):
    c = cfg()
    lan.cycle(c)
    lan.hosts[OLD] = EXT              # the router's / extender's MAC, also at 192.168.1.1
    assert lan.cycle(c)["phone"]["state"] == "online"


def test_two_places_or_another_entry_of_the_map_are_no_new_address(lan):
    second = {"id": "svc", "type": "server", "name": "Service", "parent": "router", "address": NASNEW,
              "monitor": {"type": "ping"}}
    c = cfg(extra=[second])
    lan.hosts[NASNEW] = NAS           # one machine, two addresses, both on the map
    lan.cycle(c)
    del lan.hosts[NASIP]
    for _ in range(4):
        st = lan.cycle(c)
    assert st["nas"]["reason"] == "unreachable" and "address" not in st["nas"]
    c = cfg()
    lan.hosts.update({"192.168.1.80": NAS, "192.168.1.81": NAS})
    for _ in range(4):
        st = lan.cycle(c)
    assert "offer" not in st["nas"].get("address", {})


def test_sweeps_are_rare_and_only_in_our_network(lan):
    c = cfg()
    lan.cycle(c)
    del lan.hosts[OLD]
    for _ in range(6):
        lan.cycle(c)
    assert lan.sweeps == 1
    assert sweep_targets(OLD, [ipaddress.IPv4Interface("10.0.0.2/24")]) == []
    assert len(sweep_targets("172.16.200.9", [ipaddress.IPv4Interface("172.16.200.1/16")])) == 254


def test_a_client_list_finds_a_device_in_another_network(tmp_path):
    lan = Lan(AddressBook(tmp_path))
    c = cfg(phone={"mac": PHONE})
    async def no_arp():
        return {}
    lan.read = no_arp
    lan.hosts = {"192.168.1.1": EXT, NEW: PHONE}
    for _ in range(3):
        st = lan.cycle(c, [{"mac": PHONE, "ip": NEW}], nets=[])
    assert st["phone"]["address"]["current"] == NEW


def test_the_switch_wins_and_turning_it_off_asks(lan):
    node = lambda **k: Node(id="x", name="x", **k)  # noqa: E731
    assert [follows(node(type=t)) for t in ("phone", "laptop", "nas", "other")] == [True, True, False, False]
    assert follows(node(type="nas", dynamic_ip=True)) and not follows(node(type="phone", dynamic_ip=False))
    c = cfg()
    lan.cycle(c)
    move(lan, OLD, NEW)
    for _ in range(3):
        lan.cycle(c)
    st = lan.cycle(cfg(phone={"dynamic_ip": False}))["phone"]
    assert st["address"]["offer"]["address"] == NEW and st["state"] == "down"


def test_changed_address_in_the_config_starts_anew(lan):
    c = cfg()
    lan.cycle(c)
    move(lan, OLD, NEW)
    for _ in range(3):
        lan.cycle(c)
    lan.book.sync(cfg(phone={"address": "192.168.1.200"}))
    r = lan.book.records["phone"]
    assert (r.current, r.mac) == (None, None)


def test_with_address_leaves_a_check_of_something_else_alone():
    n = cfg(nas={"monitor": {"type": "ping", "target": "example.com"}}).node_map()["nas"]
    assert with_address(n, NASNEW).monitor.target == "example.com"
    n = cfg(nas={"monitor": {"type": "ping", "target": NASIP}}).node_map()["nas"]
    assert with_address(n, NASNEW).monitor.target == NASNEW


def test_search_results_know_who_moved(lan):
    c = cfg()
    lan.cycle(c)
    found = [{"ip": NASNEW, "mac": NAS}, {"ip": NASIP, "mac": OTHER}, {"ip": NEW, "mac": PHONE},
             {"ip": "192.168.1.1", "mac": None}]
    a, b, p, r = lan.book.annotate(c, found)
    assert a["node"] == "nas" and a["node_moved"]
    assert "node" not in b and b["not_node"] == ["nas"]   # a new device at the NAS's old address
    assert p["node"] == "phone" and "node_moved" not in p  # followed by itself
    assert r["node"] == "router"


def test_a_damaged_file_is_ignored(tmp_path):
    (tmp_path / "addresses.json").write_text('{"nodes": {"nas": {"address": "x", "offer": 5, "zz": 1}, "b": 3}}')
    assert AddressBook(tmp_path).records["nas"].offer is None
    (tmp_path / "addresses.json").write_text("[")
    assert AddressBook(tmp_path).records == {}


def test_types_are_mirrored_in_the_frontend():
    js = (Path(__file__).parent.parent / "frontend/src/lib/wizard.js").read_text()
    assert re.findall(r"'(\w+)'", re.search(r"DYNAMIC_IP_TYPES = \[(.*?)\]", js).group(1)) == list(DYNAMIC_IP_TYPES)


# ------------------------------------------------------------ the whole app
def test_poll_loop_api_and_change_log(tmp_path, monkeypatch):
    store = Store(tmp_path)
    store.save(cfg())
    with TestClient(create_app(store, start_polling=False)) as c:
        rt = c.app.state.runtime
        lan = Lan(rt.addresses)
        rt.addresses.on_log = rt.log_entries
        rt.addresses.enabled = True
        lan.hosts = {"192.168.1.1": EXT, OLD: PHONE, NASIP: NAS}
        rt.read_arp = lan.read

        async def detail(host, timeout):
            return (*await lan.ping(host), False)

        async def nets():
            return NETS
        monkeypatch.setattr(pollers, "_icmp_ping_detail", detail)
        monkeypatch.setattr("backend.presence.local_networks", nets)

        def poll(times=1):
            async def run():
                for _ in range(times):
                    await rt.poll_once(pollers.PollContext(client=None, insecure_client=None))
                    if rt.addresses.task:
                        await rt.addresses.task
            asyncio.run(run())
        poll()
        move(lan, OLD, NEW)
        move(lan, NASIP, NASNEW)
        poll(5)
        st = c.get("/api/status").json()
        assert st["phone"]["state"] == "online" and st["phone"]["address"]["current"] == NEW
        assert st["nas"]["reason"] == "address_moved"
        assert c.post("/api/admin/address/nas", json={"action": "accept", "address": NASNEW}).status_code == 401
        c.post("/api/setup/password", json={"password": "correct horse"}, headers={"X-LuNetka": "1"})
        h = {"X-LuNetka": "1"}
        assert c.post("/api/admin/address/nas", json={"action": "accept", "address": OLD}, headers=h).status_code == 409
        assert c.post("/api/admin/address/none", json={"action": "accept"}, headers=h).status_code == 404
        assert c.post("/api/admin/address/nas", json={"action": "zz"}, headers=h).status_code == 400
        assert c.post("/api/admin/address/nas", json={"action": "accept", "address": NASNEW}, headers=h).status_code == 200
        saved = {n["id"]: n for n in c.get("/api/admin/config").json()["config"]["nodes"]}
        assert saved["nas"]["address"] == NASNEW and saved["phone"]["address"] == OLD   # a followed one is never written
        poll()
        assert c.get("/api/status").json()["nas"]["state"] == "online"
        kinds = [e["kind"] for e in c.get("/api/admin/changes").json()["entries"]]
        assert {"address_followed", "address_found", "address_updated"} <= set(kinds) and "up" not in kinds[:1]


def test_an_old_client_list_is_not_used(tmp_path):
    with TestClient(create_app(Store(tmp_path), start_polling=False)) as c:
        rt = c.app.state.runtime
        row = {"mac": PHONE, "ip": NEW}
        rt.clients.cache["unifi"] = {"at": time.time() - addresses.LISTS_MAX_AGE - 5, "reason": "clients_ok", "sightings": [row]}
        assert rt.fresh_sightings() == []
        rt.clients.cache["unifi"]["at"] = time.time()
        assert rt.fresh_sightings() == [row]
        assert isinstance(rt.clients, clients.ClientLists)
