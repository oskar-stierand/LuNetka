import asyncio
import ipaddress
import time

import pytest
import yaml

from backend import discovery as d
from backend import pollers

from .test_admin_api import H, make, setup_admin
from .test_config import minimal


# ------------------------------------------------------------------ subnets
@pytest.mark.parametrize("text,code", [
    ("nonsense", "subnet_invalid"),
    ("8.8.8.0/24", "subnet_not_private"),
    ("127.0.0.0/24", "subnet_not_private"),
    ("10.0.0.0/16", "subnet_too_large"),
])
def test_parse_subnet_rejects(text, code):
    with pytest.raises(d.SubnetError) as e:
        d.parse_subnet(text)
    assert str(e.value) == code


def test_parse_subnet_normalises():
    assert str(d.parse_subnet(" 192.168.0.17/24 ")) == "192.168.0.0/24"
    assert str(d.parse_subnet("10.1.0.0/22")) == "10.1.0.0/22"


def test_suggest_subnets(monkeypatch):
    monkeypatch.setattr(d, "local_ipv4", lambda: "192.168.0.50")
    monkeypatch.setattr(d, "in_container", lambda: False)
    out = d.suggest_subnets(["192.168.1.1", "", "8.8.8.8", "192.168.0.1"])
    assert out == {"subnets": [{"subnet": "192.168.1.0/24", "source": "config"},
                               {"subnet": "192.168.0.0/24", "source": "config"}],
                   "container_network": False}


def test_suggest_subnets_warns_in_docker_bridge(monkeypatch):
    monkeypatch.setattr(d, "local_ipv4", lambda: "172.18.0.2")
    monkeypatch.setattr(d, "in_container", lambda: True)
    assert d.suggest_subnets([])["container_network"] is True


# ------------------------------------------------------------------ parsers
def test_parse_proc_arp():
    text = """IP address       HW type     Flags       HW address            Mask     Device
192.168.0.1      0x1         0x2         aa:bb:cc:dd:ee:ff     *        eth0
192.168.0.9      0x1         0x0         00:00:00:00:00:00     *        eth0
"""
    assert d.parse_proc_arp(text) == {"192.168.0.1": "aa:bb:cc:dd:ee:ff"}


def test_parse_arp_an():
    text = """? (192.168.0.1) at a:bb:c:dd:ee:f on en0 ifscope [ethernet]
? (192.168.0.7) at (incomplete) on en0 ifscope [ethernet]
? (224.0.0.251) at 1:0:5e:0:0:fb on en0 ifscope permanent [ethernet]
"""
    assert d.parse_arp_an(text) == {"192.168.0.1": "0a:bb:0c:dd:ee:0f", "224.0.0.251": "01:00:5e:00:00:fb"}


def test_parse_description_ignores_entities():
    xml = """<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "boom">]><root><device>
    <deviceType>urn:schemas-upnp-org:device:InternetGatewayDevice:1</deviceType>
    <friendlyName> Archer AX10 </friendlyName><manufacturer>TP-Link</manufacturer>
    <modelName>Archer AX10</modelName><modelNumber>1.0</modelNumber></device></root>"""
    assert d.parse_description(xml) == {
        "deviceType": "urn:schemas-upnp-org:device:InternetGatewayDevice:1",
        "friendlyName": "Archer AX10", "manufacturer": "TP-Link",
        "modelName": "Archer AX10", "modelNumber": "1.0"}


@pytest.mark.parametrize("ip,ports,ssdp,host,expected", [
    ("192.168.0.1", [80], {}, None, "router"),
    ("192.168.0.2", [], {"deviceType": "urn:...:InternetGatewayDevice:1"}, None, "router"),
    ("192.168.0.3", [8123], {}, None, "pi"),
    ("192.168.0.4", [80, 443, 445], {}, None, "nas"),
    ("192.168.0.5", [5000, 5001], {}, None, "nas"),
    ("192.168.0.6", [5000, 62078], {}, None, "streamer"),     # AirPlay + lockdown: Apple TV, not a NAS
    ("192.168.0.7", [5000], {}, None, "other"),
    ("192.168.0.8", [3389, 445], {}, None, "desktop"),
    ("192.168.0.9", [22], {}, None, "server"),
    ("192.168.0.10", [], {}, "truenas.local", "nas"),
    ("192.168.0.11", [], {"friendlyName": "[TV] Samsung"}, None, "tv"),
])
def test_guess_type(ip, ports, ssdp, host, expected):
    assert d.guess_type(ip, ports, ssdp, host, "192.168.0.1") == expected


