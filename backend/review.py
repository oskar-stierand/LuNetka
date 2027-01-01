"""Network review on demand (phase 6): deterministic rules that find problems.

The rules here decide *what* is worth a look; the AI assistant may only explain
the findings (its `get_review` tool returns exactly this list). Every rule is a
pure function over:

    cfg       the validated Config
    status    the last poll results (`Runtime.status`, incl. `tailscale` and `link`)
    uptime    {node id: {"up", "down", "flaps"}} over HISTORY_DAYS (History.summary)

and returns findings, plain dicts:

    {"code": str, "severity": "info" | "warning" | "problem", "nodes": [ids], "params": {...}}

Codes and numbers only, never UI text: the frontend translates `review.<code>`.
Params never carry device names either; the UI and the assistant look names up
by id, so a name set by someone on the network stays data.

The thresholds below are deliberately conservative: a review that flags every
router or every laptop switched off at night teaches the user to ignore it.
"""
from __future__ import annotations

import re
from collections.abc import Callable

from . import tailnet
from .layout import assign_sockets
from .schema import ALWAYS_ON_TYPES, PORT_TYPES, Config, Node

SEVERITIES = ("problem", "warning", "info")
HISTORY_DAYS = 7

# network gear that other devices hang behind
INFRA_TYPES = ("router", "switch", "ap", "modem5g")
# devices that stay in one place and gain from a cable
STATIONARY_TYPES = ("nas", "server", "desktop", "tv", "streamer", "printer", "pi")
# never need a check: the internet node and the Tailscale group node
NO_CHECK_TYPES = ("internet", "tailscale")

SPOF_MIN_DEPENDENTS = 3     # devices behind a device before it counts as a single point of failure
SLOW_RATIO = 0.5            # negotiated ≤ half of what is expected → slow link
OUTAGE_PROBLEM = 90.0       # availability % below which outages are a problem
OUTAGE_WARNING = 99.0       # … and below which they are a warning
FLAPS_WARNING = 6           # down episodes in HISTORY_DAYS that count as flapping
MIN_SAMPLES = 60            # online + down samples needed before judging availability

Finding = dict


def finding(code: str, severity: str, nodes: list[str], **params) -> Finding:
    return {"code": code, "severity": severity, "nodes": nodes, "params": params}


def always_on(n: Node) -> bool:
    """Should this device run all the time? What the user set, else by its type. For the rest
    low availability is normal: a PC off at night, a washing machine whose Wi-Fi sleeps."""
    if n.type in NO_CHECK_TYPES:
        return False
    return n.always_on if n.always_on is not None else n.type in ALWAYS_ON_TYPES


def _kind(n: Node) -> str:
    return n.link.kind if n.link else "cable"


def speed_mbit(label: str | None) -> float | None:
    """Speed written in a link label ("1 Gbit", "100Mbit", "2,5 Gb/s"), the same
    parser as `speedMbit` in frontend/src/lib/flow.js."""
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*([kmg])\s*(?:bit|b/s|bps)", label or "", re.I)
    if not m:
        return None
    return float(m.group(1).replace(",", ".")) * {"k": 0.001, "m": 1, "g": 1000}[m.group(2).lower()]


def _children(cfg: Config) -> dict[str, list[Node]]:
    out: dict[str, list[Node]] = {}
    for n in cfg.nodes:
        if n.parent and n.parent != n.id:
            out.setdefault(n.parent, []).append(n)
    return out


def _descendants(node_id: str, children: dict[str, list[Node]]) -> list[str]:
    out, todo, seen = [], [node_id], {node_id}
    while todo:
        for c in children.get(todo.pop(), []):
            if c.id not in seen and _kind(c) != "tailscale":
                seen.add(c.id)
                out.append(c.id)
                todo.append(c.id)
    return out


# ------------------------------------------------------------ rules
def single_points_of_failure(cfg: Config, **_) -> list[Finding]:
    """A router / switch / AP / modem with SPOF_MIN_DEPENDENTS or more devices
    behind it and no extra link that bypasses it. The site's own gateway (the
    device right under the internet node) is left out: every home network has
    one, and saying so on each review is noise. Wi-Fi devices on a mesh node do not
    count: when it fails they roam to the main router or another node."""
    nodes = cfg.node_map()
    children = _children(cfg)
    group = tailnet.tailnet_group(cfg)
    out = []
    for n in cfg.nodes:
        if n.type not in INFRA_TYPES or n.id in group:
            continue
        parent = nodes.get(n.parent) if n.parent else None
        if parent is None or parent.type == "internet":
            continue
        # virtual machines and containers do not count: their host does
        below = [i for i in _descendants(n.id, children) if _kind(nodes[i]) != "virtual"]
        if n.link and n.link.mesh:
            roam = {x for c in children.get(n.id, []) if _kind(c) == "wifi" and not c.link.mesh
                    for x in (c.id, *_descendants(c.id, children))}
            below = [x for x in below if x not in roam]
        if len(below) < SPOF_MIN_DEPENDENTS:
            continue
        inside = set(below)
        bypass = any(ln.kind in ("cable", "wifi") and ((ln.a in inside) != (ln.b in inside))
                     and n.id not in (ln.a, ln.b) for ln in cfg.links)
        if not bypass:
            out.append(finding("single_point_of_failure", "info", [n.id, *below], count=len(below)))
    return out


