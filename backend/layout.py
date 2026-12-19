"""Derive the drawable view (trees with rows + edges) from a validated Config."""
from __future__ import annotations

from .schema import MAX_LAN_PORTS, PORT_TYPES, Config, Node

WIRED = ("cable", "internet")


def _kind(n: Node) -> str:
    return n.link.kind if n.link else "cable"


def assign_sockets(cfg: Config) -> dict[str, int]:
    """LAN socket of every cable child of a device with a port count: {child id: n}.
    The same rules as `portPlan` in frontend/src/lib/sockets.js:
    1. children with `link.socket` take that socket;
    2. the device's own uplink (switch / AP, or a router without a WAN port)
       takes the lowest socket left;
    3. the other cable children fill the free sockets in config order; those
       that do not fit get none (the "+N" on the card)."""
    out: dict[str, int] = {}
    for d in cfg.nodes:
        if d.ports is None or d.type not in PORT_TYPES:
            continue
        total = min(MAX_LAN_PORTS, d.ports.lan)
        kids = [c for c in cfg.nodes if c.parent == d.id and c.id != d.id and _kind(c) in WIRED]
        used: set[int] = set()
        for c in kids:
            s = c.link.socket if c.link and _kind(c) == "cable" else None
            if s and s <= total and s not in used:
                used.add(s)
                out[c.id] = s
        if d.parent and _kind(d) in WIRED and not (d.type == "router" and d.ports.wan):
            free = next((i for i in range(1, total + 1) if i not in used), None)
            if free:
                used.add(free)
        nxt = 1
        for c in kids:
            if c.id in out:
                continue
            while nxt in used:
                nxt += 1
            if nxt > total:
                break
            used.add(nxt)
            out[c.id] = nxt
    return out


def build_view(cfg: Config) -> dict:
    order = {n.id: i for i, n in enumerate(cfg.nodes)}
    sockets = assign_sockets(cfg)
    # Children of one device are drawn grouped by how they are connected:
    # cable first (by the socket they sit in, so lines into a card's sockets do
    # not cross; overflow and devices without a port count in config order),
    # then Wi-Fi (towards the antenna, at the right end of the socket row),
    # then the rest.
    group = {"cable": 0, "internet": 0, "wifi": 1}
    rank = {n.id: (group.get(_kind(n), 2), sockets.get(n.id, MAX_LAN_PORTS + 1), order[n.id])
            for n in cfg.nodes}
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


def public_config(cfg: Config | None) -> dict:
    """Config for the map (public): monitors reduced to their type."""
    if cfg is None:
        return {}
    data = cfg.model_dump(mode="json", exclude_none=True)
    for n in data["nodes"]:
        if "monitor" in n:
            n["monitor"] = {"type": n["monitor"]["type"]}
    return data
