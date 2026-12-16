"""Prometheus /metrics: off by default, bearer token, and output that parses."""
import math
import re
import time

import yaml
from fastapi.testclient import TestClient

from backend import metrics
from backend.main import create_app
from backend.store import Store

from .test_admin_api import H, setup_admin
from .test_config import minimal

# ------------------------------------------------------------------ a strict parser
# Text exposition format 0.0.4: https://prometheus.io/docs/instrumenting/exposition_formats/
NAME = r"[a-zA-Z_:][a-zA-Z0-9_:]*"
LABEL = r'[a-zA-Z_][a-zA-Z0-9_]*="(?:[^"\\\n]|\\[\\"n])*"'
SAMPLE = re.compile(rf"^({NAME})(?:\{{({LABEL}(?:,{LABEL})*)?\}})? (\S+)$")
VALUE = re.compile(r"^(?:[+-]?(?:\d+\.?\d*(?:[eE][+-]?\d+)?|\.\d+(?:[eE][+-]?\d+)?)|NaN|[+-]Inf)$")
TYPES = {"counter", "gauge", "histogram", "summary", "untyped"}


def unescape(v):
    return re.sub(r"\\(.)", lambda m: {"n": "\n"}.get(m.group(1), m.group(1)), v)


def parse(text):
    """→ {family: {"type", "help", "samples": [(labels dict, float)]}}; asserts on anything invalid."""
    assert text.endswith("\n")
    fams, current = {}, None
    seen = set()
    for line in text.splitlines():
        assert line, "no empty lines"
        if line.startswith("# HELP ") or line.startswith("# TYPE "):
            _, kw, name, rest = line.split(" ", 3)
            assert re.fullmatch(NAME, name)
            fam = fams.setdefault(name, {"type": None, "help": None, "samples": []})
            if kw == "TYPE":
                assert rest in TYPES and fam["type"] is None and not fam["samples"]
                fam["type"] = rest
            else:
                assert fam["help"] is None and rest
                fam["help"] = rest
            current = name
            continue
        assert not line.startswith("#")
        m = SAMPLE.match(line)
        assert m, f"bad sample line: {line!r}"
        name, labels, value = m.groups()
        assert name == current, f"{name} outside its family block"
        assert VALUE.match(value), value
        pairs = re.findall(r'([a-zA-Z_][a-zA-Z0-9_]*)="((?:[^"\\\n]|\\[\\"n])*)"', labels or "")
        lbl = {k: unescape(v) for k, v in pairs}
        assert len(lbl) == len(pairs), "duplicate label"
        key = (name, tuple(sorted(lbl.items())))
        assert key not in seen, f"duplicate series {key}"
        seen.add(key)
        fams[name]["samples"].append((lbl, float(value)))
    for name, fam in fams.items():
        assert fam["type"] and fam["help"] and fam["samples"], name
        if fam["type"] == "counter":
            assert name.endswith("_total")
    return fams


def value(fams, metric, /, **labels):
    hits = [v for lbl, v in fams[metric]["samples"] if all(lbl.get(k) == x for k, x in labels.items())]
    assert len(hits) == 1, (metric, labels, hits)
    return hits[0]


# ------------------------------------------------------------------ helpers
def make(tmp_path, config=None, secrets=None):
    (tmp_path / "config.yaml").write_text(yaml.safe_dump(config or minimal()))
    if secrets is not None:
        (tmp_path / "secrets.yaml").write_text(yaml.safe_dump(secrets))
    return TestClient(create_app(Store(tmp_path), start_polling=False))


def config():
    d = minimal()
    d["sites"][0]["name"] = 'Home "main"\\ \nflat'   # every character that needs escaping
    d["nodes"][2]["monitor"] = {"type": "http", "url": "http://nas/"}
    d["nodes"].append({"id": "tv", "type": "tv", "name": "TV", "parent": "router",
                       "monitor": {"type": "ping"}, "address": "192.168.1.20"})
    return d


