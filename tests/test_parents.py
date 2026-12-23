"""Parent suggestions (backend/parents.py): evidence from the client lists ranked
into a parent with a confidence and a reason."""
import asyncio
import ipaddress
import json

from backend import clients as c
from backend import parents as p
from backend.schema import parse_config
from backend.store import Secrets

from .test_clients import FIX, cfg, load_walk, walker_for

NET = ipaddress.IPv4Network("192.168.1.0/24")


def found(ip, mac=None, type="other", name=None, **kw):
    return {"ip": ip, "mac": mac, "type": type, "name": name or ip, "name_from": "ip" if not name else "dns",
            "hostname": kw.pop("hostname", None), "private_mac": kw.pop("private_mac", False),
            "vendor": None, "ports": [], "answers_ping": True, **kw}


def scan():
    return [
        found("192.168.1.1", "aa:00:00:00:00:01", "router", "Archer"),
        found("192.168.1.2", "00:11:22:00:00:02", "switch", "Core switch"),
        found("192.168.1.3", "00:11:32:aa:bb:cc", "nas", "diskstation"),
        found("192.168.1.11", "74:83:c2:00:00:05", "ap", "uap-nanohd", hostname="uap-nanohd.lan"),
        found("192.168.1.20", "3e:11:22:33:44:55", "phone", private_mac=True),
        found("192.168.1.30", "00:aa:00:00:00:30"),
        found("192.168.1.40", "00:0c:29:00:00:07", "server", "vm1"),
        found("192.168.1.50", "de:ad:be:ef:00:06", "phone", private_mac=True),
    ]


def node_dicts(config):
    return [n.model_dump(mode="json", exclude_none=True) for n in config.nodes]


def snmp_sightings(config):
    walker = walker_for({"192.168.1.2": load_walk("switch.walk"), "192.168.1.1": load_walk("router_arp.walk")})
    lists = c.ClientLists(walker=walker)
    asyncio.run(lists.refresh(config, Secrets()))
    return lists.sightings()


def run(config=None, sightings=None, results=None, **kw):
    config = config or cfg()
    sightings = snmp_sightings(config) if sightings is None else sightings
    out = p.suggest(results or scan(), node_dicts(config), sightings, net=NET, **kw)
    return {r["ip"]: r for r in out}


def test_alone_on_a_switch_port_is_strong_with_the_socket():
    nas = run()["192.168.1.3"]
    s = nas["suggestion"]
    assert s["parent"] == {"node": "sw"} and s["confidence"] == "strong" and s["reason"] == "switch_port"
    assert s["params"] == {"switch": "Core switch", "port": "Gi1/0/3"}
    assert s["port"] == "Gi1/0/3" and s["socket"] == 3 and s["link"] == "cable"
    # the router's ARP table is weaker evidence, kept as an alternative
    assert [(a["parent"], a["confidence"], a["reason"]) for a in nas["alternatives"]] == [
        ({"node": "router"}, "medium", "router_client")]
    assert nas["seen_by"] == ["snmp"]


def test_access_point_owns_its_port_and_its_clients_are_behind_it():
    r = run()
    ap = r["192.168.1.11"]["suggestion"]
    assert ap["parent"] == {"node": "sw"} and ap["confidence"] == "strong" and ap["socket"] == 5
    tablet = r["192.168.1.50"]["suggestion"]
    assert tablet["parent"] == {"ip": "192.168.1.11"} and tablet["confidence"] == "medium"
    assert tablet["reason"] == "behind_device"
    assert tablet["params"] == {"device": "uap-nanohd", "switch": "Core switch", "port": "Gi1/0/5"}
    assert tablet["socket"] is None


def test_several_unknown_devices_on_one_port_mean_something_unmanaged():
    vm = run()["192.168.1.40"]["suggestion"]
    assert vm["reason"] == "switch_port_shared" and vm["confidence"] == "medium"
    assert vm["parent"] == {"node": "sw"} and vm["params"]["count"] == 2 and vm["socket"] is None


def test_the_uplink_port_says_nothing():
    """The phone shows up on the switch's uplink (the router's port): it is not
    behind this switch. Left: the router's subnet (weak) and a Wi-Fi guess."""
    phone = run()["192.168.1.20"]
    assert phone["suggestion"]["reason"] == "same_subnet" and phone["suggestion"]["confidence"] == "weak"
    assert [(a["reason"], a["confidence"], a["parent"]) for a in phone["alternatives"]] == [
        ("wifi_guess", "guess", {"ip": "192.168.1.11"})]
    assert phone["alternatives"][0]["params"] == {"ap": "uap-nanohd", "why": "private_mac"}
    assert phone["alternatives"][0]["link"] == "wifi"


def test_no_evidence_falls_back_to_the_subnet_router():
    plain = run()["192.168.1.30"]["suggestion"]
    assert plain == {"parent": {"node": "router"}, "confidence": "weak", "reason": "same_subnet",
                     "params": {"router": "Archer"}, "link": None, "port": None, "socket": None}


def test_router_and_switch_get_no_parent_from_themselves():
    r = run()
    assert r["192.168.1.1"]["suggestion"] is None
    assert all(a["parent"] != {"node": "sw"} for a in [r["192.168.1.2"]["suggestion"] or {}])


