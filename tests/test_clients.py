"""Client lists (backend/clients.py): parsing recorded SNMP walks, UniFi controller
and Home Assistant replies, and the cache that the device search reads."""
import asyncio
import json
import re
from pathlib import Path

import httpx

from backend import clients as c
from backend import snmp
from backend.schema import parse_config
from backend.store import Secrets

from .snmp_agent import Agent

FIX = Path(__file__).parent / "fixtures" / "clients"


def load_walk(name: str) -> dict[str, object]:
    """An `snmpwalk -On` recording → {oid: value} as snmp.walk(raw=True) returns it
    (OCTET STRINGs as bytes, except ifName, which the walker reads as text)."""
    out: dict[str, object] = {}
    for line in (FIX / name).read_text().splitlines():
        m = re.match(r"^\.([\d.]+) = (INTEGER|STRING|Hex-STRING): (.*)$", line)
        if not m:
            continue
        oid, kind, value = m.groups()
        if kind == "INTEGER":
            out[oid] = int(value)
        elif kind == "Hex-STRING":
            out[oid] = bytes.fromhex(value.replace(" ", ""))
        else:
            text = value.strip('"')
            out[oid] = text if oid.startswith(snmp.IF_NAME + ".") else text.encode()
    return out


def walker_for(tables: dict[str, dict]):
    calls = []

    async def walker(host, community, prefix):
        calls.append((host, community, prefix))
        rows = tables.get(host, {})
        return {k: v for k, v in rows.items() if k.startswith(prefix + ".")}
    walker.calls = calls
    return walker


def cfg(**extra):
    nodes = [
        {"id": "net", "type": "internet", "name": "Internet", "site": "home"},
        {"id": "router", "type": "router", "name": "Archer", "address": "192.168.1.1", "parent": "net",
         "mac": "aa:00:00:00:00:01", "snmp": True},
        {"id": "sw", "type": "switch", "name": "Core switch", "address": "192.168.1.2", "parent": "router",
         "mac": "00:11:22:00:00:02", "snmp": True, "ports": {"lan": 16}},
    ]
    return parse_config({"version": 2, "sites": [{"id": "home", "name": "Home"}], "nodes": nodes, **extra})


# ------------------------------------------------------------------ SNMP parsing
def test_parse_fdb_qbridge_and_bridge():
    rows = load_walk("switch.walk")
    fdb = c.parse_fdb(rows, c.DOT1Q_TP_FDB_PORT)
    assert fdb["00:11:32:aa:bb:cc"] == 3          # learned in VLAN 1 and 20: one entry
    assert fdb["74:83:c2:00:00:05"] == 5
    assert "00:11:22:00:00:02" not in fdb         # port 0: the switch itself
    assert len(fdb) == 8
    plain = {f"{c.DOT1D_TP_FDB_PORT}.0.17.50.170.187.204": 3, f"{c.DOT1D_TP_FDB_PORT}.1.2.3": 4}
    assert c.parse_fdb(plain, c.DOT1D_TP_FDB_PORT) == {"00:11:32:aa:bb:cc": 3}


def test_parse_arp_table():
    arp = c.parse_arp_table(load_walk("router_arp.walk"))
    assert arp == {"192.168.1.3": "00:11:32:aa:bb:cc", "192.168.1.40": "00:0c:29:00:00:07",
                   "192.168.1.60": "00:0c:29:00:00:99"}   # the broadcast entry is dropped


def test_parse_lldp():
    rows = load_walk("switch.walk")
    col = lambda p: {k: v for k, v in rows.items() if k.startswith(p + ".")}  # noqa: E731
    out = c.parse_lldp(col(c.LLDP_REM_SYS_NAME), col(c.LLDP_REM_CHASSIS_ID), col(c.LLDP_REM_CHASSIS_SUBTYPE),
                       col(c.LLDP_REM_PORT_DESC))
    assert out == [{"local_port": 1, "name": "archer", "mac": "aa:00:00:00:00:01", "port_desc": None},
                   {"local_port": 5, "name": "uap-nanohd", "mac": "74:83:c2:00:00:05", "port_desc": "eth0"}]


