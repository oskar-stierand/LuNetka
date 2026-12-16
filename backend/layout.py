"""Derive the drawable view (trees with rows + edges) from a validated Config."""
from __future__ import annotations

from .schema import Config


def build_view(cfg: Config) -> dict:
    order = {n.id: i for i, n in enumerate(cfg.nodes)}
    # Children of one device are drawn grouped by how they are connected:
    # cable first (the order their port sockets fill in), then Wi-Fi (towards
    # the antenna, at the right end of the socket row), then the rest. Within a
    # group the config order stays, so lines from a parent do not cross.
    group = {"cable": 0, "internet": 0, "wifi": 1}
    rank = {n.id: (group.get(n.link.kind if n.link else "cable", 2), order[n.id]) for n in cfg.nodes}
    site_of = {n.id: cfg.site_of(n.id) for n in cfg.nodes}
    children: dict[str, list[str]] = {}
    for n in cfg.nodes:
        if n.parent:
            children.setdefault(n.parent, []).append(n.id)

    sites = []
    for s in cfg.sites:
        members = [n for n in cfg.nodes if site_of[n.id] == s.id]
        roots = [n.id for n in members if not n.parent or site_of.get(n.parent) != s.id]
        levels: list[list[str]] = []
        row = roots
        placed: set[str] = set()
        while row:
            levels.append(row)
            placed.update(row)
            nxt: list[str] = []
            for pid in row:
                kids = [c for c in children.get(pid, []) if site_of[c] == s.id and c not in placed]
                nxt.extend(sorted(kids, key=rank.__getitem__))
            row = nxt
        sites.append({"id": s.id, "name": s.name, "position": s.position, "levels": levels,
                      **({"width": s.width} if s.width else {})})

    edges = []
    for n in cfg.nodes:
        if n.parent:
            link = n.link
            edges.append({"a": n.parent, "b": n.id,
                          "kind": link.kind if link else "cable",
                          "label": link.label if link else None})
    for ln in cfg.links:
        edges.append({"a": ln.a, "b": ln.b, "kind": ln.kind, "label": ln.label})
    return {"sites": sites, "edges": edges}
