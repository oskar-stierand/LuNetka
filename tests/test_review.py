"""Network review (backend/review.py): each rule on a small fixture, the API and the AI tool."""
import asyncio
import json
from pathlib import Path

from backend import review
from backend.history import History
from backend.schema import parse_config

from .test_admin_api import H, make, setup_admin
from .test_assistant import FakeRuntime, make_ai

ROOT = Path(__file__).parent.parent
NOW = 1_800_000_000


def cfg(*nodes, links=(), sites=None):
    """A home site: internet → router (gateway), plus the given nodes."""
    base = [
        {"id": "net", "type": "internet", "name": "Internet", "site": "home"},
        {"id": "router", "type": "router", "name": "Router", "parent": "net", "address": "192.168.1.1",
         "link": {"kind": "internet"}, "monitor": {"type": "ping"}},
    ]
    return parse_config({"version": 2, "sites": sites or [{"id": "home", "name": "Home"}],
                         "nodes": base + list(nodes), "links": list(links)})


def dev(id, type="other", parent="router", kind="cable", monitored=True, **kw):
    n = {"id": id, "type": type, "name": id.upper(), "parent": parent, "link": {"kind": kind, **kw.pop("link", {})},
         "address": kw.pop("address", f"192.168.1.{abs(hash(id)) % 200 + 20}"), **kw}
    if monitored:
        n["monitor"] = {"type": "ping"}
    return n


def codes(findings):
    return [f["code"] for f in findings]


# ------------------------------------------------------------------ single point of failure
def test_spof_switch_with_many_devices_behind_it():
    c = cfg(dev("sw", "switch"), dev("a", parent="sw"), dev("b", parent="sw"), dev("c", parent="sw"))
    [f] = review.single_points_of_failure(c)
    assert f == {"code": "single_point_of_failure", "severity": "info", "nodes": ["sw", "a", "b", "c"],
                 "params": {"count": 3}}


def test_spof_skips_gateway_small_subtrees_and_redundant_paths():
    # the router under the internet node has 4 devices behind it: never flagged
    c = cfg(dev("a"), dev("b"), dev("c"), dev("sw", "switch"), dev("d", parent="sw"), dev("e", parent="sw"))
    assert review.single_points_of_failure(c) == []  # sw has only 2
    # a second cable from a device behind the switch to the router bypasses it
    c = cfg(dev("sw", "switch"), dev("a", parent="sw"), dev("b", parent="sw"), dev("c", parent="sw"),
            links=[{"a": "c", "b": "router", "kind": "cable"}])
    assert review.single_points_of_failure(c) == []
    # a Tailscale extra link is no redundant LAN path
    c = cfg(dev("sw", "switch"), dev("a", parent="sw"), dev("b", parent="sw"), dev("c", parent="sw"),
            links=[{"a": "c", "b": "router", "kind": "tailscale"}])
    assert codes(review.single_points_of_failure(c)) == ["single_point_of_failure"]


# ------------------------------------------------------------------ Wi-Fi
def test_wifi_stationary_and_raised_when_parent():
    c = cfg(dev("pc", "desktop", kind="wifi"), dev("phone", "phone", kind="wifi"),
            dev("nas", "nas", kind="wifi"), dev("cam", parent="nas"), dev("tv", "tv"))
    out = {f["nodes"][0]: f for f in review.wifi_stationary(c)}
    assert set(out) == {"pc", "nas"}  # the phone may roam; the TV is on a cable
    assert out["pc"]["severity"] == "info" and out["pc"]["params"] == {"type": "desktop", "count": 0}
    assert out["nas"]["severity"] == "warning" and out["nas"]["nodes"] == ["nas", "cam"]


# ------------------------------------------------------------------ Tailscale
def test_tailscale_relayed_from_check_and_vpn_layer():
    c = cfg(dev("ha", "pi"), dev("pc", "desktop"), dev("tv", "tv"))
    status = {
        "ha": {"state": "online", "reason": "reachable",
               "tailscale": {"state": "online", "reason": "tailscale_relay", "params": {"relay": "fra"}}},
        "pc": {"state": "online", "reason": "tailscale_relay", "params": {"relay": "nue"}},
        "tv": {"state": "online", "reason": "tailscale_direct", "params": {}},
    }
    out = review.tailscale_relayed(c, status)
    assert [(f["nodes"], f["params"]["relay"]) for f in out] == [(["ha"], "fra"), (["pc"], "nue")]


