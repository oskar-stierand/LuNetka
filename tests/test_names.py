"""Names of found devices: the order of the sources and the probes that ask for them."""
import asyncio
import struct

import pytest

from backend import discovery as d
from backend import names as n
from backend import snmp


# ------------------------------------------------------------------ choosing
def test_order_of_sources():
    found = [("vendor", "Apple .5"), ("netbios", "NB"), ("mdns", "MD"), ("snmp", "SN"), ("upnp", "UP"),
             ("client_list", "CL"), ("dns", "DN")]
    assert [x["source"] for x in n.rank(found)] == ["dns", "client_list", "upnp", "snmp", "mdns", "netbios"]


def test_a_name_that_says_nothing_goes_behind_a_real_one():
    ranked = n.rank([("dns", "ESP_3F2A1B"), ("mdns", "Greenhouse"), ("vendor", "Espressif .7")])
    assert [x["name"] for x in ranked] == ["Greenhouse", "ESP_3F2A1B", "Espressif .7"]


@pytest.mark.parametrize("name, generic", [
    ("ESP_3F2A1B", True), ("esp32-a1b2c3", True), ("android-8f3c2b1a0d9e8f7a", True), ("dhcp-192-168-2-146", True),
    ("_gateway", True), ("localhost", True),
    ("Google-Home-0123456789abcdef0123456789abcdef", True), ("192.168.1.5", True),
    ("NPIABDA82", True), ("BRW0080927AFBCE", True), ("MAC-9196B6", True), ("macmini", False), ("hp-office", False),
    ("audiobookshelf", False), ("nas", False), ("DESKTOP-4F2K1AB", False), ("switch-2", False), ("iPhone", False),
    ("esphome-boiler", False), ("espresso", False), ("pi4", False), ("Android TV", False),
])
def test_is_generic(name, generic):
    assert n.is_generic(name) is generic


def test_an_identifier_is_not_a_name():
    ids = ["aabbccddeeff", "aa-bb-cc-dd-ee-ff", "0123456789abcdef0123456789abcdef", "12345678-1234-1234-1234-123456789abc"]
    assert n.rank([("mdns", x) for x in ids] + [("vendor", "Google .9")]) == [{"name": "Google .9", "source": "vendor"}]


def test_rank_drops_repeats_control_characters_and_unknown_sources():
    assert n.rank([("dns", "nas"), ("netbios", "NAS"), ("mdns", " a\x00b\n"), ("other", "x"), ("snmp", "")]) == [
        {"name": "nas", "source": "dns"}, {"name": "a b", "source": "mdns"}]
    assert len(n.rank([("dns", "x" * 200)])[0]["name"]) == n.MAX_NAME


def test_apply_without_any_name_keeps_the_address():
    r = {"ip": "10.0.0.5"}
    n.apply(r, [])
    assert (r["name"], r["name_from"], r["names"]) == ("10.0.0.5", "ip", [])


# ------------------------------------------------------------------ mDNS / LLMNR
def enc(*labels):
    return b"".join(bytes([len(x.encode())]) + x.encode() for x in labels) + b"\0"


def rr(name, kind, value):
    return name + struct.pack(">2HIH", kind, 1, 120, len(value)) + value


def answer(*records):
    return struct.pack(">6H", 0, 0x8400, 0, len(records), 0, 0) + b"".join(records)


def test_reverse_answer():
    data = answer(rr(enc("5", "0", "168", "192", "in-addr", "arpa"), n.PTR, enc("audiobookshelf", "local")))
    assert n.names_from_answers([("192.168.0.5", data)]) == {"192.168.0.5": ["audiobookshelf"]}


def test_chromecast_name_comes_before_its_made_up_host():
    inst = enc("Chromecast-abc", "_googlecast", "_tcp", "local")
    host = enc("0123456789abcdef0123456789abcdef", "local")
    data = answer(rr(enc("_googlecast", "_tcp", "local"), n.PTR, inst),
                  rr(inst, n.TXT, b"\x05id=ab\x0efn=Living Room"),
                  rr(inst, n.SRV, struct.pack(">3H", 0, 0, 8009) + host),
                  rr(host, n.A, bytes([192, 168, 0, 9])))
    assert n.names_from_answers([("192.168.0.9", data)])["192.168.0.9"][0] == "Living Room"


