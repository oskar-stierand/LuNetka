"""Config change proposals (backend/proposals.py) and the assistant's propose_changes,
get_search_results and proposal endpoints. The Anthropic client is always a fake."""
import asyncio
import hashlib
import json

import pytest
import yaml

from backend import assistant, proposals
from backend.main import create_app
from backend.schema import ConfigError, parse_config
from backend.store import Store
from fastapi.testclient import TestClient

from .test_admin_api import H, setup_admin
from .test_assistant import FakeRuntime, make_ai, reply, run, text, tool


def fixture():
    return {
        "version": 2,
        "sites": [{"id": "home", "name": "Home"}, {"id": "cabin", "name": "Cabin"}],
        "nodes": [
            {"id": "net", "type": "internet", "name": "Internet", "site": "home"},
            {"id": "router", "type": "router", "name": "Router", "parent": "net", "address": "192.168.0.1",
             "link": {"kind": "internet"}, "monitor": {"type": "ping"}, "ports": {"lan": 4, "wan": 1}},
            {"id": "switch", "type": "switch", "name": "Switch", "parent": "router", "address": "192.168.0.2",
             "ports": {"lan": 8}, "link": {"socket": 1}},
            {"id": "appletv", "type": "streamer", "name": "Apple TV", "parent": "router",
             "address": "192.168.0.30", "link": {"kind": "wifi"}, "monitor": {"type": "ping"}},
            {"id": "nas", "type": "nas", "name": "NAS", "parent": "switch", "address": "192.168.0.10",
             "link": {"socket": 2}, "monitor": {"type": "ping"}},
            {"id": "cam", "type": "other", "name": "Camera", "parent": "nas"},
            {"id": "lte", "type": "modem5g", "name": "LTE", "site": "cabin"},
        ],
        "links": [{"a": "nas", "b": "lte", "kind": "tailscale"}],
    }


def base():
    return proposals.config_dict(parse_config(fixture()))


def apply(*ops):
    return proposals.apply_operations(base(), list(ops))


def codes(*ops):
    with pytest.raises(ConfigError) as e:
        apply(*ops)
    return [i["code"] for i in e.value.issues]


def node(cfg, nid):
    return next((n for n in cfg["nodes"] if n["id"] == nid), None)


# ------------------------------------------------------------------ operations
def test_add_node_printer_behind_switch_port_7_ping():
    new = apply({"op": "add_node", "node": {"name": "Printer", "type": "other", "address": "192.168.0.50",
                                            "parent": "switch", "link": {"kind": "cable", "socket": 7},
                                            "monitor": {"type": "ping"}}})
    p = node(new, "printer")
    assert p["parent"] == "switch" and p["link"]["socket"] == 7 and p["monitor"]["type"] == "ping"
    assert p["address"] == "192.168.0.50"


def test_add_node_generates_a_unique_id():
    new = apply({"op": "add_node", "node": {"name": "Šťastný NAS", "parent": "router"}},
                {"op": "add_node", "node": {"name": "NAS", "parent": "router"}})
    ids = [n["id"] for n in new["nodes"]]
    assert "stastny-nas" in ids and "nas-2" in ids


def test_update_node_sets_and_clears_fields():
    new = apply({"op": "update_node", "id": "nas", "set": {"name": "Big NAS", "monitor": None,
                                                           "meta": "TrueNAS"}})
    n = node(new, "nas")
    assert n["name"] == "Big NAS" and "monitor" not in n and n["meta"] == "TrueNAS"


def test_move_node_wifi_to_cable_socket_3():
    new = apply({"op": "move_node", "id": "appletv", "link": {"kind": "cable", "socket": 3}})
    assert node(new, "appletv")["link"] == {"kind": "cable", "socket": 3}


def test_move_node_new_parent_drops_the_old_socket():
    new = apply({"op": "move_node", "id": "nas", "parent": "router"})
    n = node(new, "nas")
    assert n["parent"] == "router" and "socket" not in n.get("link", {})