def fill(c):
    rt = c.app.state.runtime
    now = time.time()
    rt.status = {
        "net": {"state": "static", "reason": "static", "latency_ms": None, "params": {},
                "link": {"negotiated": {"mbit": 1000, "source": "upnp_wan", "at": now},
                         "traffic": {"rx_mbit": 12.5, "tx_mbit": 0.5, "source": "upnp", "at": now}}},
        "router": {"state": "online", "reason": "reachable", "latency_ms": 1.5, "params": {}},
        "nas": {"state": "down", "reason": "unreachable", "latency_ms": None, "params": {},
                "link": {"negotiated": {"mbit": 2500, "source": "snmp", "at": now},
                         "measured": {"down_mbit": 940.2, "up_mbit": 912.0, "source": "iperf3", "at": 1_700_000_000}}},
        "tv": {"state": "unknown", "reason": "poll_error", "latency_ms": None, "params": {}},
    }
    rt.polls, rt.poll_errors, rt.poll_duration, rt.last_poll = 7, 1, 0.42, now - 3
    return rt


# ------------------------------------------------------------------ tests
def test_off_by_default(tmp_path):
    with make(tmp_path) as c:
        assert c.get("/metrics").status_code == 404
        setup_admin(c)
        assert c.get("/api/admin/secrets").json()["metrics"] == {"enabled": False, "token_set": False}


def test_enabled_without_token_is_public(tmp_path):
    with make(tmp_path, config(), {"metrics": {"enabled": True}}) as c:
        fill(c)
        r = c.get("/metrics")
        assert r.status_code == 200
        assert r.headers["content-type"] == "text/plain; version=0.0.4; charset=utf-8"
        assert r.headers["cache-control"] == "no-store"
        parse(r.text)


def test_samples(tmp_path, monkeypatch):
    monkeypatch.setenv("LUNETKA_VERSION", "9.9.9")
    with make(tmp_path, config(), {"metrics": {"enabled": True}}) as c:
        fill(c)
        f = parse(c.get("/metrics").text)
    site = 'Home "main"\\ \nflat'
    assert value(f, "lunetka_build_info", version="9.9.9") == 1
    assert value(f, "lunetka_config_ready") == 1
    assert value(f, "lunetka_nodes") == 4
    assert value(f, "lunetka_polls_total") == 7 and f["lunetka_polls_total"]["type"] == "counter"
    assert value(f, "lunetka_poll_errors_total") == 1
    assert value(f, "lunetka_poll_duration_seconds") == 0.42
    assert 2.5 < value(f, "lunetka_last_poll_age_seconds") < 30
    router = {"node": "router", "name": "Router", "site": site, "type": "router", "monitor": "ping"}
    assert value(f, "lunetka_node_up", **router) == 1
    assert value(f, "lunetka_node_latency_seconds", **router) == 0.0015
    assert value(f, "lunetka_node_up", node="nas", monitor="http") == 0
    # unknown: no node_up sample (an alert on `== 0` must not fire), but the state set says so
    assert not [s for s in f["lunetka_node_up"]["samples"] if s[0]["node"] == "tv"]
    assert value(f, "lunetka_node_state", node="tv", state="unknown") == 1
    assert value(f, "lunetka_node_state", node="tv", state="online") == 0
    assert value(f, "lunetka_node_state", node="nas", state="down") == 1
    # a device without a check has no node_* series, but keeps its link values
    assert all(s[0]["node"] != "net" for s in f["lunetka_node_state"]["samples"])
    assert value(f, "lunetka_link_speed_bits_per_second", node="net", monitor="none", source="upnp_wan") == 1e9
    assert value(f, "lunetka_link_traffic_bits_per_second", node="net", direction="rx") == 12.5e6
    assert value(f, "lunetka_link_traffic_bits_per_second", node="net", direction="tx") == 0.5e6
    assert value(f, "lunetka_link_speed_bits_per_second", node="nas", source="snmp") == 2.5e9
    assert math.isclose(value(f, "lunetka_link_measured_bits_per_second", node="nas", direction="down"), 940.2e6)
    assert value(f, "lunetka_link_measured_timestamp_seconds", node="nas", source="iperf3") == 1_700_000_000
    # children inherit the site of their parent
    assert {s[0]["site"] for s in f["lunetka_node_state"]["samples"]} == {site}


