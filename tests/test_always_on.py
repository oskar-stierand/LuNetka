"""Which devices should run all the time: the type's default, the user's switch, and what
the review, the repeated outages and the weekly summary do with it."""
import json
import re
from pathlib import Path

import pytest

from backend import discovery, oui, outages, review, schema
from backend.history import History
from backend.proposals import apply_operations
from backend.schema import parse_config

from .test_review import NOW, cfg, dev

ROOT = Path(__file__).parent.parent
LOW = {"up": 957, "down": 43, "flaps": 12, "down_s": 26000}   # 95.7 %, about 7 hours


def low(c, *ids):
    return [f["nodes"][0] for f in review.outages(c, uptime={i: LOW for i in ids})]


def test_every_type_has_a_default_and_nothing_is_assumed_about_other():
    on = {t for t in schema.NODE_TYPES if t in schema.ALWAYS_ON_TYPES}
    assert on == {"modem5g", "router", "switch", "ap", "hub", "nas", "server", "pi", "vm", "container", "pangolin"}
    c = cfg(dev("washer", "appliance"), dev("thing", "other"), dev("nas", "nas"), dev("pc", "desktop"))
    assert low(c, "washer", "thing", "nas", "pc") == ["nas"]


def test_the_switch_wins_over_the_type():
    c = cfg(dev("cam", "other", always_on=True), dev("lab", "server", always_on=False), dev("pc", "desktop", always_on=True))
    assert low(c, "cam", "lab", "pc") == ["cam", "pc"]
    assert outages._eligible(c) == {"router", "cam", "pc"}   # repeated outages and the weekly summary agree


def test_internet_and_tailscale_nodes_are_never_always_on():
    c = cfg({"id": "ts", "type": "tailscale", "name": "TS", "parent": "router", "always_on": True,
             "address": "100.64.0.1", "monitor": {"type": "ping"}})
    assert low(c, "ts") == []


def test_finding_says_how_long_and_how_many():
    [f] = review.outages(cfg(dev("nas", "nas")), uptime={"nas": LOW})
    assert f["params"] == {"availability": 95.7, "flaps": 12, "down_s": 26000, "days": 7}
    # down for the whole window: no online sample before it, still one outage
    [f] = review.outages(cfg(dev("nas", "nas")), uptime={"nas": {"up": 0, "down": 900, "flaps": 0, "down_s": 27000}})
    assert f["severity"] == "problem" and f["params"]["flaps"] == 1


def test_a_pause_of_lunetka_is_not_counted_as_down_time(tmp_path):
    h = History(tmp_path)
    start = NOW - 86400
    for i in range(100):
        h.write([("a", 0 if i < 10 else 1, None)], start + i * 30)
    for i in range(100):   # LuNetka was off for 10 hours; the device is down when it starts again
        h.write([("a", 0 if i < 10 else 1, None)], start + 36000 + i * 30)
    assert h.summary(7, now=NOW)["a"] == {"up": 180, "down": 20, "flaps": 1, "down_s": 600}
    h.close()


def test_the_switch_is_kept_in_the_config_file(tmp_path):
    from backend.store import dump_config
    c = cfg(dev("cam", "other", always_on=True), dev("lab", "server", always_on=False), dev("nas", "nas"))
    text = dump_config(c)
    assert "always_on: true" in text and "always_on: false" in text and text.count("always_on") == 2


def test_assistant_can_propose_it_and_take_it_back():
    base = cfg(dev("lab", "server")).model_dump(mode="json", exclude_none=True)
    off = apply_operations(base, [{"op": "update_node", "id": "lab", "set": {"always_on": False}}])
    assert parse_config(off).node_map()["lab"].always_on is False
    back = apply_operations(off, [{"op": "update_node", "id": "lab", "set": {"always_on": None}}])
    assert parse_config(back).node_map()["lab"].always_on is None


@pytest.mark.parametrize("name,kind", [
    ("BSH Hausgeräte", "appliance"), ("Miele & Cie", "appliance"), ("iRobot", "appliance"),
    ("Qingdao Haier Technology", "appliance"), ("Qingdao Haier Multimedia", None), ("Limidea Concept", None),
    ("Espressif", None), ("Apple", "phone")])
def test_vendor_type(name, kind):
    assert oui.vendor_type(name) == kind


def test_a_bsh_washer_is_found_as_an_appliance():
    assert discovery.guess_type("192.168.0.157", [], {}, None, "192.168.0.1", "38:b4:d3:00:00:01") == "appliance"
    # services say more than the vendor
    assert discovery.guess_type("192.168.0.157", [22], {}, None, "192.168.0.1", "38:b4:d3:00:00:01") == "server"


def test_frontend_uses_the_same_types():
    js = (ROOT / "frontend/src/lib/wizard.js").read_text()
    def types(name):
        return re.findall(r"'(\w+)'", re.search(rf"{name} = \[(.*?)\]", js, re.S).group(1))
    assert tuple(types("ALWAYS_ON_TYPES")) == schema.ALWAYS_ON_TYPES
    assert set(types("DEVICE_TYPES")) | {"internet", "modem5g", "tailscale", "pangolin"} == set(schema.NODE_TYPES)
    icons = (ROOT / "frontend/src/lib/icons.js").read_text()
    assert all(re.search(rf"^  {t}:", icons, re.M) for t in schema.NODE_TYPES)


def test_text_has_every_value_in_every_language():
    for p in (ROOT / "frontend/src/locales").glob("*.json"):
        text = json.loads(p.read_text())["review"]["code"]["frequent_outages"]
        assert set(re.findall(r"{(\w+)}", text)) == {"name", "days", "down", "availability", "flaps", "always_on"}, p.name
