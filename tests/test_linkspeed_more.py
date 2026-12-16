"""Phase 8, optional part: SNMP switch ports, TrueNAS NIC, iperf3, source precedence."""
import asyncio
import json

import httpx
import pytest
import yaml
from fastapi.testclient import TestClient

from backend import linkspeed as ls
from backend import snmp
from backend.main import create_app
from backend.schema import ConfigError, parse_config
from backend.store import Secrets, Store

from .snmp_agent import Agent


def cfg_with(*nodes):
    return parse_config({"version": 2, "sites": [{"id": "s", "name": "S"}], "nodes": [
        {"id": "net", "type": "internet", "name": "Net", "site": "s"},
        {"id": "r", "type": "router", "name": "R", "parent": "net", "address": "192.168.0.1"},
        *nodes]})


# ---------------------------------------------------------------- precedence + storage
def test_sources_precedence_and_v1_migration(tmp_path):
    (tmp_path / "links.json").write_text(json.dumps({"version": 1, "nodes": {"pc": {
        "negotiated": {"mbit": 816, "source": "host_wifi", "at": 1},
        "measured": {"down_mbit": 400, "up_mbit": 300, "source": "browser", "at": 5}}}}))
    m = ls.LinkSpeed(tmp_path, enabled=False)
    assert m.view("pc")["negotiated"]["mbit"] == 816
    m.store.put("pc", "negotiated", {"mbit": 1000, "source": "snmp", "at": 2}, "snmp")
    v = m.view("pc")
    assert v["negotiated"]["source"] == "snmp" and len(v["negotiated_all"]) == 2
    m.set_measured("pc", 900, 880, "iperf3")
    v = m.view("pc")
    assert v["measured"]["source"] == "iperf3" and [x["source"] for x in v["measured_all"]] == ["iperf3", "browser"]
    m._set_traffic("upnp", {"pc": {"rx_mbit": 1, "source": "upnp"}})
    m._set_traffic("snmp", {"pc": {"rx_mbit": 2, "source": "snmp"}})
    assert m.view("pc")["traffic"]["source"] == "snmp"
    m._set_traffic("snmp", {})
    assert m.view("pc")["traffic"]["source"] == "upnp"


def test_notes_are_replaced_per_source(tmp_path):
    m = ls.LinkSpeed(tmp_path, enabled=False)
    m._set_notes("snmp", {"a": [{"source": "snmp", "reason": "snmp_timeout", "params": {}}]})
    m._set_notes("upnp", {"a": [{"source": "upnp", "reason": "upnp_not_found", "params": {}}]})
    m._set_notes("snmp", {})
    assert m.notes == {"a": [{"source": "upnp", "reason": "upnp_not_found", "params": {}}]}


# ---------------------------------------------------------------- schema
def test_schema_link_port_and_features():
    cfg = cfg_with({"id": "sw", "type": "switch", "name": "SW", "parent": "r", "address": "192.168.0.2",
                    "snmp": True},
                   {"id": "pc", "name": "PC", "parent": "sw", "link": {"port": "Gi1/0/5"}, "iperf3": True,
                    "address": "192.168.0.9"})
    assert cfg.node_map()["pc"].link.port == "Gi1/0/5"
    with pytest.raises(ConfigError) as e:
        cfg_with({"id": "sw", "type": "switch", "name": "SW", "parent": "r", "snmp": True})
    assert e.value.issues[0]["code"] == "feature_needs_address"
    assert e.value.issues[0]["params"]["feature"] == "snmp"


def test_snmp_links_side_of_the_port():
    cfg = cfg_with({"id": "sw", "type": "switch", "name": "SW", "parent": "r", "address": "192.168.0.2",
                    "snmp": True, "link": {"port": "25"}},
                   {"id": "pc", "name": "PC", "parent": "sw", "link": {"port": "Gi1/0/5"}},
                   {"id": "tv", "name": "TV", "parent": "sw"})
    # pc: the port is on its parent; sw: the port (its uplink) is on the switch itself
    assert sorted(ls.snmp_links(cfg)) == [("pc", "sw", "Gi1/0/5", True), ("sw", "sw", "25", False)]


