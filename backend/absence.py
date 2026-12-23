"""Devices that leave the network: a phone that is out is "not in the network", not an outage.

From the network a phone that left, is switched off or is broken look the same: it does not
answer. So what matters is what is expected of the device: `leaves` (phones and laptops, or
`Node.may_leave`). Its failed check becomes "unknown", which alerts, availability, the
repeated outages and the weekly summary already ignore:

1. `not_answering`: the first ABSENT_AFTER seconds. It may sleep or have a new address
   (backend/addresses.py looks for it meanwhile).
2. `absent`: not in the network. No alert, no change log entry, no history samples.
3. `absent_long`: after `Config.absent_days` days of it. One quiet change log entry asks
   whether to keep the device on the map; "keep" is valid until the device comes back.

It is not called absent when something else explains the silence:

- a client list (UniFi, Home Assistant, a switch) read well after its last answer shows its
  MAC: it is here and only does not answer (`in_client_list`, online);
- a device it hangs on is down and nothing else behind that one answers: LuNetka cannot
  know (`parent_down`), and the time does not count;
- presence.py found it over Tailscale (online), or this machine is away from the site.

Only time that LuNetka watched counts, so a server that was off for a month asks nothing.

State: <DATA_DIR>/absence.json, {"version": 1, "nodes": {id: {last, gone, absent, …}}}.
The map is public: when the device was last seen is only for the logged-in admin
(`public_status`).
"""
from __future__ import annotations

import json
import logging
import time
from dataclasses import asdict, dataclass, fields
from pathlib import Path

from . import netlog
from .schema import LEAVING_TYPES, Config, Node
from .store import _atomic_write

log = logging.getLogger("lunetka.absence")

ABSENT_AFTER = 300      # s without an answer
ABSENT_DAYS = 14        # Config.absent_days when it is not set
SAVE_SECONDS = 600      # how often "last seen" of present devices is written
# "nobody answered" (an HTTP error or a device found at another address is a real finding)
SILENT = ("unreachable", "unifi_no_reply", "offline", "entity_state", "other_device")
# client list rows that say a device is connected now (a router's ARP table remembers for hours)
CONNECTED = ("fdb", "uplink", "tracker")


@dataclass
class Record:
    last: float | None = None    # when it was last seen
    gone: float = 0.0            # s without an answer that LuNetka watched
    absent: bool = False
    asked: int | None = None     # when the user was asked (Unix s)
    kept: bool = False           # … and wants to keep it
    # not stored
    tick: float | None = None    # the previous failed check
    answered: float | None = None  # the last answer of the device itself


STORED = ("last", "gone", "absent", "asked", "kept")


def leaves(n: Node) -> bool:
    """Does the device normally leave the network?"""
    if n.monitor is None or n.type in ("internet", "tailscale"):
        return False
    return n.may_leave if n.may_leave is not None else n.type in LEAVING_TYPES and n.always_on is not True


def silent_parent(cfg: Config, status: dict[str, dict], node_id: str) -> Node | None:
    """A device between this one and the internet that is down, with nothing else behind it
    answering: then the silence is probably its fault."""
    nodes = cfg.node_map()
    kids: dict[str, list[str]] = {}
    for n in cfg.nodes:
        if n.parent:
            kids.setdefault(n.parent, []).append(n.id)
    seen, cur = {node_id}, nodes[node_id].parent
    while cur in nodes and cur not in seen:
        seen.add(cur)
        n = nodes[cur]
        if n.type != "internet" and (status.get(cur) or {}).get("state") == "down":
            todo, behind = list(kids.get(cur, ())), set()
            while todo:
                k = todo.pop()
                if k not in behind:
                    behind.add(k)
                    todo.extend(kids.get(k, ()))
            if not any((status.get(k) or {}).get("state") == "online" for k in behind):
                return n
        cur = n.parent
    return None


