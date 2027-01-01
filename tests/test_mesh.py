"""Mesh networks: `link.mesh` marks a router or access point as a mesh node, the link is its backhaul."""
import pytest

from backend import netlog, proposals, review
from backend.layout import build_view
from backend.schema import ConfigError, parse_config
from backend.store import dump_config

from .test_parents import found, run
from .test_review import cfg, codes, dev


def node(kind="wifi", type="router", **kw):
    return dev("slate", type, kind=kind, link={"mesh": True}, **kw)


def issue_codes(*nodes):
    with pytest.raises(ConfigError) as e:
        cfg(*nodes)
    return [i["code"] for i in e.value.issues]


@pytest.mark.parametrize("kind", ["wifi", "cable"])
@pytest.mark.parametrize("type", ["router", "ap"])
def test_backhaul_is_marked_on_the_edge(kind, type):
    edge = next(e for e in build_view(cfg(node(kind, type)))["edges"] if e["b"] == "slate")
    assert (edge["kind"], edge["mesh"]) == (kind, True)


def test_only_a_router_or_ap_on_wifi_or_a_cable():
    assert issue_codes(node(type="nas")) == ["mesh_wrong_type"]
    assert issue_codes(node("tailscale")) == ["mesh_wrong_link"]
    assert issue_codes(node("internet")) == ["mesh_wrong_link"]


def test_configs_without_a_mesh_are_written_as_before():
    c = cfg(dev("ap", "ap"))
    assert "mesh" not in dump_config(c)
    assert not any("mesh" in e for e in build_view(c)["edges"])
    off = parse_config({"sites": [{"id": "s", "name": "S"}], "nodes": [
        {"id": "a", "type": "router", "name": "A", "site": "s"},
        {"id": "b", "type": "router", "name": "B", "parent": "a", "link": {"mesh": False}}]})
    assert "mesh" not in dump_config(off)
    assert "mesh: true" in dump_config(cfg(node()))


def test_a_node_is_not_the_gateway_of_its_network():
    c = cfg(node(address="192.168.1.2"))
    r = run(c, sightings=[], results=[found("192.168.1.30")])["192.168.1.30"]
    assert [x["parent"] for x in (r["suggestion"], *r["alternatives"])] == [{"node": "router"}]


def test_no_wifi_guess_in_a_mesh():
    phone = [found("192.168.1.20", "3e:11:22:33:44:55", "phone", private_mac=True)]
    ap = dev("ap", "ap", address="192.168.1.3")
    offered = lambda c: {x["reason"] for r in run(c, sightings=[], results=[dict(phone[0])]).values()  # noqa: E731
                         for x in (r["suggestion"], *r["alternatives"])}
    assert "wifi_guess" in offered(cfg(ap))
    assert "wifi_guess" not in offered(cfg(ap, node(address="192.168.1.2")))
    # a mesh access point alone on the network is no guess either: the main router has Wi-Fi too
    assert "wifi_guess" not in offered(cfg(node(type="ap", address="192.168.1.2")))


def test_a_node_on_a_switch_port_is_not_the_uplink():
    from backend import parents
    mac = "aa:00:00:00:00:02"
    sw = dev("sw", "switch", address="192.168.1.5", mac="aa:00:00:00:00:05")
    for mesh in (True, False):
        c = cfg(sw, dev("slate", "router", parent="sw", address="192.168.1.2", mac=mac,
                        **({"link": {"mesh": True}} if mesh else {})))
        nodes = [n.model_dump(mode="json", exclude_none=True) for n in c.nodes]
        ix = parents.Index([found("192.168.1.2", mac, "router")], nodes)
        assert (mac in parents._uplink_markers(ix, {"node": "sw"})) is not mesh


def test_wifi_devices_of_a_node_can_roam_wired_ones_cannot():
    kids = lambda kind: [dev(x, parent="slate", kind=kind) for x in "abc"]  # noqa: E731
    assert review.single_points_of_failure(cfg(node(), *kids("wifi"))) == []
    assert codes(review.single_points_of_failure(cfg(node(), *kids("cable")))) == ["single_point_of_failure"]
    plain = dev("slate", "ap", kind="cable")
    assert codes(review.single_points_of_failure(cfg(plain, *kids("wifi")))) == ["single_point_of_failure"]


def test_change_log_and_proposals():
    old, new = cfg(dev("slate", "router", kind="wifi")), cfg(node())
    entries = [e for e in netlog.config_entries(old, new, None) if e["kind"] == "link_changed"]
    assert [(e["params"]["from"], e["params"]["to"]) for e in entries] == [("wifi", "mesh")]
    was = proposals.config_dict(old)
    move = lambda link, base=was: proposals.apply_operations(base, [{"op": "move_node", "id": "slate", "link": link}])  # noqa: E731
    now = move({"mesh": True})
    [change] = proposals.diff(was, now)
    assert [f["field"] for f in change["fields"]] == ["link.mesh"]
    link = lambda c: next(n for n in c["nodes"] if n["id"] == "slate")["link"]  # noqa: E731
    assert link(move({"kind": "cable"}, now)).get("mesh") is True
    assert "mesh" not in link(move({"kind": "internet"}, now))
