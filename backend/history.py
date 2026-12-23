"""Status history: every node's state and latency per poll cycle, in SQLite.

    <DATA_DIR>/history.sqlite

Two tables, both keyed by an integer per node id (`nodes` maps id → integer):

- `samples`: one row per node per poll cycle (state + latency), kept for
  RAW_DAYS (7 days). Used for the 24 h view and its exact uptime.
- `hourly`: per node per hour the counts of online / down / unknown samples and
  the latency sum, count and maximum, kept for HOURLY_DAYS (90 days). Updated
  on every write (an upsert), so there is no separate downsampling job and the
  7 d / 30 d views never scan raw samples.
- `events`: things that happen once rather than per cycle, kept for HOURLY_DAYS.
  So far one kind: `reboot` (a `unifi` check whose uptime dropped, see
  backend/reboots.py): ts = when the device booted, value = how long it had
  been running before (seconds). The drawer shows the latest as "last reboot".
- `changes`: the network change log (backend/netlog.py: devices going down and
  coming back, reboots, config edits, port changes), kept for HOURLY_DAYS and
  at most CHANGES_MAX rows. Text-keyed (node / site ids), not through `nodes`:
  a removed device's entries must outlive it. `params` is JSON (codes and
  values only, never UI text).

Writes run on one background thread (a single-worker executor) so the poll loop
never waits for the disk; readers open their own connection (WAL mode lets them
run beside the writer). Old rows are pruned about once an hour.

Nodes are identified by their id. Renaming a node (its name) keeps its history;
changing its id starts a new one. A deleted node's rows are not served (the API
only answers for nodes in the current config) and age out with the retention.
"static" nodes (no monitor) are not recorded: they have no state to measure.

Availability (uptime %) = online / (online + down). "unknown" samples (e.g. an
integration that is not configured) are left out, so they neither help nor hurt.
"""
from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path

log = logging.getLogger("lunetka.history")

RAW_DAYS = 7
HOURLY_DAYS = 90
PRUNE_EVERY = 3600
CHANGES_MAX = 10_000
CLIENTS_FORGET_DAYS = 180  # a MAC the client lists have not shown for this long is forgotten
STATES = {"online": 1, "down": 0, "unknown": 2}  # what is recorded; "static" is skipped
STATE_NAMES = {v: k for k, v in STATES.items()}

