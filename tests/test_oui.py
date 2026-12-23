import gzip

from backend import discovery as d
from backend import names
from backend import oui


def test_vendor_lookup_from_the_shipped_table():
    assert oui.vendor("50:c7:bf:12:34:56") == "TP-Link Technologies"
    assert oui.vendor("B8-27-EB-00-00-01") == "Raspberry Pi Foundation"
    assert oui.vendor("00:11:32:aa:bb:cc") == "Synology"
    assert oui.vendor("not a mac") is None and oui.vendor(None) is None
    assert oui.vendor("00:00:00:00:00") is None  # too short


def test_table_is_complete_and_sorted():
    lines = gzip.decompress(oui.DATA.read_bytes()).decode().splitlines()
    assert len(lines) > 30_000
    prefixes = [line.split("\t")[0] for line in lines]
    assert prefixes == sorted(prefixes) and len(set(prefixes)) == len(prefixes)


def test_private_mac():
    # iPhone / Android "private Wi-Fi address": second hex digit 2, 6, A or E
    for mac in ("da:a1:19:00:00:01", "3a:00:00:00:00:01", "a6:00:00:00:00:01", "0e:00:00:00:00:01"):
        assert oui.is_private(mac) and oui.vendor(mac) is None
    assert not oui.is_private("50:c7:bf:12:34:56")


def test_vendor_type():
    assert oui.vendor_type("Synology") == "nas"
    assert oui.vendor_type("Raspberry Pi Trading") == "pi"
    assert oui.vendor_type("Ubiquiti") == "ap"
    assert oui.vendor_type("Apple") == "phone" and oui.vendor_type("Intel Corporate") is None
    assert oui.vendor_type("TP-Link Technologies") is None and oui.vendor_type(None) is None


def test_guess_type_uses_the_vendor():
    gw = "192.168.0.1"
    # the gateway is the router whatever the vendor
    assert d.guess_type(gw, [], {}, None, gw, "f0:9f:c2:00:00:01") == "router"
    # one-product vendors decide
    assert d.guess_type("192.168.0.5", [22], {}, None, gw, "b8:27:eb:00:00:01") == "pi"
    assert d.guess_type("192.168.0.6", [], {}, None, gw, "f0:9f:c2:00:00:01") == "ap"
    # services win over a weak vendor hint; a vendor fills in when nothing else is known
    assert d.guess_type("192.168.0.7", [8001], {}, None, gw, "00:0e:58:00:00:01") == "tv"  # Sonos MAC, TV port
    assert d.guess_type("192.168.0.7", [], {}, None, gw, "00:0e:58:00:00:01") == "speaker"
    # nothing known, random MAC → a phone
    assert d.guess_type("192.168.0.8", [], {}, None, gw, "da:a1:19:00:00:01") == "phone"
    assert d.guess_type("192.168.0.9", [], {}, None, gw, "50:c7:bf:12:34:56") == "other"


def test_suggest_name_from_vendor():
    def name(ip, hostname, vendor):
        return names.rank(d.known_names(ip, hostname, {}, None, None, vendor))[0]["name"]
    assert name("192.168.0.23", None, "Ubiquiti") == "Ubiquiti .23"
    assert name("192.168.0.24", None, "Hon Hai Precision Industry") == "Hon Hai Precision Indust .24"
    assert name("192.168.0.25", "nas.lan", "Synology") == "nas"


def test_guess_type_from_the_users_real_scan():
    """Seen on the user's home network (2026-12-14), checked against their map."""
    gw = "192.168.0.1"
    apple = "3c:22:fb:00:00:01"
    assert oui.vendor(apple) == "Apple"
    assert d.guess_type("192.168.0.110", [5000, 62078], {}, None, gw, apple) == "streamer"  # Apple TV
    assert d.guess_type("192.168.0.139", [], {}, None, gw, apple) == "phone"                # iPhone, nothing open
    assert d.guess_type("192.168.0.140", [5000, 7000], {}, None, gw, apple) == "laptop"     # Mac: AirPlay only
    assert d.guess_type("192.168.0.165", [5000], {}, None, gw, "da:00:00:00:00:01") == "laptop"  # MacBook, private MAC
    assert d.guess_type("192.168.0.131", [], {}, None, gw, "da:00:00:00:00:02") == "phone"
    assert d.guess_type("192.168.0.148", [], {}, None, gw, "00:1b:21:00:00:01") == "other"   # Intel: desktop GAMING-PC