def test_suggest_name():
    assert d.suggest_name("1.2.3.4", {"friendlyName": "Living room TV"}, "tv.lan") == "Living room TV"
    assert d.suggest_name("1.2.3.4", {}, "nas.home.lan") == "nas"
    assert d.suggest_name("1.2.3.4", {}, "192-168-0-4.lan") == "1.2.3.4"
    assert d.suggest_name("1.2.3.4", {"manufacturer": "TP-Link", "modelName": "EAP"}, None) == "TP-Link EAP"


# ------------------------------------------------------------------ scan job
def test_run_lan_scan_merges_sources():
    async def ping(ip):
        return (ip in ("192.168.5.1", "192.168.5.20")), 1.5

    async def arp():  # .30 blocks ping but is in the ARP cache; 10.x is outside the subnet
        return {"192.168.5.1": "aa:aa:aa:aa:aa:01", "192.168.5.30": "aa:aa:aa:aa:aa:30", "10.0.0.1": "x"}

    async def ssdp(client):
        return {"192.168.5.1": {"friendlyName": "Archer AX10", "manufacturer": "TP-Link", "modelName": "Archer AX10"}}

    async def details(ip):
        return ({"192.168.5.20": [80, 443, 445]}.get(ip, []), {"192.168.5.30": "printer.lan"}.get(ip))

    job = d.ScanJob(subnet="192.168.5.0/24", gateway="192.168.5.1")
    asyncio.run(d.run_lan_scan(job, ping=ping, arp=arp, ssdp=ssdp, details=details))
    v = job.view()
    assert v["state"] == "done" and v["phase"] == "done"
    by_ip = {r["ip"]: r for r in v["results"]}
    assert list(by_ip) == ["192.168.5.1", "192.168.5.20", "192.168.5.30"]
    assert by_ip["192.168.5.1"] | {"latency_ms": None} == {
        "ip": "192.168.5.1", "mac": "aa:aa:aa:aa:aa:01", "vendor": None, "private_mac": True, "hostname": None, "name": "Archer AX10",
        "type": "router", "manufacturer": "TP-Link", "model": "Archer AX10", "ports": [],
        "latency_ms": None, "answers_ping": True}
    assert by_ip["192.168.5.20"]["type"] == "nas"
    assert by_ip["192.168.5.30"]["name"] == "printer" and by_ip["192.168.5.30"]["answers_ping"] is False


def test_run_lan_scan_bad_subnet():
    job = d.ScanJob(subnet="8.8.8.0/24")
    asyncio.run(d.run_lan_scan(job))
    assert job.state == "error" and job.error == "subnet_not_private" and job.finished


def test_run_lan_scan_never_hangs_on_errors():
    async def ping(ip):
        raise RuntimeError("boom")

    job = d.ScanJob(subnet="192.168.5.0/30")
    asyncio.run(d.run_lan_scan(job, ping=ping, arp=lambda: None, ssdp=lambda c: asyncio.sleep(0, {})))
    assert job.state == "error" and job.error == "scan_failed" and "boom" in job.detail


# ------------------------------------------------------------------ Tailscale
def test_tailscale_devices():
    ts = pollers.TailscaleCache()
    ts.load_status({
        "Self": {"HostName": "MacBook", "DNSName": "mac.tail.ts.net.", "TailscaleIPs": ["100.1.1.1", "fd7a::1"],
                 "OS": "macOS"},
        "Peer": {
            "a": {"HostName": "localhost", "DNSName": "phone-sam.tail.ts.net.", "TailscaleIPs": ["100.1.1.2"],
                  "OS": "iOS", "Online": True},
            "b": {"HostName": "truenas", "DNSName": "truenas.tail.ts.net.", "TailscaleIPs": ["fd7a::3", "100.1.1.3"],
                  "OS": "linux", "Online": False},
        }})
    devs = d.tailscale_devices(ts)
    assert [(x["name"], x["ip"], x["type"], x["online"], x["self"]) for x in devs] == [
        ("MacBook", "100.1.1.1", "laptop", True, True),
        ("phone-sam", "100.1.1.2", "phone", True, False),
        ("truenas", "100.1.1.3", "nas", False, False),
    ]
    assert devs[1]["hostname"] == "phone-sam.tail.ts.net"


# ------------------------------------------------------------------ can this host see the subnet?
ROUTE = """Iface\tDestination\tGateway \tFlags\tRefCnt\tUse\tMetric\tMask\t\tMTU\tWindow\tIRTT
eno1\t00000000\t0100A8C0\t0003\t0\t0\t0\t00000000\t0\t0\t0
eno1\t0000A8C0\t00000000\t0001\t0\t0\t0\t00FFFFFF\t0\t0\t0
wg0\t0000010A\t00000000\t0001\t0\t0\t0\t0000FFFF\t0\t0\t0
"""