# range → (length in seconds, bucket size in seconds, source table)
RANGES: dict[str, tuple[int, int, str]] = {
    "24h": (86400, 720, "samples"),         # 120 points of 12 min
    "7d": (7 * 86400, 3600, "hourly"),      # 168 points of 1 h
    "30d": (30 * 86400, 6 * 3600, "hourly"),  # 120 points of 6 h
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS nodes (id INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS samples (
    node INTEGER NOT NULL, ts INTEGER NOT NULL, state INTEGER NOT NULL, latency REAL,
    PRIMARY KEY (node, ts)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS hourly (
    node INTEGER NOT NULL, hour INTEGER NOT NULL,
    up INTEGER NOT NULL DEFAULT 0, down INTEGER NOT NULL DEFAULT 0, unknown INTEGER NOT NULL DEFAULT 0,
    lat_sum REAL NOT NULL DEFAULT 0, lat_n INTEGER NOT NULL DEFAULT 0, lat_max REAL,
    PRIMARY KEY (node, hour)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS events (
    node INTEGER NOT NULL, ts INTEGER NOT NULL, kind TEXT NOT NULL, value REAL,
    PRIMARY KEY (node, kind, ts)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS changes (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, kind TEXT NOT NULL,
    node TEXT, site TEXT, source TEXT, params TEXT NOT NULL DEFAULT '{}');
CREATE INDEX IF NOT EXISTS changes_ts ON changes (ts);
CREATE TABLE IF NOT EXISTS known_clients (
    mac TEXT PRIMARY KEY, first REAL NOT NULL, last REAL NOT NULL) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS client_sources (source TEXT PRIMARY KEY, since REAL NOT NULL) WITHOUT ROWID;
"""
EVENT_KINDS = ("reboot",)

UPSERT_HOURLY = """
INSERT INTO hourly (node, hour, up, down, unknown, lat_sum, lat_n, lat_max)
VALUES (?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT (node, hour) DO UPDATE SET
    up = up + excluded.up, down = down + excluded.down, unknown = unknown + excluded.unknown,
    lat_sum = lat_sum + excluded.lat_sum, lat_n = lat_n + excluded.lat_n,
    lat_max = CASE WHEN lat_max IS NULL THEN excluded.lat_max
                   WHEN excluded.lat_max IS NULL THEN lat_max
                   ELSE max(lat_max, excluded.lat_max) END
"""


def uptime(up: int, down: int) -> float | None:
    """Availability in percent (2 decimals), None without any online/down sample."""
    total = up + down
    return round(100 * up / total, 2) if total else None


class History:
    def __init__(self, data_dir: Path, raw_days: int = RAW_DAYS, hourly_days: int = HOURLY_DAYS):
        self.path = Path(data_dir) / "history.sqlite"
        self.raw_days = raw_days
        self.hourly_days = hourly_days
        self._executor: ThreadPoolExecutor | None = None
        self._conn: sqlite3.Connection | None = None  # the writer's, used only on its thread
        self._node_ids: dict[str, int] = {}
        self._last_prune = 0.0
        self._pending: Future | None = None
        self._lock = threading.Lock()
        self.failed = False  # set after a write error (logged once), cleared by the next success

    # ------------------------------------------------------------ connections
    def _connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fresh = not self.path.exists() or self.path.stat().st_size == 0
        conn = sqlite3.connect(self.path, timeout=10)
        if fresh:
            # only takes effect on a new file, and before WAL writes the first page
            conn.execute("PRAGMA auto_vacuum=INCREMENTAL")
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        return conn

    def _writer(self) -> sqlite3.Connection:
        if self._conn is None:
            conn = self._connect()
            conn.executescript(SCHEMA)
            self._conn = conn
        return self._conn

    # ------------------------------------------------------------ writing
    def record(self, status: dict[str, dict], ts: float | None = None) -> None:
        """Queue one poll cycle's statuses for writing; returns at once (called from the poll loop)."""
        ts = time.time() if ts is None else ts
        rows = [(nid, STATES[s["state"]], s.get("latency_ms"))
                for nid, s in status.items() if s.get("state") in STATES]
        # a reboot found this cycle (reboots.py marks the status)
        events = [(nid, int(r["at"]), "reboot", r.get("previous_uptime"))
                  for nid, s in status.items() if isinstance(r := s.get("reboot"), dict) and "at" in r]
        if not rows:
            return
        with self._lock:
            if self._executor is None:
                self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="history")
            self._pending = self._executor.submit(self._write_safe, rows, ts, events)

    def log(self, entries: list[dict], ts: float | None = None) -> None:
        """Queue change-log entries ({kind, node, site, source, params}, see
        backend/netlog.py) for writing; returns at once."""
        if not entries:
            return
        ts = time.time() if ts is None else ts
        rows = [(e.get("ts", ts), e["kind"], e.get("node"), e.get("site"), e.get("source"),
                 json.dumps(e.get("params") or {}, ensure_ascii=False, sort_keys=True)) for e in entries]
        with self._lock:
            if self._executor is None:
                self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="history")
            self._pending = self._executor.submit(self._log_safe, rows)

    def _log_safe(self, rows) -> None:
        try:
            conn = self._writer()
            with conn:
                conn.executemany("INSERT INTO changes (ts, kind, node, site, source, params) "
                                 "VALUES (?, ?, ?, ?, ?, ?)", rows)
        except Exception:
            log.exception("writing the change log to %s failed", self.path)

    # ------------------------------------------------------------ client lists
    def known_clients(self) -> tuple[set[str], set[str]]:
        """(MACs the client lists have shown before, sources that had their first
        successful read) for the change log's `client_new` (backend/netlog.py)."""
        try:
            conn = self._connect()
            try:
                conn.executescript(SCHEMA)
                macs = {r[0] for r in conn.execute("SELECT mac FROM known_clients")}
                sources = {r[0] for r in conn.execute("SELECT source FROM client_sources")}
            finally:
                conn.close()
            return macs, sources
        except Exception:
            log.exception("reading the known clients from %s failed", self.path)
            return set(), set()

    def remember_clients(self, macs: set[str], sources: set[str], ts: float | None = None) -> None:
        """Queue MACs seen now and sources read successfully; returns at once."""
        if not macs and not sources:
            return
        ts = time.time() if ts is None else ts
        with self._lock:
            if self._executor is None:
                self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="history")
            self._pending = self._executor.submit(self._clients_safe, sorted(macs), sorted(sources), ts)

    def _clients_safe(self, macs: list[str], sources: list[str], ts: float) -> None:
        try:
            conn = self._writer()
            with conn:
                conn.executemany("INSERT INTO known_clients (mac, first, last) VALUES (?, ?, ?) "
                                 "ON CONFLICT (mac) DO UPDATE SET last = excluded.last",
                                 [(m, ts, ts) for m in macs])
                conn.executemany("INSERT OR IGNORE INTO client_sources (source, since) VALUES (?, ?)",
                                 [(x, ts) for x in sources])
        except Exception:
            log.exception("writing the known clients to %s failed", self.path)

    def changes(self, after: int | None = None, before: int | None = None, limit: int = 200) -> dict:
        """Change-log entries, newest first: {"entries": [...], "more": older ones exist}.
        `after`: only ids above it (the live update); `before`: only ids below it (paging)."""
        limit = max(1, min(int(limit), 1000))
        out: dict = {"entries": [], "more": False}
        if not self.path.exists():
            return out
        where, args = [], []
        if after is not None:
            where.append("id > ?")
            args.append(int(after))
        if before is not None:
            where.append("id < ?")
            args.append(int(before))
        sql = ("SELECT id, ts, kind, node, site, source, params FROM changes"
               + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY id DESC LIMIT ?")
        conn = self._connect()
        try:
            rows = conn.execute(sql, (*args, limit + 1)).fetchall()
        except sqlite3.OperationalError:  # a file from before the changes table, not yet written to
            return out
        finally:
            conn.close()
        out["more"] = len(rows) > limit
        for id_, ts, kind, node, site, source, params in rows[:limit]:
            try:
                p = json.loads(params) if params else {}
            except ValueError:
                p = {}
            out["entries"].append({"id": id_, "ts": ts, "kind": kind, "node": node, "site": site,
                                   "source": source, "params": p})
        return out

    def changes_between(self, start: float, end: float, kinds: tuple[str, ...] | None = None,
                        limit: int = 50_000) -> list[dict]:
        """Change-log entries with start <= ts < end, oldest first, optionally only `kinds`
        (backend/outages.py, backend/weekly.py)."""
        if not self.path.exists():
            return []
        sql = "SELECT id, ts, kind, node, site, source, params FROM changes WHERE ts >= ? AND ts < ?"
        args: list = [start, end]
        if kinds:
            sql += " AND kind IN (%s)" % ",".join("?" * len(kinds))
            args.extend(kinds)
        conn = self._connect()
        try:
            rows = conn.execute(sql + " ORDER BY ts, id LIMIT ?", (*args, limit)).fetchall()
        except sqlite3.OperationalError:
            return []
        finally:
            conn.close()
        out = []
        for id_, ts, kind, node, site, source, params in rows:
            try:
                p = json.loads(params) if params else {}
            except ValueError:
                p = {}
            out.append({"id": id_, "ts": ts, "kind": kind, "node": node, "site": site, "source": source,
                        "params": p})
        return out

    def hourly_totals(self, start: float, end: float) -> dict[str, dict]:
        """Per node the online / down samples and latency over the whole hours that start in
        [start, end): {id: {"up", "down", "lat_sum", "lat_n"}} (the weekly summary)."""
        if not self.path.exists():
            return {}
        conn = self._connect()
        try:
            rows = conn.execute("""
                SELECT n.key, sum(h.up), sum(h.down), sum(h.lat_sum), sum(h.lat_n)
                FROM hourly h JOIN nodes n ON n.id = h.node
                WHERE h.hour >= ? AND h.hour < ? GROUP BY n.key""", (int(start), int(end))).fetchall()
        except sqlite3.OperationalError:
            return {}
        finally:
            conn.close()
        return {k: {"up": up or 0, "down": down or 0, "lat_sum": ls or 0.0, "lat_n": ln or 0}
                for k, up, down, ls, ln in rows}

    def flush(self) -> None:
        """Wait for queued writes (tests, shutdown)."""
        with self._lock:
            pending = self._pending
        if pending is not None:
            pending.result()

    def close(self) -> None:
        with self._lock:
            executor, self._executor = self._executor, None
        if executor is not None:
            executor.submit(self._close_writer)
            executor.shutdown(wait=True)

    def _close_writer(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def _write_safe(self, rows, ts, events=()) -> None:
        try:
            self.write(rows, ts, events)
            self.failed = False
        except Exception:
            if not self.failed:
                log.exception("writing history to %s failed", self.path)
            self.failed = True

    def _node_id(self, conn: sqlite3.Connection, key: str) -> int:
        nid = self._node_ids.get(key)
        if nid is None:
            conn.execute("INSERT OR IGNORE INTO nodes (key) VALUES (?)", (key,))
            nid = conn.execute("SELECT id FROM nodes WHERE key = ?", (key,)).fetchone()[0]
            self._node_ids[key] = nid
        return nid

    def write(self, rows: list[tuple[str, int, float | None]], ts: float,
              events: list[tuple[str, int, str, float | None]] | tuple = ()) -> None:
        """Store one cycle: rows of (node id, state code, latency ms) and events of
        (node id, time, kind, value). Runs on the writer thread."""
        conn = self._writer()
        t = int(ts)
        hour = t - t % 3600
        with conn:
            samples, hourly = [], []
            for key, state, lat in rows:
                nid = self._node_id(conn, key)
                lat = float(lat) if lat is not None else None
                samples.append((nid, t, state, lat))
                hourly.append((nid, hour, int(state == 1), int(state == 0), int(state == 2),
                               lat or 0.0, int(lat is not None), lat))
            conn.executemany("INSERT OR REPLACE INTO samples VALUES (?, ?, ?, ?)", samples)
            conn.executemany(UPSERT_HOURLY, hourly)
            conn.executemany("INSERT OR REPLACE INTO events VALUES (?, ?, ?, ?)",
                             [(self._node_id(conn, key), t_, kind, value) for key, t_, kind, value in events])
        if ts - self._last_prune >= PRUNE_EVERY:
            self.prune(ts)

    def prune(self, now: float | None = None) -> None:
        """Drop raw samples older than raw_days and hourly rows older than hourly_days."""
        now = time.time() if now is None else now
        conn = self._writer()
        with conn:
            conn.execute("DELETE FROM samples WHERE ts < ?", (int(now - self.raw_days * 86400),))
            conn.execute("DELETE FROM hourly WHERE hour < ?", (int(now - self.hourly_days * 86400),))
            conn.execute("DELETE FROM events WHERE ts < ?", (int(now - self.hourly_days * 86400),))
            conn.execute("DELETE FROM changes WHERE ts < ?", (now - self.hourly_days * 86400,))
            conn.execute("DELETE FROM changes WHERE id <= (SELECT max(id) FROM changes) - ?", (CHANGES_MAX,))
            # a device away for longer is news again when it comes back
            conn.execute("DELETE FROM known_clients WHERE last < ?", (now - CLIENTS_FORGET_DAYS * 86400,))
            conn.execute("DELETE FROM nodes WHERE id NOT IN (SELECT node FROM hourly) "
                         "AND id NOT IN (SELECT node FROM samples) AND id NOT IN (SELECT node FROM events)")
        self._node_ids.clear()
        conn.execute("PRAGMA incremental_vacuum").fetchall()  # runs only when stepped to the end
        self._last_prune = now

    # ------------------------------------------------------------ reading
    def query(self, key: str, range_: str = "24h", now: float | None = None) -> dict:
        """Series and availability of one node for the API (numbers and codes only)."""
        now = int(time.time() if now is None else now)
        length, bucket, table = RANGES[range_]
        end = now - now % bucket + bucket  # the last bucket holds "now"
        start = end - length
        out: dict = {"range": range_, "start": start, "end": end, "bucket_s": bucket, "points": [],
                     "uptime": {r: None for r in RANGES}, "latency": {"avg": None, "max": None},
                     "last_reboot": None}
        if not self.path.exists():
            return out
        conn = self._connect()
        try:
            row = conn.execute("SELECT id FROM nodes WHERE key = ?", (key,)).fetchone()
            if row is None:
                return out
            nid = row[0]
            if table == "samples":
                sql = """SELECT (ts - :start) / :bucket AS b,
                            sum(state = 1), sum(state = 0), sum(state = 2),
                            avg(latency), max(latency)
                         FROM samples WHERE node = :nid AND ts >= :start AND ts < :end
                         GROUP BY b ORDER BY b"""
            else:
                sql = """SELECT (hour - :start) / :bucket AS b,
                            sum(up), sum(down), sum(unknown),
                            CASE WHEN sum(lat_n) > 0 THEN sum(lat_sum) / sum(lat_n) END, max(lat_max)
                         FROM hourly WHERE node = :nid AND hour >= :start AND hour < :end
                         GROUP BY b ORDER BY b"""
            lat_sum = lat_n = 0.0
            lat_max = None
            for b, up, down, unknown, avg, mx in conn.execute(
                    sql, {"start": start, "end": end, "bucket": bucket, "nid": nid}):
                out["points"].append({"t": start + b * bucket, "up": up, "down": down, "unknown": unknown,
                                      "lat": _r(avg), "lat_max": _r(mx)})
                if avg is not None:
                    n = up + down + unknown  # weight by samples (close enough for the summary)
                    lat_sum += avg * n
                    lat_n += n
                if mx is not None:
                    lat_max = mx if lat_max is None else max(lat_max, mx)
            out["latency"] = {"avg": _r(lat_sum / lat_n) if lat_n else None, "max": _r(lat_max)}
            # the latest reboot, whatever the range: {"at": boot time, "previous_uptime": seconds}
            try:
                reboot = conn.execute("SELECT ts, value FROM events WHERE node = ? AND kind = 'reboot' "
                                      "ORDER BY ts DESC LIMIT 1", (nid,)).fetchone()
            except sqlite3.OperationalError:  # a file from before the events table, not yet written to
                reboot = None
            if reboot:
                out["last_reboot"] = {"at": reboot[0],
                                      "previous_uptime": int(reboot[1]) if reboot[1] is not None else None}
            # availability for every range, independent of the one shown
            up, down = conn.execute(
                "SELECT coalesce(sum(state = 1), 0), coalesce(sum(state = 0), 0) FROM samples "
                "WHERE node = ? AND ts > ?", (nid, now - 86400)).fetchone()
            out["uptime"]["24h"] = uptime(up, down)
            for r in ("7d", "30d"):  # whole hours that start inside the range
                up, down = conn.execute(
                    "SELECT coalesce(sum(up), 0), coalesce(sum(down), 0) FROM hourly "
                    "WHERE node = ? AND hour >= ?", (nid, now - RANGES[r][0])).fetchone()
                out["uptime"][r] = uptime(up, down)
        finally:
            conn.close()
        return out

    def summary(self, days: int = RAW_DAYS, now: float | None = None) -> dict[str, dict]:
        """Every node's online / down sample counts and down episodes ("flaps":
        an online sample followed by a down one; unknown samples are skipped)
        over the last `days` (at most RAW_DAYS: flaps need raw samples).
        {node id: {"up", "down", "flaps", "down_s"}}, for the network review.
        down_s = down samples × the usual step between two samples (longer pauses, when
        LuNetka itself was off, do not count), so it agrees with the availability."""
        now = time.time() if now is None else now
        since = int(now - min(days, self.raw_days) * 86400)
        if not self.path.exists():
            return {}
        conn = self._connect()
        try:
            rows = conn.execute("""
                SELECT n.key, sum(s.state = 1), sum(s.state = 0),
                       sum(s.state = 0 AND s.prev = 1),
                       avg(CASE WHEN s.step <= 3600 THEN s.step END)
                FROM (SELECT node, state,
                             lag(state) OVER w AS prev, ts - lag(ts) OVER w AS step
                      FROM samples WHERE ts >= ? AND state IN (0, 1)
                      WINDOW w AS (PARTITION BY node ORDER BY ts)) AS s
                JOIN nodes n ON n.id = s.node
                GROUP BY n.key""", (since,)).fetchall()
        finally:
            conn.close()
        return {key: {"up": up or 0, "down": down or 0, "flaps": flaps or 0,
                      "down_s": round((down or 0) * (step or 0))} for key, up, down, flaps, step in rows}


def _r(v: float | None) -> float | None:
    return round(v, 1) if v is not None else None
