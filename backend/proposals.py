"""Config change proposals from the AI assistant (phase 6).

The assistant never saves. Its `propose_changes` tool sends a list of structured
operations (never YAML); this module applies them to a *copy* of the saved
configuration, validates the result with the real schema (backend/schema.py)
and returns either a proposal or issue codes the model can fix and retry with.
A proposal is inert: the human opens it in Settings as unsaved changes, reviews
it there and presses the ordinary Save (admin config API, conflict check).
Nothing here writes to DATA_DIR.

Operations (`op` plus the fields below):

    add_node     node: {id?, name, type?, parent?, site?, address?, link?, monitor?,
                 meta?, mac?, tailscale?, pangolin?, ports?, fields?, hub?, snmp?, iperf3?,
                 dhcp?, always_on?, dynamic_ip?, may_leave?}
                 id is generated from the name when omitted
    update_node  id, set: {field: value | null} for name, type, address, meta, mac,
                 tailscale, pangolin, monitor (whole object), ports, fields, hub, snmp, iperf3,
                 dhcp, always_on, dynamic_ip, may_leave (null = by the type)
    move_node    id, parent? (id | null = top of its location), site?, link?
                 {kind, medium, mesh, socket, uplink_socket, label, port} merged into the current link (null
                 removes a key). A new parent drops the old socket and switch port, a non-cable
                 kind the socket, the medium and (Wi-Fi, Tailscale) the uplink socket,
                 and a kind other than cable and Wi-Fi the mesh mark.
    remove_node  id, children?: "move_up" (default: they take its place) | "remove"
                 (deleted with it). Extra links to removed devices go too.
    add_site     site: {id?, name, position?}
    update_site  id, set: {name, position, width}
    add_link     a, b, kind?, medium?, label?        an extra link (typically Tailscale); refused
                 when the two are already linked (remove_link first to change one)
    remove_link  a, b                       either direction

Out of scope on purpose: alerts, integrations, title, language, refresh, deleting
a location. Alert settings name the channels whose credentials live in
secrets.yaml, and the integrations *are* credentials; neither reaches the model
as something it can change. Ids are checked against the config, so an operation
can only name devices and locations that exist (or that it adds).

The diff the user sees is computed from the old and the new config, not taken
from the operations, so it always shows what Save would really change.
"""
from __future__ import annotations

import copy
import re
import secrets as pysecrets
import time
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError

from . import review
from .schema import ID_PATTERN, MESH_KINDS, Config, ConfigError, Issue, parse_config

MAX_OPS = 50
PROPOSAL_TTL = 2 * 3600
MAX_PROPOSALS = 40

OPS = ("add_node", "update_node", "move_node", "remove_node", "add_site", "update_site", "add_link", "remove_link")
NODE_FIELDS = ("id", "name", "type", "parent", "site", "address", "link", "monitor", "meta", "mac", "tailscale", "pangolin",
               "ports", "fields", "hub", "snmp", "iperf3", "dhcp", "always_on", "dynamic_ip", "may_leave")
UPDATE_FIELDS = ("name", "type", "address", "meta", "mac", "tailscale", "pangolin", "monitor", "ports", "fields", "hub",
                 "snmp", "iperf3", "dhcp", "always_on", "dynamic_ip", "may_leave")
LINK_FIELDS = ("kind", "medium", "mesh", "socket", "uplink_socket", "label", "port")
SITE_FIELDS = ("id", "name", "position")
SITE_UPDATE_FIELDS = ("name", "position", "width")

# what the codes below mean, for the model (the UI translates `issue.<code>`)
CODE_MEANINGS = {
    "proposal_unknown_op": "the operation name is not one of the supported ones",
    "proposal_unknown_node": "no device with this id (use ids from the configuration or ones added earlier "
                             "in the same list)",
    "proposal_unknown_site": "no location with this id",
    "proposal_duplicate_id": "a device or location with this id already exists",
    "proposal_field_not_allowed": "this field cannot be set by this operation",
    "proposal_bad_value": "a value has the wrong shape (see message)",
    "proposal_link_not_found": "no extra link between these two devices",
    "proposal_link_exists": "these two devices already have an extra link (remove_link first to change it)",
    "proposal_too_many": "too many operations in one proposal",
    "proposal_empty": "no operations given",
    "proposal_no_change": "the operations change nothing",
    "proposal_not_found": "`based_on` names no open proposal of this chat",
    "proposal_outdated": "the configuration was saved since that proposal; start from the current one",
    "proposal_no_config": "there is no valid saved configuration to change",
}


