"""Virtual machines and containers: found by their MAC address, linked to the host they run on."""
import pytest

from backend import discovery, linkspeed, oui, parents, review
from backend.layout import assign_sockets, build_view
from backend.schema import ConfigError, parse_config

VM, DOCKER, PHONE = "52:54:00:12:34:56", "02:42:c0:a8:01:37", "da:a1:19:00:00:01"


def config(*extra, nas=None):
    return parse_config({"version": 2, "sites": [{"id": "s", "name": "S"}], "nodes": [
        {"id": "net", "type": "internet", "name": "Internet", "site": "s"},
        {"id": "r", "type": "router", "name": "Router", "parent": "net", "address": "192.168.1.1"},
        {"id": "sw", "type": "switch", "name": "Switch", "parent": "r"},
        {"id": "nas", "type": "nas", "name": "NAS", "parent": "sw", "address": "192.168.1.10", "ports": {"lan": 1}},
        *extra]})


def guest(i, **kw):
    return {"id": f"g{i}", "type": "vm", "name": f"G{i}", "parent": "nas", "address": f"192.168.1.{50 + i}",
            "link": {"kind": "virtual"}, **kw}


@pytest.mark.parametrize("mac,kind", [
    (VM, "vm"), ("bc:24:11:00:00:01", "vm"), ("00:0c:29:00:00:01", "vm"), ("08:00:27:00:00:01", "vm"),
    ("00:15:5d:00:00:01", "vm"), ("00:16:3e:00:00:01", "vm"), ("00:1c:42:00:00:01", "vm"), ("00:05:69:00:00:01", "vm"),
    (DOCKER, "container"), (PHONE, None), ("3c:ec:ef:10:20:10", None), (None, None), ("", None)])
def test_type_from_the_mac_address(mac, kind):
    assert oui.virtual_type(mac) == kind


def test_a_guest_is_not_taken_for_a_phone():
    assert not oui.is_private(VM) and not oui.is_private(DOCKER) and oui.is_private(PHONE)
    guess = lambda mac, ports=(): discovery.guess_type("192.168.1.55", list(ports), {}, None, "192.168.1.1", mac)  # noqa: E731
    assert (guess(VM), guess(DOCKER), guess(PHONE)) == ("vm", "container", "phone")
    assert guess(VM, [22, 80]) == "vm"
    assert discovery.guess_type("192.168.1.1", [], {}, None, "192.168.1.1", VM) == "router"   # a virtual router


def test_a_guest_is_not_suggested_on_wifi():
    found = [{"ip": "192.168.1.55", "mac": VM, "private_mac": oui.is_private(VM), "type": "vm", "name": "vm"}]
    nodes = [{"id": "ap", "type": "ap", "name": "AP", "address": "192.168.1.2"}]
    [r] = parents.suggest(found, nodes, [], add_unseen=False)
    assert r["suggestion"] is None or r["suggestion"]["reason"] != "wifi_guess"


def test_a_guest_takes_no_port_of_its_host():
    cfg = config(guest(1), guest(2, type="container"))
    assert not {"g1", "g2"} & set(assign_sockets(cfg))
    edges = {e["b"]: e["kind"] for e in build_view(cfg)["edges"]}
    assert edges["g1"] == edges["g2"] == "virtual"


def test_a_port_cannot_be_set_for_it():
    with pytest.raises(ConfigError) as e:
        config(guest(1, link={"kind": "virtual", "socket": 1}))
    assert "socket_not_cable" in str(e.value.issues)


def test_guests_do_not_make_a_single_point_of_failure():
    assert review.single_points_of_failure(config(*(guest(i) for i in range(5)))) == []
    wired = [guest(i, type="desktop", parent="sw", link={"kind": "cable"}) for i in range(3)]
    [f] = review.single_points_of_failure(config(guest(8), *wired))
    assert f["params"]["count"] == 4 and "g8" not in f["nodes"]


def test_no_speed_is_estimated(tmp_path):
    targets = dict(linkspeed.LinkSpeed(tmp_path).estimate_targets(
        config(guest(1, monitor={"type": "ping"}), guest(2, type="desktop", link={"kind": "cable"}, monitor={"type": "ping"}))))
    assert "g1" not in targets and "g2" in targets