# ---------------------------------------------------------------- SNMP codec + client
def test_ber_roundtrip():
    msg = snmp.encode_request(snmp.GET, "public", ["1.3.6.1.2.1.31.1.1.1.15.10001"], 4242)
    community, pdu, rid, err, binds = snmp.decode_message(msg)
    assert (community, pdu, rid, err) == ("public", snmp.GET, 4242, 0)
    assert binds[0][0] == "1.3.6.1.2.1.31.1.1.1.15.10001"
    resp = snmp.encode_response("public", 7, [("1.3.6.1.2.1.31.1.1.1.6.1", 0x46, 2 ** 63 + 5),
                                              ("1.3.6.1.2.1.2.2.1.8.1", 0x02, 1),
                                              ("1.3.6.1.2.1.31.1.1.1.1.1", 0x04, "Gi1/0/1"),
                                              ("1.3.6.1.2.1.2.2.1.5.9", snmp.NO_SUCH_INSTANCE, None)])
    rid, err, binds = snmp.decode_response(resp)
    assert rid == 7 and [b[1] for b in binds] == [2 ** 63 + 5, 1, "Gi1/0/1", None]
    with pytest.raises(snmp.SnmpError):
        snmp.decode_response(b"\x30\x05garbage")


def test_index_of_and_port_reading():
    names, descrs = {1: "Gi1/0/1", 2: "Gi1/0/2"}, {1: "GigabitEthernet1/0/1", 3: "Port 3"}
    assert snmp.index_of("gi1/0/2", names, descrs) == 2
    assert snmp.index_of("Port 3", names, descrs) == 3
    assert snmp.index_of("1", names, descrs) == 1
    assert snmp.index_of("Gi9", names, descrs) is None
    vals = {f"{snmp.IF_SPEED}.4": 100_000_000, f"{snmp.IF_OPER}.4": 1, f"{snmp.IF_IN}.4": 10, f"{snmp.IF_OUT}.4": 20}
    assert snmp.port_reading(vals, 4) == {"mbit": 100.0, "up": True, "in_octets": 10, "out_octets": 20, "bits": 32}


def switch_table(idx: int, name: str, speed: int, inn: int, out: int, oper: int = 1):
    return {f"{snmp.IF_NAME}.{idx}": (0x04, name), f"{snmp.IF_DESCR}.{idx}": (0x04, f"port {name}"),
            f"{snmp.IF_HIGH_SPEED}.{idx}": (0x42, speed), f"{snmp.IF_OPER}.{idx}": (0x02, oper),
            f"{snmp.IF_HC_IN}.{idx}": (0x46, inn), f"{snmp.IF_HC_OUT}.{idx}": (0x46, out)}


def test_snmp_refresh_against_a_fake_switch(tmp_path, monkeypatch):
    table = {**switch_table(1, "Gi1", 1000, 0, 0), **switch_table(2, "Gi2", 100, 0, 0, oper=2)}
    with Agent(table) as agent:
        monkeypatch.setattr(snmp, "request", _with_port(snmp.request, agent.port))
        cfg = cfg_with({"id": "sw", "type": "switch", "name": "SW", "parent": "r", "address": "127.0.0.1",
                        "snmp": True},
                       {"id": "pc", "name": "PC", "parent": "sw", "link": {"port": "Gi1"}},
                       {"id": "tv", "name": "TV", "parent": "sw", "link": {"port": "Gi2"}},
                       {"id": "nas", "name": "NAS", "parent": "sw", "link": {"port": "Gi7"}})
        m = ls.LinkSpeed(tmp_path, enabled=False)
        asyncio.run(m._refresh_snmp(cfg, "public"))
        pc = m.view("pc")
        assert pc["negotiated"] == {**pc["negotiated"], "mbit": 1000.0, "source": "snmp"}
        assert pc["negotiated"]["params"] == {"switch": "SW", "port": "Gi1"}
        assert m.view("tv")["notes"][0]["reason"] == "snmp_port_down"
        assert m.view("nas")["notes"][0]["reason"] == "snmp_port_not_found"
        # traffic from the second reading: 125 MB out of the switch port = towards the PC
        table[f"{snmp.IF_HC_OUT}.1"] = (0x46, 125_000_000)
        table[f"{snmp.IF_HC_IN}.1"] = (0x46, 12_500_000)
        m._snmp_last[("sw", 1)] = (m._snmp_last[("sw", 1)][0] - 10, 0, 0, 64)
        asyncio.run(m._refresh_snmp(cfg, "public"))
        t = m.view("pc")["traffic"]
        assert t["source"] == "snmp" and t["rx_mbit"] == pytest.approx(100, rel=0.02)
        assert t["tx_mbit"] == pytest.approx(10, rel=0.02)
        assert m.diag["snmp"]["reason"] == "snmp_partial"