def _issue(code: str, i: int | None = None, **params: Any) -> Issue:
    return Issue(code, f"operations.{i}" if i is not None else "", **params)


def config_dict(cfg: Config) -> dict:
    """The normalized form everything is compared in (the same as GET /api/admin/config)."""
    return cfg.model_dump(mode="json", exclude_none=True)


def slug_id(name: str, taken: set[str], fallback: str) -> str:
    s = unicodedata.normalize("NFKD", str(name or "")).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")[:40].strip("-") or fallback
    if not re.match(ID_PATTERN, s):
        s = fallback
    out, k = s, 2
    while out in taken:
        out, k = f"{s}-{k}", k + 1
    return out


class _OpError(Exception):
    def __init__(self, issue: Issue):
        self.issue = issue


def _fields(obj: Any, allowed: tuple[str, ...], i: int, what: str) -> dict:
    if not isinstance(obj, dict):
        raise _OpError(_issue("proposal_bad_value", i, field=what, message="expected an object"))
    bad = [k for k in obj if k not in allowed]
    if bad:
        raise _OpError(_issue("proposal_field_not_allowed", i, field=str(bad[0])[:40]))
    return obj


def _set(target: dict, values: dict) -> None:
    for k, v in values.items():
        if v is None or v == "":
            target.pop(k, None)
        else:
            target[k] = copy.deepcopy(v)


def _children_of(nodes: list[dict], nid: str) -> list[dict]:
    return [n for n in nodes if n.get("parent") == nid]