def test_move_node_to_wifi_drops_the_socket_and_to_top_keeps_the_site():
    new = apply({"op": "move_node", "id": "nas", "link": {"kind": "wifi"}},
                {"op": "move_node", "id": "cam", "parent": None})
    assert node(new, "nas")["link"] == {"kind": "wifi"}
    assert "parent" not in node(new, "cam") and node(new, "cam")["site"] == "home"


def test_remove_node_moves_children_up_and_drops_its_links():
    new = apply({"op": "remove_node", "id": "nas"})
    assert node(new, "nas") is None
    assert node(new, "cam")["parent"] == "switch"
    assert new["links"] == []


def test_remove_node_with_children():
    new = apply({"op": "remove_node", "id": "switch", "children": "remove"})
    assert {n["id"] for n in new["nodes"]} == {"net", "router", "appletv", "lte"}


def test_sites_and_links():
    new = apply({"op": "add_site", "site": {"name": "Office"}},
                {"op": "update_site", "id": "cabin", "set": {"name": "Chata", "position": "bottom"}},
                {"op": "add_node", "node": {"name": "Office router", "type": "router", "site": "office"}},
                {"op": "remove_link", "a": "lte", "b": "nas"},
                {"op": "add_link", "a": "appletv", "b": "lte"})
    assert {"id": "office", "name": "Office", "position": "top"} in new["sites"]
    cabin = next(s for s in new["sites"] if s["id"] == "cabin")
    assert cabin["name"] == "Chata" and cabin["position"] == "bottom"
    assert new["links"] == [{"a": "appletv", "b": "lte", "kind": "tailscale"}]


def test_invalid_operations_give_codes_not_crashes():
    assert codes({"op": "update_node", "id": "nope", "set": {"name": "x"}}) == ["proposal_unknown_node"]
    assert codes({"op": "add_node", "node": {"name": "X", "parent": "ghost"}}) == ["proposal_unknown_node"]
    assert codes({"op": "add_node", "node": {"id": "nas", "name": "X", "parent": "router"}}) == \
        ["proposal_duplicate_id"]
    assert codes({"op": "add_site", "site": {"id": "home", "name": "X"}}) == ["proposal_duplicate_id"]
    assert codes({"op": "move_node", "id": "appletv", "link": {"kind": "cable", "socket": 9}}) == \
        ["socket_out_of_range"]
    assert codes({"op": "move_node", "id": "appletv", "parent": "switch", "link": {"kind": "cable", "socket": 2}}) \
        == ["socket_taken"]
    assert codes({"op": "move_node", "id": "switch", "parent": "cam"}) == ["parent_cycle"]
    assert codes({"op": "explode"}) == ["proposal_unknown_op"]
    assert codes("not an op") == ["proposal_unknown_op"]
    assert codes({"op": "update_node", "id": "nas", "set": {"id": "x"}}) == ["proposal_field_not_allowed"]
    assert codes({"op": "update_node", "id": "nas", "set": {"parent": "router"}}) == ["proposal_field_not_allowed"]
    assert codes({"op": "update_node", "id": "nas", "set": "x"}) == ["proposal_bad_value"]
    assert codes({"op": "update_node", "id": "nas", "set": {"type": "toaster"}}) == ["invalid_field"]
    assert codes({"op": "update_site", "id": "mars", "set": {"name": "x"}}) == ["proposal_unknown_site"]
    assert codes({"op": "remove_link", "a": "nas", "b": "router"}) == ["proposal_link_not_found"]
    assert codes({"op": "add_node", "node": {"type": "pi", "parent": "router"}}) == ["proposal_bad_value"]
    with pytest.raises(ConfigError) as e:
        proposals.apply_operations(base(), [])
    assert e.value.issues[0]["code"] == "proposal_empty"
    with pytest.raises(ConfigError) as e:
        proposals.apply_operations(base(), [{"op": "update_node", "id": "nas", "set": {}}] * 51)
    assert e.value.issues[0]["code"] == "proposal_too_many"


