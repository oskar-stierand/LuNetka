"""Link speed: the capacity and the measured throughput of each node's uplink.

A *link* here is a node's connection to its parent (the tree edge parent → node
from `layout.build_view`), keyed by the child node's id. Each link can carry
these values, every one with its source and a timestamp (`at`, Unix seconds):

    negotiated  {mbit, source, at, params}   the rate the link negotiated
                source: snmp                        (the switch port, IF-MIB)
                        host_wifi | host_ethernet   (this machine's own NIC)
                        truenas                     (the NAS's NIC, TrueNAS API)
                        upnp_wan                    (the router's WAN, UPnP IGD)
    measured    {down_mbit, up_mbit, source, at}
                source: browser (a test between a browser and LuNetka) or
                iperf3 (LuNetka ↔ an iperf3 server on the device); both measure
                the whole path, so they give the bottleneck's speed
    estimate    {mbit | None, reason, source: "ping_slope", at, params}
                a rough estimate from ping round-trip times by packet size
    traffic     {rx_mbit, tx_mbit, source: snmp | upnp, at}   current use (memory only);
                rx = towards the device (its download), tx = from it
    notes       [{source, reason, params}]   why a source gave nothing useful

Several sources may report one link: the view sends the winner
(NEGOTIATED_PRIORITY, the newest measurement) plus `*_all` lists for the drawer.

Only numbers and codes, never UI text. The manual link label in config.yaml
always wins: the frontend shows automatic values only where the label says
nothing about speed (see frontend/src/lib/linkspeed.js).

Values live in `<DATA_DIR>/links.json`: they are runtime data, not
configuration, so config.yaml stays exactly what the user wrote.
"""
from __future__ import annotations

import asyncio
import ipaddress
import json
import logging
import os
import re
import socket
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Awaitable, Callable
from urllib.parse import urljoin, urlparse

import httpx

from . import snmp
from .discovery import SSDP_ADDR, SSDP_PORT, local_ipv4, parse_ssdp_response
from .schema import Config, Node
from .store import Secrets, _atomic_write

log = logging.getLogger("lunetka.linkspeed")

HOST_INTERVAL = 300        # s between reads of this machine's link (system_profiler takes seconds)
IGD_DISCOVER_INTERVAL = 600  # s between searches for the router when none answered
ESTIMATE_INTERVAL = 1800   # s between ping-slope estimates of one node
ESTIMATE_FIRST_DELAY = 60  # s after start before the first estimates
ESTIMATE_CONCURRENCY = 2
PING_SIZES = (16, 256, 512, 768, 1024, 1280, 1472)  # ICMP payload bytes (1472 = no fragmentation at MTU 1500)
PING_COUNT = 5
SNMP_NAMES_INTERVAL = 600  # s between re-reading a switch's port names
TRUENAS_INTERVAL = 300     # s between reads of the NAS's interfaces
IPERF_SECONDS = 3

# which value wins when several sources report one link
NEGOTIATED_PRIORITY = {"snmp": 4, "host_ethernet": 3, "host_wifi": 3, "truenas": 3, "upnp_wan": 1}
TRAFFIC_PRIORITY = {"snmp": 2, "upnp": 1}

Runner = Callable[[list[str], float], Awaitable[str | None]]


async def run_cmd(cmd: list[str], timeout: float = 10) -> str | None:
    """stdout of a command, or None if it is missing, fails or times out."""
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    except (OSError, ValueError):
        return None
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        return None
    return out.decode(errors="ignore") if proc.returncode == 0 else None


# ================================================================ parsers
def parse_route_get(text: str) -> str | None:
    """macOS `route -n get default` → the interface of the default route."""
    m = re.search(r"^\s*interface:\s*(\S+)", text or "", re.M)
    return m.group(1) if m else None


def parse_proc_route(text: str) -> str | None:
    """Linux /proc/net/route → the interface of the default route."""
    for line in (text or "").splitlines()[1:]:
        cols = line.split()
        if len(cols) >= 2 and cols[1] == "00000000":
            return cols[0]
    return None


def parse_ifconfig_media(text: str) -> int | None:
    """macOS `ifconfig <if>` → negotiated wired speed in Mbit/s:
    'media: autoselect (1000baseT <full-duplex>)' → 1000, '(2500Base-T …)' → 2500,
    '(10Gbase-T …)' → 10000. Wi-Fi shows just 'media: autoselect' → None."""
    m = re.search(r"media:.*?\((\d+(?:\.\d+)?)\s*(G?)base", text or "", re.I)
    if not m:
        return None
    return int(float(m.group(1)) * (1000 if m.group(2) else 1))


def parse_system_profiler(text: str, iface: str | None = None) -> dict | None:
    """`system_profiler SPAirPortDataType -json` → {mbit, rssi, noise, phy, channel}
    of the connected Wi-Fi interface (the transmit rate macOS shows with ⌥-click)."""
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        return None
    for block in data.get("SPAirPortDataType") or []:
        for itf in block.get("spairport_airport_interfaces") or []:
            if iface and itf.get("_name") != iface:
                continue
            cur = itf.get("spairport_current_network_information") or {}
            rate = cur.get("spairport_network_rate")
            if not isinstance(rate, (int, float)) or rate <= 0:
                continue
            out: dict = {"mbit": float(rate)}
            sn = re.findall(r"(-?\d+)\s*dBm", str(cur.get("spairport_signal_noise") or ""))
            if sn:
                out["rssi"] = int(sn[0])
                if len(sn) > 1:
                    out["noise"] = int(sn[1])
            if cur.get("spairport_network_phymode"):
                out["phy"] = str(cur["spairport_network_phymode"])[:20]
            if cur.get("spairport_network_channel"):
                out["channel"] = str(cur["spairport_network_channel"])[:40]
            return out
    return None