def test_snmp_node_switch_and_router():
    config = cfg()
    walker = walker_for({"192.168.1.2": load_walk("switch.walk"), "192.168.1.1": load_walk("router_arp.walk")})
    sw = asyncio.run(c.snmp_node(config.node_map()["sw"], "public", walker))
    fdb = {s["mac"]: s for s in sw if s["kind"] == "fdb"}
    assert fdb["00:11:32:aa:bb:cc"] == {"source": "snmp", "kind": "fdb", "via": {"node": "sw"},
                                        "mac": "00:11:32:aa:bb:cc", "port": "Gi1/0/3", "port_no": 3,
                                        "port_macs": ["00:11:32:aa:bb:cc"]}
    assert fdb["de:ad:be:ef:00:06"]["port_macs"] == ["5a:00:00:00:00:07", "74:83:c2:00:00:05", "de:ad:be:ef:00:06"]
    lldp = [s for s in sw if s["kind"] == "lldp"]
    assert [(s["name"], s["port"]) for s in lldp] == [("archer", "Gi1/0/1"), ("uap-nanohd", "Gi1/0/5")]
    # a switch is not asked for an ARP table; a router is
    assert not any(p == c.IP_NET_TO_MEDIA_PHYS for _, _, p in walker.calls)
    rt = asyncio.run(c.snmp_node(config.node_map()["router"], "public", walker))
    assert {(s["kind"], s["ip"], s["mac"]) for s in rt} >= {("arp", "192.168.1.40", "00:0c:29:00:00:07")}


def test_snmp_walk_raw_octets_through_a_real_agent():
    """The bridge table carries MACs as six raw bytes: walk(raw=True) keeps them."""
    oid = f"{c.IP_NET_TO_MEDIA_PHYS}.2.192.168.1.3"
    with Agent({oid: (0x04, bytes.fromhex("001132aabbcc"))}) as agent:
        rows = asyncio.run(snmp.walk("127.0.0.1", "public", c.IP_NET_TO_MEDIA_PHYS, port=agent.port,
                                     raw=True, timeout=1))
    assert c.parse_arp_table(rows) == {"192.168.1.3": "00:11:32:aa:bb:cc"}


# ------------------------------------------------------------------ UniFi
def test_parse_unifi_classic():
    sta = json.loads((FIX / "unifi_stat_sta.json").read_text())["data"]
    dev = json.loads((FIX / "unifi_stat_device.json").read_text())["data"]
    out = c.parse_unifi_classic(sta, dev)
    kinds = {(s["kind"], s["mac"]): s for s in out}
    assert kinds[("device", "74:83:c2:00:00:05")]["dtype"] == "ap"
    assert kinds[("device", "00:11:22:00:00:02")]["dtype"] == "switch"
    ap_up = kinds[("uplink", "74:83:c2:00:00:05")]
    assert ap_up["via"]["mac"] == "00:11:22:00:00:02" and ap_up["port"] == "5" and ap_up["link"] == "cable"
    tablet = kinds[("uplink", "de:ad:be:ef:00:06")]
    assert tablet["link"] == "wifi" and tablet["via"]["name"] == "uap-nanohd" and tablet["ssid"] == "Home"
    nas = kinds[("uplink", "00:11:32:aa:bb:cc")]
    assert nas["port_no"] == 3 and nas["name"] == "DiskStation"
    assert kinds[("tracker", "02:aa:bb:cc:dd:ee")]["ip"] == "192.168.1.70"   # no AP known


def test_parse_unifi_official():
    cl = json.loads((FIX / "unifi_integration_clients.json").read_text())["data"]
    dv = json.loads((FIX / "unifi_integration_devices.json").read_text())["data"]
    out = c.parse_unifi_official(cl, dv)
    up = {s["mac"]: s for s in out if s["kind"] == "uplink"}
    assert up["de:ad:be:ef:00:06"]["via"]["name"] == "uap-nanohd" and up["de:ad:be:ef:00:06"]["link"] == "wifi"
    assert up["00:11:32:aa:bb:cc"]["link"] == "cable" and "port" not in up["00:11:32:aa:bb:cc"]
    assert not any(s.get("name") == "road-warrior" for s in out)   # VPN clients are not on the LAN
    assert {s["dtype"] for s in out if s["kind"] == "device"} == {"ap", "switch"}


def unifi_os_transport(seen: list):
    sta = (FIX / "unifi_stat_sta.json").read_text()
    dev = (FIX / "unifi_stat_device.json").read_text()

    def handle(req: httpx.Request) -> httpx.Response:
        seen.append((req.method, req.url.path, req.headers.get("x-csrf-token")))
        if req.url.path == "/api/auth/login":
            body = json.loads(req.content)
            if body["password"] != "pw":
                return httpx.Response(401)
            return httpx.Response(200, json={}, headers={"x-csrf-token": "tok", "set-cookie": "TOKEN=abc"})
        if req.url.path.endswith("/stat/sta"):
            return httpx.Response(200, text=sta)
        if req.url.path.endswith("/stat/device"):
            return httpx.Response(200, text=dev)
        if req.url.path == "/api/auth/logout":
            return httpx.Response(200, json={})
        return httpx.Response(404)
    return httpx.MockTransport(handle)