# ------------------------------------------------------------------ unmonitored
def test_unmonitored_skips_internet_and_tailscale_nodes():
    c = parse_config({"version": 2, "sites": [{"id": "home", "name": "Home"}, {"id": "ts", "name": "TS"}],
                      "nodes": [{"id": "net", "type": "internet", "name": "I", "site": "home"},
                                {"id": "sw", "type": "switch", "name": "S", "parent": "net"},
                                {"id": "tn", "type": "tailscale", "name": "T", "site": "ts"},
                                dev("ok", parent="sw"), dev("bare", parent="sw", monitored=False)]})
    assert review.unmonitored(c) == [{"code": "unmonitored", "severity": "info", "nodes": ["sw", "bare"],
                                      "params": {"count": 2}}]
    assert review.unmonitored(cfg(dev("a"))) == []


# ------------------------------------------------------------------ outages
def test_outages_thresholds_and_user_powered_devices():
    c = cfg(dev("nas", "nas"), dev("sw", "switch"), dev("pi", "pi"), dev("pc", "desktop"), dev("new", "server"),
            dev("ok", "server"))
    uptime = {"nas": {"up": 80, "down": 20, "flaps": 3, "down_s": 600},     # 80 % → problem
              "sw": {"up": 970, "down": 30, "flaps": 2},     # 97 % → warning
              "pi": {"up": 1000, "down": 6, "flaps": 6},     # 99.4 % but 6 flaps → flapping
              "pc": {"up": 10, "down": 990, "flaps": 7},     # switched off at night: ignored
              "new": {"up": 5, "down": 5, "flaps": 1},       # too few samples
              "ok": {"up": 1000, "down": 1, "flaps": 1}}
    out = {f["nodes"][0]: f for f in review.outages(c, uptime=uptime)}
    assert set(out) == {"nas", "sw", "pi"}
    assert out["nas"]["code"] == "frequent_outages" and out["nas"]["severity"] == "problem"
    assert out["nas"]["params"] == {"availability": 80.0, "flaps": 3, "down_s": 600, "days": 7}
    assert out["sw"]["severity"] == "warning" and out["sw"]["params"]["availability"] == 97.0
    assert out["pi"]["code"] == "flapping" and out["pi"]["params"]["flaps"] == 6
    # the router (gateway) and unmonitored devices without history are fine
    assert review.outages(c, uptime={}) == []


def test_history_summary_counts_flaps(tmp_path):
    h = History(tmp_path)
    states = [1, 1, 0, 0, 1, 2, 0, 1, 1, 0]  # 2 = unknown, skipped: 1 → (2) → 0 is a flap
    for i, s in enumerate(states):
        h.write([("a", s, None), ("b", 1, 1.0)], NOW - 3600 + i * 30)
    h.write([("a", 0, None)], NOW - 8 * 86400)  # outside 7 days
    assert h.summary(7, now=NOW) == {"a": {"up": 5, "down": 4, "flaps": 3, "down_s": 135},
                                      "b": {"up": 10, "down": 0, "flaps": 0, "down_s": 0}}
    h.close()
    assert History(tmp_path / "none").summary(7, now=NOW) == {}


# ------------------------------------------------------------------ slow links
def neg(mbit, source="snmp"):
    return {"state": "online", "link": {"negotiated": {"mbit": mbit, "source": source, "at": 1}}}


def test_slow_link_against_label_label_wins():
    c = cfg(dev("nas", "nas", link={"label": "1 Gbit"}), dev("tv", "tv", link={"label": "100Mbit"}),
            dev("wifi", "laptop", kind="wifi", link={"label": "1 Gbit"}))
    status = {"nas": neg(100), "tv": neg(100), "wifi": neg(100, "host_wifi")}
    [f] = review.slow_links(c, status)
    assert f == {"code": "slow_link_label", "severity": "warning", "nodes": ["nas"],
                 "params": {"mbit": 100.0, "expected_mbit": 1000.0, "source": "snmp"}}
    assert review.slow_links(c, {"nas": neg(940)}) == []


