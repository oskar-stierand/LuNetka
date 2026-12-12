"""Upgrade older configuration formats to the current one (version 2).

Version 1 (the original MVP format) arranged each tree by hand in `groups[].levels`
and listed every connection in `links` with short keys (`k`, `l`). Version 2
stores `parent` + `link` on each node and derives the layout.

Conversion: for every node on level i > 0 of a group, its parent is the first
node on level i - 1 of the same group that it is linked to. Links used that
way become the node's `link`; all remaining links stay as extra links.
"""
from __future__ import annotations

import copy
from typing import Any

CURRENT_VERSION = 2

_KIND_V1 = {"cable": "cable", "wifi": "wifi", "net": "internet", "ts": "tailscale"}


def detect_version(data: Any) -> int:
    if isinstance(data, dict):
        if "version" in data:
            return int(data["version"])
        if "groups" in data:
            return 1
    return CURRENT_VERSION


def migrate(data: Any) -> tuple[Any, bool]:
    """Return (data in the current format, whether anything was converted)."""
    if detect_version(data) == 1:
        return _v1_to_v2(data), True
    return data, False


def _link_v1(link: dict) -> dict:
    out = {"kind": _KIND_V1.get(link.get("k", "cable"), "cable")}
    if link.get("l"):
        out["label"] = str(link["l"])
    return out


def _monitor_v1(m: dict | None) -> dict | None:
    if not m:
        return None
    m = copy.deepcopy(m)
    if "host" in m and "target" not in m:
        m["target"] = m.pop("host")
    m.pop("host", None)
    return m


def _v1_to_v2(src: dict) -> dict:
    nodes_in = src.get("nodes") or []
    if isinstance(nodes_in, dict):
        nodes_in = [{"id": k, **v} for k, v in nodes_in.items()]
    links_in = [l for l in (src.get("links") or []) if isinstance(l, dict)]

    sites: list[dict] = []
    placement: dict[str, tuple[str, int]] = {}  # node id -> (site id, level index)
    level_rows: dict[str, list[list[str]]] = {}
    for g in src.get("groups") or []:
        gid = str(g.get("id"))
        bottom = g.get("region") == "bottom" or gid == "tail"
        sites.append({"id": gid, "name": str(g.get("label") or gid),
                      **({"position": "bottom"} if bottom else {})})
        level_rows[gid] = g.get("levels") or []
        for li, row in enumerate(level_rows[gid]):
            for nid in row:
                placement.setdefault(nid, (gid, li))

    def linked(a: str, b: str) -> int | None:
        for i, l in enumerate(links_in):
            if {l.get("a"), l.get("b")} == {a, b}:
                return i
        return None

    used_links: set[int] = set()
    out_nodes: list[dict] = []
    unplaced = False
    for n in nodes_in:
        nid = n["id"]
        node: dict[str, Any] = {"id": nid, "type": n.get("type", "other"),
                                "name": str(n.get("name") or nid)}
        if nid in placement:
            gid, li = placement[nid]
            parent = None
            if li > 0:
                for cand in level_rows[gid][li - 1]:
                    idx = linked(cand, nid)
                    if idx is not None:
                        parent, used_links = cand, used_links | {idx}
                        node["parent"] = cand
                        node["link"] = _link_v1(links_in[idx])
                        break
            if parent is None:
                node["site"] = gid
            elif placement.get(parent, (None,))[0] != gid:
                node["site"] = gid
        else:
            node["site"] = "other"
            unplaced = True
        for key in ("meta", "hub", "fields"):
            if n.get(key):
                node[key] = {k: str(v) for k, v in n[key].items()} if key == "fields" else n[key]
        mon = _monitor_v1(n.get("monitor"))
        if mon:
            node["monitor"] = mon
        out_nodes.append(node)

    if unplaced:
        sites.append({"id": "other", "name": "Other"})

    extra = []
    for i, l in enumerate(links_in):
        if i in used_links:
            continue
        extra.append({"a": l.get("a"), "b": l.get("b"), **_link_v1(l)})

    out: dict[str, Any] = {"version": CURRENT_VERSION}
    if src.get("title"):
        out["title"] = src["title"]
    if src.get("refresh_seconds"):
        out["refresh_seconds"] = src["refresh_seconds"]
    out.update({"sites": sites, "nodes": out_nodes, "links": extra})
    return out
