"""Repeated outages (phase 6, "tracking over time"): fixed rules over the change log.

The rules decide what counts as a repeated outage; the AI assistant may only explain
the findings (its `get_outages` tool returns exactly what `report` computes). Input:

    episodes   outages rebuilt from the change log (backend/netlog.py): a `down` entry
               and the `up` that ends it. The log already carries the alerts' debounce
               (down only after `alerts.failures` failed checks), so one lost ping is
               never an outage here. `up.duration_s` is measured from the first failed
               check, so an episode starts at `up.ts - duration_s`.
    reboots    `reboot` entries of `unifi` checks (the uptime dropped)

Rules, for devices that should be on all the time (the review's USER_POWERED_TYPES,
a desktop off at night, are left out):

    outages_common_parent  several devices went down within GROUP_GAP_S of each other,
                           at least GROUP_MIN_TIMES times, and share a parent that
                           itself stayed up (or has no check): a switch, a PoE port,
                           a power strip, a cable between them
    outage_time_pattern    outages on at least PATTERN_MIN_DAYS different days that start
                           within ±PATTERN_WINDOW_MIN of the same time of day (local time
                           of the server): a schedule, a nightly reconnect, a backup
    repeated_outages       at least REPEAT_MIN outages in the window (no time pattern)
    repeated_reboots       a `unifi` device restarted at least REBOOT_MIN times

An outage that starts while a device on its path (a parent, grandparent…) is down
or restarting is that device's outage, not its own: it counts for the parent only.
So a router that reconnects every night is one finding, not one per device behind it.

Findings have the review's shape ({code, severity, nodes, params}: codes and numbers
only, names looked up by id), so the review, the drawer, the change log and the
weekly summary all show the same thing.
"""
from __future__ import annotations

import time
from datetime import datetime, tzinfo

from .review import NO_CHECK_TYPES, USER_POWERED_TYPES, finding
from .schema import Config

WINDOW_DAYS = 7
REPEAT_MIN = 3              # outages in the window that count as repeated
PATTERN_MIN_DAYS = 3        # different days with an outage at the same time of day
PATTERN_WINDOW_MIN = 30     # ± minutes that still count as "the same time"
PATTERN_SHARE = 0.5         # … and that holds at least this share of the device's outages
GROUP_GAP_S = 120           # outages starting this close together happened together
GROUP_MIN_TIMES = 2         # … and must have happened together this many times
REBOOT_MIN = 2              # restarts in the window that count as repeated
PARENT_REBOOT_S = 300       # an outage this close to a parent's restart is the restart
MAX_EPISODES = 50           # per device in a report (newest)

CODES = ("outages_common_parent", "outage_time_pattern", "repeated_outages", "repeated_reboots")


def local(ts: float, tz: tzinfo | None = None) -> datetime:
    """The server's local time (or `tz`, for tests and the demo)."""
    return datetime.fromtimestamp(ts, tz) if tz is not None else datetime.fromtimestamp(ts).astimezone()


def tz_name(tz: tzinfo | None = None) -> str:
    """The time zone's short name ("CET", "UTC"…), shown next to times of day."""
    d = datetime.now(tz) if tz is not None else datetime.now().astimezone()
    return d.tzname() or "UTC"


# ------------------------------------------------------------------ episodes
def episodes(entries: list[dict]) -> dict[str, list[dict]]:
    """Change-log entries (any order, any kinds) → {node: [episode, ...]} oldest first.
    Episode: {"start", "end" (None while still down), "duration_s" (None while down)}.
    A `down` with no `up` before the next `down` (LuNetka restarted meanwhile) ends
    unknown: it keeps its start, end and duration stay None."""
    out: dict[str, list[dict]] = {}
    open_: dict[str, dict] = {}
    for e in sorted(entries, key=lambda e: (e["ts"], e.get("id") or 0)):
        node, kind = e.get("node"), e.get("kind")
        if not node or kind not in ("down", "up"):
            continue
        eps = out.setdefault(node, [])
        if kind == "down":
            ep = {"start": float(e["ts"]), "end": None, "duration_s": None}
            eps.append(ep)
            open_[node] = ep
            continue
        dur = (e.get("params") or {}).get("duration_s")
        ep = open_.pop(node, None)
        end = float(e["ts"])
        start = end - float(dur) if isinstance(dur, (int, float)) else (ep["start"] if ep else end)
        if ep is None:          # its `down` is older than what was read
            ep = {"start": start}
            eps.append(ep)
        ep.update(start=min(start, ep["start"]), end=end, duration_s=round(end - min(start, ep["start"])))
    for eps in out.values():
        eps.sort(key=lambda ep: ep["start"])
    return out