def test_alerts_and_general_settings_are_out_of_reach():
    for op in ({"op": "update_node", "id": "nas", "set": {"alerts": {}}},
               {"op": "update_site", "id": "home", "set": {"title": "x"}},
               {"op": "add_node", "node": {"name": "X", "parent": "router", "secret": "x"}}):
        assert codes(op) == ["proposal_field_not_allowed"]
    assert not {op for op in proposals.OPS if "alert" in op or "secret" in op}


def test_the_base_is_never_modified():
    b = base()
    snap = json.dumps(b, sort_keys=True)
    proposals.apply_operations(b, [{"op": "remove_node", "id": "switch", "children": "remove"}])
    assert json.dumps(b, sort_keys=True) == snap


# ------------------------------------------------------------------ diff + warnings
def test_diff_is_computed_from_the_configs():
    b = base()
    new = proposals.apply_operations(b, [
        {"op": "add_node", "node": {"name": "Printer", "address": "192.168.0.50", "parent": "switch",
                                    "link": {"socket": 7}, "monitor": {"type": "ping"}}},
        {"op": "move_node", "id": "appletv", "link": {"kind": "cable", "socket": 3}},
        {"op": "remove_node", "id": "cam"},
        {"op": "update_site", "id": "cabin", "set": {"name": "Chata"}},
    ])
    ch = proposals.diff(b, new)
    kinds = [c["kind"] for c in ch]
    assert kinds == ["update_site", "add_node", "update_node", "remove_node"]
    add = ch[1]
    assert add == {"kind": "add_node", "node": "printer", "name": "Printer", "type": "other",
                   "address": "192.168.0.50", "parent": "switch", "site": None, "link": "cable", "socket": 7,
                   "monitor": "ping"}
    assert ch[2]["fields"] == [{"field": "link.kind", "from": "wifi", "to": "cable"},
                               {"field": "link.socket", "from": None, "to": 3}]
    assert ch[3] == {"kind": "remove_node", "node": "cam", "name": "Camera"}
    assert ch[0]["fields"] == [{"field": "name", "from": "Cabin", "to": "Chata"}]
    assert proposals.diff(b, b) == []


def test_link_diff_and_names():
    b = base()
    new = proposals.apply_operations(b, [{"op": "add_link", "a": "appletv", "b": "lte"},
                                         {"op": "remove_link", "a": "nas", "b": "lte"}])
    assert proposals.diff(b, new) == [{"kind": "add_link", "a": "appletv", "b": "lte", "link": "tailscale"},
                                      {"kind": "remove_link", "a": "nas", "b": "lte", "link": "tailscale"}]
    assert proposals.names(b)["appletv"] == "Apple TV" and proposals.names(b)["cabin"] == "Cabin"


def test_warnings_are_new_review_findings_only():
    b = base()
    new = proposals.apply_operations(b, [{"op": "add_node", "node": {"name": "Big server", "type": "server",
                                                                     "parent": "router", "link": {"kind": "wifi"},
                                                                     "address": "192.168.0.60"}}])
    w = proposals.warnings(b, new)
    assert {f["code"] for f in w} == {"wifi_stationary", "unmonitored"}
    assert all(f["nodes"] == ["big-server"] for f in w)
    # a change that adds nothing worth a warning has none (cam was already unmonitored)
    same = proposals.apply_operations(b, [{"op": "update_node", "id": "cam", "set": {"name": "Cam"}}])
    assert proposals.warnings(b, same) == []


# ------------------------------------------------------------------ store: TTL, scoping, chaining
class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def test_store_scopes_proposals_to_the_conversation_and_expires_them():
    clock = Clock()
    st = proposals.ProposalStore(ttl=60, clock=clock)
    cfg = parse_config(fixture())
    p = st.propose("conv-a", cfg, [{"op": "update_node", "id": "nas", "set": {"name": "N"}}])
    assert st.get(p.id, "conv-a") is p
    assert st.get(p.id, "conv-b") is None
    clock.t += 61
    assert st.get(p.id, "conv-a") is None


