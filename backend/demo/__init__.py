"""Demo mode: a fictional network with simulated live data.

    backend/demo/config.yaml   the fictional network (also the README's example config)

Nothing here touches the real network or the disk. `DemoRuntime` stands in for
`main.Runtime` with the same read-only surface (`loaded`, `status`,
`last_poll`, `history.query`, `history.summary`, `review()`, `tailscale`,
`public_config()`), so the API, the network review and the AI assistant's tools
work on it unchanged. It has no poll loop: the status of a moment is a pure
function of the device id and the time (`Model`), computed when asked and
cached for one refresh interval. The history is the same function sampled once
a minute back in time (`DemoHistory`), so the drawer's sparklines, the
availability figures and the live map always agree, and tests can pin the clock.

What the simulation shows (see `PROFILES`):
- most devices online with jittered latency (cabin devices slower, over LTE);
- desktops, the TV and laptops that are on only at some hours;
- the garden camera dropping off Wi-Fi now and then (alerts excluded for it),
  the porch camera with a short drop about once a day ("flapping" in the review);
- the cabin thermostat "unknown" (Home Assistant is not connected);
- a Tailscale peer on a DERP relay, the others direct, the NAS as the host itself;
- UniFi model, firmware and uptime; the access point reboots every 6 days;
- the cabin's LTE router reconnecting at about 03:02 on five nights a week (the
  provider's forced reconnect), taking the cabin behind it down for 3 minutes
  ("outage at the same time of day" in the review and the weekly summary);
- link speeds (SNMP, UPnP, the host's NIC, a browser test, ping estimates) and
  traffic that follows the time of day; the TV's cable negotiated 100 Mbit
  although its label says 1 Gbit (a "slow link" in the review).

Determinism: random-looking values come from a hash of (device, purpose, time
slot), never from `random`, so the same clock gives the same answer.
"""
from __future__ import annotations

import hashlib
import math
import time
from datetime import timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Callable

import yaml

from .. import macs, netlog, outages, pangolin, pollers, review, tailnet, weekly
from ..history import RANGES, uptime
from ..layout import public_config
from ..schema import Config, parse_config
from ..store import LoadResult

CONFIG_PATH = Path(__file__).with_name("config.yaml")
SAMPLE_S = 60               # the history is sampled once a minute
LOCAL_OFFSET_S = 3600       # the demo's "local time" (UTC+1) for daily schedules
HISTORY_DAYS = 30
LOG_DAYS = 3                # the demo's change log reaches this far back
RUN_SCAN_MAX_S = 2 * 86400  # how far ahead an outage's end is looked for
DEMO_TZ = timezone(timedelta(seconds=LOCAL_OFFSET_S))

# the weekly summary's text in the demo: pre-written (no API call), matching what the
# simulation does every week; other languages get the English one
SUMMARY_TEXTS = {
    "en": """A fairly calm week at home; the weak spots were the garden camera and the cabin, much like the week before.

- **Garden camera** dropped off many times a day, each time for a minute or two. It moved from the switch to Wi-Fi this week, so a weak signal at the edge of the garden is the likely cause. A cable, or an access point closer to it, would fix it.
- **Cabin LTE router** went down at about 3:00 on most nights for a few minutes, and the whole cabin with it. That looks like the provider's scheduled reconnect: harmless, but some routers let you choose when it happens.
- **Porch camera**, new this week, had a few short drops. Keep an eye on it; if they go on, check its power supply and signal.
- The **NAS** opened ports 8443 and 32400 and closed 21. If you did not install anything new (32400 is usually Plex), check what is listening there.

The old printer was removed from the map.""",
    "cs": """Doma docela klidný týden; slabá místa byla zahradní kamera a chalupa, podobně jako týden předtím.

- **Zahradní kamera** vypadávala mnohokrát denně, pokaždé na minutu nebo dvě. Tento týden se přesunula ze switche na Wi-Fi, takže pravděpodobnou příčinou je slabý signál na konci zahrady. Pomohl by kabel nebo přístupový bod blíž ke kameře.
- **LTE router na chalupě** většinu nocí kolem 3:00 na pár minut vypadl a s ním celá chalupa. Vypadá to na plánované přepojení u operátora: neškodné, ale některé routery dovolí zvolit, kdy k němu dojde.
- **Kamera na verandě**, nová od tohoto týdne, měla pár krátkých výpadků. Stojí za to ji sledovat; když budou pokračovat, zkontrolujte napájení a signál.
- **NAS** otevřel porty 8443 a 32400 a zavřel 21. Pokud se nic nového neinstalovalo (32400 bývá Plex), ověřte, co na nich poslouchá.

Starou tiskárnu z mapy odebrali.""",
}