def reboots(entries: list[dict]) -> dict[str, list[float]]:
    """{node: [boot times]} from the change log's `reboot` entries."""
    out: dict[str, list[float]] = {}
    for e in entries:
        if e.get("kind") == "reboot" and e.get("node"):
            out.setdefault(e["node"], []).append(float(e["ts"]))
    return out


# ------------------------------------------------------------------ rules
def _eligible(cfg: Config) -> set[str]:
    return {n.id for n in cfg.nodes
            if n.monitor is not None and n.type not in USER_POWERED_TYPES and n.type not in NO_CHECK_TYPES}


def _ancestors(cfg: Config) -> dict[str, list[str]]:
    nodes = cfg.node_map()
    out: dict[str, list[str]] = {}
    for n in cfg.nodes:
        chain, seen, p = [], {n.id}, n.parent
        while p and p in nodes and p not in seen:
            chain.append(p)
            seen.add(p)
            p = nodes[p].parent
        out[n.id] = chain
    return out


def _down_at(eps: list[dict], t: float, now: float) -> bool:
    """Only the newest episode can still be going on. An older one without an end
    (LuNetka restarted while the device was down) has an unknown end: it counts
    at its start only, or it would swallow every later outage behind the device."""
    last = len(eps) - 1
    return any(ep["start"] - GROUP_GAP_S
               <= t <= (ep["end"] if ep["end"] is not None else now if i == last else ep["start"]) + GROUP_GAP_S
               for i, ep in enumerate(eps))


def _minute_of_day(ts: float, tz: tzinfo | None) -> tuple[int, int]:
    """(day ordinal, minute of the day) in local time."""
    d = local(ts, tz)
    return d.toordinal(), d.hour * 60 + d.minute


def _pattern(own: list[dict], tz: tzinfo | None) -> tuple[int, int] | None:
    """(days, minute of day) of the largest cluster of outage starts on different days
    within ±PATTERN_WINDOW_MIN of one time of day, or None below PATTERN_MIN_DAYS or
    PATTERN_SHARE (a device that drops all day long has no time of day)."""
    points = [_minute_of_day(ep["start"], tz) for ep in own]
    best: tuple[int, int] | None = None
    for _, m in points:
        offs: dict[int, int] = {}
        size = 0
        for day, m2 in points:
            d = (m2 - m + 720) % 1440 - 720     # circular: 23:50 and 00:10 are 20 min apart
            if abs(d) <= PATTERN_WINDOW_MIN:
                offs.setdefault(day, d)
                size += 1
        if len(offs) >= PATTERN_MIN_DAYS and size >= PATTERN_SHARE * len(points) \
                and (best is None or len(offs) > best[0]):
            centre = (m + round(sum(offs.values()) / len(offs))) % 1440
            best = (len(offs), centre)
    return best