def test_slow_link_against_parent_only_for_network_gear():
    c = cfg(dev("sw", "switch"), dev("a", parent="sw"), dev("tv", "tv"),
            sites=None)
    c.nodes[1].link.label = "1 Gbit"  # the router's uplink
    status = {"sw": neg(100), "tv": neg(100)}
    [f] = review.slow_links(c, status)
    assert f["code"] == "slow_link_parent" and f["nodes"] == ["sw", "router"]
    assert f["params"]["expected_mbit"] == 1000.0
    assert review.speed_mbit("2,5 Gb/s") == 2500.0 and review.speed_mbit("1 Gbitt") == 1000.0
    assert review.speed_mbit("5 GHz") is None


# ------------------------------------------------------------------ ports
def test_port_overflow():
    sw = dev("sw", "switch", ports={"lan": 3})  # uplink takes port 1 → 2 free
    c = cfg(sw, dev("a", parent="sw"), dev("b", parent="sw"), dev("c", parent="sw"),
            dev("w", parent="sw", kind="wifi"))
    assert review.port_overflow(c) == [{"code": "port_overflow", "severity": "warning", "nodes": ["sw", "c"],
                                        "params": {"ports": 3, "cables": 3, "over": 1}}]
    c = cfg(dev("sw", "switch", ports={"lan": 4}), dev("a", parent="sw"), dev("b", parent="sw"))
    assert review.port_overflow(c) == []


# ------------------------------------------------------------------ away
def test_site_away():
    c = parse_config({"version": 2, "sites": [{"id": "home", "name": "Home"}, {"id": "cot", "name": "Cottage"}],
                      "nodes": [{"id": "net", "type": "internet", "name": "I", "site": "cot"},
                                dev("r", "router", parent="net", kind="internet"), dev("x", parent="r"),
                                {"id": "h", "type": "router", "name": "H", "site": "home"}]})
    away = {"state": "unknown", "reason": "away_from_site", "params": {"site": "Cottage"}}
    out = review.sites_away(c, {"r": away, "x": away, "h": {"state": "online", "reason": "reachable"}})
    assert out == [{"code": "site_away", "severity": "warning", "nodes": ["r", "x"],
                    "params": {"site": "cot", "count": 2}}]


# ------------------------------------------------------------------ run, API, AI tool, i18n
def test_run_sorts_by_severity_and_handles_no_config():
    c = cfg(dev("nas", "nas", kind="wifi"), dev("sw", "switch", monitored=False))
    out = review.run(c, {}, {"nas": {"up": 10, "down": 90, "flaps": 1}})
    assert [f["severity"] for f in out] == ["problem", "info", "info"]
    assert set(codes(out)) == {"frequent_outages", "wifi_stationary", "unmonitored"}
    assert review.run(None) == []
    assert {f["code"] for f in out} <= set(review.CODES)
    assert set(review.CODE_MEANINGS) == set(review.CODES)


def test_review_endpoint_is_admin_only(tmp_path):
    from .test_config import minimal
    with make(tmp_path, minimal()) as c:
        assert c.get("/api/admin/review").status_code == 401
        setup_admin(c)
        r = c.get("/api/admin/review")
        assert r.status_code == 200
        body = r.json()
        assert body["days"] == 7 and body["checked_at"] is None
        # minimal(): the NAS has no check
        assert body["findings"] == [{"code": "unmonitored", "severity": "info", "nodes": ["nas"],
                                     "params": {"count": 1}}]


def test_assistant_get_review_tool_returns_ids_codes_and_names_as_data():
    rt = FakeRuntime()
    rt.review = lambda: {"checked_at": 1000.0, "days": 7, "findings": review.run(rt.loaded.config, rt.status, {})}
    ai, _ = make_ai(runtime=rt)
    out, err = asyncio.run(ai.run_tool("get_review", {}))
    assert not err
    assert out["findings"][0]["code"] == "unmonitored" and out["names"] == {"nas": "NAS"}
    assert "Home" in out["sites"].values()
    from backend.assistant import TOOLS
    desc = next(t for t in TOOLS if t["name"] == "get_review")["description"]
    assert all(code in desc for code in review.CODES)


def test_review_codes_are_translated():
    for path in (ROOT / "frontend" / "src" / "locales").glob("*.json"):
        msgs = json.loads(path.read_text())
        missing = [c for c in review.CODES if c not in msgs["review"]["code"]]
        missing += [s for s in review.SEVERITIES if s not in msgs["review"]["severity"]]
        assert not missing, f"{path.name}: {missing}"
        assert "tool_get_review" in msgs["assistant"], path.name
