"""The network change log (backend/netlog.py): deriving entries and storing them."""
import copy
import json
from pathlib import Path

from backend import alerts as al
from backend import netlog
from backend.demo import DemoRuntime
from backend.history import History
from backend.schema import parse_config

from .test_admin_api import H, make, setup_admin
from .test_alerts import OFF, ON, UNK, cfg_with, run
from .test_config import minimal

ROOT = Path(__file__).parent.parent


def kinds(entries):
    return [(e["kind"], e["node"] or e["site"]) for e in entries]


# ------------------------------------------------------------------ state
def test_log_tracker_logs_excluded_devices_and_ignores_alert_toggles():
    cfg = cfg_with(failures=2, exclude=["pc"], recovery=False, reboot=False)
    t = al.Tracker(log_all=True)
    res = run(t, cfg, [ON, OFF, OFF, OFF, ON], node="pc")
    assert res == [[], [], [("down", "pc")], [], [("up", "pc")]]
    # the alerts' own tracker stays silent for the same device
    assert all(r == [] for r in run(al.Tracker(), cfg, [ON, OFF, OFF, OFF, ON], node="pc"))


def test_log_tracker_keeps_the_alert_debounce_and_skips_unknown():
    t = al.Tracker(log_all=True)
    res = run(t, cfg_with(failures=3), [ON, OFF, OFF, ON, OFF, UNK, UNK, ON])
    assert all(r == [] for r in res)  # never three failures in a row; unknown is no state change


def test_state_entries_carry_name_site_and_duration():
    t = al.Tracker(log_all=True)
    cfg = cfg_with(failures=1)
    events = []
    for i, st in enumerate([ON, OFF, ON]):
        events += t.update(cfg, {"router": st, "pc": ON}, now=1000 + 60 * i)
    out = netlog.state_entries(events)
    assert [e["kind"] for e in out] == ["down", "up"]
    assert out[0] == {"kind": "down", "node": "router", "site": "home", "source": None,
                      "params": {"name": "Router", "reason": "unreachable"}}
    assert out[1]["params"] == {"name": "Router", "duration_s": 60}
    reboot = al.Event("reboot", "router", "Router", "home", ON, previous_uptime_s=3600.4)
    assert netlog.state_entries([reboot])[0]["params"] == {"name": "Router", "previous_uptime_s": 3600}


# ------------------------------------------------------------------ config
def base():
    data = minimal()
    data["sites"].append({"id": "cabin", "name": "Cabin"})
    data["nodes"] += [
        {"id": "switch", "type": "switch", "name": "Switch", "parent": "router", "ports": {"lan": 8}},
        {"id": "pc", "type": "desktop", "name": "PC", "parent": "switch", "address": "192.168.1.20",
         "monitor": {"type": "ping"}},
        {"id": "cab-net", "type": "internet", "name": "Cabin internet", "site": "cabin"},
    ]
    return data


def diff(change, source="settings"):
    old = parse_config(base())
    data = base()
    change(data)
    return netlog.config_entries(old, parse_config(data), source)


def node(data, nid):
    return next(n for n in data["nodes"] if n["id"] == nid)


def test_first_save_is_one_entry():
    out = netlog.config_entries(None, parse_config(base()), "wizard")
    assert out == [{"kind": "config_created", "node": None, "site": None, "source": "wizard",
                    "params": {"sites": 2, "nodes": 6}}]


def test_unchanged_and_cosmetic_saves_log_nothing():
    assert diff(lambda d: None) == []

    def cosmetic(d):
        d["sites"][0]["width"] = 900
        node(d, "pc")["address"] = "192.168.1.21"
        node(d, "pc")["fields"] = {"OS": "Linux"}
        d["title"] = "Other"
    assert diff(cosmetic) == []


def test_added_removed_renamed():
    def change(d):
        d["nodes"].append({"id": "tv", "type": "tv", "name": "TV", "parent": "switch"})
        d["nodes"] = [n for n in d["nodes"] if n["id"] != "nas"]
        node(d, "pc")["name"] = "Desk PC"
        d["sites"].append({"id": "flat", "name": "Flat"})
        d["sites"][0]["name"] = "House"
    out = diff(change, "assistant")
    assert kinds(out) == [("site_renamed", "home"), ("site_added", "flat"), ("node_renamed", "pc"),
                          ("node_added", "tv"), ("node_removed", "nas")]
    assert {e["source"] for e in out} == {"assistant"}
    by = {e["kind"]: e for e in out}
    assert by["node_added"]["params"] == {"name": "TV", "type": "tv", "parent": "switch", "parent_name": "Switch"}
    assert by["node_added"]["site"] == "home"
    assert by["node_removed"]["params"] == {"name": "NAS", "type": "nas"} and by["node_removed"]["site"] == "home"
    assert by["node_renamed"]["params"] == {"name": "Desk PC", "from": "PC", "to": "Desk PC"}
    assert by["site_renamed"]["params"] == {"name": "House", "from": "Home", "to": "House"}