def parse_iw_link(text: str) -> dict | None:
    """Linux `iw dev <if> link` → {mbit (tx bitrate), rx_mbit, rssi}; None when not connected."""
    if not text or "Not connected" in text:
        return None
    tx = re.search(r"tx bitrate:\s*([\d.]+)\s*MBit/s", text)
    if not tx:
        return None
    out: dict = {"mbit": float(tx.group(1))}
    rx = re.search(r"rx bitrate:\s*([\d.]+)\s*MBit/s", text)
    if rx:
        out["rx_mbit"] = float(rx.group(1))
    sig = re.search(r"signal:\s*(-?\d+)\s*dBm", text)
    if sig:
        out["rssi"] = int(sig.group(1))
    freq = re.search(r"freq:\s*(\d+)", text)
    if freq:
        out["freq_mhz"] = int(freq.group(1))
    return out


def parse_ping_times(text: str) -> list[float]:
    """All 'time=1.23 ms' values of a ping run (macOS and Linux formats)."""
    return [float(x) for x in re.findall(r"time[=<]([\d.]+)\s*ms", text or "")]


# ================================================================ this machine's link
async def host_link(run: Runner = run_cmd, platform: str = sys.platform,
                    sysfs: Path = Path("/sys/class/net")) -> dict:
    """Negotiated speed of the NIC this machine uses for its default route:
    {mbit, source: host_wifi | host_ethernet, params} or {reason}."""
    if platform == "darwin":
        iface = parse_route_get(await run(["route", "-n", "get", "default"], 5) or "")
        if not iface:
            return {"reason": "host_link_unknown"}
        speed = parse_ifconfig_media(await run(["ifconfig", iface], 5) or "")
        if speed:
            return {"mbit": float(speed), "source": "host_ethernet", "params": {"iface": iface}}
        wifi = parse_system_profiler(await run(["system_profiler", "SPAirPortDataType", "-json"], 30) or "", iface)
        if wifi:
            mbit = wifi.pop("mbit")
            return {"mbit": mbit, "source": "host_wifi", "params": {"iface": iface, **wifi}}
        return {"reason": "host_link_unknown", "params": {"iface": iface}}
    if platform.startswith("linux"):
        try:
            iface = parse_proc_route(Path("/proc/net/route").read_text())
        except OSError:
            iface = None
        if not iface:
            return {"reason": "host_link_unknown"}
        base = sysfs / iface
        if (base / "wireless").exists() or (base / "phy80211").exists():
            wifi = parse_iw_link(await run(["iw", "dev", iface, "link"], 5) or "")
            if wifi:
                mbit = wifi.pop("mbit")
                return {"mbit": mbit, "source": "host_wifi", "params": {"iface": iface, **wifi}}
            return {"reason": "host_link_unknown", "params": {"iface": iface}}
        if not (base / "device").exists():
            # veth / bridge (e.g. inside Docker): its "speed" is made up
            return {"reason": "host_link_virtual", "params": {"iface": iface}}
        try:
            speed = int((base / "speed").read_text().strip())
        except (OSError, ValueError):
            speed = -1
        if speed > 0:
            return {"mbit": float(speed), "source": "host_ethernet", "params": {"iface": iface}}
        return {"reason": "host_link_unknown", "params": {"iface": iface}}
    return {"reason": "host_link_unsupported"}


def _is_ip(text: str | None) -> bool:
    try:
        ipaddress.ip_address(str(text))
        return True
    except ValueError:
        return False


def host_addresses() -> set[str]:
    """Addresses of this machine (best effort, no packets sent)."""
    out = {"127.0.0.1", "::1"}
    own = local_ipv4()
    if own:
        out.add(own)
    try:
        name = socket.gethostname()
        out.add(name.lower())
        out.add(name.split(".")[0].lower())
    except OSError:
        pass
    return out


def find_host_node(cfg: Config, status: dict[str, dict], own: set[str]) -> str | None:
    """The node that is this machine: Tailscale says "this device" (`tailscale_self`),
    or its address is one of this machine's addresses. Nodes hanging below the
    Tailscale node are skipped: their line is the VPN, not a NIC."""
    def eligible(n: Node) -> bool:
        return not (n.link and n.link.kind == "tailscale") and n.parent is not None

    for n in cfg.nodes:
        st = status.get(n.id) or {}
        if eligible(n) and ((st.get("tailscale") or {}).get("reason") == "tailscale_self"
                            or st.get("reason") == "tailscale_self"):
            return n.id
    for n in cfg.nodes:
        if eligible(n) and n.address and n.address.strip().lower() in own:
            return n.id
    return None


def normalize_ip(ip: str | None) -> str:
    """'::ffff:192.168.0.5' → '192.168.0.5'."""
    ip = (ip or "").strip()
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return ip
    if a.version == 6 and a.ipv4_mapped:
        return str(a.ipv4_mapped)
    return str(a)


def is_local_client(ip: str, own: set[str]) -> bool:
    try:
        if ipaddress.ip_address(ip).is_loopback:
            return True
    except ValueError:
        pass
    return ip in own


async def node_for_ip(cfg: Config, status: dict[str, dict], ip: str,
                      resolve: Callable[[str], Awaitable[set[str]]] | None = None) -> str | None:
    """The node a client address belongs to: its address, its Tailscale address
    (configured or found), or — for nodes with a host name — what the name resolves to.
    Nodes with a physical uplink win over entries in the Tailscale group."""
    def rank(n: Node) -> int:
        return 1 if n.link and n.link.kind == "tailscale" else 0

    nodes = sorted((n for n in cfg.nodes if n.parent), key=rank)
    for n in nodes:
        ts_ip = ((status.get(n.id) or {}).get("tailscale") or {}).get("ip")
        if ip in {(n.address or "").strip(), (n.tailscale or "").strip(), ts_ip}:
            return n.id
    if resolve:
        for n in nodes:
            addr = (n.address or "").strip()
            if addr and not _is_ip(addr) and ip in await resolve(addr):
                return n.id
    return None


async def resolve_host(name: str, timeout: float = 2.0) -> set[str]:
    try:
        infos = await asyncio.wait_for(asyncio.to_thread(socket.getaddrinfo, name, None), timeout)
    except (OSError, asyncio.TimeoutError, UnicodeError):
        return set()
    return {normalize_ip(i[4][0]) for i in infos}


# ================================================================ UPnP IGD (router WAN)
IGD_TYPES = ("urn:schemas-upnp-org:device:InternetGatewayDevice:1",
             "urn:schemas-upnp-org:device:InternetGatewayDevice:2")
