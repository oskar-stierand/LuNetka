import asyncio
import sqlite3

import httpx

from backend import pollers
from backend.history import History, uptime

from .test_api import client
from .test_config import minimal

DAY = 86400
NOW = 1_800_000_000 - 1_800_000_000 % 3600 + 1800  # half past an hour


def st(state, lat=None):
    return {"state": state, "latency_ms": lat, "reason": "x", "params": {}}


def rows(db, sql):
    con = sqlite3.connect(db)
    try:
        return con.execute(sql).fetchall()
    finally:
        con.close()


def test_uptime_math():
    assert uptime(0, 0) is None
    assert uptime(3, 1) == 75.0
    assert uptime(2, 1) == 66.67
    assert uptime(5, 0) == 100.0


def test_record_skips_static_and_aggregates_hourly(tmp_path):
    h = History(tmp_path)
    h.record({"a": st("online", 10.0), "net": st("static"), "b": st("unknown")}, NOW)
    h.record({"a": st("down"), "b": st("online", 2.0)}, NOW + 30)
    h.record({"a": st("online", 30.0)}, NOW + 60)
    h.flush()
    db = tmp_path / "history.sqlite"
    assert rows(db, "SELECT key FROM nodes ORDER BY key") == [("a",), ("b",)]
    assert rows(db, "SELECT count(*) FROM samples") == [(5,)]
    hourly = rows(db, "SELECT n.key, up, down, unknown, lat_sum, lat_n, lat_max FROM hourly "
                      "JOIN nodes n ON n.id = node ORDER BY n.key")
    assert hourly == [("a", 2, 1, 0, 40.0, 2, 30.0), ("b", 1, 0, 1, 2.0, 1, 2.0)]
    h.close()


def test_query_24h_series_and_uptime(tmp_path):
    h = History(tmp_path)
    h.write([("a", 1, 10.0)], NOW - 2 * 3600)
    h.write([("a", 0, None)], NOW - 3600)
    h.write([("a", 1, 20.0)], NOW - 60)
    h.write([("a", 1, 30.0)], NOW - 40 * DAY)  # pruned (older than both retentions)
    q = h.query("a", "24h", NOW)
    assert q["bucket_s"] == 720 and q["end"] - q["start"] == DAY and q["start"] <= NOW - DAY + 720
    assert [(p["up"], p["down"], p["lat"]) for p in q["points"]] == [(1, 0, 10.0), (0, 1, None), (1, 0, 20.0)]
    assert all(q["start"] <= p["t"] < q["end"] for p in q["points"])
    assert q["uptime"] == {"24h": 66.67, "7d": 66.67, "30d": 66.67}
    assert q["latency"] == {"avg": 15.0, "max": 20.0}
    assert h.query("missing", "24h", NOW)["points"] == []


def test_query_long_ranges_use_hourly(tmp_path):
    h = History(tmp_path)
    for day in range(20):  # one sample a day, down on every 4th day
        h.write([("a", 0 if day % 4 == 0 else 1, 5.0 + day)], NOW - day * DAY - 100)
    q7 = h.query("a", "7d", NOW)
    assert q7["bucket_s"] == 3600 and len(q7["points"]) == 7
    q30 = h.query("a", "30d", NOW)
    assert q30["bucket_s"] == 6 * 3600 and len(q30["points"]) == 20
    assert q30["latency"]["max"] == 24.0
    assert q30["uptime"]["30d"] == 75.0  # 5 of 20 days down
    assert q30["uptime"]["7d"] == uptime(5, 2)  # days 0..6: down on day 0 and 4


def test_retention_prunes_samples_and_hourly(tmp_path):
    h = History(tmp_path, raw_days=7, hourly_days=90)
    h.write([("old", 1, 1.0)], NOW - 100 * DAY)
    h.write([("a", 1, 1.0)], NOW - 10 * DAY)
    h.write([("a", 1, 1.0)], NOW - DAY + 60)
    h.prune(NOW)
    db = tmp_path / "history.sqlite"
    assert rows(db, "SELECT count(*) FROM samples") == [(1,)]
    assert rows(db, "SELECT count(*) FROM hourly") == [(2,)]
    assert rows(db, "SELECT key FROM nodes") == [("a",)]  # "old" has no rows left
    # the 30d uptime still sees the 10-day-old hour after its raw sample is gone
    assert h.query("a", "30d", NOW)["uptime"]["30d"] == 100.0
    # writing again after the prune still works (node ids were re-read)
    h.write([("a", 0, None)], NOW)
    assert h.query("a", "24h", NOW)["uptime"]["24h"] == 50.0


def test_write_errors_do_not_raise(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("not a directory")
    h = History(blocker / "sub")
    h.record({"a": st("online", 1.0)}, NOW)
    h.flush()
    assert h.failed
    assert h.query("a", "24h", NOW)["points"] == []
    h.close()


def test_api_history_after_poll(tmp_path):
    with client(tmp_path, minimal()) as c:
        rt = c.app.state.runtime
        tcp = httpx.AsyncClient()
        rt.loaded.config.nodes[1].monitor.port = 1  # TCP to a closed port → fast "down"
        rt.loaded.config.nodes[1].monitor.timeout = 0.5
        rt.loaded.config.nodes[1].address = "127.0.0.1"
        asyncio.run(rt.poll_once(pollers.PollContext(client=tcp, insecure_client=tcp)))
        rt.history.flush()
        body = c.get("/api/history/router").json()
        assert body["node"] == "router" and body["range"] == "24h"
        assert len(body["points"]) == 1 and body["points"][0]["down"] == 1
        assert body["uptime"]["24h"] == 0.0
        assert c.get("/api/history/net").json()["points"] == []  # static node: nothing recorded
        assert c.get("/api/history/router?range=30d").json()["bucket_s"] == 6 * 3600
        assert c.get("/api/history/router?range=1y").status_code == 400
        assert c.get("/api/history/ghost").status_code == 404
    assert (tmp_path / "history.sqlite").exists()
