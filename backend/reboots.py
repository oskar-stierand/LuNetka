"""Reboot detection for devices with a `unifi` check.

The UniFi discovery reply carries the device's uptime (seconds since it booted).
Between two replies the uptime must grow by the time that passed; when it is
clearly lower than that, the device booted again in between: it rebooted.

    expected = previous uptime + seconds elapsed (this host's monotonic clock)
    rebooted  if  uptime + slack < expected,   slack = SLACK_S + DRIFT × elapsed

The slack absorbs clock jitter: the reply may be up to the check's timeout late,
the device rounds to whole seconds and its clock drifts a little. A reboot
always loses far more than that (the whole previous uptime), so it never hides
one, and a monotonic clock means a wall-clock jump (NTP, DST) cannot fake one.

Not a reboot, on purpose — **a recovery**: when the device was down (no reply)
for `alerts.failures` checks in a row or more before it answered with a low
uptime, the alert Tracker (backend/alerts.py) already counted it as down and
sends "back online" for it. Reporting a reboot as well would announce the same
outage twice, so the watch only remembers the new uptime. A shorter gap (fewer
failed checks than that, e.g. a quick reboot between two checks, or one lost
packet) was never announced as down, so there the reboot is the only event.

`RebootWatch` is pure and synchronous like the Tracker (easy to test). It lives
in memory: after LuNetka starts, the first reply of each device is its baseline,
and a reboot while LuNetka itself was not running is not reported (the drawer
still shows the boot time from the current uptime).
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass

from .schema import Config, Node

SLACK_S = 30.0     # seconds of jitter tolerated whatever the interval
DRIFT = 0.01       # plus 1 % of the time between the two replies


def _signature(n: Node) -> str:
    """Which device is asked; when it changes, the previous uptime belongs to another one."""
    return json.dumps([n.monitor.model_dump(mode="json") if n.monitor else None, n.address], sort_keys=True)


@dataclass
class _Seen:
    sig: str
    uptime: float        # seconds, from the last reply
    clock: float         # monotonic time of that reply
    misses: int = 0      # "down" results since that reply


class RebootWatch:
    def __init__(self):
        self.seen: dict[str, _Seen] = {}

    def update(self, cfg: Config, status: dict[str, dict], now: float | None = None,
               clock: float | None = None) -> list[dict]:
        """Look at one poll cycle. For every device that rebooted, sets
        `status[id]["reboot"] = {"at", "previous_uptime"}` (boot time, Unix seconds;
        how long it had been running before, seconds) and returns
        [{"node", "at", "previous_uptime"}]."""
        now = time.time() if now is None else now
        clock = time.monotonic() if clock is None else clock
        failures = cfg.alerts.failures
        found: list[dict] = []
        alive: set[str] = set()
        for n in cfg.nodes:
            if n.monitor is None or n.monitor.type != "unifi" or n.id not in status:
                continue
            alive.add(n.id)
            st = status[n.id]
            sig = _signature(n)
            prev = self.seen.get(n.id)
            if prev is not None and prev.sig != sig:
                prev = None
                del self.seen[n.id]
            state = st.get("state")
            if state == "down":
                if prev is not None:
                    prev.misses += 1
                continue
            uptime = (st.get("params") or {}).get("uptime")
            if state != "online" or not isinstance(uptime, (int, float)) or isinstance(uptime, bool):
                if state == "online" and prev is not None:
                    prev.misses = 0  # it answered: the failures before it were not one outage
                continue  # unknown, or a reply without an uptime: no information
            if prev is not None:
                elapsed = max(0.0, clock - prev.clock)
                expected = prev.uptime + elapsed
                if uptime + SLACK_S + DRIFT * elapsed < expected and prev.misses < failures:
                    # (prev.misses >= failures: a recovery, already reported as "back")
                    event = {"at": round(now - uptime), "previous_uptime": round(expected - uptime)}
                    st["reboot"] = event
                    found.append({"node": n.id, **event})
            self.seen[n.id] = _Seen(sig, float(uptime), clock)
        for gone in set(self.seen) - alive:
            del self.seen[gone]
        return found