WAN_COMMON = "urn:schemas-upnp-org:service:WANCommonInterfaceConfig:1"
# MiniUPnPd answers these when it cannot read the real WAN speed
# (TP-Link Archer AX10: 8 Mbit down / 4 Mbit up on a gigabit line)
DEFAULT_RATES = {(8388608, 4194304), (4194304, 8388608), (4200000, 4200000), (0, 0)}
COUNTER_WRAP = 2 ** 32


def _msearch(st: str, host: str = SSDP_ADDR) -> bytes:
    return (f"M-SEARCH * HTTP/1.1\r\nHOST: {host}:{SSDP_PORT}\r\n"
            f'MAN: "ssdp:discover"\r\nMX: 2\r\nST: {st}\r\n\r\n').encode()


def _igd_search(unicast: list[str], wait: float = 2.5) -> list[tuple[str, dict]]:
    """M-SEARCH for an Internet Gateway Device: multicast, plus unicast to the
    routers in the config (works from a Docker bridge network, where multicast
    does not get out)."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
    sock.settimeout(0.4)
    found = []
    try:
        for st in IGD_TYPES:
            for dst in [SSDP_ADDR, *unicast]:
                try:
                    sock.sendto(_msearch(st, dst), (dst, SSDP_PORT))
                except OSError:
                    pass
        deadline = time.monotonic() + wait
        while time.monotonic() < deadline:
            try:
                data, addr = sock.recvfrom(8192)
            except socket.timeout:
                continue
            h = parse_ssdp_response(data.decode(errors="ignore"))
            if "internetgatewaydevice" in h.get("st", "").lower():
                found.append((addr[0], h))
    except OSError:
        pass
    finally:
        sock.close()
    return found


def parse_igd_description(xml: str, location: str) -> str | None:
    """Absolute control URL of the WANCommonInterfaceConfig service, or None.
    Regex instead of an XML parser (no entity expansion), like discovery.py."""
    base = re.search(r"<URLBase>\s*([^<]+?)\s*</URLBase>", xml)
    root = base.group(1) if base else location
    for block in re.findall(r"<service>(.*?)</service>", xml, re.S):
        if WAN_COMMON.rsplit(":", 1)[0] in block:
            m = re.search(r"<controlURL>\s*([^<]+?)\s*</controlURL>", block)
            if m:
                return urljoin(root, m.group(1))
    return None


def parse_soap(xml: str, *tags: str) -> dict[str, str]:
    out = {}
    for tag in tags:
        m = re.search(rf"<(?:\w+:)?{tag}>\s*([^<]*?)\s*</(?:\w+:)?{tag}>", xml or "")
        if m:
            out[tag] = m.group(1)
    return out


def rate_reliable(down_bps: int, up_bps: int) -> bool:
    return (down_bps, up_bps) not in DEFAULT_RATES and down_bps > 0 and up_bps > 0


def counter_delta(old: int, new: int) -> int | None:
    """Bytes between two readings of a 32-bit counter (it wraps at 4 GiB on
    many routers); None when the counter was reset (router restarted)."""
    if new >= old:
        return new - old
    if old > COUNTER_WRAP // 2:  # wrapped
        return new + COUNTER_WRAP - old
    return None


@dataclass
class Igd:
    """One router found over UPnP, with the last byte counters."""
    ip: str
    control: str
    last: tuple[float, int, int] | None = None   # (time, received, sent)
    unreliable: bool = False                      # the rate it reports is not real

    async def _call(self, client: httpx.AsyncClient, action: str) -> str:
        body = ('<?xml version="1.0"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
                's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body>'
                f'<u:{action} xmlns:u="{WAN_COMMON}"/></s:Body></s:Envelope>')
        r = await client.post(self.control, content=body, timeout=4, headers={
            "Content-Type": 'text/xml; charset="utf-8"', "SOAPAction": f'"{WAN_COMMON}#{action}"'})
        r.raise_for_status()
        return r.text[:16384]

    async def read(self, client: httpx.AsyncClient, now: float | None = None) -> dict:
        """{negotiated?, traffic?, notes} for the router's uplink. Read-only SOAP calls."""
        now = now or time.time()
        props = parse_soap(await self._call(client, "GetCommonLinkProperties"),
                           "NewLayer1DownstreamMaxBitRate", "NewLayer1UpstreamMaxBitRate",
                           "NewPhysicalLinkStatus", "NewWANAccessType")
        rx = parse_soap(await self._call(client, "GetTotalBytesReceived"), "NewTotalBytesReceived")
        tx = parse_soap(await self._call(client, "GetTotalBytesSent"), "NewTotalBytesSent")
        return self.interpret(props, rx.get("NewTotalBytesReceived"), tx.get("NewTotalBytesSent"), now)

    def interpret(self, props: dict, rx: str | None, tx: str | None, now: float) -> dict:
        out: dict = {"notes": []}
        traffic = None
        try:
            cur = (now, int(rx), int(tx))  # type: ignore[arg-type]
        except (TypeError, ValueError):
            cur = None
            out["notes"].append({"source": "upnp", "reason": "upnp_no_counters", "params": {}})
        if cur and self.last and cur[0] > self.last[0]:
            drx, dtx = counter_delta(self.last[1], cur[1]), counter_delta(self.last[2], cur[2])
            dt = cur[0] - self.last[0]
            if drx is not None and dtx is not None:
                traffic = {"rx_mbit": round(drx * 8 / dt / 1e6, 2), "tx_mbit": round(dtx * 8 / dt / 1e6, 2),
                           "source": "upnp", "at": now, "params": {"seconds": round(dt)}}
        if cur:
            self.last = cur
        if traffic:
            out["traffic"] = traffic
        try:
            down, up = int(props["NewLayer1DownstreamMaxBitRate"]), int(props["NewLayer1UpstreamMaxBitRate"])
        except (KeyError, ValueError):
            down = up = 0
        # a rate lower than the traffic that actually went through is not the line's rate
        if traffic and down and (traffic["rx_mbit"] * 1e6 > down * 1.2 or traffic["tx_mbit"] * 1e6 > max(up, 1) * 1.2):
            self.unreliable = True
        if rate_reliable(down, up) and not self.unreliable:
            out["negotiated"] = {"mbit": round(down / 1e6, 1), "source": "upnp_wan", "at": now,
                                 "params": {"down_mbit": round(down / 1e6, 1), "up_mbit": round(up / 1e6, 1),
                                            "access": props.get("NewWANAccessType", "")[:20],
                                            "router": self.ip}}
        else:
            out["notes"].append({"source": "upnp", "reason": "upnp_rate_unreliable",
                                 "params": {"down_mbit": round(down / 1e6, 1), "up_mbit": round(up / 1e6, 1)}})
        if props.get("NewPhysicalLinkStatus") and props["NewPhysicalLinkStatus"].lower() != "up":
            out["notes"].append({"source": "upnp", "reason": "upnp_wan_down",
                                 "params": {"state": props["NewPhysicalLinkStatus"][:20]}})
        return out


