import asyncio
import ipaddress
import time

import pytest
import yaml

from backend import discovery as d
from backend import names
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


def test_known_names():
    def best(hostname, ssdp):
        return [(n["source"], n["name"]) for n in names.rank(d.known_names("1.2.3.4", hostname, ssdp, None, None, None))]
    assert best("tv.lan", {"friendlyName": "Living room TV"}) == [("dns", "tv"), ("upnp", "Living room TV")]
    assert best("nas.home.lan", {}) == [("dns", "nas")]
    assert best("192-168-0-4.lan", {}) == []
    assert best(None, {"manufacturer": "TP-Link", "modelName": "EAP"}) == [("model", "TP-Link EAP")]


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
        "latency_ms": None, "answers_ping": True, "unifi": None, "name_from": "upnp",
        "names": [{"name": "Archer AX10", "source": "upnp"}, {"name": "TP-Link Archer AX10", "source": "model"}],
        "suggestion": None, "alternatives": [], "seen_by": []}
    assert by_ip["192.168.5.20"]["type"] == "nas"
    # no client lists: only the weak "behind the scanned gateway" suggestion
    assert by_ip["192.168.5.20"]["suggestion"]["reason"] == "gateway"
    assert by_ip["192.168.5.20"]["suggestion"]["parent"] == {"ip": "192.168.5.1"}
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


# ------------------------------------------------------------------ Ubiquiti discovery (UDP 10001)
# A real reply of the UAP-nanoHD on the user's cottage network, captured over a
# Tailscale subnet router (where ARP gave no MAC and UPnP was not seen).
from pathlib import Path  # noqa: E402

NANOHD = bytes.fromhex((Path(__file__).parent / "fixtures" / "unifi_uap_nanohd.hex").read_text().strip())


def _tlv(t: int, v: bytes) -> bytes:
    return bytes([t]) + len(v).to_bytes(2, "big") + v


def _reply(*tlvs: bytes) -> bytes:
    body = b"".join(tlvs)
    return b"\x01\x00" + len(body).to_bytes(2, "big") + body


def test_parse_unifi_reply_real_nanohd():
    info = d.parse_unifi_reply(NANOHD)
    assert info["model"] == "UAP-nanoHD"
    assert info["short_model"] == "U7NHD"
    assert info["hostname"] == "Cabin AP nanoHD"
    assert info["hwaddr"] == "d0:21:f9:00:00:03"
    assert info["ips"] == ["192.168.50.11"] and info["macs"] == ["d0:21:f9:00:00:03"]
    assert info["firmware"] == "BZ.mt7621_6.7.57+15670.260722.0519"
    assert info["uptime"] == 2891313
    assert d.unifi_mac(info, "192.168.50.11") == "d0:21:f9:00:00:03"
    assert d.unifi_type(info) == "ap"


def test_parse_unifi_reply_rejects_garbage():
    assert d.parse_unifi_reply(b"") is None
    assert d.parse_unifi_reply(b"\x01\x00") is None
    assert d.parse_unifi_reply(b"\x01\x00\x00\x00") is None            # our own request echoed
    assert d.parse_unifi_reply(b"\x02\x06\x00\x10" + b"\x00" * 16) is None  # v2 or unknown header
    assert d.parse_unifi_reply(b"HTTP/1.1 400 Bad Request\r\n\r\n") is None
    assert d.parse_unifi_reply(_reply(_tlv(0x99, b"xyz"))) is None     # only unknown types


def test_parse_unifi_reply_truncated_keeps_what_was_read():
    cut = NANOHD[:NANOHD.index(b"Cabin AP") + 4]  # the hostname TLV is cut short
    info = d.parse_unifi_reply(cut)
    assert info["hwaddr"] == "d0:21:f9:00:00:03" and info["uptime"] == 2891313
    assert "hostname" not in info and "model" not in info
    # a header that claims more than arrived reads only what is there
    short = _reply(_tlv(0x0B, b"ap"))[:-1]
    assert d.parse_unifi_reply(short) is None
    # a TLV header cut in the middle
    assert d.parse_unifi_reply(_reply(_tlv(0x0B, b"ap")) + b"\x0c\x00")["hostname"] == "ap"


