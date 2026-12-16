"""Prometheus metrics: `GET /metrics` in the text exposition format (version 0.0.4).

Off until the admin enables it (Settings → General → Prometheus). An optional
bearer token, stored in secrets.yaml and never sent back to the browser,
protects the endpoint; without a token it is as public as the map itself.

Written by hand (no prometheus_client dependency). Everything comes from
memory: the latest poll cycle's statuses, the link-speed view and the poll
counters on `Runtime`; a scrape never runs a check or touches SQLite.

Series (per-node labels: node = device id, name, site = location name, type =
device type, monitor = check type or "none"):

    luneta_build_info{version}                      1
    luneta_start_time_seconds                       process start (Unix time)
    luneta_config_ready                             1 when a valid config is loaded
    luneta_nodes                                    devices in the config
    luneta_polls_total                              finished poll cycles (counter)
    luneta_poll_errors_total                        cycles that raised (counter)
    luneta_poll_duration_seconds                    the last cycle's duration
    luneta_last_poll_timestamp_seconds              when the last cycle finished
    luneta_last_poll_age_seconds                    seconds since then
    luneta_node_up{…}                               1 online, 0 down; absent while unknown
    luneta_node_state{…, state}                     online | down | unknown (one is 1)
    luneta_node_latency_seconds{…}                  check latency, when the check has one
    luneta_link_speed_bits_per_second{…, source}    negotiated link rate (snmp, upnp_wan, …)
    luneta_link_traffic_bits_per_second{…, direction, source}   current use; rx = to the device
    luneta_link_measured_bits_per_second{…, direction, source}  last speed test (down | up)
    luneta_link_measured_timestamp_seconds{…, source}           when it was measured

Devices without a check (state "static") get no node_* series, but their link
series are kept (an unmonitored switch can still report SNMP port speeds).
All devices are checked together in one cycle, so their "last check" is the
cycle's: luneta_last_poll_* instead of a per-device copy of the same number.
"""
from __future__ import annotations

import hmac
import math
import os
import time
from typing import Any

CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"
STATES = ("online", "down", "unknown")
NODE_LABELS = ("node", "name", "site", "type", "monitor")


def escape(value: Any) -> str:
    """Label value escaping: backslash, double quote and newline."""
    return str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def number(v: float) -> str:
    if isinstance(v, bool):
        return "1" if v else "0"
    if isinstance(v, int):
        return str(v)
    if math.isnan(v):
        return "NaN"
    if math.isinf(v):
        return "+Inf" if v > 0 else "-Inf"
    return repr(float(v))


class Exposition:
    """Collects samples grouped by metric family; HELP/TYPE once per family."""

    def __init__(self) -> None:
        self.families: dict[str, tuple[str, str, list[str]]] = {}

    def add(self, name: str, kind: str, help_: str, value: float | None,
            labels: dict[str, Any] | None = None) -> None:
        fam = self.families.setdefault(name, (kind, help_, []))
        if value is None:
            return
        lbl = ""
        if labels:
            lbl = "{" + ",".join(f'{k}="{escape(v)}"' for k, v in labels.items()) + "}"
        fam[2].append(f"{name}{lbl} {number(value)}")

    def render(self) -> str:
        out: list[str] = []
        for name, (kind, help_, samples) in self.families.items():
            if not samples:
                continue
            out.append(f"# HELP {name} {help_}")
            out.append(f"# TYPE {name} {kind}")
            out.extend(samples)
        return "\n".join(out) + "\n"


def token_ok(expected: str | None, authorization: str | None) -> bool:
    """No token configured → open. Otherwise `Authorization: Bearer <token>`."""
    if not expected:
        return True
    if not authorization:
        return False
    scheme, _, given = authorization.partition(" ")
    if scheme.lower() != "bearer":
        return False
    return hmac.compare_digest(given.strip().encode(), expected.encode())