def apply_operations(base: dict, ops: Any) -> dict:
    """Apply `ops` to a deep copy of `base` (a config dict). Raises ConfigError
    with proposal_* or schema issue codes; returns the new, valid config dict."""
    if not isinstance(ops, list) or not ops:
        raise ConfigError([_issue("proposal_empty")])
    if len(ops) > MAX_OPS:
        raise ConfigError([_issue("proposal_too_many", max=MAX_OPS)])
    data = copy.deepcopy(base)
    nodes: list[dict] = data.setdefault("nodes", [])
    sites: list[dict] = data.setdefault("sites", [])
    links: list[dict] = data.setdefault("links", [])

    def node(nid: Any, i: int) -> dict:
        for n in nodes:
            if n["id"] == nid:
                return n
        raise _OpError(_issue("proposal_unknown_node", i, node=str(nid)[:80]))

    def need_site(sid: Any, i: int) -> None:
        if not any(s["id"] == sid for s in sites):
            raise _OpError(_issue("proposal_unknown_site", i, site=str(sid)[:80]))

    for i, op in enumerate(ops):
        try:
            if not isinstance(op, dict) or op.get("op") not in OPS:
                raise _OpError(_issue("proposal_unknown_op", i, op=str(op.get("op") if isinstance(op, dict)
                                                                      else op)[:40]))
            kind = op["op"]
            if kind == "add_node":
                spec = copy.deepcopy(_fields(op.get("node"), NODE_FIELDS, i, "node"))
                if not isinstance(spec.get("name"), str) or not spec["name"].strip():
                    raise _OpError(_issue("proposal_bad_value", i, field="name", message="a name is required"))
                taken = {n["id"] for n in nodes}
                if spec.get("id"):
                    if spec["id"] in taken:
                        raise _OpError(_issue("proposal_duplicate_id", i, id=str(spec["id"])[:80]))
                else:
                    spec["id"] = slug_id(spec["name"], taken, "device")
                if spec.get("parent"):
                    node(spec["parent"], i)
                if spec.get("site"):
                    need_site(spec["site"], i)
                if "link" in spec:
                    _fields(spec["link"], LINK_FIELDS, i, "link")
                nodes.append({k: v for k, v in spec.items() if v is not None and v != ""})
            elif kind == "update_node":
                n = node(op.get("id"), i)
                _set(n, _fields(op.get("set"), UPDATE_FIELDS, i, "set"))
            elif kind == "move_node":
                n = node(op.get("id"), i)
                _fields({k: v for k, v in op.items() if k != "op"}, ("id", "parent", "site", "link"), i, "move_node")
                link = dict(n.get("link") or {})
                new_parent = "parent" in op and op["parent"] != n.get("parent")
                if "parent" in op:
                    if op["parent"]:
                        node(op["parent"], i)
                        n["parent"] = op["parent"]
                    else:  # to the top of its location: it keeps the site it was in
                        sid = _site_of(nodes, n["id"])
                        n.pop("parent", None)
                        if sid and not op.get("site"):
                            n["site"] = sid
                if op.get("site"):
                    need_site(op["site"], i)
                    n["site"] = op["site"]
                given = _fields(op.get("link") or {}, LINK_FIELDS, i, "link")
                _set(link, given)
                if "socket" not in given and (new_parent or link.get("kind", "cable") != "cable"):
                    link.pop("socket", None)  # the socket belonged to the old parent / a cable
                if "port" not in given and new_parent:
                    link.pop("port", None)  # so did the switch port: on the new parent it is another cable
                if "medium" not in given and link.get("kind", "cable") != "cable":
                    link.pop("medium", None)
                if "mesh" not in given and link.get("kind", "cable") not in MESH_KINDS:
                    link.pop("mesh", None)
                if "uplink_socket" not in given and link.get("kind", "cable") not in ("cable", "internet"):
                    link.pop("uplink_socket", None)
                if link:
                    n["link"] = link
                else:
                    n.pop("link", None)
            elif kind == "remove_node":
                n = node(op.get("id"), i)
                mode = op.get("children") or "move_up"
                if mode not in ("move_up", "remove"):
                    raise _OpError(_issue("proposal_bad_value", i, field="children", message="move_up or remove"))
                gone = {n["id"]}
                if mode == "remove":
                    todo = [n["id"]]
                    while todo:
                        for c in _children_of(nodes, todo.pop()):
                            if c["id"] not in gone:
                                gone.add(c["id"])
                                todo.append(c["id"])
                else:
                    sid = _site_of(nodes, n["id"])
                    for c in _children_of(nodes, n["id"]):
                        if n.get("parent"):
                            c["parent"] = n["parent"]
                        else:
                            c.pop("parent", None)
                            c.setdefault("site", sid)
                        if isinstance(c.get("link"), dict):
                            c["link"].pop("socket", None)
                            c["link"].pop("port", None)  # the port of the removed parent, like the socket
                nodes[:] = [x for x in nodes if x["id"] not in gone]
                links[:] = [ln for ln in links if ln["a"] not in gone and ln["b"] not in gone]
            elif kind == "add_site":
                spec = copy.deepcopy(_fields(op.get("site"), SITE_FIELDS, i, "site"))
                if not isinstance(spec.get("name"), str) or not spec["name"].strip():
                    raise _OpError(_issue("proposal_bad_value", i, field="name", message="a name is required"))
                taken = {s["id"] for s in sites}
                if spec.get("id"):
                    if spec["id"] in taken:
                        raise _OpError(_issue("proposal_duplicate_id", i, id=str(spec["id"])[:80]))
                else:
                    spec["id"] = slug_id(spec["name"], taken, "site")
                sites.append(spec)
            elif kind == "update_site":
                need_site(op.get("id"), i)
                s = next(x for x in sites if x["id"] == op["id"])
                _set(s, _fields(op.get("set"), SITE_UPDATE_FIELDS, i, "set"))
            elif kind == "add_link":
                node(op.get("a"), i)
                node(op.get("b"), i)
                if op["a"] == op["b"]:
                    raise _OpError(_issue("proposal_bad_value", i, field="b", message="a link needs two devices"))
                # a second link between the same two would be drawn as one line and, before the
                # diff counted links, was added without showing on the card
                if any({ln["a"], ln["b"]} == {op["a"], op["b"]} for ln in links):
                    raise _OpError(_issue("proposal_link_exists", i, a=str(op["a"])[:80], b=str(op["b"])[:80]))
                ln = {"a": op["a"], "b": op["b"], "kind": op.get("kind") or "tailscale"}
                for k in ("medium", "label"):
                    if op.get(k):
                        ln[k] = op[k]
                links.append(ln)
            elif kind == "remove_link":
                pair = {op.get("a"), op.get("b")}
                keep = [ln for ln in links if {ln["a"], ln["b"]} != pair]
                if len(keep) == len(links):
                    raise _OpError(_issue("proposal_link_not_found", i, a=str(op.get("a"))[:80],
                                          b=str(op.get("b"))[:80]))
                links[:] = keep
        except _OpError as e:
            raise ConfigError([e.issue]) from None
        except (TypeError, KeyError, AttributeError) as e:  # a value of the wrong shape
            raise ConfigError([_issue("proposal_bad_value", i, field="", message=str(e)[:200])]) from None
    try:
        cfg = parse_config(data)
    except ValidationError as e:  # pragma: no cover - parse_config wraps these
        raise ConfigError([_issue("proposal_bad_value", message=str(e)[:200])]) from None
    return config_dict(cfg)