def test_topology_edits():
    def change(d):
        pc = node(d, "pc")
        pc["parent"] = "router"
        pc["link"] = {"kind": "wifi"}
        pc["monitor"] = {"type": "http", "url": "http://192.168.1.20"}
        pc["type"] = "laptop"
    out = diff(change)
    assert kinds(out) == [("node_type_changed", "pc"), ("node_moved", "pc"), ("link_changed", "pc"),
                          ("monitor_changed", "pc")]
    by = {e["kind"]: e["params"] for e in out}
    assert by["node_moved"] == {"name": "PC", "from_parent": "switch", "to_parent": "router",
                                "from_name": "Switch", "to_name": "Router"}
    assert by["link_changed"] == {"name": "PC", "from": "cable", "to": "wifi"}
    assert by["monitor_changed"] == {"name": "PC", "from": "ping", "to": "http"}
    assert by["node_type_changed"] == {"name": "PC", "from": "desktop", "to": "laptop"}


def test_socket_pinned_and_released():
    out = diff(lambda d: node(d, "pc").__setitem__("link", {"kind": "cable", "socket": 3}))
    assert kinds(out) == [("socket_changed", "pc")]
    assert out[0]["params"] == {"name": "PC", "parent_name": "Switch", "to": 3}  # from: automatic (None)

    def release(d):
        node(d, "pc")["link"] = {"kind": "cable"}
    old = base()
    node(old, "pc")["link"] = {"kind": "cable", "socket": 3}
    new = base()
    release(new)
    out = netlog.config_entries(parse_config(old), parse_config(new), "settings")
    assert out[0]["params"] == {"name": "PC", "parent_name": "Switch", "from": 3}


def test_moving_a_parent_is_one_entry_and_root_site_change_counts():
    def change(d):
        node(d, "switch")["parent"] = "net"
        node(d, "cab-net")["site"] = "home"
    out = diff(change)
    assert kinds(out) == [("node_moved", "switch"), ("node_moved", "cab-net")]
    assert out[1]["params"]["from_name"] == "Cabin" and out[1]["params"]["to_name"] == "Home"


def test_unknown_source_is_dropped():
    assert diff(lambda d: node(d, "pc").__setitem__("name", "X"), "evil")[0]["source"] is None


# ------------------------------------------------------------------ ports
def test_port_entries():
    cfg = parse_config(base())
    out = netlog.port_entries(cfg, "pc", [443, 22], [21])
    assert kinds(out) == [("ports_opened", "pc"), ("ports_closed", "pc")]
    assert out[0]["params"] == {"name": "PC", "ports": [22, 443]}
    assert netlog.port_entries(cfg, "pc", [], []) == []
    assert netlog.port_entries(cfg, "gone", [1], []) == []


# ------------------------------------------------------------------ storage
def test_history_stores_pages_and_prunes(tmp_path):
    h = History(tmp_path)
    assert h.changes() == {"entries": [], "more": False}  # no file yet
    h.log([netlog.entry("down", "pc", "home", name="PC")], ts=1000)
    h.log([netlog.entry("up", "pc", "home", name="PC", duration_s=60),
           netlog.entry("node_renamed", "pc", "home", "rename", name="PC2", **{"from": "PC", "to": "PC2"})], ts=1060)
    h.log([])  # nothing queued
    h.flush()
    res = h.changes()
    assert [e["kind"] for e in res["entries"]] == ["node_renamed", "up", "down"] and not res["more"]
    first = res["entries"][-1]
    assert first == {"id": 1, "ts": 1000, "kind": "down", "node": "pc", "site": "home", "source": None,
                     "params": {"name": "PC"}}
    assert res["entries"][0]["source"] == "rename" and res["entries"][0]["params"]["from"] == "PC"
    page = h.changes(limit=2)
    assert [e["id"] for e in page["entries"]] == [3, 2] and page["more"]
    assert [e["id"] for e in h.changes(before=2)["entries"]] == [1]
    assert [e["id"] for e in h.changes(after=1)["entries"]] == [3, 2]
    # retention: older than hourly_days, and at most CHANGES_MAX rows
    h._executor.submit(h.prune, 1000 + 90 * 86400 + 30).result()  # on the writer thread
    assert [e["id"] for e in h.changes()["entries"]] == [3, 2]
    h.close()