def wifi_stationary(cfg: Config, **_) -> list[Finding]:
    """A device that stays in one place (NAS, server, desktop, TV…) on Wi-Fi.
    A warning instead of info when other devices hang behind it."""
    children = _children(cfg)
    group = tailnet.tailnet_group(cfg)
    out = []
    for n in cfg.nodes:
        if n.type not in STATIONARY_TYPES or _kind(n) != "wifi" or n.id in group:
            continue
        below = _descendants(n.id, children)
        out.append(finding("wifi_stationary", "warning" if below else "info", [n.id, *below],
                           type=n.type, count=len(below)))
    return out


def tailscale_relayed(cfg: Config, status: dict[str, dict], **_) -> list[Finding]:
    """A device whose Tailscale connection goes over a DERP relay, not direct:
    either its own Tailscale check, or the VPN layer of a physical device."""
    out = []
    for n in cfg.nodes:
        st = status.get(n.id) or {}
        for src in (st, st.get("tailscale") or {}):
            if src.get("reason") == "tailscale_relay":
                out.append(finding("tailscale_relayed", "info", [n.id],
                                   relay=str((src.get("params") or {}).get("relay") or "DERP")[:40]))
                break
    return out


def unmonitored(cfg: Config, **_) -> list[Finding]:
    """Devices with no check at all (one finding listing them)."""
    ids = [n.id for n in cfg.nodes if n.monitor is None and n.type not in NO_CHECK_TYPES]
    return [finding("unmonitored", "info", ids, count=len(ids))] if ids else []


def outages(cfg: Config, uptime: dict[str, dict], **_) -> list[Finding]:
    """Low availability or repeated down/up over HISTORY_DAYS, from the history.
    Only devices that should be on all the time (`always_on`). Samples taken away from a site are "unknown" and
    do not count (backend/presence.py)."""
    out = []
    for n in cfg.nodes:
        if n.monitor is None or not always_on(n):
            continue
        u = uptime.get(n.id)
        if not u:
            continue
        up, down, flaps = u.get("up", 0), u.get("down", 0), u.get("flaps", 0)
        if up + down < MIN_SAMPLES:
            continue
        avail = round(100 * up / (up + down), 1)
        if avail < OUTAGE_WARNING:
            sev = "problem" if avail < OUTAGE_PROBLEM else "warning"
            out.append(finding("frequent_outages", sev, [n.id], availability=avail,
                               flaps=max(1, flaps),   # down for the whole window: one outage
                               down_s=u.get("down_s"), days=HISTORY_DAYS))
        elif flaps >= FLAPS_WARNING:
            out.append(finding("flapping", "warning", [n.id], availability=avail, flaps=flaps,
                               days=HISTORY_DAYS))
    return out


def slow_links(cfg: Config, status: dict[str, dict], **_) -> list[Finding]:
    """A cable that negotiated far less than expected. Expected = the speed in the
    link label the user typed (it always wins); without one, for network gear
    only, the capacity of its parent's own uplink (label, else negotiated). A TV
    on 100 Mbit under a gigabit router is normal, a switch on 100 Mbit is not."""
    nodes = cfg.node_map()
    children = _children(cfg)
    out = []

    def negotiated(nid: str) -> tuple[float | None, str | None]:
        neg = ((status.get(nid) or {}).get("link") or {}).get("negotiated") or {}
        mbit = neg.get("mbit")
        return (float(mbit), neg.get("source")) if isinstance(mbit, (int, float)) and mbit > 0 else (None, None)

    for n in cfg.nodes:
        if not n.parent or _kind(n) != "cable":
            continue
        mbit, source = negotiated(n.id)
        if mbit is None:
            continue
        label = speed_mbit(n.link.label if n.link else None)
        if label is not None:
            if mbit <= label * SLOW_RATIO:
                out.append(finding("slow_link_label", "warning", [n.id], mbit=mbit, expected_mbit=label,
                                   source=source))
            continue
        parent = nodes.get(n.parent)
        if n.type not in INFRA_TYPES or not children.get(n.id) or parent is None:
            continue
        cap = speed_mbit(parent.link.label if parent.link else None) or negotiated(parent.id)[0]
        if cap is not None and mbit <= cap * SLOW_RATIO:
            out.append(finding("slow_link_parent", "warning", [n.id, parent.id], mbit=mbit,
                               expected_mbit=cap, source=source))
    return out


def port_overflow(cfg: Config, **_) -> list[Finding]:
    """More cable devices than a router / switch / AP / NAS has ports (the "+N" on
    its card): the count is wrong or something is plugged in elsewhere."""
    sockets = assign_sockets(cfg)
    out = []
    for d in cfg.nodes:
        if d.ports is None or d.type not in PORT_TYPES:
            continue
        kids = [c for c in cfg.nodes if c.parent == d.id and c.id != d.id and _kind(c) in ("cable", "internet")]
        over = [c.id for c in kids if c.id not in sockets]
        if over:
            out.append(finding("port_overflow", "warning", [d.id, *over], ports=d.ports.total,
                               cables=len(kids), over=len(over)))
    return out


