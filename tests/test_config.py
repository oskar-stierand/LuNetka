from pathlib import Path

import pytest
import yaml

from backend.layout import build_view
from backend.migrate import detect_version, migrate
from backend.schema import ConfigError, parse_config

FIXTURES = Path(__file__).parent / "fixtures"
ROOT = Path(__file__).parent.parent


def minimal(**over):
    data = {
        "version": 2,
        "sites": [{"id": "home", "name": "Home"}],
        "nodes": [
            {"id": "net", "type": "internet", "name": "Internet", "site": "home"},
            {"id": "router", "type": "router", "name": "Router", "parent": "net",
             "address": "192.168.1.1", "link": {"kind": "internet"}, "monitor": {"type": "ping"}},
            {"id": "nas", "type": "nas", "name": "NAS", "parent": "router", "address": "192.168.1.10"},
        ],
    }
    data.update(over)
    return data


def codes(data):
    with pytest.raises(ConfigError) as e:
        parse_config(data)
    return [i["code"] for i in e.value.issues]


# ------------------------------------------------------------------ schema
def test_minimal_config_is_valid():
    cfg = parse_config(minimal())
    assert cfg.language == "en"
    assert cfg.site_of("nas") == "home"


def test_empty_config_defaults():
    cfg = parse_config({"version": 2})
    assert cfg.nodes == [] and cfg.title == "My network"


def test_unknown_field_rejected():
    assert codes(minimal(colour="red")) == ["invalid_field"]


def test_unknown_language_rejected():
    assert "invalid_field" in codes(minimal(language="xx"))


def test_duplicate_node_id():
    d = minimal()
    d["nodes"].append({"id": "nas", "name": "dup", "parent": "router"})
    assert "duplicate_id" in codes(d)


def test_missing_parent_and_site():
    d = minimal()
    d["nodes"].append({"id": "pc", "name": "PC", "parent": "ghost"})
    d["nodes"].append({"id": "loose", "name": "Loose"})
    d["nodes"].append({"id": "far", "name": "Far", "site": "nowhere"})
    assert set(codes(d)) == {"parent_not_found", "node_without_site", "site_not_found"}


def test_parent_cycle_detected_once():
    d = minimal()
    d["nodes"] += [{"id": "a", "name": "A", "parent": "b"}, {"id": "b", "name": "B", "parent": "a"}]
    assert codes(d) == ["parent_cycle"]


def test_monitor_needs_target():
    d = minimal()
    d["nodes"][2]["address"] = None
    d["nodes"][2]["monitor"] = {"type": "ping"}
    assert codes(d) == ["monitor_needs_target"]


def test_http_monitor_requires_url():
    d = minimal()
    d["nodes"][2]["monitor"] = {"type": "http"}
    assert codes(d) == ["field_required"]  # a missing value names the device and field


def test_extra_link_to_unknown_node():
    assert codes(minimal(links=[{"a": "nas", "b": "ghost"}])) == ["link_node_not_found"]


def test_invalid_id_format():
    d = minimal()
    d["nodes"][2]["id"] = "Bad ID"
    assert "invalid_field" in codes(d)


# ------------------------------------------------------------------ layout
def test_layout_rows_follow_parents():
    d = minimal()
    d["nodes"].append({"id": "ap", "type": "ap", "name": "AP", "parent": "router",
                       "link": {"kind": "cable", "label": "1 Gbit"}})
    d["nodes"].append({"id": "phone", "type": "phone", "name": "Phone", "parent": "ap",
                       "link": {"kind": "wifi"}})
    view = build_view(parse_config(d))
    assert view["sites"][0]["levels"] == [["net"], ["router"], ["nas", "ap"], ["phone"]]
    assert {"a": "router", "b": "ap", "kind": "cable", "label": "1 Gbit"} in view["edges"]
    assert {"a": "router", "b": "nas", "kind": "cable", "label": None} in view["edges"]