async def find_igds(client: httpx.AsyncClient, routers: list[str], search=None) -> tuple[dict[str, Igd], str]:
    """({ip: router}, "") for every router that answered and shares its internet
    link, or ({}, reason) — upnp_not_found | upnp_no_wan_service. The routers of
    the config come first, then whatever else answered the multicast search."""
    answers = await asyncio.to_thread(search or _igd_search, routers)
    if not answers:
        return {}, "upnp_not_found"
    answers.sort(key=lambda a: a[0] not in routers)
    found: dict[str, Igd] = {}
    for ip, h in answers:
        if ip in found:
            continue
        loc = h.get("location", "")
        u = urlparse(loc)
        if u.scheme != "http" or u.hostname != ip:
            continue
        try:
            r = await client.get(loc, timeout=4)
            xml = r.text[:65536] if r.status_code == 200 else ""
        except Exception:
            continue
        control = parse_igd_description(xml, loc)
        if control and urlparse(control).hostname == ip:
            found[ip] = Igd(ip=ip, control=control)
    return found, "" if found else "upnp_no_wan_service"


async def find_igd(client: httpx.AsyncClient, routers: list[str], search=None) -> tuple[Igd | None, str]:
    """The first router of find_igds: (router, "") or (None, reason)."""
    found, reason = await find_igds(client, routers, search)
    return (next(iter(found.values())), "") if found else (None, reason)


def node_with_address(cfg: Config, ip: str) -> str | None:
    """The node below something (so it has an uplink) with exactly this address."""
    for n in cfg.nodes:
        if n.address and n.address.strip() == ip and n.parent:
            return n.id
    return None


def exit_routers(cfg: Config) -> list[str]:
    """One device per internet line: a router right below an internet / 5G modem
    node, and a 5G / LTE modem below an internet node that has no router of its
    own below it (it is the router then)."""
    types = {n.id: n.type for n in cfg.nodes}
    routers = [n for n in cfg.nodes
               if n.type == "router" and n.parent and types.get(n.parent) in ("internet", "modem5g")]
    fed = {n.parent for n in routers}
    return [n.id for n in cfg.nodes
            if n in routers or (n.type == "modem5g" and n.parent and types.get(n.parent) == "internet"
                                and n.id not in fed)]


def router_node(cfg: Config, ip: str | None) -> str | None:
    """Whose uplink is the internet line: the node with the router's address, else
    the first router hanging below an internet / 5G modem node."""
    node = node_with_address(cfg, ip) if ip else None
    if node:
        return node
    exits = exit_routers(cfg)
    return exits[0] if exits else None


# ================================================================ ping-slope estimate
def estimate_bandwidth(samples: dict[int, list[float]]) -> dict:
    """Rough bottleneck bandwidth from ping RTT by payload size.

    The time to put a packet on a link grows with its size; the echo reply has
    the same size, so every extra payload byte crosses the path twice. Taking
    the minimum RTT per size (the one with the least queueing) and fitting a
    line, slope = 2 × 8 / bandwidth (summed over store-and-forward hops, so the
    result is at most the slowest link). Returns {mbit, params} or
    {mbit: None, reason}: estimate_no_reply | estimate_too_fast | estimate_noisy.
    """
    pts = [(s, min(v)) for s, v in sorted(samples.items()) if v]
    if len(pts) < 3:
        return {"mbit": None, "reason": "estimate_no_reply", "params": {}}
    n = len(pts)
    mx = sum(p[0] for p in pts) / n
    my = sum(p[1] for p in pts) / n
    sxx = sum((p[0] - mx) ** 2 for p in pts)
    sxy = sum((p[0] - mx) * (p[1] - my) for p in pts)
    syy = sum((p[1] - my) ** 2 for p in pts)
    slope = sxy / sxx if sxx else 0.0          # ms per byte
    span = slope * (pts[-1][0] - pts[0][0])    # ms between smallest and largest
    params = {"rtt_ms": round(pts[0][1], 3), "sizes": n}
    # below ~50 µs across the whole size range (≈ 470 Mbit/s and faster) the
    # clock resolution and jitter dominate
    if slope <= 0 or span < 0.05:
        return {"mbit": None, "reason": "estimate_too_fast", "params": params}
    r2 = (sxy * sxy) / (sxx * syy) if syy else 0.0
    params["fit"] = round(r2, 2)
    if r2 < 0.5:
        return {"mbit": None, "reason": "estimate_noisy", "params": params}
    mbit = 2 * 8 / (slope / 1000) / 1e6
    return {"mbit": round(mbit, 1 if mbit < 100 else 0), "params": params}


async def ping_samples(host: str, run: Runner = run_cmd, platform: str = sys.platform,
                       sizes=PING_SIZES, count: int = PING_COUNT) -> dict[int, list[float]]:
    out: dict[int, list[float]] = {}
    for size in sizes:
        wait = "1000" if platform == "darwin" else "1"
        text = await run(["ping", "-n", "-c", str(count), "-i", "0.2", "-W", wait, "-s", str(size), host],
                         count * 1.5 + 3)
        out[size] = parse_ping_times(text or "")
    return out