def test_store_states_and_based_on():
    st = proposals.ProposalStore()
    cfg = parse_config(fixture())
    cur = proposals.config_dict(cfg)
    p1 = st.propose("c", cfg, [{"op": "update_node", "id": "nas", "set": {"name": "N"}}])
    assert p1.state(cur) == "open"
    p2 = st.propose("c", cfg, [{"op": "update_node", "id": "cam", "set": {"name": "Cam"}}], based_on=p1.id)
    assert {c["node"] for c in p2.changes} == {"nas", "cam"}
    assert p1.state(cur) == "superseded" and p2.state(cur) == "open"
    assert p2.state(p2.config) == "saved"
    other = proposals.config_dict(parse_config({**fixture(), "title": "Changed"}))
    assert p2.state(other) == "outdated"
    p2.discarded = True
    assert p2.state(cur) == "discarded"
    with pytest.raises(ConfigError) as e:
        st.propose("c", cfg, [{"op": "update_node", "id": "nas", "set": {"name": "N"}}], based_on=p2.id)
    assert e.value.issues[0]["code"] == "proposal_not_found"
    with pytest.raises(ConfigError) as e:
        st.propose("other", cfg, [{"op": "update_node", "id": "nas", "set": {"name": "N"}}], based_on=p1.id)
    assert e.value.issues[0]["code"] == "proposal_not_found"
    p3 = st.propose("c", cfg, [{"op": "update_node", "id": "nas", "set": {"name": "M"}}])
    with pytest.raises(ConfigError) as e:
        st.propose("c", parse_config({**fixture(), "title": "Changed"}), [{"op": "remove_node", "id": "cam"}],
                   based_on=p3.id)
    assert e.value.issues[0]["code"] == "proposal_outdated"
    with pytest.raises(ConfigError) as e:
        st.propose("c", cfg, [{"op": "update_node", "id": "nas", "set": {"name": "NAS"}}])
    assert e.value.issues[0]["code"] == "proposal_no_change"
    with pytest.raises(ConfigError) as e:
        st.propose("c", None, [{"op": "remove_node", "id": "cam"}])
    assert e.value.issues[0]["code"] == "proposal_no_config"


# ------------------------------------------------------------------ the assistant tool loop
def test_propose_changes_tool_streams_a_proposal_event():
    ops = [{"op": "move_node", "id": "appletv", "link": {"kind": "cable", "socket": 3}}]
    ai, client = make_ai([reply(tool("propose_changes", operations=ops)), reply(text("Prepared."))],
                         runtime=FakeRuntime(fixture()))
    ev = run(ai, "move Apple TV to cable on LAN 3")
    prop = next(e for e in ev if e["type"] == "proposal")
    assert prop["changes"][0]["fields"][0] == {"field": "link.kind", "from": "wifi", "to": "cable"}
    assert prop["names"]["appletv"] == "Apple TV"
    result = json.loads(client.calls[1]["messages"][-1]["content"][0]["content"])
    assert result["proposal"]["id"] == prop["id"] and result["saved"] is False
    conv = ev[0]["id"]
    view = ai.proposal_view(prop["id"], conv)
    assert view["state"] == "open" and next(n for n in view["config"]["nodes"]
                                            if n["id"] == "appletv")["link"] == {"kind": "cable", "socket": 3}
    assert ai.proposal_view(prop["id"], "someone-else") is None
    assert ai.discard_proposal(prop["id"], conv) and ai.proposal_view(prop["id"], conv)["state"] == "discarded"


def test_propose_changes_errors_go_back_to_the_model_as_codes():
    bad = [{"op": "move_node", "id": "appletv", "link": {"kind": "cable", "socket": 99}}]
    ai, client = make_ai([reply(tool("propose_changes", operations=bad)), reply(text("Port 99 is too high."))],
                         runtime=FakeRuntime(fixture()))
    ev = run(ai, "move it to port 99")
    assert not [e for e in ev if e["type"] == "proposal"] and ev[-1]["type"] == "done"
    res = client.calls[1]["messages"][-1]["content"][0]
    assert res["is_error"] is True
    assert json.loads(res["content"])["errors"][0]["code"] == "invalid_field"  # socket > 52: pydantic