def test_parse_proc_route():
    assert [str(n) for n in d.parse_proc_route(ROUTE)] == ["192.168.0.0/24", "10.1.0.0/16"]
    assert d.parse_proc_route("header\nbroken line\n") == []


def src_from(table):
    """A fake route_source: the first matching prefix wins, else the default route."""
    def source(ip):
        for net, src in table.items():
            if net and ipaddress.IPv4Address(ip) in ipaddress.IPv4Network(net):
                return src
        return table.get("")
    return source


HOME = src_from({"192.168.0.0/24": "192.168.0.10", "": "192.168.0.10"})


@pytest.mark.parametrize("subnet, routes, source, reach", [
    ("192.168.0.0/24", [], HOME, "local"),
    # the office network of the laptop running the browser: only the default route
    ("172.16.200.0/22", [], HOME, "unreachable"),
    # a static route / VPN in the main table
    ("10.1.4.0/24", d.parse_proc_route(ROUTE), HOME, "routed"),
    # a Tailscale subnet route (its own table, other source address)
    ("192.168.50.0/24", [], src_from({"192.168.50.0/24": "100.70.10.10", "": "192.168.0.10"}), "routed"),
    # no network at all
    ("192.168.5.0/24", [], lambda ip: None, "unknown"),
])
def test_subnet_reach(subnet, routes, source, reach):
    r = d.subnet_reach(ipaddress.IPv4Network(subnet), source=source, routes=routes, container=False)
    assert r["reach"] == reach


def test_subnet_reach_docker_bridge_is_unknown():
    bridge = src_from({"": "172.17.0.2"})
    r = d.subnet_reach(ipaddress.IPv4Network("192.168.0.0/24"), source=bridge, routes=[], container=True)
    assert r == {"reach": "unknown", "host": "172.17.0.2"}


def test_reach_api_and_scan_warning(tmp_path, monkeypatch):
    async def fake_scan(job, **_):
        job.state, job.phase = "done", "done"

    monkeypatch.setattr(d, "run_lan_scan", fake_scan)
    monkeypatch.setattr(d, "route_source", HOME)
    monkeypatch.setattr(d, "host_routes", lambda: [])
    monkeypatch.setattr(d, "in_container", lambda: False)
    with make(tmp_path) as c:
        assert c.get("/api/admin/discover/reach", params={"subnet": "192.168.0.0/24"}).status_code == 401
        setup_admin(c)
        r = c.get("/api/admin/discover/reach", params={"subnet": "192.168.0.0/24"}).json()
        assert r["reach"] == "local" and r["issues"] == []
        r = c.get("/api/admin/discover/reach", params={"subnet": "172.16.200.0/22"}).json()
        assert r["reach"] == "unreachable"
        assert r["issues"] == [{"code": "subnet_unreachable", "path": "subnet",
                                "params": {"subnet": "172.16.200.0/22", "host": "192.168.0.10"}}]
        bad = c.get("/api/admin/discover/reach", params={"subnet": "nonsense"})
        assert bad.status_code == 422 and bad.json()["issues"][0]["code"] == "subnet_invalid"
        # the scan still runs (a router may have its own route there), but carries the warning
        job = c.post("/api/admin/discover/lan", json={"subnet": "172.16.200.0/22"}, headers=H).json()
        assert job["warning"]["code"] == "subnet_unreachable" and job["warning"]["params"]["subnet"] == "172.16.200.0/22"
        time.sleep(0.05)
        job = c.post("/api/admin/discover/lan", json={"subnet": "192.168.0.0/24"}, headers=H).json()
        assert job["warning"] is None


# ------------------------------------------------------------------ API
def test_discovery_api_requires_login(tmp_path):
    with make(tmp_path) as c:
        assert c.get("/api/admin/discover/subnets").status_code == 401
        assert c.post("/api/admin/discover/lan", json={"subnet": "192.168.0.0/24"}, headers=H).status_code == 401
        assert c.get("/api/admin/discover/tailscale").status_code == 401


def test_discover_subnets_api(tmp_path, monkeypatch):
    monkeypatch.setattr(d, "local_ipv4", lambda: None)
    cfg = minimal()
    cfg["nodes"].append({"id": "r", "type": "router", "name": "R", "site": "home", "address": "10.9.8.1"})
    with make(tmp_path, cfg) as c:
        setup_admin(c)
        r = c.get("/api/admin/discover/subnets", params={"address": ["192.168.7.1"]}).json()
        subnets = [s["subnet"] for s in r["subnets"]]
        assert subnets[0] == "192.168.7.0/24" and "10.9.8.0/24" in subnets