def _site_of(nodes: list[dict], nid: str) -> str | None:
    by = {n["id"]: n for n in nodes}
    seen: set[str] = set()
    cur = by.get(nid)
    while cur is not None and cur["id"] not in seen:
        if cur.get("site"):
            return cur["site"]
        seen.add(cur["id"])
        cur = by.get(cur.get("parent"))
    return None


# ---------------------------------------------------------------- diff
def _look(link: dict) -> str:
    """What a device's link is called in the UI (`link.<code>`), as in netlog._link_look."""
    kind = link.get("kind", "cable")
    if link.get("mesh"):
        return "mesh" if kind == "wifi" else "mesh_cable"
    return link.get("medium") or kind


def _flat(d: Any, prefix: str = "") -> dict[str, Any]:
    """{"link": {"kind": "wifi"}} → {"link.kind": "wifi"}; lists stay whole."""
    if not isinstance(d, dict):
        return {prefix: d}
    out: dict[str, Any] = {}
    for k, v in d.items():
        key = f"{prefix}.{k}" if prefix else k
        if isinstance(v, dict) and v:
            out.update(_flat(v, key))
        else:
            out[key] = v
    return out


def _field_changes(old: dict, new: dict, skip: tuple[str, ...] = ()) -> list[dict]:
    a, b = _flat(old), _flat(new)
    return [{"field": k, "from": a.get(k), "to": b.get(k)}
            for k in sorted(set(a) | set(b)) if k not in skip and a.get(k) != b.get(k)]


def diff(old: dict, new: dict) -> list[dict]:
    """What would change, as data: [{kind, node|site|a,b, ...}] in a stable order."""
    out: list[dict] = []
    os_, ns = {s["id"]: s for s in old.get("sites", [])}, {s["id"]: s for s in new.get("sites", [])}
    for sid, s in ns.items():
        if sid not in os_:
            out.append({"kind": "add_site", "site": sid, "name": s.get("name")})
        elif os_[sid] != s:
            out.append({"kind": "update_site", "site": sid, "name": s.get("name"),
                        "fields": _field_changes(os_[sid], s, ("id",))})
    for sid, s in os_.items():
        if sid not in ns:
            out.append({"kind": "remove_site", "site": sid, "name": s.get("name")})
    on, nn = {n["id"]: n for n in old.get("nodes", [])}, {n["id"]: n for n in new.get("nodes", [])}
    for nid, n in nn.items():  # added first, then changed, then removed
        if nid not in on:
            link = n.get("link") or {}
            out.append({"kind": "add_node", "node": nid, "name": n.get("name"), "type": n.get("type"),
                        "address": n.get("address"), "parent": n.get("parent"), "site": n.get("site"),
                        "link": _look(link), "socket": link.get("socket"),
                        "monitor": (n.get("monitor") or {}).get("type")})
    for nid, n in nn.items():
        if nid in on and on[nid] != n:
            out.append({"kind": "update_node", "node": nid, "name": n.get("name"),
                        "fields": _field_changes(on[nid], n, ("id",))})
    for nid, n in on.items():
        if nid not in nn:
            out.append({"kind": "remove_node", "node": nid, "name": n.get("name")})
    # links are counted, not just listed, and the label is part of a link: a second link
    # between the same two devices or a changed label is a change Save would make, so the
    # card must show it (a changed label shows as the old link removed and the new one added)
    key = lambda ln: (ln["a"], ln["b"], ln.get("medium") or ln.get("kind", "cable"), ln.get("label") or "")  # noqa: E731
    ol, nl = Counter(key(x) for x in old.get("links", [])), Counter(key(x) for x in new.get("links", []))
    for kind, more in (("add_link", nl - ol), ("remove_link", ol - nl)):
        out += [{"kind": kind, "a": a, "b": b, "link": k, **({"label": label} if label else {})}
                for a, b, k, label in sorted(more.elements())]
    return out