def sites_away(cfg: Config, status: dict[str, dict], **_) -> list[Finding]:
    """A site whose devices are "unknown" because LuNetka is not in its network,
    cannot reach it and has moved since it last could (`away_from_site`, backend/presence.py)."""
    by_site: dict[str, list[str]] = {}
    for n in cfg.nodes:
        if (status.get(n.id) or {}).get("reason") == "away_from_site":
            site = cfg.site_of(n.id)
            if site:
                by_site.setdefault(site, []).append(n.id)
    return [finding("site_away", "warning", ids, site=site, count=len(ids)) for site, ids in by_site.items()]


RULES: tuple[Callable[..., list[Finding]], ...] = (
    single_points_of_failure, wifi_stationary, tailscale_relayed, unmonitored,
    outages, slow_links, port_overflow, sites_away,
)


def run(cfg: Config | None, status: dict[str, dict] | None = None,
        uptime: dict[str, dict] | None = None, repeated: list[Finding] | None = None) -> list[Finding]:
    """All findings, most severe first (then in rule order). `repeated`: the findings of
    backend/outages.py (repeated outages from the change log); a device already
    reported for low availability or flapping gets no second "repeated_outages"."""
    if cfg is None:
        return []
    status, uptime = status or {}, uptime or {}
    out: list[Finding] = []
    for rule in RULES:
        out.extend(rule(cfg, status=status, uptime=uptime))
    flagged = {f["nodes"][0] for f in out if f["code"] in ("frequent_outages", "flapping")}
    out.extend(f for f in repeated or [] if not (f["code"] == "repeated_outages" and f["nodes"][0] in flagged))
    return sorted(out, key=lambda f: SEVERITIES.index(f["severity"]))


CODES = ("single_point_of_failure", "wifi_stationary", "tailscale_relayed", "unmonitored",
         "frequent_outages", "flapping", "slow_link_label", "slow_link_parent", "port_overflow", "site_away",
         # backend/outages.py (repeated outages from the change log)
         "outages_common_parent", "outage_time_pattern", "repeated_outages", "repeated_reboots")

# for the AI model only (the get_review tool description), never shown in the UI
CODE_MEANINGS = {
    "single_point_of_failure": "nodes[0] is a router/switch/AP/modem with params.count devices behind it "
                               "(nodes[1:]) and no other path: if it fails, all of them go offline",
    "wifi_stationary": "nodes[0] stays in one place (params.type) but is on Wi-Fi; a cable would be faster "
                       "and steadier; severity is higher when devices hang behind it (nodes[1:])",
    "tailscale_relayed": "nodes[0] reaches the tailnet over a DERP relay (params.relay), not directly: "
                         "slower; usually strict NAT, CGNAT or blocked outgoing UDP 41641 on either side",
    "unmonitored": "these devices have no check, so LuNetka cannot tell whether they work",
    "frequent_outages": "nodes[0] should be always on but was reachable only params.availability % of the "
                        "time in params.days days (params.down_s seconds without an answer, params.flaps down "
                        "episodes). When it is normally switched off or sleeps, set always_on: false",
    "flapping": "nodes[0] went down and back params.flaps times in params.days days though availability "
                "is fine: a loose cable, power-saving, Wi-Fi roaming or an overloaded device",
    "slow_link_label": "the cable of nodes[0] negotiated params.mbit Mbit/s although its label says "
                       "params.expected_mbit: a bad cable or port, or a device that only does 100 Mbit",
    "slow_link_parent": "network device nodes[0] negotiated params.mbit Mbit/s to its parent nodes[1], whose "
                        "own uplink has params.expected_mbit: it slows down everything behind it",
    "port_overflow": "nodes[0] has params.ports LAN ports but params.cables cable devices "
                     "(params.over do not fit: nodes[1:]); the port count or the topology is wrong",
    "site_away": "the site params.site is unknown because LuNetka is not in its network and cannot reach "
                 "it; a Tailscale subnet router at that site fixes it (see LuNetka's README)",
    "outages_common_parent": "nodes[1:] went down together params.times times in params.days days and all hang "
                             "behind nodes[0], which itself stayed up (params.monitored false: it has no check): "
                             "suspect what they share, e.g. the switch or AP, a PoE port, a power strip or a cable",
    "outage_time_pattern": "nodes[0] went down on params.on_days different days around params.hour:params.minute "
                           "local time (params.outages outages in params.days days): something scheduled, e.g. a "
                           "provider's nightly reconnect, a timer, a backup, a firmware update or power saving",
    "repeated_outages": "nodes[0] went down params.outages times in params.days days (params.down_s s in total, the "
                        "longest params.longest_s s), not because of a device on its path: a loose cable or "
                        "connector, weak Wi-Fi, power, overheating or the device itself",
    "repeated_reboots": "nodes[0] restarted params.reboots times in params.days days by itself: power supply, "
                        "firmware, overheating or a scheduled reboot",
}