# ================================================================ TrueNAS
def media_speed(text: str | None) -> float | None:
    """Mbit/s from a media description: '1000Mb/s Twisted Pair' (TrueNAS SCALE),
    '10Gb/s', 'Autoselect (1000baseT <full-duplex>)', '10Gbase-T'."""
    t = str(text or "")
    m = re.search(r"(\d+(?:\.\d+)?)\s*([MG])b/s", t, re.I)
    if m:
        return float(m.group(1)) * (1000 if m.group(2).upper() == "G" else 1)
    m = re.search(r"(\d+(?:\.\d+)?)\s*(G?)base", t, re.I)
    if m:
        return float(m.group(1)) * (1000 if m.group(2) else 1)
    return None


def parse_truenas_interfaces(data, address: str | None) -> dict:
    """`GET /api/v2.0/interface` → {mbit, params: {iface}} of the interface that
    carries `address` (else the first physical one that is up), or {reason}.
    Bridges and VLANs take their member's / parent's speed, a LAGG the sum."""
    if not isinstance(data, list):
        return {"reason": "truenas_no_speed"}
    by_name = {i.get("name"): i for i in data if isinstance(i, dict)}

    def addresses(i: dict) -> set[str]:
        out = set()
        for a in ((i.get("state") or {}).get("aliases") or []) + (i.get("aliases") or []):
            if isinstance(a, dict) and a.get("address"):
                out.add(str(a["address"]))
        return out

    def up(i: dict) -> bool:
        return (i.get("state") or {}).get("link_state") == "LINK_STATE_UP"

    def speed(i: dict, depth: int = 0) -> float | None:
        if depth > 3:
            return None
        own = media_speed((i.get("state") or {}).get("active_media_subtype"))
        if own:
            return own
        if i.get("type") == "LINK_AGGREGATION":
            total = sum(speed(by_name[p], depth + 1) or 0 for p in i.get("lag_ports") or []
                        if p in by_name and up(by_name[p]))
            return total or None
        for p in ([i.get("vlan_parent_interface")] if i.get("type") == "VLAN" else i.get("bridge_members") or []):
            if p in by_name and up(by_name[p]):
                s = speed(by_name[p], depth + 1)
                if s:
                    return s
        return None

    pick = next((i for i in by_name.values() if address and address in addresses(i)), None)
    if pick is None:
        pick = next((i for i in by_name.values() if i.get("type") == "PHYSICAL" and up(i)), None)
    if pick is None:
        return {"reason": "truenas_no_speed"}
    mbit = speed(pick)
    if not mbit:
        return {"reason": "truenas_no_speed", "params": {"iface": str(pick.get("name"))[:20]}}
    return {"mbit": mbit, "params": {"iface": str(pick.get("name"))[:20]}}


# ================================================================ iperf3
def parse_iperf3(text: str) -> dict:
    """`iperf3 -J` output → {mbit} (what the receiver got) or {reason, params}."""
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        return {"reason": "iperf3_failed", "params": {"error": (text or "")[:120]}}
    if data.get("error"):
        return {"reason": "iperf3_failed", "params": {"error": str(data["error"])[:120]}}
    end = data.get("end") or {}
    bps = (end.get("sum_received") or {}).get("bits_per_second") or (end.get("sum") or {}).get("bits_per_second")
    if not bps:
        return {"reason": "iperf3_failed", "params": {"error": "no result"}}
    return {"mbit": round(bps / 1e6, 1)}


async def run_iperf3(host: str, reverse: bool, exe: str, seconds: int = IPERF_SECONDS) -> dict:
    cmd = [exe, "-c", host, "-J", "-t", str(seconds), "-O", "1", "--connect-timeout", "3000"]
    if reverse:
        cmd.append("-R")
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        out, _ = await asyncio.wait_for(proc.communicate(), seconds + 12)
    except asyncio.TimeoutError:
        proc.kill()
        return {"reason": "iperf3_failed", "params": {"error": "timeout"}}
    except OSError:
        return {"reason": "iperf3_missing", "params": {}}
    return parse_iperf3(out.decode(errors="ignore"))


# ================================================================ SNMP (switch ports)
def snmp_links(cfg: Config) -> list[tuple[str, str, str, bool]]:
    """(child id, switch id, port, towards_child_is_out) for links with a port.
    The port is on the parent if it has SNMP (its out-octets go to the child),
    else on the child itself (its in-octets come from the parent)."""
    nodes = cfg.node_map()
    out = []
    for n in cfg.nodes:
        port = (n.link.port or "").strip() if n.link else ""
        if not port or not n.parent:
            continue
        parent = nodes.get(n.parent)
        if parent and parent.snmp and parent.address:
            out.append((n.id, parent.id, port, True))
        elif n.snmp and n.address:
            out.append((n.id, n.id, port, False))
    return out


def octet_delta(old: int, new: int, bits: int) -> int | None:
    if new >= old:
        return new - old
    return counter_delta(old, new) if bits == 32 else None


# ================================================================ storage + manager
@dataclass
class LinkStore:
    """links.json: {"version": 2, "nodes": {node_id: {
        "negotiated": {source: value}, "measured": {source: value}, "estimate": value}}}."""
    path: Path
    nodes: dict[str, dict] = field(default_factory=dict)

    @classmethod
    def open(cls, data_dir: Path) -> "LinkStore":
        st = cls(Path(data_dir) / "links.json")
        try:
            # NaN / Infinity are not JSON: a file holding one would make every /api/status fail
            data = json.loads(st.path.read_text(encoding="utf-8"), parse_constant=lambda _c: None)
            if isinstance(data, dict) and isinstance(data.get("nodes"), dict):
                for nid, entry in data["nodes"].items():
                    if not isinstance(entry, dict):
                        continue
                    for kind in ("negotiated", "measured"):  # version 1: one value per kind
                        v = entry.get(kind)
                        if isinstance(v, dict) and "source" in v:
                            entry[kind] = {v["source"]: v}
                    st.nodes[nid] = entry
        except (OSError, ValueError):
            pass
        return st

    def save(self) -> None:
        try:
            _atomic_write(self.path, json.dumps({"version": 2, "nodes": self.nodes}, indent=1))
        except OSError:
            log.exception("could not write %s", self.path)

    def put(self, node_id: str, kind: str, value: dict | None, source: str | None = None) -> None:
        """Set (value) or clear (None) one value; `source` for per-source kinds."""
        entry = self.nodes.setdefault(node_id, {})
        if source is None:
            if value is None:
                entry.pop(kind, None)
            else:
                entry[kind] = value
        else:
            per = entry.setdefault(kind, {})
            if value is None:
                per.pop(source, None)
            else:
                per[source] = value
            if not per:
                entry.pop(kind, None)
        if not entry:
            self.nodes.pop(node_id, None)

    def drop_source(self, kind: str, source: str, keep: set[str] = frozenset()) -> bool:
        """Remove `kind` values from `source` on every node not in `keep`."""
        changed = False
        for nid, entry in list(self.nodes.items()):
            if nid not in keep and source in (entry.get(kind) or {}):
                self.put(nid, kind, None, source)
                changed = True
        return changed

    def prune(self, ids: set[str]) -> bool:
        gone = [k for k in self.nodes if k not in ids]
        for k in gone:
            del self.nodes[k]
        return bool(gone)