class AbsenceBook:
    def __init__(self, data_dir: Path | None = None):
        self.path = Path(data_dir) / "absence.json" if data_dir else None
        self.records: dict[str, Record] = {}
        self._saved_at = 0.0
        self._read()

    # ------------------------------------------------------------ storage
    def _read(self) -> None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8")) if self.path else {}
        except (OSError, ValueError):
            return
        nodes = data.get("nodes") if isinstance(data, dict) else None
        number = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)  # noqa: E731
        ok = {"last": number, "gone": number, "asked": number}
        for nid, r in (nodes.items() if isinstance(nodes, dict) else ()):
            if isinstance(r, dict):
                known = {f.name for f in fields(Record)} & set(STORED)
                self.records[nid] = Record(**{k: v for k, v in r.items() if k in known
                                              and ok.get(k, lambda v: isinstance(v, bool))(v)})

    def save(self) -> None:
        self._saved_at = time.time()
        if not self.path or (not self.records and not self.path.exists()):
            return
        nodes = {nid: {k: v for k, v in asdict(r).items() if k in STORED and v} for nid, r in self.records.items()}
        try:
            _atomic_write(self.path, json.dumps({"version": 1, "nodes": nodes}, indent=1))
        except OSError:
            log.exception("could not write %s", self.path)

    # ------------------------------------------------------------ one poll cycle
    def update(self, cfg: Config, status: dict[str, dict], known_macs: dict[str, str] | None = None,
               lists: list[tuple[float, list[dict]]] = (), now: float | None = None) -> list[dict]:
        """Correct `status` in place, after presence.py and addresses.py. `known_macs`: {node
        id: MAC}; `lists`: [(when it was read, sightings)] of the client lists. Returns the
        change log entries."""
        now = time.time() if now is None else now
        limit = (cfg.absent_days or ABSENT_DAYS) * 86400
        out: list[dict] = []
        changed = False
        records: dict[str, Record] = {}
        for n in cfg.nodes:
            st = status.get(n.id)
            if not leaves(n):
                continue
            rec = records[n.id] = self.records.get(n.id) or Record()
            if st is None:
                continue
            before = (rec.absent, rec.asked, rec.kept)
            if st.get("state") == "online":
                self._back(rec, now)
                rec.answered = now
            elif st.get("state") in ("down", "unknown") and st.get("reason") in SILENT:
                mac = (known_macs or {}).get(n.id) or n.mac
                read = max((at for at, rows in lists if mac and at >= (rec.answered or rec.last or 0) + ABSENT_AFTER
                            and any(s.get("mac") == mac and s.get("kind") in CONNECTED for s in rows)), default=None)
                if read is not None:
                    self._back(rec, read)
                    st.update(state="online", reason="in_client_list", params={}, latency_ms=None)
                elif (p := silent_parent(cfg, status, n.id)) is not None:
                    self._pause(rec)
                    st.update(state="unknown", reason="parent_down", params={"name": p.name}, latency_ms=None)
                else:
                    self._missed(cfg, rec, st, now)
                    if rec.absent and rec.gone >= limit and rec.asked is None and \
                            (st.get("tailscale") or {}).get("state") != "online":
                        rec.asked = int(now)
                        out.append(netlog.entry("absent_long", n.id, cfg.site_of(n.id), name=n.name,
                                                days=cfg.absent_days or ABSENT_DAYS, asked=rec.asked))
                    if rec.asked is not None:
                        st["reason"] = "absent_long"
                    self.attach(n.id, st)
            else:
                self._pause(rec)   # something else is known, or LuNetka is not in that network
            changed |= before != (rec.absent, rec.asked, rec.kept)
        changed |= records.keys() != self.records.keys()
        self.records = records
        if changed or now - self._saved_at >= SAVE_SECONDS:
            self.save()
        return out

    @staticmethod
    def _back(rec: Record, seen: float) -> None:
        rec.last = max(seen, rec.last or 0)
        rec.gone, rec.absent, rec.asked, rec.kept, rec.tick = 0.0, False, None, False, None

    @staticmethod
    def _pause(rec: Record) -> None:
        rec.tick = None
        if not rec.absent:
            rec.gone = 0.0

    @staticmethod
    def _missed(cfg: Config, rec: Record, st: dict, now: float) -> None:
        if rec.tick is not None:   # a long gap (this machine slept) was not watched
            rec.gone += min(max(0.0, now - rec.tick), 2 * cfg.refresh_seconds + 30)
        rec.tick = now
        if rec.gone >= ABSENT_AFTER:
            rec.absent = True
        if rec.absent:
            st.update(state="unknown", reason="absent", params={}, latency_ms=None)
        elif st.get("reason") != "other_device":
            st.update(state="unknown", reason="not_answering", params={}, latency_ms=None)

    def attach(self, node_id: str, st: dict) -> None:
        """`status[id]["absent"]`: {last?, asked?}; asked = the question waits for an answer."""
        rec = self.records.get(node_id) or Record()
        if not rec.absent:
            return
        st["absent"] = {"last": rec.last, "asked": rec.asked if not rec.kept else None}

    def keep(self, node_id: str, st: dict | None = None) -> bool:
        """The user keeps the device on the map: no more questions until it comes back."""
        rec = self.records.get(node_id)
        if rec is None or rec.asked is None or rec.kept:
            return False
        rec.kept = True
        self.save()
        if st:
            self.attach(node_id, st)
        return True

    def waiting(self, node_id: str) -> bool:
        rec = self.records.get(node_id)
        return bool(rec and rec.asked is not None and not rec.kept)


def recorded(status: dict[str, dict]) -> dict[str, dict]:
    """The statuses for the history: a device that is away leaves a gap, not "unknown" samples."""
    return {k: v for k, v in status.items() if v.get("reason") not in ("absent", "absent_long")}


def public_status(status: dict[str, dict]) -> dict[str, dict]:
    """For visitors who are not logged in: not how long somebody's phone is away."""
    out = {}
    for nid, st in status.items():
        if "absent" in st:
            st = {k: v for k, v in st.items() if k != "absent"} | {"reason": "absent"}
        out[nid] = st
    return out