def test_layout_groups_children_cable_first_then_wifi():
    d = minimal()
    d["nodes"] += [
        {"id": "laptop", "name": "Laptop", "parent": "router", "link": {"kind": "wifi"}},
        {"id": "tv", "name": "TV", "parent": "router"},
        {"id": "vpn", "name": "VPN", "parent": "router", "link": {"kind": "tailscale"}},
        {"id": "phone", "name": "Phone", "parent": "router", "link": {"kind": "wifi"}},
        {"id": "pc", "name": "PC", "parent": "router", "link": {"kind": "cable"}},
    ]
    view = build_view(parse_config(d))
    assert view["sites"][0]["levels"][2] == ["nas", "tv", "pc", "laptop", "phone", "vpn"]


def test_layout_child_in_other_site_is_root_there():
    d = minimal()
    d["sites"].append({"id": "vpn", "name": "VPN", "position": "bottom"})
    d["nodes"].append({"id": "laptop", "name": "Laptop", "parent": "router", "site": "vpn"})
    view = build_view(parse_config(d))
    assert view["sites"][1]["levels"] == [["laptop"]]
    assert view["sites"][0]["levels"][-1] == ["nas"]


# ------------------------------------------------------------------ migration
def test_v1_detected_and_migrated_to_valid_v2():
    raw = yaml.safe_load((FIXTURES / "config_v1.yaml").read_text())
    assert detect_version(raw) == 1
    data, migrated = migrate(raw)
    assert migrated and data["version"] == 2
    cfg = parse_config(data)
    view = build_view(cfg)
    rows = {s["id"]: s["levels"] for s in view["sites"]}
    # identical to the hand-written v1 rows
    for g in raw["groups"]:
        assert rows[g["id"]] == g["levels"]
    assert next(s for s in cfg.sites if s.id == "tail").position == "bottom"
    nodes = cfg.node_map()
    assert nodes["nas"].parent == "ax10" and nodes["nas"].link.label == "1 Gbit"
    assert nodes["mac"].parent == "tailnet" and nodes["mac"].link.kind == "tailscale"
    # tailnet ↔ nas / ha are not tree links → extra links
    assert {(l.a, l.b) for l in cfg.links} == {("tailnet", "nas"), ("tailnet", "ha")}
    assert len(view["edges"]) == len(raw["links"])


def test_v2_passes_through_unchanged():
    data, migrated = migrate(minimal())
    assert not migrated and data == minimal()


def test_example_config_is_valid_v2():
    raw = yaml.safe_load((ROOT / "backend" / "demo" / "config.yaml").read_text())
    assert detect_version(raw) == 2
    parse_config(raw)


# ------------------------------------------------------------------ port counts
def with_ports(node_id, ports, **extra):
    data = minimal()
    for n in data["nodes"]:
        if n["id"] == node_id:
            n["ports"] = ports
            n.update(extra)
    return data


def test_router_ports_lan_and_wan():
    cfg = parse_config(with_ports("router", {"lan": 4, "wan": 1}))
    ports = cfg.node_map()["router"].ports
    assert (ports.lan, ports.wan) == (4, 1)
    # passes through to the public config untouched
    dumped = cfg.model_dump(mode="json", exclude_none=True)
    assert dumped["nodes"][1]["ports"] == {"lan": 4, "wan": 1}


def test_switch_ports_default_to_no_wan():
    cfg = parse_config(with_ports("nas", {"lan": 16}, type="switch"))
    assert cfg.node_map()["nas"].ports.wan == 0


def test_no_ports_by_default():
    assert parse_config(minimal()).node_map()["router"].ports is None


@pytest.mark.parametrize("ports", [{"lan": 0}, {"lan": 53}, {"lan": 4, "wan": 3}, {"lan": 4, "wan": -1},
                                   {"lan": "many"}, {"lan": 4, "sfp": 2}])
def test_ports_shape_is_validated(ports):
    assert codes(with_ports("router", ports)) == ["invalid_field"]


def test_ports_need_a_lan_count():
    assert codes(with_ports("router", {"wan": 1})) == ["field_required"]


def test_ports_only_on_router_switch_ap():
    assert codes(with_ports("nas", {"lan": 2})) == ["ports_wrong_type"]
    parse_config(with_ports("nas", {"lan": 8}, type="ap"))