def test_unifi_classic_login_reads_and_logs_out():
    seen = []
    s = c.UnifiSettings(url="https://udm.local/", username="ro", password="pw", site="default")

    async def go():
        async with httpx.AsyncClient(transport=unifi_os_transport(seen)) as client:
            return await c.unifi_sightings(s, client)
    out = asyncio.run(go())
    assert any(x["kind"] == "uplink" and x.get("port") == "3" for x in out)
    paths = [p for _, p, _ in seen]
    assert paths == ["/api/auth/login", "/proxy/network/api/s/default/stat/sta",
                     "/proxy/network/api/s/default/stat/device", "/api/auth/logout"]
    assert all(t == "tok" for _, p, t in seen[1:])           # the CSRF token travels along
    assert all(m in ("GET", "POST") for m, _, _ in seen)


def test_unifi_classic_controller_fallback_and_wrong_password():
    seen = []

    def handle(req):
        seen.append(req.url.path)
        if req.url.path == "/api/login":
            return httpx.Response(400, json={"meta": {"rc": "error", "msg": "api.err.Invalid"}})
        return httpx.Response(404)
    s = c.UnifiSettings(url="https://ctrl:8443", username="ro", password="nope")

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
            return await c.unifi_sightings(s, client)
    try:
        asyncio.run(go())
        raise AssertionError("expected SourceError")
    except c.SourceError as e:
        assert e.code == "integration_unauthorized"
    assert seen == ["/api/auth/login", "/api/login"]


def test_unifi_api_key_pages_through_the_official_api():
    cl = json.loads((FIX / "unifi_integration_clients.json").read_text())
    dv = json.loads((FIX / "unifi_integration_devices.json").read_text())
    keys = []

    def handle(req):
        keys.append(req.headers.get("x-api-key"))
        p = req.url.path
        if p.endswith("/integration/v1/sites"):
            return httpx.Response(200, json={"data": [{"id": "s1", "internalReference": "default", "name": "Default"}]})
        if p.endswith("/sites/s1/clients"):
            return httpx.Response(200, json=cl)
        if p.endswith("/sites/s1/devices"):
            return httpx.Response(200, json=dv)
        return httpx.Response(404)
    s = c.UnifiSettings(url="https://udm.local", api_key="KEY")

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
            return await c.unifi_sightings(s, client)
    out = asyncio.run(go())
    assert {x["mac"] for x in out if x["kind"] == "uplink"} == {"de:ad:be:ef:00:06", "00:11:32:aa:bb:cc"}
    assert set(keys) == {"KEY"}


# ------------------------------------------------------------------ Home Assistant
def test_parse_ha_trackers():
    out = c.parse_ha_trackers(json.loads((FIX / "ha_states.json").read_text()))
    assert out == [
        {"source": "home_assistant", "kind": "tracker", "mac": "de:ad:be:ef:00:06", "ip": "192.168.1.50",
         "name": "kitchen-tablet", "link": None},
        {"source": "home_assistant", "kind": "tracker", "mac": "00:1b:a9:00:00:80", "ip": "192.168.1.80",
         "name": "printer", "link": "cable"},
    ]   # away (not_home) and GPS trackers are left out


# ------------------------------------------------------------------ the cache
def test_client_lists_refresh_and_status():
    config = cfg()
    walker = walker_for({"192.168.1.2": load_walk("switch.walk"), "192.168.1.1": load_walk("router_arp.walk")})
    lists = c.ClientLists(walker=walker)
    secrets = Secrets(snmp_community="s3cret")
    assert c.configured_sources(config, secrets) == ["snmp"]
    assert lists.status(config, secrets) == [{"source": "snmp", "at": None, "reason": "clients_pending", "params": {}}]
    asyncio.run(lists.refresh(config, secrets))
    st = lists.status(config, secrets)[0]
    assert st["reason"] == "clients_ok" and st["params"]["count"] == len(lists.sightings()) > 0
    assert {comm for _, comm, _ in walker.calls} == {"s3cret"}


def test_client_lists_snmp_failure_is_reported():
    async def broken(host, community, prefix):
        if host == "192.168.1.1":
            raise snmp.SnmpError("snmp_timeout")
        return load_walk("switch.walk")
    config = cfg()
    lists = c.ClientLists(walker=broken)
    asyncio.run(lists.refresh(config, Secrets()))
    st = lists.status(config, Secrets())[0]
    assert st["reason"] == "clients_partial" and st["params"]["devices"] == "Archer"

    async def dead(host, community, prefix):
        raise snmp.SnmpError("snmp_timeout")
    lists = c.ClientLists(walker=dead)
    asyncio.run(lists.refresh(config, Secrets()))
    assert lists.status(config, Secrets())[0]["reason"] == "clients_snmp_failed"