class LinkSpeed:
    """Collects link values in the background and hands out a view per node.
    `refresh()` is called once per poll cycle and never waits for slow work."""

    def __init__(self, data_dir: Path, enabled: bool = True):
        self.store = LinkStore.open(data_dir)
        self.enabled = enabled
        self.traffic: dict[str, dict[str, dict]] = {}   # node → source → value (memory only)
        self.notes: dict[str, list[dict]] = {}
        self.diag: dict[str, dict] = {}      # source → {reason, params} for /api/healthz
        self.igds: dict[str, Igd] = {}       # router ip → UPnP router (several locations, several routers)
        self._igd_search_at = 0.0
        self._igd_reason = ""                # why the last search found nothing
        self._host_at = 0.0
        self._truenas_at = 0.0
        self._snmp_names: dict[str, tuple[float, dict[int, str], dict[int, str]]] = {}
        self._snmp_last: dict[tuple[str, int], tuple[float, int, int, int]] = {}
        # a restart does not re-run estimates that are still fresh
        self._estimate_at: dict[str, float] = {
            nid: float((e.get("estimate") or {}).get("at") or 0) for nid, e in self.store.nodes.items()}
        self._started = time.time()
        self._tasks: dict[str, asyncio.Task] = {}
        self._iperf = asyncio.Lock()
        self.own = host_addresses()
        # called when background work has new values (Runtime re-attaches them
        # to the live status, so the map does not wait for the next poll)
        self.on_update: Callable[[], None] | None = None

    # ---------------------------------------------------------- view
    def view(self, node_id: str) -> dict | None:
        stored = self.store.nodes.get(node_id) or {}
        entry: dict = {}
        neg = sorted((stored.get("negotiated") or {}).values(),
                     key=lambda v: -NEGOTIATED_PRIORITY.get(v.get("source"), 0))
        if neg:
            entry["negotiated"] = neg[0]
            if len(neg) > 1:
                entry["negotiated_all"] = neg
        meas = sorted((stored.get("measured") or {}).values(), key=lambda v: -(v.get("at") or 0))
        if meas:
            entry["measured"] = meas[0]
            if len(meas) > 1:
                entry["measured_all"] = meas
        if stored.get("estimate"):
            entry["estimate"] = stored["estimate"]
        traffic = sorted((self.traffic.get(node_id) or {}).values(),
                         key=lambda v: -TRAFFIC_PRIORITY.get(v.get("source"), 0))
        if traffic:
            entry["traffic"] = traffic[0]
        if self.notes.get(node_id):
            entry["notes"] = self.notes[node_id]
        return entry or None

    def attach(self, status: dict[str, dict]) -> None:
        for nid, st in status.items():
            v = self.view(nid)
            if v:
                st["link"] = v
            else:
                st.pop("link", None)

    # ---------------------------------------------------------- values
    def set_measured(self, node_id: str, down_mbit: float | None, up_mbit: float | None,
                     source: str = "browser", params: dict | None = None) -> dict:
        value = {"down_mbit": down_mbit, "up_mbit": up_mbit, "source": source, "at": time.time()}
        if params:
            value["params"] = params
        self.store.put(node_id, "measured", value, source)
        self.store.save()
        return value

    def _set_notes(self, source: str, notes: dict[str, list[dict]]) -> None:
        """Replace every note of `source` with `notes`."""
        out = {k: [x for x in v if x["source"] != source] for k, v in self.notes.items()}
        for nid, items in notes.items():
            out.setdefault(nid, []).extend(items)
        self.notes = {k: v for k, v in out.items() if v}

    def _set_traffic(self, source: str, values: dict[str, dict]) -> None:
        for per in self.traffic.values():
            per.pop(source, None)
        for nid, v in values.items():
            self.traffic.setdefault(nid, {})[source] = v
        self.traffic = {k: v for k, v in self.traffic.items() if v}

    def _spawn(self, name: str, coro) -> None:
        t = self._tasks.get(name)
        if t and not t.done():
            coro.close()
            return
        task = asyncio.create_task(coro)
        self._tasks[name] = task

        def done(t: asyncio.Task) -> None:
            if not t.cancelled() and self.on_update:
                try:
                    self.on_update()
                except Exception:
                    log.exception("link speed update failed")

        task.add_done_callback(done)

    async def refresh(self, cfg: Config, status: dict[str, dict], client: httpx.AsyncClient,
                      secrets: Secrets | None = None, insecure: httpx.AsyncClient | None = None) -> None:
        if self.store.prune({n.id for n in cfg.nodes}):
            self.store.save()
        if not self.enabled:
            return
        secrets = secrets or Secrets()
        now = time.time()
        if now - self._host_at >= HOST_INTERVAL:
            self._host_at = now
            self._spawn("host", self._refresh_host(cfg, status))
        self._spawn("igd", self._refresh_igd(cfg, client))
        self._spawn("snmp", self._refresh_snmp(cfg, secrets.snmp_community or "public"))
        if now - self._truenas_at >= TRUENAS_INTERVAL:
            self._truenas_at = now
            self._spawn("truenas", self._refresh_truenas(cfg, secrets, client, insecure or client))
        if now - self._started >= ESTIMATE_FIRST_DELAY:
            self._spawn("estimate", self._refresh_estimates(cfg))

    async def close(self) -> None:
        for t in self._tasks.values():
            t.cancel()
        for t in self._tasks.values():
            try:
                await t
            except (asyncio.CancelledError, Exception):
                pass

    async def _refresh_host(self, cfg: Config, status: dict[str, dict]) -> None:
        try:
            # read again each time: the network may not have been up at start, or the address changed
            self.own = host_addresses() or self.own
            node = find_host_node(cfg, status, self.own)
            if not node:
                # e.g. right after start-up, before Tailscale answered: try again
                # next cycle instead of in HOST_INTERVAL (finding the node is cheap)
                self.diag["host"] = {"reason": "host_node_not_found", "params": {}}
                self._host_at = 0.0
                return
            res = await host_link()
            sources = ("host_wifi", "host_ethernet")
            for src in sources:  # one NIC at a time: Wi-Fi and cable never both
                self.store.drop_source("negotiated", src)
            if "mbit" in res:
                self.store.put(node, "negotiated", {"mbit": res["mbit"], "source": res["source"],
                                                    "at": time.time(), "params": res.get("params", {})},
                               res["source"])
                self.diag["host"] = {"reason": "ok", "params": {"node": node}}
            else:
                self.diag["host"] = {"reason": res["reason"], "params": res.get("params", {})}
            self.store.save()
        except Exception:
            log.exception("host link refresh failed")

    async def _refresh_igd(self, cfg: Config, client: httpx.AsyncClient) -> None:
        """Internet lines over UPnP: every router of the config that answers (also one
        in another location, reached over a routed network) and, as before, a router
        found by the multicast search that the config does not know by address."""
        try:
            now = time.time()
            routers = [n.address.strip() for n in cfg.nodes
                       if n.type in ("router", "modem5g") and n.parent and n.address
                       and not (n.link and n.link.mesh)  # a mesh node has no internet line of its own
                       and _is_ip(n.address.strip())]
            missing = [ip for ip in routers if ip not in self.igds]
            if (missing or not self.igds) and now - self._igd_search_at >= IGD_DISCOVER_INTERVAL:
                self._igd_search_at = now
                found, self._igd_reason = await find_igds(client, missing)
                for ip, igd in found.items():
                    self.igds.setdefault(ip, igd)
            # which node each router is: its own by address; one the config does not know
            # by address is the first exit router, unless that one answered by itself
            nodes: dict[str, str] = {}
            for ip in self.igds:
                node = node_with_address(cfg, ip)
                if node:
                    nodes[ip] = node
            fallback = router_node(cfg, None)
            for ip in list(self.igds):
                if ip in nodes:
                    continue
                if fallback and fallback not in nodes.values():
                    nodes[ip] = fallback
                else:
                    del self.igds[ip]
            notes: dict[str, list[dict]] = {}
            traffic: dict[str, dict] = {}
            negotiated: dict[str, dict] = {}
            failed = []
            for ip, igd in list(self.igds.items()):
                try:
                    res = await igd.read(client, now)
                except Exception:
                    failed.append(ip)
                    del self.igds[ip]  # search again later; its traffic goes with it:
                    continue           # the map shows it as "now", an old value must not stay
                node = nodes[ip]
                if res["notes"]:
                    notes[node] = res["notes"]
                if "traffic" in res:
                    traffic[node] = res["traffic"]
                if "negotiated" in res:
                    negotiated[node] = res["negotiated"]
            answered = {nodes[ip] for ip in self.igds}
            # why an internet line has no numbers: said at each exit router that gave none
            why = self._igd_reason or "upnp_not_found"
            broken = {nodes[ip] for ip in failed}
            for node in exit_routers(cfg):
                if node not in answered:
                    notes[node] = [{"source": "upnp", "reason": "upnp_error" if node in broken else why,
                                    "params": {}}]
            if self.igds:
                first = next(iter(self.igds))
                self.diag["upnp"] = {"reason": "ok", "params": {"router": first, "node": nodes[first],
                                                                "routers": len(self.igds)}}
            elif failed:
                self.diag["upnp"] = {"reason": "upnp_error", "params": {"router": failed[0]}}
            else:
                self.diag["upnp"] = {"reason": why, "params": {}}
            self._set_notes("upnp", notes)
            self._set_traffic("upnp", traffic)
            changed = self.store.drop_source("negotiated", "upnp_wan", set(negotiated))
            for node, value in negotiated.items():
                old = ((self.store.nodes.get(node) or {}).get("negotiated") or {}).get("upnp_wan") or {}
                self.store.put(node, "negotiated", value, "upnp_wan")
                changed = changed or old.get("mbit") != value["mbit"]
            if changed:
                self.store.save()
        except Exception:
            log.exception("UPnP refresh failed")

    async def _refresh_snmp(self, cfg: Config, community: str) -> None:
        try:
            links = snmp_links(cfg)
            nodes = cfg.node_map()
            notes: dict[str, list[dict]] = {}
            traffic: dict[str, dict] = {}
            seen: set[str] = set()
            changed = False
            by_switch: dict[str, list[tuple[str, str, bool]]] = {}
            for child, switch, port, out in links:
                by_switch.setdefault(switch, []).append((child, port, out))

            def note(child: str, reason: str, **params) -> None:
                notes.setdefault(child, []).append({"source": "snmp", "reason": reason, "params": params})

            for switch, items in by_switch.items():
                host = nodes[switch].address.strip()
                name = nodes[switch].name
                now = time.time()
                try:
                    cached = self._snmp_names.get(switch)
                    ports = {p for _, p, _ in items}
                    if not cached or now - cached[0] > SNMP_NAMES_INTERVAL:
                        names = {k: str(v) for k, v in snmp.column(
                            await snmp.walk(host, community, snmp.IF_NAME), snmp.IF_NAME).items()}
                        descrs = {k: str(v) for k, v in snmp.column(
                            await snmp.walk(host, community, snmp.IF_DESCR), snmp.IF_DESCR).items()}
                        cached = (now, names, descrs)
                        self._snmp_names[switch] = cached
                    index = {p: snmp.index_of(p, cached[1], cached[2]) for p in ports}
                    wanted = sorted({i for i in index.values() if i is not None})
                    values = await snmp.get(host, community, [o for i in wanted for o in snmp.port_oids(i)])
                except snmp.SnmpError as e:
                    for child, port, _ in items:
                        note(child, str(e), switch=name)
                    self._snmp_names.pop(switch, None)
                    continue
                now = time.time()
                for child, port, out in items:
                    idx = index.get(port)
                    if idx is None:
                        note(child, "snmp_port_not_found", switch=name, port=port)
                        continue
                    r = snmp.port_reading(values, idx)
                    params = {"switch": name, "port": cached[1].get(idx) or port}
                    if r["up"] is False:
                        note(child, "snmp_port_down", **params)
                    elif r["mbit"]:
                        seen.add(child)
                        old = ((self.store.nodes.get(child) or {}).get("negotiated") or {}).get("snmp") or {}
                        if old.get("mbit") != r["mbit"] or old.get("params") != params:
                            changed = True
                        self.store.put(child, "negotiated", {"mbit": r["mbit"], "source": "snmp", "at": now,
                                                             "params": params}, "snmp")
                    if r["in_octets"] is not None and r["out_octets"] is not None:
                        key = (switch, idx)
                        last = self._snmp_last.get(key)
                        self._snmp_last[key] = (now, r["in_octets"], r["out_octets"], r["bits"])
                        if last and now > last[0] and last[3] == r["bits"]:
                            din = octet_delta(last[1], r["in_octets"], r["bits"])
                            dout = octet_delta(last[2], r["out_octets"], r["bits"])
                            if din is not None and dout is not None:
                                dt = now - last[0]
                                to_child, from_child = (dout, din) if out else (din, dout)
                                traffic[child] = {"rx_mbit": round(to_child * 8 / dt / 1e6, 2),
                                                  "tx_mbit": round(from_child * 8 / dt / 1e6, 2),
                                                  "source": "snmp", "at": now,
                                                  "params": {**params, "seconds": round(dt)}}
            changed = self.store.drop_source("negotiated", "snmp", seen) or changed
            self._set_notes("snmp", notes)
            self._set_traffic("snmp", traffic)
            if links:
                bad = sum(len(v) for v in notes.values())
                self.diag["snmp"] = {"reason": "ok" if not bad else "snmp_partial",
                                     "params": {"links": len(links), "problems": bad}}
            if changed:
                self.store.save()
        except Exception:
            log.exception("SNMP refresh failed")

    async def _refresh_truenas(self, cfg: Config, secrets: Secrets, client: httpx.AsyncClient,
                               insecure: httpx.AsyncClient) -> None:
        try:
            targets = [n for n in cfg.nodes if n.parent and n.monitor and n.monitor.type == "truenas"]
            if not targets:
                return
            if not secrets.truenas_url or not secrets.truenas_key:
                self.diag["truenas"] = {"reason": "integration_not_configured", "params": {}}
                return
            verify = all(n.monitor.verify_tls for n in targets)
            notes: dict[str, list[dict]] = {}
            seen: set[str] = set()
            try:
                r = await (client if verify else insecure).get(
                    secrets.truenas_url.rstrip("/") + "/api/v2.0/interface", timeout=8,
                    headers={"Authorization": f"Bearer {secrets.truenas_key}"})
                r.raise_for_status()
                data = r.json()
            except Exception:
                self.diag["truenas"] = {"reason": "integration_unreachable", "params": {}}
                return
            for n in targets:
                res = parse_truenas_interfaces(data, (n.address or "").strip())
                if "mbit" in res:
                    seen.add(n.id)
                    self.store.put(n.id, "negotiated", {"mbit": res["mbit"], "source": "truenas",
                                                        "at": time.time(), "params": res["params"]}, "truenas")
                else:
                    notes[n.id] = [{"source": "truenas", "reason": res["reason"], "params": res.get("params", {})}]
            self.store.drop_source("negotiated", "truenas", seen)
            self._set_notes("truenas", notes)
            self.diag["truenas"] = {"reason": "ok", "params": {"nodes": sorted(seen)}}
            self.store.save()
        except Exception:
            log.exception("TrueNAS link refresh failed")

    async def measure_iperf3(self, node_id: str, host: str, exe: str | None = None) -> dict:
        """Both directions against `iperf3 -s` on the device: LuNetka → device is the
        device's download, `-R` its upload. One run at a time."""
        import shutil
        exe = exe or shutil.which("iperf3")
        if not exe:
            return {"reason": "iperf3_missing", "params": {}}
        if self._iperf.locked():
            return {"reason": "iperf3_busy", "params": {}}
        async with self._iperf:
            down = await run_iperf3(host, False, exe)
            if "reason" in down:
                return down
            up = await run_iperf3(host, True, exe)
        value = self.set_measured(node_id, down["mbit"], up.get("mbit"), "iperf3", {"host": host})
        return {"node": node_id, **value}

    def estimate_targets(self, cfg: Config) -> list[tuple[str, str]]:
        """(node id, host) of ICMP-ping-monitored nodes, except this machine."""
        out = []
        for n in cfg.nodes:
            m = n.monitor
            if not n.parent or not m or m.type != "ping" or m.port:
                continue
            if n.link and n.link.kind == "virtual":  # it has no line of its own to its host
                continue
            host = (m.target or n.address or "").strip()
            if host and host.lower() not in self.own:
                out.append((n.id, host))
        return out

    async def _refresh_estimates(self, cfg: Config) -> None:
        now = time.time()
        due = [(nid, h) for nid, h in self.estimate_targets(cfg)
               if now - self._estimate_at.get(nid, 0) >= ESTIMATE_INTERVAL]
        if not due:
            return
        sem = asyncio.Semaphore(ESTIMATE_CONCURRENCY)

        async def one(nid: str, host: str):
            async with sem:
                self._estimate_at[nid] = time.time()
                try:
                    res = estimate_bandwidth(await ping_samples(host))
                except Exception:
                    log.exception("ping estimate failed for %s", nid)
                    return
                self.store.put(nid, "estimate", {**res, "source": "ping_slope", "at": time.time()})

        await asyncio.gather(*(one(nid, h) for nid, h in due))
        self.store.save()