def test_bearer_token(tmp_path):
    with make(tmp_path, config(), {"metrics": {"enabled": True, "token": "s3cret-token"}}) as c:
        fill(c)
        r = c.get("/metrics")
        assert r.status_code == 401 and r.headers["www-authenticate"].startswith("Bearer")
        assert c.get("/metrics", headers={"Authorization": "Bearer nope"}).status_code == 401
        assert c.get("/metrics", headers={"Authorization": "Basic s3cret-token"}).status_code == 401
        assert c.get("/metrics", headers={"Authorization": "Bearer s3cret-token"}).status_code == 200
        assert c.get("/metrics", headers={"Authorization": "bearer s3cret-token"}).status_code == 200
        # an admin session does not replace the token (Prometheus has no cookie anyway)
        setup_admin(c)
        assert c.get("/metrics").status_code == 401


def test_settings_round_trip_never_returns_token(tmp_path):
    with make(tmp_path) as c:
        setup_admin(c)
        r = c.put("/api/admin/secrets", headers=H, json={"metrics": {"enabled": True, "token": "abc123"}})
        assert r.json()["metrics"] == {"enabled": True, "token_set": True}
        assert "abc123" not in r.text and "abc123" not in c.get("/api/admin/secrets").text
        assert yaml.safe_load((tmp_path / "secrets.yaml").read_text())["metrics"] == {"enabled": True, "token": "abc123"}
        assert c.get("/metrics").status_code == 401
        # other fields keep the token; "" clears it
        c.put("/api/admin/secrets", headers=H, json={"home_assistant": {"url": "http://ha"}})
        assert c.get("/metrics", headers={"Authorization": "Bearer abc123"}).status_code == 200
        r = c.put("/api/admin/secrets", headers=H, json={"metrics": {"token": ""}})
        assert r.json()["metrics"] == {"enabled": True, "token_set": False}
        assert c.get("/metrics").status_code == 200
        c.put("/api/admin/secrets", headers=H, json={"metrics": {"enabled": False}})
        assert c.get("/metrics").status_code == 404


def test_subpath_needs_nothing(tmp_path):
    """Behind a proxy that strips /lunetka, Prometheus scrapes /lunetka/metrics and LuNetka sees /metrics;
    the route is not shadowed by the frontend mount."""
    with make(tmp_path, config(), {"metrics": {"enabled": True}}) as c:
        fill(c)
        r = c.get("/metrics")
        assert r.status_code == 200 and r.text.startswith("# HELP lunetka_build_info")


def test_setup_state_and_no_poll_yet(tmp_path):
    with TestClient(create_app(Store(tmp_path), start_polling=False)) as c:
        (tmp_path / "secrets.yaml").write_text(yaml.safe_dump({"metrics": {"enabled": True}}))
        f = parse(c.get("/metrics").text)
        assert value(f, "lunetka_config_ready") == 0
        assert value(f, "lunetka_nodes") == 0
        assert value(f, "lunetka_polls_total") == 0
        assert "lunetka_last_poll_age_seconds" not in f and "lunetka_node_up" not in f


def test_escape_and_numbers():
    assert metrics.escape('a"b\\c\nd') == 'a\\"b\\\\c\\nd'
    assert metrics.number(True) == "1" and metrics.number(3) == "3"
    assert metrics.number(float("nan")) == "NaN" and metrics.number(float("-inf")) == "-Inf"
    assert metrics.number(0.1) == "0.1"
    assert metrics.token_ok(None, None) and not metrics.token_ok("x", None)


def test_poll_loop_counts_cycles_and_errors(tmp_path, monkeypatch):
    import asyncio
    import contextlib

    from backend.main import Runtime

    d = minimal()
    for n in d["nodes"]:
        n.pop("monitor", None)   # static devices only: no network checks
    (tmp_path / "config.yaml").write_text(yaml.safe_dump(d))
    rt = Runtime(Store(tmp_path), linkspeed_enabled=False)
    rt.reload()

    async def go(fail):
        if fail:
            async def boom(ctx):
                raise RuntimeError("x")
            monkeypatch.setattr(rt, "poll_once", boom)
        task = asyncio.create_task(rt.run())
        for _ in range(200):
            await asyncio.sleep(0.01)
            if rt.polls or rt.poll_errors:
                break
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task

    asyncio.run(go(False))
    assert rt.polls == 1 and rt.poll_errors == 0 and rt.poll_duration is not None and rt.last_poll
    asyncio.run(go(True))
    assert rt.polls == 1 and rt.poll_errors == 1
    rt.history.close()