def test_history_caps_the_number_of_changes(tmp_path, monkeypatch):
    from backend import history
    monkeypatch.setattr(history, "CHANGES_MAX", 3)
    h = History(tmp_path)
    h.log([netlog.entry("down", f"n{i}") for i in range(5)], ts=1000)
    h.flush()
    h._executor.submit(h.prune, 1001).result()
    assert [e["node"] for e in h.changes()["entries"]] == ["n4", "n3", "n2"]
    h.close()


# ------------------------------------------------------------------ API
def test_config_saves_are_logged_with_their_source(tmp_path):
    with make(tmp_path) as c:
        setup_admin(c)
        assert c.get("/api/admin/changes").json() == {"entries": [], "more": False, "repeats": {}}
        assert c.put("/api/admin/config?source=wizard", json=base(), headers=H).status_code == 200
        data = copy.deepcopy(base())
        node(data, "pc")["name"] = "Desk PC"
        assert c.put("/api/admin/config?source=rename", json=data, headers=H).status_code == 200
        node(data, "pc")["parent"] = "router"
        assert c.put("/api/admin/config?source=bogus", json=data, headers=H).status_code == 200
        c.app.state.runtime.history.flush()
        out = c.get("/api/admin/changes").json()["entries"]
        assert [(e["kind"], e["source"]) for e in out] == [
            ("node_moved", "settings"), ("node_renamed", "rename"), ("config_created", "wizard")]
        newer = c.get(f"/api/admin/changes?after={out[1]['id']}").json()["entries"]
        assert [e["kind"] for e in newer] == ["node_moved"]
        # an invalid config changes nothing and logs nothing
        bad = copy.deepcopy(data)
        node(bad, "pc")["parent"] = "nowhere"
        assert c.put("/api/admin/config", json=bad, headers=H).status_code == 422
        # the site width (dragged on the map) is not a change worth logging
        assert c.put("/api/admin/sites/home/width", json={"width": 900}, headers=H).status_code == 200
        c.app.state.runtime.history.flush()
        assert len(c.get("/api/admin/changes").json()["entries"]) == 3


def test_import_is_logged(tmp_path):
    from backend.store import dump_config
    with make(tmp_path, base()) as c:
        setup_admin(c)
        data = base()
        data["nodes"].append({"id": "tv", "type": "tv", "name": "TV", "parent": "switch"})
        r = c.post("/api/admin/config/import", json={"yaml": dump_config(parse_config(data)), "apply": True},
                   headers=H)
        assert r.status_code == 200
        c.app.state.runtime.history.flush()
        out = c.get("/api/admin/changes").json()["entries"]
        assert [(e["kind"], e["node"], e["source"]) for e in out] == [("node_added", "tv", "import")]


def test_changes_need_login_and_demo_is_public(tmp_path):
    with make(tmp_path, base()) as c:
        assert c.get("/api/admin/changes").status_code == 401
        r = c.get("/api/demo/changes?limit=5")
        assert r.status_code == 200 and len(r.json()["entries"]) == 5 and r.json()["more"]


def test_poll_cycle_logs_state_changes(tmp_path, monkeypatch):
    """Runtime.poll_once feeds the log tracker: an excluded device's outage is logged."""
    import asyncio

    import httpx

    from backend import pollers, presence
    from backend.main import Runtime
    from backend.store import Store
    data = cfg_with(failures=1, exclude=["router"]).model_dump(mode="json", exclude_none=True)
    (tmp_path / "config.yaml").write_text(json.dumps(data))
    rt = Runtime(Store(tmp_path), linkspeed_enabled=False)
    rt.reload()
    states = iter([ON, OFF, ON])
    current = {}

    async def poll_node(n, ctx):
        return dict(current["router"]) if n.id == "router" else (dict(ON) if n.monitor else {"state": "static"})

    async def no_presence(cfg, status, nets, **_):
        return None

    async def no_networks():
        return []

    async def no_arp():
        return {}

    monkeypatch.setattr(pollers, "poll_node", poll_node)
    monkeypatch.setattr(presence, "apply", no_presence)
    monkeypatch.setattr(presence, "local_networks", no_networks)
    rt.read_arp = no_arp

    async def go():
        async with httpx.AsyncClient() as client:
            ctx = pollers.PollContext(client=client, insecure_client=client)
            for st in states:
                current["router"] = st
                await rt.poll_once(ctx)
        await rt.alerts.drain()
    asyncio.run(go())
    rt.history.flush()
    out = rt.history.changes()["entries"]
    assert [(e["kind"], e["node"]) for e in out] == [("up", "router"), ("down", "router")]
    rt.history.close()