def test_airplay_name_with_dots_and_a_printer_shared_by_a_mac():
    air = answer(rr(enc("_airplay", "_tcp", "local"), n.PTR, enc("Living Room 2.0", "_airplay", "_tcp", "local")))
    shared = answer(rr(enc("_ipp", "_tcp", "local"), n.PTR, enc("HP @ iMac", "_ipp", "_tcp", "local")))
    out = n.names_from_answers([("10.0.0.2", air), ("10.0.0.3", shared)])
    assert out["10.0.0.2"] == ["Living Room 2.0"] and not out.get("10.0.0.3")


def test_compressed_names_and_garbage():
    head = struct.pack(">6H", 0, 0x8400, 0, 1, 0, 0)
    name = enc("5", "0", "168", "192", "in-addr", "arpa")
    data = head + rr(name, n.PTR, b"\x03nas\xc0" + bytes([12]))   # points at the first name
    assert n.names_from_answers([("x", data)])["192.168.0.5"] == ["nas"]
    loop = head + b"\xc0\x0c" + b"\0" * 10
    for bad in (b"", b"\0" * 11, loop, data[:-3], b"\xff" * 60, n.dns_query(["a.local"])):
        assert n.names_from_answers([("x", bad)]) == {}


# ------------------------------------------------------------------ device types
def service(kind, instance="Thing", **txt):
    inst = enc(instance, kind, "_tcp", "local")
    pairs = [f"{k}={v}".encode() for k, v in txt.items()]
    return answer(rr(enc(kind, "_tcp", "local"), n.PTR, inst),
                  rr(inst, n.TXT, b"".join(bytes([len(x)]) + x for x in pairs) or b"\0"))


@pytest.mark.parametrize("packet, expected", [
    (service("_airplay", model="AppleTV14,1"), ("streamer", True)),
    (service("_airplay", model="AudioAccessory5,1"), ("speaker", True)),
    (service("_airplay", model="MacBookPro18,3"), ("laptop", True)),
    (service("_airplay", "Studio iMac", model="Mac15,4"), ("desktop", True)),
    (service("_airplay", "Work", model="Mac14,2"), ("laptop", True)),
    (service("_companion-link", rpMd="iPhone15,2"), ("phone", True)),
    (service("_airplay", model="ShairportSync"), None),            # any computer can run it
    (service("_googlecast", md="Chromecast Ultra", ca="4101"), ("streamer", True)),
    (service("_googlecast", md="Nest Mini", ca="2052"), ("speaker", True)),
    (service("_googlecast", md="BRAVIA 4K", ca="2053"), ("tv", False)),
    (service("_googlecast", md="x", ca="9" * 200), None),
    (service("_sonos"), ("speaker", True)),
    (service("_ipp", "HP LaserJet"), ("printer", True)),
    (service("_ipp", "HP LaserJet @ iMac"), None),                 # shared by a computer
    (service("_hap", ci="2"), ("hub", False)),
    (service("_hap", ci="7"), None),
    (service("_http"), None),
])
def test_type_from_mdns(packet, expected):
    assert n.types_from_answers([("10.0.0.9", packet)]).get("10.0.0.9") == expected


def test_a_stated_model_goes_before_a_printing_service():
    for order in (1, -1):
        packets = [("10.0.0.9", service("_ipp", "Printer")), ("10.0.0.9", service("_airplay", model="Macmini9,1"))][::order]
        assert n.types_from_answers(packets)["10.0.0.9"] == ("desktop", True)


@pytest.mark.parametrize("ip, details_ports, hint, expected", [
    ("192.168.5.1", [], ("hub", True), "router"),       # the gateway stays a router
    ("192.168.5.20", [22], ("hub", False), "server"),   # an unsure hint does not replace a guess
    ("192.168.5.20", [22], ("printer", True), "printer"),
])
def test_when_the_hint_is_used(ip, details_ports, hint, expected):
    async def ping(x):
        return x == ip, 1.0

    async def nothing(*a):
        return {}

    async def details(x):
        return details_ports, None

    async def probe(ips):
        return {}, {ip: hint}

    job = d.ScanJob(subnet="192.168.5.0/24", gateway="192.168.5.1")
    asyncio.run(d.run_lan_scan(job, ping=ping, arp=nothing, ssdp=nothing, details=details, name_probe=probe))
    assert job.results[0]["type"] == expected