def test_snmp_wrong_community_is_a_note(tmp_path, monkeypatch):
    with Agent(switch_table(1, "Gi1", 1000, 0, 0), community="secret") as agent:
        monkeypatch.setattr(snmp, "request", _with_port(snmp.request, agent.port, timeout=0.2, retries=0))
        cfg = cfg_with({"id": "sw", "type": "switch", "name": "SW", "parent": "r", "address": "127.0.0.1",
                        "snmp": True},
                       {"id": "pc", "name": "PC", "parent": "sw", "link": {"port": "Gi1"}})
        m = ls.LinkSpeed(tmp_path, enabled=False)
        asyncio.run(m._refresh_snmp(cfg, "public"))
        assert m.view("pc")["notes"][0]["reason"] == "snmp_timeout"
        asyncio.run(m._refresh_snmp(cfg, "secret"))
        assert m.view("pc")["negotiated"]["mbit"] == 1000.0 and "notes" not in m.view("pc")


def _with_port(fn, port, **extra):
    async def wrapped(host, community, pdu, oids, **kw):
        return await fn(host, community, pdu, oids, **{**kw, "port": port, **extra})
    return wrapped


# ---------------------------------------------------------------- TrueNAS
def iface(name, typ="PHYSICAL", media="1000Mb/s Twisted Pair", up=True, addr=None, **kw):
    state = {"name": name, "link_state": "LINK_STATE_UP" if up else "LINK_STATE_DOWN",
             "active_media_subtype": media, "aliases": [{"type": "INET", "address": addr, "netmask": 24}] if addr else []}
    return {"name": name, "type": typ, "state": state, "aliases": [], **kw}


def test_media_speed():
    assert ls.media_speed("1000Mb/s Twisted Pair") == 1000
    assert ls.media_speed("10Gb/s") == 10000
    assert ls.media_speed("Autoselect (2500baseT <full-duplex>)") == 2500
    assert ls.media_speed("Unknown") is None


def test_parse_truenas_interfaces():
    data = [iface("enp2s0", addr="192.168.0.210"), iface("enp3s0", media="10Gb/s", up=True)]
    assert ls.parse_truenas_interfaces(data, "192.168.0.210") == {"mbit": 1000.0, "params": {"iface": "enp2s0"}}
    # no address match: the first physical interface that is up
    assert ls.parse_truenas_interfaces(data, "10.0.0.1")["params"]["iface"] == "enp2s0"
    bridge = [iface("eno1", media="2500Mb/s"), iface("br0", typ="BRIDGE", media="", addr="192.168.0.5",
                                                    bridge_members=["eno1"])]
    assert ls.parse_truenas_interfaces(bridge, "192.168.0.5")["mbit"] == 2500
    lagg = [iface("eno1"), iface("eno2"), iface("bond0", typ="LINK_AGGREGATION", media="", addr="192.168.0.6",
                                                lag_ports=["eno1", "eno2"])]
    assert ls.parse_truenas_interfaces(lagg, "192.168.0.6")["mbit"] == 2000
    assert ls.parse_truenas_interfaces([iface("x", media="")], None)["reason"] == "truenas_no_speed"
    assert ls.parse_truenas_interfaces({"error": 1}, None)["reason"] == "truenas_no_speed"


def test_truenas_refresh(tmp_path):
    seen = []

    def handler(req):
        seen.append((req.url.path, req.headers["Authorization"]))
        return httpx.Response(200, json=[iface("enp2s0", addr="192.168.0.210")])

    cfg = cfg_with({"id": "nas", "type": "nas", "name": "NAS", "parent": "r", "address": "192.168.0.210",
                    "monitor": {"type": "truenas", "verify_tls": False}})
    m = ls.LinkSpeed(tmp_path, enabled=False)

    async def go(secrets):
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            await m._refresh_truenas(cfg, secrets, c, c)

    asyncio.run(go(Secrets()))
    assert m.diag["truenas"]["reason"] == "integration_not_configured" and not seen
    asyncio.run(go(Secrets(truenas_url="https://nas/", truenas_key="k")))
    assert seen == [("/api/v2.0/interface", "Bearer k")]
    assert m.view("nas")["negotiated"] == {**m.view("nas")["negotiated"], "mbit": 1000.0, "source": "truenas"}