def load_config() -> Config:
    return parse_config(yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8")))


def _u(*parts) -> float:
    """A uniform number in [0, 1) from the parts: deterministic 'randomness'."""
    h = hashlib.blake2b(repr(parts).encode(), digest_size=8).digest()
    return int.from_bytes(h, "big") / 2**64


def _local_hours(t: float) -> tuple[int, float, int]:
    """(day number, hour of day as a float, weekday 0 = Monday) in the demo's local time."""
    lt = t + LOCAL_OFFSET_S
    day = int(lt // 86400)
    return day, (lt % 86400) / 3600, (day + 3) % 7   # 1970-01-01 was a Thursday


# ---------------------------------------------------------------- profiles
# lat: (base ms, jitter ms); hours: (from, to) local time when it is on (to may be 24);
# weekdays: only Monday–Friday; flaky / blips: see Model.state; unifi: see UNIFI;
# nightly: (local minute of day, minutes, weekdays) down, with every device behind it.
PROFILES: dict[str, dict] = {
    "router": {"lat": (0.5, 0.6)},
    "switch": {"lat": (0.9, 0.8)},
    "nas": {"lat": (0.1, 0.1)},
    "game-server": {"lat": (0.3, 0.2)},
    "ap": {"lat": (1.4, 1.5)},
    "study-pc": {"lat": (4.0, 6.0), "hours": (7, 24)},
    "office-pc": {"lat": (0.7, 0.5), "hours": (7, 19), "weekdays": True},
    "homeassistant": {"lat": (18.0, 12.0)},
    "gaming-pc": {"lat": (0.6, 0.4), "hours": (14, 24)},
    "tv": {"lat": (1.1, 0.9), "hours": (17, 24)},
    "laptop": {"lat": (5.0, 9.0), "hours": (6, 24)},
    "phone-alex": {"lat": (9.0, 25.0)},
    "garden-cam": {"lat": (14.0, 40.0), "flaky": True},
    "lte-router": {"lat": (38.0, 20.0), "nightly": (3 * 60 + 2, 3, (0, 1, 3, 4, 5))},
    "subnet-router": {"lat": (40.0, 18.0)},
    "cabin-ap": {"lat": (41.0, 22.0)},
    "porch-cam": {"lat": (47.0, 30.0), "blips": True},
    "thermostat": {"unknown": True},
    "travel-laptop": {"lat": (60.0, 30.0), "hours": (8, 24)},
    "phone-sam": {"lat": (90.0, 40.0)},
    "vps": {"lat": (22.0, 5.0)},
}

# UniFi devices: what their discovery reply says, and the reboot schedule
# (a boot every `period` seconds at `phase`; down for the two minutes before it)
UNIFI: dict[str, dict] = {
    "router": {"model": "UniFi Dream Router", "short_model": "UDR", "hostname": "router",
               "firmware": "UDR.al324.v4.1.13.15384.241009.1745", "period": 41 * 86400, "phase": 5 * 3600},
    "switch": {"model": "USW-Lite-8-PoE", "short_model": "USL8LP", "hostname": "switch",
               "firmware": "USL8LP.realtek.v7.1.26.15869.241105.1524", "period": 29 * 86400, "phase": 17 * 3600},
    "ap": {"model": "U6-Lite", "short_model": "UAL6", "hostname": "ap-upstairs",
           "firmware": "UAL6.mt7621.v6.6.77.15402.240917.1729", "period": 6 * 86400, "phase": 3 * 3600 + 1234},
}
REBOOT_DOWN_S = 120

# made-up config and port changes for the demo's change log: (days ago, (hour, minute) local, entry)
_E = netlog.entry
DEMO_EDITS = [
    (2, (9, 41), _E("node_removed", "old-printer", "home", "settings", name="Old printer", type="other")),
    (2, (9, 44), _E("node_added", "porch-cam", "cabin", "settings", name="Porch camera", type="other",
                    parent="cabin-ap", parent_name="Cabin AP")),
    (1, (20, 15), _E("node_moved", "garden-cam", "home", "assistant", name="Garden camera",
                     from_parent="switch", to_parent="ap", from_name="Switch", to_name="Access point")),
    (1, (20, 15), _E("link_changed", "garden-cam", "home", "assistant", name="Garden camera",
                     **{"from": "cable", "to": "wifi"})),
    (1, (21, 3), _E("ports_opened", "nas", "home", name="NAS", ports=[8443, 32400])),
    (1, (21, 3), _E("ports_closed", "nas", "home", name="NAS", ports=[21])),
    (1, (22, 40), _E("client_new", None, "home", name="Galaxy-Tab-S9", ip="192.168.1.143", mac="6a:3f:0c:21:9e:44",
                     private=True, parent="ap", parent_name="Access point", sources=["unifi"])),
    (0, (8, 5), _E("node_renamed", "tv", "home", "rename", name="Living room TV",
                   **{"from": "TV", "to": "Living room TV"})),
    (0, (8, 30), _E("socket_changed", "gaming-pc", "home", "settings", name="Gaming PC", parent_name="Switch",
                    **{"from": None, "to": 4})),
]

# the fake `tailscale status --json`: node id → peer data (NAS = this host)
TAILNET = {
    "nas": {"HostName": "nas", "OS": "linux", "self": True},
    "subnet-router": {"HostName": "cabin-gw", "OS": "linux", "CurAddr": "203.0.113.20:41641"},
    "travel-laptop": {"HostName": "travel-laptop", "OS": "macOS", "CurAddr": "198.51.100.4:41641"},
    "phone-sam": {"HostName": "phone-sam", "OS": "iOS", "CurAddr": ""},   # relayed
    "vps": {"HostName": "vps", "OS": "linux", "CurAddr": "198.51.100.9:41641"},
}
RELAY = "ams"


# the fake answer of Pangolin's /org/{org}/resources
def _published(name: str, host: str, port: int, site: str, health: str | None = "healthy") -> dict:
    return {"name": name, "fullDomain": f"{name.lower()}.example.com", "ssl": True, "enabled": True,
            "targets": [{"ip": host, "port": port, "enabled": True, "healthStatus": health, "siteNiceId": site}]}


PANGOLIN_RESOURCES = [
    _published("Photos", "192.168.1.10", 2283, "home-nas"),
    _published("Jellyfin", "jellyfin", 8096, "home-nas"),            # a container next to the connector
    _published("Cabin", "localhost", 8123, "cabin-gw", None),
    _published("Wiki", "192.168.1.77", 3000, "home-nas", "unhealthy"),  # nothing on the map has this address
]


class Model:
    """State and latency of every demo device at any moment, as pure functions."""

    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.nodes = cfg.node_map()
        self.monitored = [n.id for n in cfg.nodes if n.monitor is not None]
        # devices with a nightly drop on the path of each device (itself included)
        self.nightly: dict[str, list[tuple]] = {}
        for n in cfg.nodes:
            chain, cur, seen = [], n, set()
            while cur is not None and cur.id not in seen:
                seen.add(cur.id)
                if "nightly" in PROFILES.get(cur.id, {}):
                    chain.append(PROFILES[cur.id]["nightly"])
                cur = self.nodes.get(cur.parent) if cur.parent else None
            self.nightly[n.id] = chain

    def state(self, nid: str, t: float) -> str:
        """online | down | unknown for the sample minute that holds `t`."""
        p = PROFILES.get(nid, {})
        if p.get("unknown"):
            return "unknown"
        m = int(t // SAMPLE_S)
        for at, length, days in self.nightly.get(nid, ()):
            _, hour, weekday = _local_hours(t)
            if weekday in days and at <= hour * 60 < at + length:
                return "down"
        if nid in UNIFI:
            u = UNIFI[nid]
            if (t - u["phase"]) % u["period"] >= u["period"] - REBOOT_DOWN_S:
                return "down"
        if "hours" in p:
            day, hour, weekday = _local_hours(t)
            start, end = p["hours"]
            start += _u(nid, "start", day) - 0.5   # ± half an hour from day to day
            end = min(24.0, end + _u(nid, "end", day) - 0.5) if end < 24 else 24.0
            if not (start <= hour < end) or (p.get("weekdays") and weekday >= 5):
                return "down"
        if p.get("flaky"):  # a drop of 1–3 minutes in about one 10-minute block of eight
            block = m // 10
            if _u(nid, "block", block) < 0.12:
                first = int(_u(nid, "first", block) * 10)
                if first <= m % 10 < first + 1 + int(_u(nid, "len", block) * 3):
                    return "down"
        if p.get("blips") and _u(nid, "hour", m // 60) < 0.05 and m % 60 == int(_u(nid, "minute", m // 60) * 60):
            return "down"   # one lost minute in about one hour of twenty
        return "online"

    def latency(self, nid: str, slot: int) -> float | None:
        base, jitter = PROFILES.get(nid, {}).get("lat", (1.0, 1.0))
        v = base + jitter * _u(nid, "lat", slot) ** 2
        if _u(nid, "spike", slot) < 0.04:
            v *= 4
        return round(v, 1)

    def uptime(self, nid: str, t: float) -> int:
        u = UNIFI[nid]
        return int((t - u["phase"]) % u["period"])

    def last_reboot(self, nid: str, now: float) -> dict | None:
        """{"at": boot time, "previous_uptime": s} of the latest boot within the history."""
        if nid not in UNIFI:
            return None
        u = UNIFI[nid]
        at = now - self.uptime(nid, now)
        if now - at > 90 * 86400:
            return None
        return {"at": int(at), "previous_uptime": int(u["period"] - REBOOT_DOWN_S)}


def _daily(t: float) -> float:
    """0.25 at night … 1.0 in the evening: how busy the network is."""
    _, hour, _ = _local_hours(t)
    return 0.25 + 0.75 * max(0.0, math.sin(math.pi * (hour - 6) / 18)) if 6 <= hour else 0.25


# ---------------------------------------------------------------- tailscale
class DemoTailscale(pollers.TailscaleCache):
    """A TailscaleCache fed with a made-up `tailscale status --json`, so the real
    lookup / overlay code decides direct, relay and offline. `refresh` never
    asks a real tailscaled."""

    def __init__(self, model: Model):
        super().__init__()
        self.model = model
        self.set_time(time.time())

    async def refresh(self) -> None:  # noqa: D401 — deliberately does nothing
        return None

    def set_time(self, t: float) -> None:
        def entry(nid: str, p: dict) -> dict:
            n = self.model.nodes[nid]
            ip = n.tailscale or n.address
            online = p.get("self") or self.model.state(nid, t) == "online"
            d = {"HostName": p["HostName"], "DNSName": f"{p['HostName']}.example.ts.net.",
                 "TailscaleIPs": [ip], "OS": p["OS"], "Online": bool(online), "Relay": RELAY}
            if p.get("CurAddr"):
                d["CurAddr"] = p["CurAddr"]
            return d

        self_id = next(k for k, v in TAILNET.items() if v.get("self"))
        self.load_status({"Self": entry(self_id, TAILNET[self_id]),
                          "Peer": {nid: entry(nid, p) for nid, p in TAILNET.items() if not p.get("self")}})


class DemoPangolin(pangolin.PangolinCache):
    """The Pangolin lists as its API would return them, made up; never asks a server."""

    def __init__(self, model: Model):
        super().__init__()
        self.model = model
        self.set_time(time.time())

    async def refresh(self, *args, **kw) -> None:
        return None

    def set_time(self, t: float) -> None:
        self.sites = pangolin.parse_sites([
            {"niceId": n.pangolin, "name": n.site or n.name, "type": "newt", "online": self.model.state(n.id, t) == "online"}
            for n in self.model.cfg.nodes if n.pangolin])
        self.resources = pangolin.parse_resources(PANGOLIN_RESOURCES, self.sites)
        self.error = None


# ---------------------------------------------------------------- link speeds
def _snmp(port: int, mbit: float, t: float) -> dict:
    return {"mbit": mbit, "source": "snmp", "at": t, "params": {"switch": "Switch", "port": f"Port {port}"}}


SWITCH_PORTS = {"printer": (2, 100), "office-pc": (3, 1000), "homeassistant": (4, 1000),
                "gaming-pc": (5, 1000), "tv": (7, 100)}
# typical traffic (rx, tx Mbit/s) at the busiest hour
UPNP_ROUTERS = ("router", "lte-router")  # their own WAN counters, the rest are switch ports
TRAFFIC = {"router": (180, 40), "lte-router": (5.5, 1.1), "switch": (95, 22), "office-pc": (12, 4), "homeassistant": (1.5, 0.8),
           "gaming-pc": (60, 6), "tv": (24, 0.6), "printer": (0.05, 0.02)}
ESTIMATES = {"study-pc": 180, "garden-cam": 6, "porch-cam": 12, "lte-router": 74}


def link_view(model: Model, nid: str, t: float, refresh: int, online: bool) -> dict | None:
    """What linkspeed.LinkSpeed.view() would say for the node's uplink."""
    day0 = (t + LOCAL_OFFSET_S) // 86400 * 86400 - LOCAL_OFFSET_S
    out: dict = {}
    if nid == "router":
        out["negotiated"] = {"mbit": 1000.0, "source": "upnp_wan", "at": t,
                             "params": {"down_mbit": 1000.0, "up_mbit": 500.0, "access": "Ethernet",
                                        "router": "192.168.1.1"}}
    elif nid == "switch":
        out["negotiated"] = _snmp(1, 1000.0, t)
    elif nid == "nas":
        out["negotiated"] = {"mbit": 1000.0, "source": "host_ethernet", "at": t, "params": {"iface": "eth0"}}
    elif nid in SWITCH_PORTS:
        port, mbit = SWITCH_PORTS[nid]
        # a switched-off PC takes its port down; the printer and the TV (standby) keep theirs
        if not online and nid not in ("printer", "tv"):
            return {"notes": [{"source": "snmp", "reason": "snmp_port_down",
                               "params": {"switch": "Switch", "port": f"Port {port}"}}]}
        out["negotiated"] = _snmp(port, float(mbit), t)
    if nid == "laptop":
        out["measured"] = {"down_mbit": 412.0, "up_mbit": 188.0, "source": "browser", "at": day0 + 9.5 * 3600
                           if t >= day0 + 9.5 * 3600 else day0 - 14.5 * 3600}
    if nid in ESTIMATES:
        out["estimate"] = {"mbit": float(ESTIMATES[nid]), "source": "ping_slope", "at": day0 + 3 * 3600}
    if nid in TRAFFIC and online:
        rx, tx = TRAFFIC[nid]
        cycle = int(t // refresh)
        f = _daily(t)
        src = "upnp" if nid in UPNP_ROUTERS else "snmp"
        params = {"seconds": refresh} if src == "upnp" else {**out["negotiated"]["params"], "seconds": refresh}
        out["traffic"] = {"rx_mbit": round(rx * f * (0.4 + _u(nid, "rx", cycle)), 2),
                          "tx_mbit": round(tx * f * (0.4 + _u(nid, "tx", cycle)), 2),
                          "source": src, "at": t, "params": params}
    return out or None


# ---------------------------------------------------------------- history
class DemoHistory:
    """`history.History`'s read side, computed from the model (no SQLite, no files)."""

    def __init__(self, model: Model, clock: Callable[[], float] = time.time):
        self.model = model
        self.clock = clock
        self._hour = lru_cache(maxsize=60_000)(self._hour_uncached)
        self._runs = lru_cache(maxsize=10_000)(self._runs_uncached)

    def _samples(self, nid: str, start: int, end: int):
        """(state, latency) once a minute in [start, end)."""
        first = -(-start // SAMPLE_S) * SAMPLE_S
        for ts in range(first, end, SAMPLE_S):
            st = self.model.state(nid, ts)
            yield st, (self.model.latency(nid, ts // SAMPLE_S) if st == "online" else None)

    def _aggregate(self, nid: str, start: int, end: int) -> tuple:
        """(up, down, unknown, lat_sum, lat_n, lat_max, flaps, first, last) where first/last
        are the first and last online-or-down states (for flaps across the edges)."""
        up = down = unknown = lat_n = flaps = 0
        lat_sum, lat_max = 0.0, None
        first = last = None
        for st, lat in self._samples(nid, start, end):
            if st == "unknown":
                unknown += 1
                continue
            if st == "online":
                up += 1
            else:
                down += 1
                if last == "online":
                    flaps += 1
            first = first or st
            last = st
            if lat is not None:
                lat_sum += lat
                lat_n += 1
                lat_max = lat if lat_max is None else max(lat_max, lat)
        return up, down, unknown, lat_sum, lat_n, lat_max, flaps, first, last

    def _hour_uncached(self, nid: str, hour: int) -> tuple:
        return self._aggregate(nid, hour, hour + 3600)

    def _hours(self, nid: str, start: int, end: int, now: int) -> tuple:
        """Aggregate of whole hours from start to end (an hour still running counts up to now)."""
        acc = [0, 0, 0, 0.0, 0, None, 0, None, None]
        for hour in range(start - start % 3600, end, 3600):
            part = self._hour(nid, hour) if hour + 3600 <= now else self._aggregate(nid, hour, min(now + 1, hour + 3600))
            _merge(acc, part)
        return tuple(acc)

    def query(self, key: str, range_: str = "24h", now: float | None = None) -> dict:
        """The same shape as History.query."""
        now = int(time.time() if now is None else now)
        length, bucket, table = RANGES[range_]
        end = now - now % bucket + bucket
        start = end - length
        out: dict = {"range": range_, "start": start, "end": end, "bucket_s": bucket, "points": [],
                     "uptime": {r: None for r in RANGES}, "latency": {"avg": None, "max": None},
                     "last_reboot": None}
        if key not in self.model.monitored:
            return out
        lat_sum = lat_n = 0.0
        lat_max = None
        for b in range(start, min(end, now + 1), bucket):
            if table == "samples":
                a = self._aggregate(key, max(b, now - 7 * 86400), min(b + bucket, now + 1))
            else:
                a = self._hours(key, b, b + bucket, now)
            up, down, unknown, ls, ln, mx = a[:6]
            if up + down + unknown == 0:
                continue
            avg = ls / ln if ln else None
            out["points"].append({"t": b, "up": up, "down": down, "unknown": unknown,
                                  "lat": _r(avg), "lat_max": _r(mx)})
            if avg is not None:
                n = up + down + unknown
                lat_sum += avg * n
                lat_n += n
            if mx is not None:
                lat_max = mx if lat_max is None else max(lat_max, mx)
        out["latency"] = {"avg": _r(lat_sum / lat_n) if lat_n else None, "max": _r(lat_max)}
        out["last_reboot"] = self.model.last_reboot(key, now)
        day = self._aggregate(key, now - 86400 + 1, now + 1)
        out["uptime"]["24h"] = uptime(day[0], day[1])
        for r in ("7d", "30d"):  # whole hours that start inside the range, as History does
            first = -(-(now - RANGES[r][0]) // 3600) * 3600
            a = self._hours(key, first, now + 1, now)
            out["uptime"][r] = uptime(a[0], a[1])
        return out

    def summary(self, days: int = 7, now: float | None = None) -> dict[str, dict]:
        """The same shape as History.summary: {node: {"up", "down", "flaps", "down_s"}}."""
        now = int(time.time() if now is None else now)
        since = now - min(days, 7) * 86400
        out = {}
        for nid in self.model.monitored:
            a = self._hours(nid, -(-since // 3600) * 3600, now + 1, now)
            if a[0] + a[1]:
                out[nid] = {"up": a[0], "down": a[1], "flaps": a[6], "down_s": a[1] * SAMPLE_S}
        return out

    # ---------------------------------------------------------- change log
    def _runs_uncached(self, nid: str, hour: int) -> tuple:
        """Outages that start in this hour: ((start, end), ...), end = first online-or-unknown
        minute (None if not found within RUN_SCAN_MAX_S). One lost minute is four failed
        checks at the demo's 15 s refresh, so every run counts, as in the real Tracker."""
        runs = []
        prev = self.model.state(nid, hour - SAMPLE_S)
        for ts in range(hour, hour + 3600, SAMPLE_S):
            st = self.model.state(nid, ts)
            if st == "down" and prev != "down":
                end = ts + SAMPLE_S
                while end < ts + RUN_SCAN_MAX_S and self.model.state(nid, end) == "down":
                    end += SAMPLE_S
                runs.append((ts, end if end < ts + RUN_SCAN_MAX_S else None))
            prev = st
        return tuple(runs)

    def _log_entries(self, now: int, start: int | None = None) -> list[dict]:
        """Every change-log entry from `start` (default: LOG_DAYS back) up to `now`, with ids
        (newest last)."""
        cfg = self.model.cfg
        nodes = self.model.nodes
        index = {n.id: i for i, n in enumerate(cfg.nodes)}
        out: list[tuple[float, int, dict]] = []
        start = now - LOG_DAYS * 86400 if start is None else start
        confirm = 3 * cfg.refresh_seconds  # the Tracker says "down" after `failures` checks
        for nid in self.model.monitored:
            n = nodes[nid]
            site = cfg.site_of(nid)
            for hour in range(start - start % 3600, now + 1, 3600):
                for a, b in self._runs(nid, hour):
                    if start <= a + confirm <= now:
                        out.append((a + confirm, index[nid], netlog.entry("down", nid, site, name=n.name,
                                                                           reason="unreachable")))
                    if b is not None and start <= b <= now:
                        out.append((b, index[nid], netlog.entry("up", nid, site, name=n.name, duration_s=b - a)))
        # a few made-up edits, at fixed local times of the last days
        day = (now + LOCAL_OFFSET_S) // 86400
        for k, (days_ago, (h, m), e) in enumerate(DEMO_EDITS):
            ts = (day - days_ago) * 86400 - LOCAL_OFFSET_S + h * 3600 + m * 60
            if start <= ts <= now:
                out.append((ts, 90 + k, e))
        out.sort(key=lambda x: (x[0], x[1]))
        return [{"id": int(ts) * 100 + i, "ts": ts, **e} for ts, i, e in out]

    def changes(self, after: int | None = None, before: int | None = None, limit: int = 200,
                now: float | None = None) -> dict:
        """The same shape as History.changes: {"entries": newest first, "more"}."""
        now = int((self.clock() if now is None else now) // 60 * 60)
        rows = [e for e in reversed(self._log_entries(now))
                if (after is None or e["id"] > after) and (before is None or e["id"] < before)]
        return {"entries": rows[:limit], "more": len(rows) > limit}

    def changes_between(self, start: float, end: float, kinds: tuple[str, ...] | None = None) -> list[dict]:
        """The same shape as History.changes_between (oldest first)."""
        now = int(min(end, self.clock()) // 60 * 60)
        start = int(max(start, self.clock() - HISTORY_DAYS * 86400))
        if now <= start:
            return []
        return [e for e in self._log_entries(now, start) if start <= e["ts"] < end and (not kinds or e["kind"] in kinds)]

    def hourly_totals(self, start: float, end: float) -> dict[str, dict]:
        """The same shape as History.hourly_totals."""
        now = int(self.clock())
        first = -(-int(start) // 3600) * 3600
        out = {}
        for nid in self.model.monitored:
            a = self._hours(nid, first, min(int(end), now + 1), now)
            if a[0] + a[1] + a[2]:
                out[nid] = {"up": a[0], "down": a[1], "lat_sum": a[3], "lat_n": a[4]}
        return out

    def flush(self) -> None:   # the History API, for code that waits for writes
        return None

    def close(self) -> None:
        return None


def _merge(acc: list, part: tuple) -> None:
    up, down, unknown, ls, ln, mx, flaps, first, last = part
    if first is not None:
        if acc[8] == "online" and first == "down":
            flaps += 1
        acc[7] = acc[7] or first
        acc[8] = last
    acc[0] += up
    acc[1] += down
    acc[2] += unknown
    acc[3] += ls
    acc[4] += ln
    if mx is not None:
        acc[5] = mx if acc[5] is None else max(acc[5], mx)
    acc[6] += flaps


def _r(v: float | None) -> float | None:
    return round(v, 1) if v is not None else None


# ---------------------------------------------------------------- runtime
class DemoRuntime:
    """The demo network, served under the same API as the real one. Read-only:
    nothing is polled, alerted, measured or saved."""

    demo = True
    tz = DEMO_TZ

    def __init__(self, clock: Callable[[], float] = time.time):
        self.clock = clock
        cfg = load_config()
        self.loaded = LoadResult("ready", cfg, source=CONFIG_PATH)
        self.model = Model(cfg)
        self.history = DemoHistory(self.model, clock)
        self.tailscale = DemoTailscale(self.model)
        self.pangolin = DemoPangolin(self.model)
        self.started = clock()
        self.polls = 0
        self.poll_errors = 0
        self.poll_duration = None
        self._cycle: int | None = None
        self._status: dict[str, dict] = {}
        self._summary: tuple[int, dict] | None = None

    @property
    def refresh(self) -> int:
        return self.loaded.config.refresh_seconds

    @property
    def last_poll(self) -> float:
        return int(self.clock() // self.refresh) * self.refresh

    @property
    def status(self) -> dict[str, dict]:
        cycle = int(self.clock() // self.refresh)
        if cycle != self._cycle:
            self._status = self.poll(cycle * self.refresh)
            self._cycle = cycle
            self.polls += 1
        return self._status

    def poll(self, t: float) -> dict[str, dict]:
        """One simulated poll cycle at time t: the statuses a real Runtime would hold."""
        cfg = self.loaded.config
        model = self.model
        self.tailscale.set_time(t)
        self.pangolin.set_time(t)
        cycle = int(t // self.refresh)
        out: dict[str, dict] = {}
        for n in cfg.nodes:
            m = n.monitor
            state = model.state(n.id, t)
            lat = model.latency(n.id, cycle) if state == "online" else None
            if m is None:
                res = pollers.result("static", "static")
            elif m.type == "tailscale":
                res = self.tailscale.lookup(m.target or n.tailscale or n.address)
            elif m.type == "pangolin":
                res = self.pangolin.server() | {"latency_ms": lat}
            elif m.type == "home_assistant":
                res = pollers.result("unknown", "integration_not_configured", integration="home_assistant")
            elif m.type == "unifi":
                info = {k: v for k, v in UNIFI[n.id].items() if k not in ("period", "phase")}
                res = pollers.result("online", "unifi_up", lat, **info, uptime=model.uptime(n.id, t)) \
                    if state == "online" else pollers.result("down", "unifi_no_reply")
                boot = t - model.uptime(n.id, t)
                if state == "online" and t - boot < self.refresh:   # came back this cycle
                    res["reboot"] = {"at": int(boot), "previous_uptime": UNIFI[n.id]["period"] - REBOOT_DOWN_S}
            elif m.type == "http":
                res = pollers.result("online", "http_status", lat, status=200) if state == "online" \
                    else pollers.result("down", "unreachable")
            else:
                res = pollers.result("online", "reachable", lat) if state == "online" \
                    else pollers.result("down", "unreachable")
            res["updated"] = t
            link = link_view(model, n.id, t, self.refresh, state == "online" or m is None)
            if link:
                res["link"] = link
            out[n.id] = res
        for node_id, vpn in tailnet.overlay(cfg, self.tailscale).items():
            out[node_id]["tailscale"] = vpn
        for node_id, layer in pangolin.overlay(cfg, self.pangolin).items():
            out[node_id]["pangolin"] = layer
        macs.attach(cfg, out)  # the config's addresses only: the demo has no ARP cache
        return out

    def outage_report(self, node: str | None = None) -> dict:
        """Repeated outages of the demo (backend/outages.py), in the demo's local time."""
        return outages.report(self.loaded.config, self.history, self.clock(), DEMO_TZ, node)

    def review(self) -> dict:
        cfg = self.loaded.config
        now = self.clock()
        return {"checked_at": self.last_poll, "days": review.HISTORY_DAYS,
                "findings": review.run(cfg, self.status, self.history.summary(review.HISTORY_DAYS, now),
                                       self.outage_report()["findings"])}

    def summary(self, language: str = "en") -> dict:
        """The demo's weekly summary: facts of the last 7 days from the simulation and a
        pre-written text (never an API call). Recomputed once an hour."""
        hour = int(self.clock() // 3600) * 3600
        if self._summary is None or self._summary[0] != hour:
            facts = weekly.compute_facts(self.loaded.config, self.history, hour - weekly.WEEK, hour, DEMO_TZ)
            self._summary = (hour, facts)
        facts = self._summary[1]
        lang = language if language in SUMMARY_TEXTS else "en"
        return {"id": f"demo-{hour}", "kind": "manual", "created": hour, "start": facts["start"],
                "end": facts["end"], "tz": "UTC+01:00", "language": lang, "facts": facts,
                "text": {"content": SUMMARY_TEXTS[lang], "model": weekly.MODEL, "demo": True,
                         "usage": None, "created": hour},
                "ai_error": None, "sent": {}, "demo": True}

    def public_config(self) -> dict:
        return public_config(self.loaded.config)

    async def ping(self, host: str, timeout: float = 2) -> tuple[bool, float | None]:
        """The assistant's `ping` tool on demo data: the simulated state, no packet sent."""
        now = self.clock()
        for n in self.loaded.config.nodes:
            if host and host in (n.address, n.tailscale):
                if self.model.state(n.id, now) == "online":
                    return True, self.model.latency(n.id, int(now // self.refresh))
                return False, None
        return False, None


__all__ = ["CONFIG_PATH", "DemoRuntime", "DemoHistory", "Model", "load_config"]