# ------------------------------------------------------------------ demo
def test_demo_log_is_deterministic_and_newest_first():
    t = 1_797_686_400.0
    a = DemoRuntime(clock=lambda: t).history.changes(limit=1000)
    b = DemoRuntime(clock=lambda: t).history.changes(limit=1000)
    assert a == b and a["entries"]
    ids = [e["id"] for e in a["entries"]]
    assert ids == sorted(ids, reverse=True) and len(set(ids)) == len(ids)
    assert all(e["kind"] in netlog.KINDS for e in a["entries"])
    assert {"down", "up", "node_added", "ports_opened"} <= {e["kind"] for e in a["entries"]}
    assert all(e["ts"] <= t for e in a["entries"])
    later = DemoRuntime(clock=lambda: t + 3600).history.changes(after=ids[0])["entries"]
    assert all(e["id"] > ids[0] for e in later)


# ------------------------------------------------------------------ i18n
def test_every_kind_and_source_is_translated():
    for path in (ROOT / "frontend" / "src" / "locales").glob("*.json"):
        msgs = json.loads(path.read_text())["log"]
        assert not set(netlog.KINDS) - msgs["kind"].keys(), path.name
        assert not set(netlog.SOURCES) - msgs["source"].keys(), path.name


# ------------------------------------------------------------------ clients
def _dev(mac, ip="192.168.1.50", seen=("unifi",), in_config=False, parent="router", **extra):
    return {"mac": mac, "ip": ip, "name": ip, "name_from": "ip", "vendor": None, "private_mac": False,
            "seen_by": list(seen), "in_config": in_config,
            "suggestion": {"parent": {"node": parent}} if parent else None, **extra}


def test_client_entries_baseline_known_and_map():
    cfg = parse_config(minimal())
    devs = [_dev("aa:00:00:00:00:01"), _dev("aa:00:00:00:00:02", in_config=True),
            _dev("aa:00:00:00:00:03", seen=("snmp",)), _dev(None)]
    # the first read of unifi: its baseline, nothing logged, every MAC remembered
    out, seen = netlog.client_entries(cfg, devs, set(), set(), {"unifi"})
    assert out == [] and seen == {"aa:00:00:00:00:01", "aa:00:00:00:00:02"}
    # later: a known MAC, a device on the map and one only a failed source lists
    out, _ = netlog.client_entries(cfg, devs, {"aa:00:00:00:00:01"}, {"unifi"}, {"unifi"})
    assert out == []
    out, _ = netlog.client_entries(cfg, devs, set(), {"unifi", "snmp"}, {"unifi", "snmp"})
    assert [e["params"]["mac"] for e in out] == ["aa:00:00:00:00:01", "aa:00:00:00:00:03"]


def test_client_entry_params():
    cfg = parse_config(minimal())
    parent = cfg.nodes[1]
    d = _dev("02:00:00:00:00:09", parent=parent.id, name="Pixel-7", name_from="hostname", vendor=None,
             private_mac=True)
    [e], _ = netlog.client_entries(cfg, [d], set(), {"unifi"}, {"unifi"})
    assert e["kind"] == "client_new" and e["node"] is None and e["site"] == cfg.site_of(parent.id)
    assert e["params"] == {"name": "Pixel-7", "ip": "192.168.1.50", "mac": "02:00:00:00:00:09", "private": True,
                           "parent": parent.id, "parent_name": parent.name, "sources": ["unifi"]}
    # no name of its own (only the IP) and a parent that is not on the map
    [e], _ = netlog.client_entries(cfg, [_dev("aa:00:00:00:00:01", parent="gone")], set(), {"unifi"}, {"unifi"})
    assert "name" not in e["params"] and "parent" not in e["params"] and e["site"] is None


def test_many_new_clients_are_one_entry():
    devs = [_dev(f"aa:00:00:00:00:{i:02x}") for i in range(netlog.CLIENTS_MAX + 1)]
    out, seen = netlog.client_entries(None, devs, set(), {"unifi"}, {"unifi"})
    assert [e["kind"] for e in out] == ["clients_new_many"] and out[0]["params"] == {"count": 11}
    assert len(seen) == 11


def test_history_remembers_and_forgets_clients(tmp_path):
    h = History(tmp_path)
    assert h.known_clients() == (set(), set())
    h.remember_clients({"aa:00:00:00:00:01"}, {"unifi"}, ts=1_000_000)
    h.remember_clients({"aa:00:00:00:00:02"}, set(), ts=1_000_000 + 200 * 86400)
    h.flush()
    assert h.known_clients() == ({"aa:00:00:00:00:01", "aa:00:00:00:00:02"}, {"unifi"})
    h._executor.submit(h.prune, 1_000_000 + 200 * 86400).result()  # on the writer thread
    assert h.known_clients() == ({"aa:00:00:00:00:02"}, {"unifi"})
    h.close()