def _mbit(v: Any) -> float | None:
    return float(v) * 1e6 if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def render(runtime: Any, now: float | None = None) -> str:
    now = time.time() if now is None else now
    ex = Exposition()
    cfg = runtime.loaded.config
    ex.add("luneta_build_info", "gauge", "LuNeta version (always 1).", 1,
           {"version": os.environ.get("LUNETA_VERSION", "dev")})
    ex.add("luneta_start_time_seconds", "gauge", "When the LuNeta process started (Unix time).", runtime.started)
    ex.add("luneta_config_ready", "gauge", "1 when a valid configuration is loaded.",
           1 if runtime.loaded.state == "ready" else 0)
    ex.add("luneta_nodes", "gauge", "Devices in the configuration.", len(cfg.nodes) if cfg else 0)
    ex.add("luneta_polls_total", "counter", "Finished poll cycles since start.", runtime.polls)
    ex.add("luneta_poll_errors_total", "counter", "Poll cycles that failed with an error since start.",
           runtime.poll_errors)
    ex.add("luneta_poll_duration_seconds", "gauge", "Duration of the last finished poll cycle.",
           runtime.poll_duration)
    ex.add("luneta_last_poll_timestamp_seconds", "gauge", "When the last poll cycle finished (Unix time).",
           runtime.last_poll)
    ex.add("luneta_last_poll_age_seconds", "gauge", "Seconds since the last poll cycle finished.",
           round(now - runtime.last_poll, 3) if runtime.last_poll else None)
    if cfg is None:
        return ex.render()

    # declare the per-node families in a fixed order (empty ones are not rendered)
    ex.add("luneta_node_up", "gauge", "1 when the device is online, 0 when down (absent while unknown).", None)
    ex.add("luneta_node_state", "gauge", "Current state of the device's check (one of the states is 1).", None)
    ex.add("luneta_node_latency_seconds", "gauge", "Latency of the device's last check.", None)
    sites = {s.id: s.name for s in cfg.sites}
    status = runtime.status
    for n in cfg.nodes:
        st = status.get(n.id)
        if st is None:
            continue
        base = {"node": n.id, "name": n.name, "site": sites.get(cfg.site_of(n.id) or "", ""), "type": n.type,
                "monitor": n.monitor.type if n.monitor else "none"}
        state = st.get("state")
        if state in STATES:
            if state != "unknown":
                ex.add("luneta_node_up", "gauge", "", 1 if state == "online" else 0, base)
            for s in STATES:
                ex.add("luneta_node_state", "gauge", "", 1 if s == state else 0, {**base, "state": s})
            lat = st.get("latency_ms")
            if isinstance(lat, (int, float)) and not isinstance(lat, bool):
                ex.add("luneta_node_latency_seconds", "gauge", "", lat / 1000, base)
        link = st.get("link") or {}
        neg = link.get("negotiated") or {}
        ex.add("luneta_link_speed_bits_per_second", "gauge",
               "Negotiated rate of the device's uplink (best source).",
               _mbit(neg.get("mbit")), {**base, "source": neg.get("source") or ""})
        tr = link.get("traffic") or {}
        for direction in ("rx", "tx"):
            ex.add("luneta_link_traffic_bits_per_second", "gauge",
                   "Current traffic on the device's uplink; rx = towards the device, tx = from it.",
                   _mbit(tr.get(f"{direction}_mbit")),
                   {**base, "direction": direction, "source": tr.get("source") or ""})
        me = link.get("measured") or {}
        for direction in ("down", "up"):
            ex.add("luneta_link_measured_bits_per_second", "gauge",
                   "Throughput from the device's last speed test (browser or iperf3).",
                   _mbit(me.get(f"{direction}_mbit")),
                   {**base, "direction": direction, "source": me.get("source") or ""})
        at = me.get("at")
        ex.add("luneta_link_measured_timestamp_seconds", "gauge", "When the last speed test ran (Unix time).",
               at if me and isinstance(at, (int, float)) else None, {**base, "source": me.get("source") or ""})
    return ex.render()