def test_parse_unifi_reply_odd_values():
    info = d.parse_unifi_reply(_reply(
        _tlv(0x02, b"\x00" * 3),                       # wrong length: ignored
        _tlv(0x01, b"\xff" * 6),                       # broadcast MAC: ignored
        _tlv(0x0A, b"\x01"),                           # uptime of a wrong size: ignored
        _tlv(0x0B, b"\xff\xfeswitch\x00"),             # bad UTF-8 and NUL padding
        _tlv(0x15, b"USW-Lite-8-PoE"),
        _tlv(0x14, b"later model TLV loses"),
        _tlv(0x02, bytes.fromhex("aabbccddee01") + bytes([10, 0, 0, 2])),
        _tlv(0x02, bytes.fromhex("aabbccddee02") + bytes([192, 168, 1, 2])),
    ))
    assert info["model"] == "USW-Lite-8-PoE" and "uptime" not in info and "hwaddr" not in info
    assert info["hostname"].endswith("switch")
    assert d.unifi_type(info) == "switch"
    assert d.unifi_mac(info, "192.168.1.2") == "aa:bb:cc:dd:ee:02"
    assert d.unifi_mac(info, "172.16.0.9") == "aa:bb:cc:dd:ee:01"  # no IP match: first MAC


@pytest.mark.parametrize("model,short,kind", [
    ("UAP-nanoHD", None, "ap"), ("U6-Lite", None, "ap"), (None, "U7PG2", "ap"),
    ("USW-24-PoE", None, "switch"), ("US-8-60W", None, "switch"),
    ("UDM-Pro", None, "router"), ("UXG-Lite", None, "router"), ("USG-3P", None, "router"),
    ("NanoStation 5AC", "NS5AC", None), (None, None, None),
])
def test_unifi_type(model, short, kind):
    assert d.unifi_type({"model": model, "short_model": short}) == kind


def test_unifi_probe_against_a_local_responder():
    async def main():
        loop = asyncio.get_running_loop()
        got = []

        class Responder(asyncio.DatagramProtocol):
            def connection_made(self, t):
                self.t = t

            def datagram_received(self, data, addr):
                got.append(data)
                self.t.sendto(NANOHD, addr)

        t, _ = await loop.create_datagram_endpoint(Responder, local_addr=("127.0.0.1", 0))
        port = t.get_extra_info("sockname")[1]
        try:
            info = await d.unifi_probe("127.0.0.1", asyncio.Semaphore(2), timeout=1, port=port)
        finally:
            t.close()
        return info, got

    info, got = asyncio.run(main())
    assert got == [d.UNIFI_PROBE] and info["model"] == "UAP-nanoHD"


def test_unifi_probe_silent_host_is_bounded():
    async def main():
        loop = asyncio.get_running_loop()
        got = []

        class Silent(asyncio.DatagramProtocol):
            def datagram_received(self, data, addr):
                got.append(data)

        t, _ = await loop.create_datagram_endpoint(Silent, local_addr=("127.0.0.1", 0))
        port = t.get_extra_info("sockname")[1]
        start = time.monotonic()
        try:
            info = await d.unifi_probe("127.0.0.1", timeout=0.4, port=port)
        finally:
            t.close()
        return info, got, time.monotonic() - start

    info, got, took = asyncio.run(main())
    assert info is None and len(got) == 2 and took < 1.0  # one resend, then give up


def test_run_lan_scan_fills_in_unifi_identity():
    """Across a subnet router: no ARP, no UPnP, only SSH open; the UniFi reply
    gives name, MAC, vendor, model and type. Only live hosts are asked."""
    asked = []

    async def ping(ip):
        return ip in ("192.168.50.1", "192.168.50.11"), 20.0

    async def arp():
        return {}

    async def ssdp(client):
        return {}

    async def details(ip):
        return ([22] if ip == "192.168.50.11" else [80]), None

    async def unifi(ip):
        asked.append(ip)
        return d.parse_unifi_reply(NANOHD) if ip == "192.168.50.11" else None

    job = d.ScanJob(subnet="192.168.50.0/24", gateway="192.168.50.1")
    asyncio.run(d.run_lan_scan(job, ping=ping, arp=arp, ssdp=ssdp, details=details, unifi=unifi))
    assert sorted(asked) == ["192.168.50.1", "192.168.50.11"]
    r = {x["ip"]: x for x in job.view()["results"]}["192.168.50.11"]
    assert (r["name"], r["mac"], r["vendor"], r["manufacturer"], r["model"], r["type"]) == (
        "Cabin AP nanoHD", "d0:21:f9:00:00:03", "Ubiquiti", "Ubiquiti", "UAP-nanoHD", "ap")
    # firmware and uptime for the results list, and the hint to propose the `unifi` check
    assert r["unifi"]["firmware"] == "BZ.mt7621_6.7.57+15670.260722.0519" and r["unifi"]["uptime"] == 2891313
    assert {x["ip"]: x for x in job.view()["results"]}["192.168.50.1"]["unifi"] is None


# ------------------------------------------------------------------ TP-Link discovery (UDP 20002)
# A real reply of a Tapo P110 plug on the user's cottage network, captured over the
# Tailscale subnet router. device_id and owner (an account hash) are zeroed; the
# header's CRC is therefore stale, which the parser does not check.
P110 = bytes.fromhex((Path(__file__).parent / "fixtures" / "tapo_p110.hex").read_text().strip())