# ---------------------------------------------------------------- iperf3
IPERF_OK = json.dumps({"end": {"sum_sent": {"bits_per_second": 9.5e8}, "sum_received": {"bits_per_second": 9.41e8}}})


def test_parse_iperf3():
    assert ls.parse_iperf3(IPERF_OK) == {"mbit": 941.0}
    err = ls.parse_iperf3(json.dumps({"error": "unable to connect to server: Connection refused"}))
    assert err["reason"] == "iperf3_failed" and "refused" in err["params"]["error"]
    assert ls.parse_iperf3("garbage")["reason"] == "iperf3_failed"


def test_measure_iperf3(tmp_path, monkeypatch):
    calls = []

    async def fake(host, reverse, exe, seconds=3):
        calls.append(reverse)
        return {"mbit": 500.0 if reverse else 900.0}

    monkeypatch.setattr(ls, "run_iperf3", fake)
    m = ls.LinkSpeed(tmp_path, enabled=False)
    res = asyncio.run(m.measure_iperf3("nas", "192.168.0.210", exe="/x/iperf3"))
    assert calls == [False, True] and res["down_mbit"] == 900.0 and res["up_mbit"] == 500.0
    assert m.view("nas")["measured"]["source"] == "iperf3"
    monkeypatch.setattr("shutil.which", lambda name: None)
    assert asyncio.run(m.measure_iperf3("nas", "x"))["reason"] == "iperf3_missing"


def test_iperf3_endpoint(tmp_path, monkeypatch):
    d = {"version": 2, "sites": [{"id": "s", "name": "S"}], "nodes": [
        {"id": "net", "type": "internet", "name": "Net", "site": "s"},
        {"id": "nas", "type": "nas", "name": "NAS", "parent": "net", "address": "10.0.0.5", "iperf3": True},
        {"id": "tv", "name": "TV", "parent": "net", "address": "10.0.0.6"}]}
    (tmp_path / "config.yaml").write_text(yaml.safe_dump(d))
    app = create_app(Store(tmp_path), start_polling=False)

    async def fake(self, node_id, host, exe=None):
        return {"node": node_id, **self.set_measured(node_id, 800.0, 700.0, "iperf3")}

    monkeypatch.setattr(ls.LinkSpeed, "measure_iperf3", fake)
    with TestClient(app) as c:
        assert c.post("/api/admin/iperf3/nas", headers={"X-LuNetka": "1"}).status_code == 401
        c.post("/api/setup/password", headers={"X-LuNetka": "1"}, json={"password": "test-pass-123"})
        H = {"X-LuNetka": "1"}
        assert c.post("/api/admin/iperf3/tv", headers=H).json()["reason"] == "iperf3_not_enabled"
        assert c.post("/api/admin/iperf3/ghost", headers=H).status_code == 404
        assert c.post("/api/admin/iperf3/nas", headers=H).json()["down_mbit"] == 800.0


def test_snmp_community_secret(tmp_path):
    (tmp_path / "config.yaml").write_text(yaml.safe_dump({"version": 2, "sites": [], "nodes": []}))
    with TestClient(create_app(Store(tmp_path), start_polling=False)) as c:
        H = {"X-LuNetka": "1"}
        c.post("/api/setup/password", headers=H, json={"password": "test-pass-123"})
        assert c.get("/api/admin/secrets").json()["snmp"] == {"community_set": False}
        assert c.put("/api/admin/secrets", headers=H, json={"snmp": {"community": "s3cret"}}).json()["snmp"] == {
            "community_set": True}
        assert Store(tmp_path).load_secrets().snmp_community == "s3cret"
        c.put("/api/admin/secrets", headers=H, json={"snmp": {"community": ""}})
        assert Store(tmp_path).load_secrets().snmp_community is None