def test_lan_scan_api(tmp_path, monkeypatch):
    async def fake_scan(job, **_):
        job.results = [{"ip": "192.168.0.9"}]
        job.state, job.phase = "done", "done"

    monkeypatch.setattr(d, "run_lan_scan", fake_scan)
    with make(tmp_path) as c:
        setup_admin(c)
        r = c.post("/api/admin/discover/lan", json={"subnet": "8.8.8.0/24"}, headers=H)
        assert r.status_code == 422 and r.json()["issues"][0]["code"] == "subnet_not_private"
        job = c.post("/api/admin/discover/lan", json={"subnet": "192.168.0.0/24"}, headers=H).json()
        for _ in range(50):
            v = c.get(f"/api/admin/discover/lan/{job['id']}").json()
            if v["state"] != "running":
                break
            time.sleep(0.02)
        assert v["state"] == "done" and v["results"] == [{"ip": "192.168.0.9"}]
        assert c.get("/api/admin/discover/lan/nope").status_code == 404


def test_tailscale_api_unavailable(tmp_path, monkeypatch):
    monkeypatch.setattr(pollers, "tailscale_candidates", lambda: [])
    with make(tmp_path) as c:
        setup_admin(c)
        assert c.get("/api/admin/discover/tailscale").json() == {
            "available": False, "reason": "tailscale_cli_missing", "params": {}, "devices": []}


# ------------------------------------------------------------------ YAML import / export
def test_export_and_import(tmp_path):
    with make(tmp_path, minimal()) as c:
        setup_admin(c)
        r = c.get("/api/admin/config/export")
        assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
        exported = r.text
        data = yaml.safe_load(exported)
        data["title"] = "Imported"
        text = yaml.safe_dump(data)
        # check only
        r = c.post("/api/admin/config/import", json={"yaml": text}, headers=H).json()
        assert r["ok"] and not r["applied"] and r["summary"]["title"] == "Imported"
        assert c.get("/api/config").json()["config"]["title"] != "Imported"
        # apply
        r = c.post("/api/admin/config/import", json={"yaml": text, "apply": True}, headers=H).json()
        assert r["applied"] and c.get("/api/config").json()["config"]["title"] == "Imported"
        assert (tmp_path / "config.yaml.bak").exists()


def test_import_v1_is_migrated(tmp_path):
    from pathlib import Path
    v1 = (Path(__file__).parent / "fixtures" / "config_v1.yaml").read_text()
    with make(tmp_path) as c:
        setup_admin(c)
        r = c.post("/api/admin/config/import", json={"yaml": v1}, headers=H).json()
        assert r["ok"] and r["summary"]["migrated"] is True and r["summary"]["nodes"] > 5


@pytest.mark.parametrize("text,code", [
    ("title: [unclosed", "yaml_error"),
    ("- just\n- a list\n", "not_a_mapping"),
    ("version: 2\nsites: []\nnodes: [{id: a, type: nas, name: A, site: nowhere}]\n", "site_not_found"),
])
def test_import_rejects(tmp_path, text, code):
    with make(tmp_path, minimal()) as c:
        setup_admin(c)
        r = c.post("/api/admin/config/import", json={"yaml": text, "apply": True}, headers=H)
        assert r.status_code == 422 and r.json()["issues"][0]["code"] == code
        assert not (tmp_path / "config.yaml.bak").exists()  # nothing was saved


@pytest.mark.parametrize("ports,ssdp,host,expected", [
    ([8001, 8080], {}, None, "tv"),
    ([], {"deviceType": "urn:schemas-upnp-org:device:MediaRenderer:1", "friendlyName": "[TV] Samsung LED40"}, None, "tv"),
    ([62078], {}, "apple-tv.local", "phone"),  # hostname alone without "apple tv" text stays a phone guess
    ([], {"modelName": "Apple TV"}, None, "streamer"),
    ([], {"friendlyName": "Chromecast Ultra"}, None, "streamer"),
    ([], {"friendlyName": "Living room", "manufacturer": "LG", "server": "WebOS/4.1"}, None, "tv"),
    ([], {"modelName": "Pixel", "server": "Android"}, None, "phone"),
])
def test_guess_tv(ports, ssdp, host, expected):
    assert d.guess_type("192.168.0.50", ports, ssdp, host, "192.168.0.1") == expected