def _tdp(body: bytes, version: int = 2) -> bytes:
    return bytes([version, 0, 0, 1]) + len(body).to_bytes(2, "big") + b"\x02\x00" + b"\x00" * 8 + body


def test_parse_tplink_reply_real_p110():
    info = d.parse_tplink_reply(P110)
    assert info == {"brand": "Tapo", "device_type": "SMART.TAPOPLUG", "model": "P110(FR)",
                    "mac": "78:8c:b5:00:00:04", "ip": "192.168.50.4", "type": None}
    assert d.tplink_name(info, "192.168.50.4") == "Tapo P110 .4"
    assert b"88B8D7" not in P110  # the account hash stays out of the repo


def test_parse_tplink_reply_rejects_garbage():
    assert d.parse_tplink_reply(b"") is None
    assert d.parse_tplink_reply(d.TPLINK_PROBE) is None                      # our own query echoed
    assert d.parse_tplink_reply(P110[:40]) is None                           # JSON cut short
    assert d.parse_tplink_reply(_tdp(b"not json")) is None
    assert d.parse_tplink_reply(_tdp(b"[1, 2]")) is None
    assert d.parse_tplink_reply(_tdp(b'{"error_code": -1, "result": {"device_model": "P110"}}')) is None
    assert d.parse_tplink_reply(_tdp(b'{"result": {"ip": "1.2.3.4"}}')) is None  # no type, no model
    assert d.parse_tplink_reply(_tdp(b'{"result": {"device_model": "P110"}}', version=1)) is None
    assert d.parse_tplink_reply(_tdp(b"\xff\xfe{}")) is None


def test_parse_tplink_reply_kinds_and_odd_values():
    hub = d.parse_tplink_reply(_tdp(b'{"result": {"device_type": "SMART.TAPOHUB", "device_model": "H100(EU)",'
                                    b' "mac": "zz", "ip": "nope"}, "error_code": 0}'))
    assert (hub["brand"], hub["type"], hub["mac"], hub["ip"]) == ("Tapo", "hub", None, None)
    kasa = d.parse_tplink_reply(_tdp(b'{"result": {"device_type": "SMART.KASAPLUG", "device_model": "KP125M(US)"}}'))
    assert kasa["brand"] == "Kasa" and d.tplink_name(kasa, "10.0.0.9") == "Kasa KP125M .9"
    other = d.parse_tplink_reply(_tdp(b'{"result": {"device_model": "X1"}}'))
    assert other["brand"] is None and d.tplink_name(other, "10.0.0.2") == "TP-Link X1 .2"


def test_tplink_probe_against_a_local_responder():
    async def main():
        loop = asyncio.get_running_loop()
        got = []

        class Responder(asyncio.DatagramProtocol):
            def connection_made(self, t):
                self.t = t

            def datagram_received(self, data, addr):
                got.append(data)
                self.t.sendto(P110, addr)

        t, _ = await loop.create_datagram_endpoint(Responder, local_addr=("127.0.0.1", 0))
        try:
            info = await d.tplink_probe("127.0.0.1", timeout=1, port=t.get_extra_info("sockname")[1])
        finally:
            t.close()
        return info, got

    info, got = asyncio.run(main())
    assert got == [d.TPLINK_PROBE] and info["model"] == "P110(FR)"


def test_run_lan_scan_fills_in_tapo_identity():
    """Across a subnet router: no ARP, only port 80; the TDP reply gives name, MAC,
    vendor and model, and the type stays `other` (not router/AP from the vendor)."""
    asked = []

    async def ping(ip):
        return ip in ("192.168.50.1", "192.168.50.4"), 20.0

    async def arp():
        return {}

    async def ssdp(client):
        return {}

    async def details(ip):
        return [80], None

    async def tplink(ip):
        asked.append(ip)
        return d.parse_tplink_reply(P110) if ip == "192.168.50.4" else None

    job = d.ScanJob(subnet="192.168.50.0/24", gateway="192.168.50.1")
    asyncio.run(d.run_lan_scan(job, ping=ping, arp=arp, ssdp=ssdp, details=details, tplink=tplink))
    assert sorted(asked) == ["192.168.50.1", "192.168.50.4"]
    r = {x["ip"]: x for x in job.view()["results"]}["192.168.50.4"]
    assert (r["name"], r["mac"], r["manufacturer"], r["model"], r["type"]) == (
        "Tapo P110 .4", "78:8c:b5:00:00:04", "TP-Link", "P110(FR)", "other")
    assert r["vendor"]  # from the OUI table (TP-Link), or the TP-Link fallback