def test_get_config_carries_state_and_issues():
    ai, _ = make_ai(runtime=FakeRuntime(fixture()))
    out, err = asyncio.run(ai.run_tool("get_config", {}))
    assert not err and out["state"] == "ready" and out["issues"] == [] and out["config"]["nodes"]


def test_get_search_results_marks_devices_already_in_the_config():
    job = {"state": "done", "subnet": "192.168.0.0/24", "gateway": "192.168.0.1", "results": [
        {"ip": "192.168.0.10", "mac": None, "name": "nas", "type": "nas", "ports": [445]},
        {"ip": "192.168.0.77", "mac": "aa:bb:cc:dd:ee:ff", "name": "HP LaserJet", "type": "other",
         "vendor": "HP", "ports": [631, 9100]},
    ]}
    ai = assistant.Assistant(FakeRuntime(fixture()), lambda: None, search_results=lambda: job)
    out, err = asyncio.run(ai.run_tool("get_search_results", {}))
    assert not err and out["available"] and [d["in_config"] for d in out["devices"]] == ["nas", None]
    assert out["devices"][1]["vendor"] == "HP"
    none = assistant.Assistant(FakeRuntime(fixture()), lambda: None)
    assert asyncio.run(none.run_tool("get_search_results", {}))[0] == {"available": False}


# ------------------------------------------------------------------ endpoints: nothing is written
def tree_hash(path):
    h = hashlib.sha256()
    for f in sorted(path.rglob("*")):
        if f.is_file():
            h.update(str(f.relative_to(path)).encode())
            h.update(f.read_bytes())
    return h.hexdigest()


def test_proposals_never_write_data_dir(tmp_path):
    (tmp_path / "config.yaml").write_text(yaml.safe_dump(fixture()))
    (tmp_path / "secrets.yaml").write_text(yaml.safe_dump({"assistant": {"enabled": True, "api_key": "sk-x"}}))
    ops = [{"op": "add_node", "node": {"name": "Printer", "parent": "switch", "address": "192.168.0.50",
                                       "link": {"socket": 7}, "monitor": {"type": "ping"}}},
           {"op": "remove_node", "id": "cam"}]
    from .test_assistant import FakeClient
    client = FakeClient([reply(tool("propose_changes", operations=ops)), reply(text("Done."))])
    app = create_app(Store(tmp_path), start_polling=False, assistant_client=lambda key: client)
    with TestClient(app) as c:
        setup_admin(c)
        before = tree_hash(tmp_path)
        lines = [json.loads(x) for x in c.post("/api/admin/assistant/chat", json={"message": "add a printer"},
                                               headers=H).text.splitlines()]
        prop = next(e for e in lines if e["type"] == "proposal")
        conv = lines[0]["id"]
        r = c.get(f"/api/admin/assistant/proposals/{prop['id']}", params={"conversation": conv})
        assert r.status_code == 200 and r.json()["state"] == "open"
        assert c.get(f"/api/admin/assistant/proposals/{prop['id']}", params={"conversation": "x"}).status_code == 404
        assert c.delete(f"/api/admin/assistant/proposals/{prop['id']}", params={"conversation": conv},
                        headers=H).status_code == 200
        assert tree_hash(tmp_path) == before  # discard and propose changed no file
        # the user saves it through the normal admin API: then the card says "saved"
        proposed = r.json()["config"]
        assert c.put("/api/admin/config", json=proposed, headers=H).status_code == 200
        assert c.get(f"/api/admin/assistant/proposals/{prop['id']}",
                     params={"conversation": conv}).json()["state"] == "saved"


def test_proposal_endpoints_need_admin(tmp_path):
    (tmp_path / "config.yaml").write_text(yaml.safe_dump(fixture()))
    with TestClient(create_app(Store(tmp_path), start_polling=False)) as c:
        assert c.get("/api/admin/assistant/proposals/x", params={"conversation": "y"}).status_code == 401
        assert c.delete("/api/admin/assistant/proposals/x", params={"conversation": "y"}).status_code == 401
