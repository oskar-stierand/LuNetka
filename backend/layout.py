"""Derive the drawable view (trees with rows + edges) from a validated Config."""
from __future__ import annotations

from .schema import MAX_LAN_PORTS, PORT_TYPES, Config, Node

WIRED = ("cable", "internet")


def _kind(n: Node) -> str:
    return n.link.kind if n.link else "cable"


def _fiber(n: Node) -> bool:
    return bool(n.link and n.link.medium == "fiber")


def assign_sockets(cfg: Config) -> dict[str, int]:
    """Socket of every cable child of a device with a port count: {child id: n}.
    Sockets 1..lan are RJ45, the `sfp` ones follow. The same rules as `portPlan` in
    frontend/src/lib/sockets.js:
    1. the device's own uplink takes its `link.uplink_socket`, children with
       `link.socket` take that socket;
    2. an uplink without one (switch / AP, or a router without a WAN port) takes the
       lowest socket left;
    3. the other cable children fill the free sockets in config order; those
       that do not fit get none (the "+N" on the card).
    In 2 and 3 a fiber cable looks for a free SFP slot first and a copper one for a
    free RJ45 port; when there is none, either takes what is left (a copper module or
    a DAC cable in an SFP slot, a media converter)."""
    out: dict[str, int] = {}
    for d in cfg.nodes:
        if d.ports is None or d.type not in PORT_TYPES:
            continue
        total = min(MAX_LAN_PORTS, d.ports.total)
        kids = [c for c in cfg.nodes if c.parent == d.id and c.id != d.id and _kind(c) in WIRED]
        used: set[int] = set()

        def free(fiber: bool) -> int | None:
            left = [i for i in range(1, total + 1) if i not in used]
            return next((i for i in left if (i > d.ports.lan) == fiber), left[0] if left else None)

        uplink = bool(d.parent) and _kind(d) in WIRED
        own = d.link.uplink_socket if uplink and d.link else None
        if own and own <= total:
            used.add(own)
            uplink = False
        for c in kids:
            s = c.link.socket if c.link and _kind(c) == "cable" else None
            if s and s <= total and s not in used:
                used.add(s)
                out[c.id] = s
        if uplink and not (d.type == "router" and d.ports.wan):
            s = free(_fiber(d))
            if s:
                used.add(s)
        for c in kids:
            if c.id in out:
                continue
            s = free(_fiber(c))
            if s is None:
                break
            used.add(s)
            out[c.id] = s
    return out


def _heads(n: Node, children: dict[str, list[str]], site_of: dict[str, str | None]) -> bool:
    """Does this root start a tree in its location? The internet, a Tailscale group, Pangolin, or
    a device that hangs on nothing and has something behind it there."""
    return not n.parent and (n.type in ("internet", "tailscale", "pangolin")
                             or any(site_of[c] == site_of[n.id] for c in children.get(n.id, [])))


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

    cfg_nodes = cfg.node_map()
    sites = []
    for s in cfg.sites:
        members = [n for n in cfg.nodes if site_of[n.id] == s.id]
        roots = [n.id for n in members if not n.parent or site_of.get(n.parent) != s.id]
        # A device plugged in somewhere else, or not at all, does not belong at the top next to
        # the internet: when the location has a tree of its own, it goes to its last row.
        top = [r for r in roots if _heads(cfg_nodes[r], children, site_of)]
        loose = [r for r in roots if r not in top] if top else []
        levels: list[list[str]] = []
        row = top or roots
        placed: set[str] = set()
        while row or loose:
            if not row:
                row, loose = levels.pop() + loose, []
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
                          "label": link.label if link else None,
                          **({"medium": link.medium} if link and link.medium else {}),
                          **({"mesh": True} if link and link.mesh else {})})
    for ln in cfg.links:
        edges.append({"a": ln.a, "b": ln.b, "kind": ln.kind, "label": ln.label, "extra": True,
                      **({"medium": ln.medium} if ln.medium else {})})
    return {"sites": sites, "edges": edges}


def public_config(cfg: Config | None) -> dict:
    """Config for the map (public): monitors reduced to their type, no Pangolin site names."""
    if cfg is None:
        return {}
    data = cfg.model_dump(mode="json", exclude_none=True)
    for n in data["nodes"]:
        if "monitor" in n:
            n["monitor"] = {"type": n["monitor"]["type"]}
        n.pop("pangolin", None)  # the map gets what it needs from the status
    return data