def test_printer_ports_unless_it_is_a_computer():
    assert d.guess_type("10.0.0.9", [80, 443, 445, 631, 9100], {}, None, None) == "printer"
    assert d.guess_type("10.0.0.9", [22, 631, 9100], {}, None, None) == "server"


# ------------------------------------------------------------------ NetBIOS
def nbstat(*entries):
    body = bytes([len(entries)]) + b"".join(
        name.encode().ljust(15) + bytes([suffix]) + struct.pack(">H", flags) for name, suffix, flags in entries)
    return struct.pack(">6H", 1, 0x8400, 0, 1, 0, 0) + b"\x20CK" + b"A" * 30 + b"\0" + struct.pack(
        ">2HIH", 0x21, 1, 0, len(body)) + body


def test_parse_netbios_takes_the_computer_not_the_workgroup():
    assert n.parse_netbios(nbstat(("WORKGROUP", 0, 0x8400), ("OFFICE-PC", 0x20, 0x400), ("OFFICE-PC", 0, 0x400))) == "OFFICE-PC"
    assert n.parse_netbios(nbstat(("WORKGROUP", 0, 0x8400))) is None
    for bad in (b"", b"\xff" * 30, nbstat(("PC", 0, 0x400))[:-10], n.NETBIOS_QUERY):
        assert n.parse_netbios(bad) is None


def test_netbios_query_is_50_bytes():
    assert len(n.NETBIOS_QUERY) == 50


# ------------------------------------------------------------------ probe
def test_probe_sends_the_own_community_only_to_snmp_devices(monkeypatch):
    asked = {}

    async def get(ip, community, oids, **kw):
        asked[ip] = community
        if ip == "10.0.0.3":
            raise snmp.SnmpError("snmp_timeout")
        return {n.SYS_NAME: "core.home.lan" if ip == "10.0.0.1" else "Office printer"}

    async def query(ip, port, payload, timeout, sem):
        return nbstat(("FILES", 0, 0x400)) if ip == "10.0.0.3" else None

    async def no_multicast(*a, **kw):
        raise AssertionError("not in this network")

    monkeypatch.setattr(n.snmp, "get", get)
    monkeypatch.setattr(n, "ask_multicast", no_multicast)
    ips = ["10.0.0.1", "10.0.0.2", "10.0.0.3"]
    out, types = asyncio.run(n.probe(ips, query, None, {"10.0.0.1": "secret"}))
    assert types == {}
    assert asked == {"10.0.0.1": "secret", "10.0.0.2": "public", "10.0.0.3": "public"}
    assert out == {"10.0.0.1": [("snmp", "core")], "10.0.0.2": [("snmp", "Office printer")],
                   "10.0.0.3": [("netbios", "FILES")]}


def test_scan_uses_the_probed_names():
    async def ping(ip):
        return ip in ("192.168.5.20", "192.168.5.21"), 1.0

    async def arp():
        return {}

    async def ssdp(client):
        return {}

    async def details(ip):
        return [], {"192.168.5.20": "ESP_3F2A1B.lan"}.get(ip)

    async def probe(ips):
        return {"192.168.5.20": [("mdns", "Greenhouse")]}, {"192.168.5.20": ("hub", False)}

    job = d.ScanJob(subnet="192.168.5.0/24")
    asyncio.run(d.run_lan_scan(job, ping=ping, arp=arp, ssdp=ssdp, details=details, name_probe=probe))
    a, b = job.view()["results"]
    assert (a["name"], a["name_from"]) == ("Greenhouse", "mdns")
    assert (a["type"], b["type"]) == ("hub", "other")
    assert a["names"][1] == {"name": "ESP_3F2A1B", "source": "dns"}
    assert (b["name"], b["name_from"], b["names"]) == ("192.168.5.21", "ip", [])