def analyze(cfg: Config, eps: dict[str, list[dict]], boots: dict[str, list[float]],
            start: float, end: float, tz: tzinfo | None = None) -> dict:
    """Findings for outages that start in [start, end), plus per device numbers:
    {"findings": [...], "nodes": {id: {"outages", "own", "down_s", "own_down_s", "longest_s"}}};
    `own` = outages not explained by a device on its path.
    `eps` / `boots` may reach further back (an outage that began earlier still
    explains one of its children)."""
    eligible = _eligible(cfg)
    ancestors = _ancestors(cfg)
    days = max(1, round((end - start) / 86400))
    nodes: dict[str, dict] = {}
    own: dict[str, list[dict]] = {}
    for nid, all_eps in eps.items():
        if nid not in eligible:
            continue
        inside = [ep for ep in all_eps if start <= ep["start"] < end]
        if not inside:
            continue
        mine = []
        for ep in inside:
            cause = next((a for a in ancestors.get(nid, [])
                          if _down_at(eps.get(a, []), ep["start"], end)
                          or any(abs(b - ep["start"]) <= PARENT_REBOOT_S for b in boots.get(a, []))), None)
            if cause is None:
                mine.append(ep)
        durs = [ep["duration_s"] for ep in inside if ep["duration_s"] is not None]
        nodes[nid] = {"outages": len(inside), "own": len(mine), "down_s": round(sum(durs)),
                      "own_down_s": round(sum(ep["duration_s"] for ep in mine if ep["duration_s"] is not None)),
                      "longest_s": round(max(durs)) if durs else None}
        own[nid] = mine

    findings: list[dict] = []
    # several devices together, behind a parent that stayed up
    starts = sorted((ep["start"], nid) for nid, mine in own.items() for ep in mine)
    groups, cur = [], []
    for t, nid in starts:
        if cur and t - cur[-1][0] > GROUP_GAP_S:
            groups.append(cur)
            cur = []
        cur.append((t, nid))
    if cur:
        groups.append(cur)
    together: dict[str, dict] = {}
    for g in groups:
        ids = sorted({nid for _, nid in g})
        if len(ids) < 2:
            continue
        common = [a for a in ancestors.get(ids[0], []) if all(a in ancestors.get(i, []) for i in ids[1:])]
        if not common:
            continue  # nothing in common (other sites): rather LuNetka's own connection
        anc = common[0]
        if _down_at(eps.get(anc, []), g[0][0], end):
            continue  # the parent itself was down: its own finding says it
        acc = together.setdefault(anc, {"times": 0, "nodes": set()})
        acc["times"] += 1
        acc["nodes"].update(ids)
    nmap = cfg.node_map()
    for anc, acc in together.items():
        if acc["times"] >= GROUP_MIN_TIMES:
            findings.append(finding("outages_common_parent", "warning", [anc, *sorted(acc["nodes"])],
                                    times=acc["times"], devices=len(acc["nodes"]),
                                    monitored=nmap[anc].monitor is not None, days=days))
    # per device: a time of day, else just many
    for nid in sorted(own, key=lambda i: -len(own[i])):
        mine = own[nid]
        n = nodes[nid]
        pat = _pattern(mine, tz) if len(mine) >= PATTERN_MIN_DAYS else None
        if pat:
            findings.append(finding("outage_time_pattern", "warning", [nid], hour=pat[1] // 60,
                                    minute=pat[1] % 60, on_days=pat[0], outages=len(mine), days=days))
        elif len(mine) >= REPEAT_MIN:
            durs = [ep["duration_s"] for ep in mine if ep["duration_s"] is not None]
            findings.append(finding("repeated_outages", "warning", [nid], outages=len(mine),
                                    down_s=round(sum(durs)), longest_s=round(max(durs)) if durs else None,
                                    days=days))
    for nid, times in sorted(boots.items()):
        k = sum(1 for b in times if start <= b < end)
        if k >= REBOOT_MIN and nid in nmap:
            findings.append(finding("repeated_reboots", "info", [nid], reboots=k, days=days))
    return {"findings": findings, "nodes": nodes}


# ------------------------------------------------------------------ report
def report(cfg: Config | None, history, now: float | None = None, tz: tzinfo | None = None,
           node: str | None = None, days: int = WINDOW_DAYS) -> dict:
    """Repeated outages over the last `days` (the review, the drawer, the change log,
    the assistant's get_outages). `history`: History or DemoHistory (`changes_between`).
    With `node`: also that device's outages (newest first)."""
    now = time.time() if now is None else now
    start = now - days * 86400
    out: dict = {"days": days, "start": start, "end": now, "findings": [], "nodes": {}}
    if cfg is None:
        return out
    entries = history.changes_between(start - 86400, now + 1, kinds=("down", "up", "reboot"))
    eps = episodes(entries)
    res = analyze(cfg, eps, reboots(entries), start, now, tz)
    out.update(res)
    if node is not None:
        out["findings"] = [f for f in res["findings"] if node in f["nodes"]]
        mine = [ep for ep in eps.get(node, []) if ep["start"] >= start]
        out["episodes"] = list(reversed(mine))[:MAX_EPISODES]
        out["nodes"] = {node: res["nodes"][node]} if node in res["nodes"] else {}
    return out


def repeats(rep: dict) -> dict[str, int]:
    """{node: outages} of devices with a repeated-outage finding (the change log's badge)."""
    out: dict[str, int] = {}
    for f in rep.get("findings", []):
        if f["code"] in ("outage_time_pattern", "repeated_outages"):
            nid = f["nodes"][0]
            out[nid] = rep["nodes"].get(nid, {}).get("outages", f["params"].get("outages", 0))
    return out