def names(*cfgs: dict) -> dict[str, str]:
    """{id: name} of every device and location in the given configs (data for the UI)."""
    out: dict[str, str] = {}
    for c in cfgs:
        for x in c.get("sites", []) + c.get("nodes", []):
            out.setdefault(x["id"], x.get("name") or x["id"])
    return out


# review rules that need nothing but the config: a proposal that adds such a finding warns
CONFIG_RULES = (review.wifi_stationary, review.port_overflow, review.single_points_of_failure, review.unmonitored)


def warnings(old: dict, new: dict) -> list[dict]:
    def found(d: dict) -> list[dict]:
        cfg = parse_config(d)
        return [f for rule in CONFIG_RULES for f in rule(cfg)]
    before = {(f["code"], tuple(f["nodes"])) for f in found(old)}
    added = {n["id"] for n in new.get("nodes", [])} - {n["id"] for n in old.get("nodes", [])}
    out = []
    for f in found(new):
        if (f["code"], tuple(f["nodes"])) in before:
            continue
        # "unmonitored" lists every such device: only report the ones this proposal adds
        if f["code"] == "unmonitored":
            f = {**f, "nodes": [x for x in f["nodes"] if x in added]}
            if isinstance(f.get("params"), dict) and "count" in f["params"]:
                f["params"] = {**f["params"], "count": len(f["nodes"])}
            if not f["nodes"] or ("unmonitored", tuple(f["nodes"])) in before:
                continue
        out.append(f)
    return out


# ---------------------------------------------------------------- store
@dataclass
class Proposal:
    id: str
    conversation: str
    base: dict           # the saved config it was computed from
    config: dict         # the proposed config
    operations: list
    changes: list[dict]
    warnings: list[dict]
    created: float = field(default_factory=time.time)
    discarded: bool = False
    superseded: bool = False

    def state(self, current: dict | None) -> str:
        """open | saved | outdated | discarded | superseded, against the saved config now."""
        if current is not None and current == self.config:
            return "saved"
        if self.discarded:
            return "discarded"
        if self.superseded:
            return "superseded"
        if current is None or current != self.base:
            return "outdated"
        return "open"

    def summary(self) -> dict:
        return {"id": self.id, "changes": self.changes, "warnings": self.warnings,
                "names": names(self.config, self.base)}  # new names win; removed devices keep theirs


class ProposalStore:
    """In memory only, per conversation, expiring after PROPOSAL_TTL."""

    def __init__(self, ttl: float = PROPOSAL_TTL, clock=time.time):
        self.ttl = ttl
        self.clock = clock
        self.items: dict[str, Proposal] = {}

    def _expire(self) -> None:
        now = self.clock()
        for pid in [p for p, v in self.items.items() if now - v.created > self.ttl]:
            del self.items[pid]
        while len(self.items) >= MAX_PROPOSALS:
            del self.items[min(self.items.values(), key=lambda p: p.created).id]

    def get(self, pid: Any, conversation: Any) -> Proposal | None:
        self._expire()
        p = self.items.get(pid) if isinstance(pid, str) else None
        return p if p is not None and p.conversation == conversation else None

    def propose(self, conversation: str, current: Config | None, ops: Any, based_on: Any = None) -> Proposal:
        """Raises ConfigError with codes; the proposal is stored and returned."""
        if current is None:
            raise ConfigError([_issue("proposal_no_config")])
        base = config_dict(current)
        start = base
        prev = None
        if based_on:
            prev = self.get(based_on, conversation)
            if prev is None or prev.discarded:
                raise ConfigError([_issue("proposal_not_found", id=str(based_on)[:40])])
            if prev.base != base:
                raise ConfigError([_issue("proposal_outdated", id=prev.id)])
            start = prev.config
        new = apply_operations(start, ops)
        if new == base:
            raise ConfigError([_issue("proposal_no_change")])
        self._expire()
        p = Proposal(pysecrets.token_urlsafe(9), conversation, base, new,
                     (prev.operations if prev else []) + copy.deepcopy(ops),
                     diff(base, new), warnings(base, new), created=self.clock())
        if prev is not None:
            prev.superseded = True
        self.items[p.id] = p
        return p


__all__ = ["OPS", "CODE_MEANINGS", "Proposal", "ProposalStore", "apply_operations", "diff", "warnings",
           "config_dict", "names", "slug_id"]