def test_unconfigured_sources_are_dropped():
    lists = c.ClientLists()
    lists.cache["unifi"] = {"at": 1, "sightings": [{"source": "unifi"}], "reason": "clients_ok", "params": {}}
    asyncio.run(lists.refresh(None, Secrets()))
    assert lists.cache == {} and lists.sightings() == []


# ------------------------------------------------------------------ admin API
def test_unifi_secrets_are_masked_and_merge(tmp_path):
    from .test_admin_api import H, make, setup_admin
    with make(tmp_path, {"version": 2, "sites": [{"id": "h", "name": "H"}], "nodes": []}) as cl:
        setup_admin(cl)
        r = cl.put("/api/admin/secrets", headers=H, json={"unifi": {
            "url": "https://udm.local", "username": "ro", "password": "pw-secret", "api_key": "key-secret",
            "verify_tls": True}})
        assert r.status_code == 200
        v = cl.get("/api/admin/secrets")
        assert "pw-secret" not in v.text and "key-secret" not in v.text
        assert v.json()["unifi"] == {"url": "https://udm.local", "username": "ro", "site": None, "verify_tls": True,
                                     "api_key_set": True, "password_set": True}
        cl.put("/api/admin/secrets", headers=H, json={"unifi": {"password": "", "verify_tls": False}})
        u = cl.get("/api/admin/secrets").json()["unifi"]
        assert u["password_set"] is False and u["api_key_set"] is True and u["verify_tls"] is False
        # the Test button with nothing usable
        cl.put("/api/admin/secrets", headers=H, json={"unifi": {"url": "", "api_key": ""}})
        t = cl.post("/api/admin/integrations/test", headers=H, json={"integration": "unifi"}).json()
        assert t["reason"] == "integration_not_configured" and t["params"]["integration"] == "unifi"


def test_discover_clients_endpoint(tmp_path):
    from .test_admin_api import H, make, setup_admin
    config = cfg().model_dump(mode="json", exclude_none=True)
    with make(tmp_path, config) as cl:
        setup_admin(cl)
        rt = cl.app.state.runtime
        rt.clients.walker = walker_for({"192.168.1.2": load_walk("switch.walk"),
                                        "192.168.1.1": load_walk("router_arp.walk")})
        assert cl.get("/api/admin/discover/clients").status_code == 200
        out = cl.get("/api/admin/discover/clients?refresh=true").json()
        assert out["sources"][0]["source"] == "snmp" and out["sources"][0]["reason"] == "clients_ok"
        by_ip = {d["ip"]: d for d in out["devices"]}
        assert by_ip["192.168.1.60"]["in_config"] is False
        assert by_ip["192.168.1.60"]["suggestion"]["reason"] == "router_client"
        assert out["new"] == sum(not d["in_config"] for d in out["devices"]) >= 1


def test_new_clients_reach_the_change_log(tmp_path):
    """The first read of a source is its baseline; a MAC seen later for the first time
    is logged once (`client_new`), with the suggested parent; a device on the map is not."""
    from .test_admin_api import H, make, setup_admin
    config = cfg().model_dump(mode="json", exclude_none=True)
    arp = load_walk("router_arp.walk")
    with make(tmp_path, config) as cl:
        setup_admin(cl)
        rt = cl.app.state.runtime
        tables = {"192.168.1.2": load_walk("switch.walk"), "192.168.1.1": dict(arp)}
        rt.clients.walker = walker_for(tables)
        cl.get("/api/admin/discover/clients?refresh=true")
        rt.history.flush()
        assert rt.history.changes()["entries"] == []  # the baseline

        tables["192.168.1.1"]["1.3.6.1.2.1.4.22.1.2.2.192.168.1.77"] = bytes.fromhex("0c8bfd0000aa")
        cl.get("/api/admin/discover/clients?refresh=true")
        cl.get("/api/admin/discover/clients?refresh=true")  # seen again: nothing new
        rt.history.flush()
        out = rt.history.changes()["entries"]
        assert [e["kind"] for e in out] == ["client_new"]
        p = out[0]["params"]
        assert p["ip"] == "192.168.1.77" and p["mac"] == "0c:8b:fd:00:00:aa"
        assert p["parent"] == "router" and p["parent_name"] == "Archer" and out[0]["site"] == "home"
        assert p["sources"] == ["snmp"] and out[0]["node"] is None

    # after a restart the known MACs come from history.sqlite: still nothing new
    import asyncio
    with make(tmp_path, config) as cl:
        rt = cl.app.state.runtime
        rt.clients.walker = walker_for(tables)
        rt.note_clients()  # nothing read yet: no source succeeded, nothing happens
        asyncio.run(rt.read_clients())
        rt.history.flush()
        assert [e["kind"] for e in rt.history.changes()["entries"]] == ["client_new"]