def test_wan_ports_only_on_a_router():
    assert codes(with_ports("nas", {"lan": 8, "wan": 1}, type="switch")) == ["ports_wan_router_only"]


# ------------------------------------------------------------------ pinned sockets (link.socket)
def cottage(**pins):
    """The user's cottage: NE200 → HP 1410 16G (16 ports) → Home Assistant, Tapo H200."""
    nodes = [
        {"id": "o2", "type": "internet", "name": "O2", "site": "home"},
        {"id": "ne200", "type": "modem5g", "name": "NE200", "parent": "o2", "link": {"kind": "internet"}},
        {"id": "hp", "type": "switch", "name": "HP 1410 16G", "parent": "ne200", "ports": {"lan": 16}},
        {"id": "ha", "type": "pi", "name": "Home Assistant", "parent": "hp"},
        {"id": "tapo", "type": "hub", "name": "Tapo H200", "parent": "hp", "link": {"label": "100 Mbit"}},
        {"id": "pc", "type": "desktop", "name": "PC", "parent": "hp"},
    ]
    for n in nodes:
        if n["id"] in pins:
            n.setdefault("link", {})["socket"] = pins[n["id"]]
    return minimal(nodes=nodes)


def test_socket_is_valid_and_optional():
    cfg = parse_config(cottage(ha=5, tapo=12))
    assert cfg.node_map()["ha"].link.socket == 5
    assert cfg.node_map()["pc"].link is None


@pytest.mark.parametrize("sock", [0, 53, "five", -1])
def test_socket_shape_is_validated(sock):
    assert codes(cottage(ha=sock)) == ["invalid_field"]


def test_socket_within_the_parent_ports():
    assert codes(cottage(ha=17)) == ["socket_out_of_range"]
    with pytest.raises(ConfigError) as e:
        parse_config(cottage(ha=17))
    assert e.value.issues[0]["params"] == {"node": "Home Assistant", "parent": "HP 1410 16G",
                                            "socket": 17, "max": 16}
    parse_config(cottage(ha=16))


def test_two_devices_cannot_share_a_socket():
    with pytest.raises(ConfigError) as e:
        parse_config(cottage(ha=5, tapo=5))
    [issue] = e.value.issues
    assert issue["code"] == "socket_taken"
    assert issue["params"]["other"] == "Home Assistant" and issue["path"] == "nodes.4.link.socket"


def test_socket_needs_a_port_count_and_a_cable():
    d = cottage(ha=3)
    del d["nodes"][2]["ports"]
    assert codes(d) == ["socket_without_ports"]
    d = cottage(ha=3)
    d["nodes"][3]["link"]["kind"] = "wifi"
    assert codes(d) == ["socket_not_cable"]


def test_pinned_children_are_drawn_in_socket_order():
    from backend.layout import assign_sockets
    cfg = parse_config(cottage(ha=5, tapo=12))
    # pins first; the uplink takes the lowest socket left (1), pc the next free (2)
    assert assign_sockets(cfg) == {"ha": 5, "tapo": 12, "pc": 2}
    assert build_view(cfg)["sites"][0]["levels"][-1] == ["pc", "ha", "tapo"]
    # a child pinned to port 1 of a switch moves the uplink to the next free socket
    cfg = parse_config(cottage(tapo=1))
    assert assign_sockets(cfg) == {"tapo": 1, "ha": 3, "pc": 4}


def test_socket_assignment_on_a_router_and_overflow():
    from backend.layout import assign_sockets
    d = minimal()
    d["nodes"][1]["ports"] = {"lan": 2, "wan": 1}
    d["nodes"] += [{"id": "tv", "type": "tv", "name": "TV", "parent": "router"},
                   {"id": "atv", "type": "streamer", "name": "Apple TV", "parent": "router",
                    "link": {"socket": 1}}]
    # the router's uplink is in the WAN: LAN 1 is Apple TV's, nas gets 2, tv does not fit
    assert assign_sockets(parse_config(d)) == {"atv": 1, "nas": 2}