def test_client_list_only_devices_are_added_in_the_subnet():
    r = run()
    extra = r["192.168.1.60"]
    assert extra["seen_only"] and not extra["answers_ping"] and extra["mac"] == "00:0c:29:00:00:99"
    assert extra["suggestion"]["reason"] == "router_client" and extra["suggestion"]["confidence"] == "medium"
    # outside the scanned subnet: not added
    outside = [{"source": "home_assistant", "kind": "tracker", "mac": "00:1b:a9:00:00:80", "ip": "10.0.0.5"}]
    assert "10.0.0.5" not in run(sightings=outside)


def test_a_pinned_socket_is_not_offered_again():
    config = cfg()
    data = config.model_dump(mode="json", exclude_none=True)
    data["nodes"].append({"id": "printer", "type": "other", "name": "Printer", "parent": "sw",
                          "link": {"kind": "cable", "socket": 3}})
    taken = parse_config(data)
    nas = p.suggest(scan(), node_dicts(taken), snmp_sightings(config), net=NET)
    s = next(r for r in nas if r["ip"] == "192.168.1.3")["suggestion"]
    assert s["reason"] == "switch_port" and s["socket"] is None and s["port"] == "Gi1/0/3"


def test_unifi_controller_names_ap_and_switch_port():
    sta = json.loads((FIX / "unifi_stat_sta.json").read_text())["data"]
    dev = json.loads((FIX / "unifi_stat_device.json").read_text())["data"]
    sightings = c.parse_unifi_classic(sta, dev)
    r = run(sightings=sightings)
    tablet = r["192.168.1.50"]["suggestion"]
    assert tablet["reason"] == "unifi_wifi" and tablet["confidence"] == "strong"
    assert tablet["parent"] == {"ip": "192.168.1.11"} and tablet["link"] == "wifi"
    assert tablet["params"] == {"ap": "uap-nanohd", "ssid": "Home"}
    nas = r["192.168.1.3"]["suggestion"]
    assert nas["reason"] == "unifi_switch_port" and nas["parent"] == {"node": "sw"} and nas["socket"] == 3
    assert r["192.168.1.11"]["suggestion"]["reason"] == "unifi_switch_port"
    # the guest phone the controller knows but the scan did not find
    assert r["192.168.1.70"]["seen_only"] and r["192.168.1.70"]["name"] == "guest-phone"


def test_client_lists_fill_in_mac_name_and_type():
    """A routed network (Tailscale subnet router): no ARP, so no MAC from the scan."""
    results = [found("192.168.1.80")]
    results[0]["name_from"] = "ip"
    ha = c.parse_ha_trackers(json.loads((FIX / "ha_states.json").read_text()))
    out = run(sightings=ha, results=results, add_unseen=False)
    pr = out["192.168.1.80"]
    assert pr["mac"] == "00:1b:a9:00:00:80" and pr["name"] == "printer" and pr["name_from"] == "client_list"
    assert pr["seen_by"] == ["home_assistant"]
    assert "192.168.1.50" not in out   # add_unseen=False
    # the client list (DHCP) goes before what the device says about itself, but after DNS
    named = [found("192.168.1.80", name="HP LaserJet")]
    named[0]["name_from"] = "upnp"
    assert run(sightings=ha, results=named, add_unseen=False)["192.168.1.80"]["names"] == [
        {"name": "printer", "source": "client_list"}, {"name": "HP LaserJet", "source": "upnp"}]
    named = [found("192.168.1.80", name="laserjet")]
    assert run(sightings=ha, results=named, add_unseen=False)["192.168.1.80"]["name"] == "laserjet"


def test_controller_device_type_replaces_other():
    dev = json.loads((FIX / "unifi_stat_device.json").read_text())["data"]
    out = run(sightings=c.parse_unifi_classic([], dev), results=[found("192.168.1.11", "74:83:c2:00:00:05")])
    assert out["192.168.1.11"]["type"] == "ap"


def test_gateway_found_in_the_scan_is_a_weak_parent():
    empty = parse_config({"version": 2, "sites": [{"id": "x", "name": "X"}], "nodes": []})
    out = p.suggest([found("10.0.0.1", type="router"), found("10.0.0.7")], node_dicts(empty), [],
                    gateway="10.0.0.1", net=ipaddress.IPv4Network("10.0.0.0/24"))
    s = {r["ip"]: r for r in out}["10.0.0.7"]["suggestion"]
    assert s["parent"] == {"ip": "10.0.0.1"} and s["reason"] == "gateway" and s["confidence"] == "weak"


def test_ranking_order():
    assert p.RANK["strong"] > p.RANK["medium"] > p.RANK["weak"] > p.RANK["guess"]


def test_the_one_new_router_found_is_a_weak_parent_without_a_gateway():
    empty = parse_config({"version": 2, "sites": [{"id": "x", "name": "X"}], "nodes": []})
    out = p.suggest([found("10.0.0.1", type="router"), found("10.0.0.7"), found("10.0.1.7")], node_dicts(empty), [])
    by = {r["ip"]: r for r in out}
    assert by["10.0.0.7"]["suggestion"]["reason"] == "gateway"
    assert by["10.0.1.7"]["suggestion"] is None        # another network
    assert by["10.0.0.1"]["suggestion"] is None
