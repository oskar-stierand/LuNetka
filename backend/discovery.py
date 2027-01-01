"""Finding devices to add to the map: a LAN scan and the Tailscale device list.

LAN scan (adapted from the earlier local-network-scanner project, made async
and dependency-free; nothing needs root):
  1. ping sweep of the subnet (bounded concurrency)
  2. ARP cache — also catches hosts that answer ARP but block ping
  3. UPnP/SSDP — friendly name, manufacturer, model
  4. per host: reverse DNS and a few TCP ports, used to guess the device type
  5. MAC vendor from the offline IEEE table (`oui.py`), also for the type guess
  6. Ubiquiti discovery (UDP 10001, unicast to live hosts only): name, MAC and
     model of UniFi / airMAX gear, also across routed or Tailscale subnets where
     ARP gives no MAC
  7. TP-Link discovery (UDP 20002, unicast to live hosts only): model, MAC and
     kind of Tapo / Kasa smart devices (plugs, bulbs, hubs, cameras)
No data leaves the local network (no MAC-vendor web lookups).
"""
from __future__ import annotations

import asyncio
import ipaddress
import json
import os
import re
import socket
import time
import uuid
from dataclasses import dataclass, field
from urllib.parse import urlparse

import httpx

from . import names, oui, parents, pollers

MIN_PREFIX = 22            # largest subnet we scan: /22 = 1022 hosts
PING_CONCURRENCY = 64
PORT_CONCURRENCY = 128
PING_TIMEOUT = 1.0
PORT_TIMEOUT = 0.4
SSDP_ADDR, SSDP_PORT, SSDP_WAIT = "239.255.255.250", 1900, 2.5
DESCRIPTION_MAX_BYTES = 64 * 1024
UNIFI_PORT = 10001
UNIFI_CONCURRENCY = 64
UNIFI_TIMEOUT = 1.2        # whole probe; the packet is sent twice within it
UNIFI_PROBE = b"\x01\x00\x00\x00"  # discovery v1 request
CLIENTS_TIMEOUT = 40       # reading every client list during a search
TPLINK_PORT = 20002
TPLINK_PROBE = bytes.fromhex("020000010000000000000000463cb5d3")  # TDP v2 header, empty body

# port → what it suggests (used for the type guess and shown as hints)
PROBE_PORTS = {
    22: "ssh", 80: "http", 443: "https", 445: "smb", 548: "afp", 554: "rtsp", 631: "ipp",
    1883: "mqtt", 2049: "nfs", 3389: "rdp", 5000: "dsm", 5001: "dsm-https", 8006: "proxmox",
    7000: "airplay", 8001: "samsung-tv", 8123: "home-assistant", 9100: "printer", 32400: "plex", 62078: "apple-device",
}


class SubnetError(ValueError):
    """Carries an issue code: subnet_invalid | subnet_not_private | subnet_too_large."""


def parse_subnet(text: str) -> ipaddress.IPv4Network:
    try:
        net = ipaddress.IPv4Network(str(text).strip(), strict=False)
    except (ValueError, TypeError):
        raise SubnetError("subnet_invalid") from None
    if not net.is_private or net.is_loopback or net.is_link_local:
        raise SubnetError("subnet_not_private")
    if net.prefixlen < MIN_PREFIX:
        raise SubnetError("subnet_too_large")
    return net


# ---------------------------------------------------------------- subnet suggestions
def local_ipv4() -> str | None:
    """The address this machine uses for outgoing traffic (no packet is sent)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.0.2.1", 9))  # TEST-NET-1; UDP connect only picks a route
        return s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()


def in_container() -> bool:
    return os.path.exists("/.dockerenv") or os.path.exists("/run/.containerenv")


def suggest_subnets(addresses: list[str]) -> dict:
    """Subnets worth scanning: /24 around router addresses from the config and around
    this machine's own address. `container_network` warns that LuNetka probably only
    sees a Docker bridge network."""
    out: list[dict] = []

    def add(ip: str | None, source: str):
        try:
            addr = ipaddress.IPv4Address(ip)
        except (ValueError, TypeError):
            return
        if not addr.is_private or addr.is_loopback:
            return
        net = str(ipaddress.IPv4Network(f"{addr}/24", strict=False))
        if all(o["subnet"] != net for o in out):
            out.append({"subnet": net, "source": source})

    for a in addresses:
        add(a, "config")
    own = local_ipv4()
    add(own, "this_host")
    container = bool(own) and in_container() and ipaddress.IPv4Address(own) in ipaddress.IPv4Network("172.16.0.0/12")
    return {"subnets": out, "container_network": container}


# ---------------------------------------------------------------- can this host see a subnet?
# The scan runs on the LuNetka host (the NAS), not in the browser. A network the
# browser's laptop is on (an office Wi-Fi) is often invisible from there: say so
# before scanning instead of returning an empty result with no explanation.
TEST_NET = "192.0.2.1"  # TEST-NET-1: the route to it is the default route


def route_source(ip: str) -> str | None:
    """The source address the kernel would use to reach `ip` (no packet is sent).
    Policy routing is included (Tailscale's subnet routes live in their own table)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect((ip, 9))
        return s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()


def parse_proc_route(text: str) -> list[ipaddress.IPv4Network]:
    """Non-default routes of Linux's main table (/proc/net/route: little-endian hex)."""
    out = []
    for line in text.splitlines()[1:]:
        f = line.split()
        if len(f) < 8:
            continue
        try:
            dest = ipaddress.IPv4Address(int(f[1], 16).to_bytes(4, "little"))
            mask = ipaddress.IPv4Address(int(f[7], 16).to_bytes(4, "little"))
            net = ipaddress.IPv4Network(f"{dest}/{mask}", strict=False)
        except ValueError:
            continue
        if net.prefixlen:
            out.append(net)
    return out


def host_routes() -> list[ipaddress.IPv4Network]:
    try:
        with open("/proc/net/route") as f:
            return parse_proc_route(f.read())
    except OSError:  # not Linux: the source-address test below still works
        return []


def subnet_reach(net: ipaddress.IPv4Network, source=None, routes=None, container: bool | None = None) -> dict:
    """Whether this host can see `net`: {reach, host}.
    reach = local (one of its own networks) | routed (a route leads there: a static
    route, a VPN, a Tailscale subnet router) | unreachable (only the default route,
    i.e. towards the internet, where a private network is not) | unknown.
    A router with its own route to the network (site-to-site VPN) is invisible from
    here, so `unreachable` is a warning, not a refusal."""
    source = source or route_source
    routes = host_routes() if routes is None else routes
    probe = str(net.network_address + 1) if net.num_addresses > 1 else str(net.network_address)
    src = source(probe)
    default = source(TEST_NET)
    host = default or src
    if src and ipaddress.IPv4Address(src) in net:
        return {"reach": "local", "host": src}
    if any(r.overlaps(net) for r in routes):
        return {"reach": "routed", "host": src or host}
    if src and default and src != default:  # another interface (VPN, tailscale0)
        return {"reach": "routed", "host": src}
    container = in_container() if container is None else container
    if container and host and ipaddress.IPv4Address(host) in ipaddress.IPv4Network("172.16.0.0/12"):
        return {"reach": "unknown", "host": host}  # Docker bridge: the container warning covers it
    if not src and not default:
        return {"reach": "unknown", "host": None}  # no network at all
    return {"reach": "unreachable", "host": host}


# ---------------------------------------------------------------- ARP cache
_MAC = re.compile(r"([0-9a-f]{1,2}(?::[0-9a-f]{1,2}){5})", re.I)


def _norm_mac(mac: str) -> str | None:
    parts = mac.lower().split(":")
    if len(parts) != 6:
        return None
    mac = ":".join(p.zfill(2) for p in parts)
    return None if mac in ("00:00:00:00:00:00", "ff:ff:ff:ff:ff:ff") else mac


def parse_proc_arp(text: str) -> dict[str, str]:
    """Linux /proc/net/arp → {ip: mac} (complete entries only)."""
    out = {}
    for line in text.splitlines()[1:]:
        cols = line.split()
        if len(cols) >= 4 and cols[2] != "0x0":
            mac = _norm_mac(cols[3])
            if mac:
                out[cols[0]] = mac
    return out


def parse_arp_an(text: str) -> dict[str, str]:
    """`arp -an` (macOS/BSD) → {ip: mac}: '? (192.168.0.1) at aa:bb:cc:dd:ee:ff on en0 …'."""
    out = {}
    for line in text.splitlines():
        m = re.search(r"\((\d+\.\d+\.\d+\.\d+)\) at (\S+)", line)
        if m and _MAC.fullmatch(m.group(2)):
            mac = _norm_mac(m.group(2))
            if mac:
                out[m.group(1)] = mac
    return out


async def read_arp_cache() -> dict[str, str]:
    if os.path.exists("/proc/net/arp"):
        try:
            with open("/proc/net/arp", encoding="utf-8") as f:
                return parse_proc_arp(f.read())
        except OSError:
            return {}
    try:
        proc = await asyncio.create_subprocess_exec(
            "arp", "-an", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        out, _ = await asyncio.wait_for(proc.communicate(), 5)
        return parse_arp_an(out.decode(errors="ignore"))
    except (OSError, asyncio.TimeoutError):
        return {}


# ---------------------------------------------------------------- SSDP / UPnP
def parse_ssdp_response(text: str) -> dict[str, str]:
    headers = {}
    for line in text.splitlines()[1:]:
        if ":" in line:
            k, _, v = line.partition(":")
            headers[k.strip().lower()] = v.strip()
    return headers


def _ssdp_search(wait: float) -> list[tuple[str, dict]]:
    msg = (f"M-SEARCH * HTTP/1.1\r\nHOST: {SSDP_ADDR}:{SSDP_PORT}\r\n"
           'MAN: "ssdp:discover"\r\nMX: 2\r\nST: ssdp:all\r\n\r\n').encode()
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
    sock.settimeout(0.5)
    found = []
    try:
        sock.sendto(msg, (SSDP_ADDR, SSDP_PORT))
        deadline = time.monotonic() + wait
        while time.monotonic() < deadline:
            try:
                data, addr = sock.recvfrom(8192)
            except socket.timeout:
                continue
            found.append((addr[0], parse_ssdp_response(data.decode(errors="ignore"))))
    except OSError:
        pass
    finally:
        sock.close()
    return found


_TAGS = ("friendlyName", "manufacturer", "modelName", "modelNumber", "deviceType")


def parse_description(xml: str) -> dict[str, str]:
    """Pick a few tags from a UPnP description (regex, so no XML entity expansion)."""
    out = {}
    for tag in _TAGS:
        m = re.search(rf"<{tag}>\s*([^<]{{1,200}}?)\s*</{tag}>", xml)
        if m:
            out[tag] = m.group(1).strip()
    return out


async def ssdp_devices(client: httpx.AsyncClient, wait: float = SSDP_WAIT) -> dict[str, dict]:
    """{ip: {server, friendlyName, manufacturer, modelName, deviceType}}"""
    responses = await asyncio.to_thread(_ssdp_search, wait)
    by_ip: dict[str, dict] = {}
    locations: dict[str, str] = {}
    for ip, h in responses:
        info = by_ip.setdefault(ip, {})
        if h.get("server") and "server" not in info:
            info["server"] = h["server"][:120]
        loc = h.get("location", "")
        u = urlparse(loc)
        # only fetch descriptions from the device that answered (no redirects elsewhere)
        if u.scheme in ("http", "https") and u.hostname == ip and ip not in locations:
            locations[ip] = loc

    async def fetch(ip: str, url: str):
        try:
            async with client.stream("GET", url, timeout=3) as r:
                if r.status_code != 200:
                    return
                body = b""
                async for chunk in r.aiter_bytes():
                    body += chunk
                    if len(body) > DESCRIPTION_MAX_BYTES:
                        break
            by_ip[ip].update(parse_description(body.decode(errors="ignore")))
        except Exception:
            pass

    await asyncio.gather(*(fetch(ip, url) for ip, url in locations.items()))
    return by_ip


# ---------------------------------------------------------------- Ubiquiti discovery
# UniFi and airMAX devices answer `01 00 00 00` on UDP 10001 with their identity:
# header (version 1, command, 2-byte payload length) and TLVs (1-byte type,
# 2-byte big-endian length, value). Sent unicast to hosts that already answered,
# so it works over routed and Tailscale subnet-router networks (no broadcast).
# Seen on the user's cottage network: a UAP-nanoHD offered only dropbear SSH and
# no ARP entry, but answered this with its name, MAC and model.
_UNIFI_TEXT = {0x03: "firmware", 0x0B: "hostname", 0x0C: "short_model",
               0x14: "model", 0x15: "model", 0x16: "version", 0x0D: "essid"}

# model prefix → device type (first match wins; checked on model, then short model)
UNIFI_TYPES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("router", ("UDM", "UDR", "UXG", "USG", "UCG", "UDW", "UX7", "UX-")),
    ("switch", ("USW", "US-", "US8", "US16", "US24", "US48", "USMINI", "USL", "USF", "USC")),
    ("ap", ("UAP", "U6", "U7", "UAL", "UAE", "UWB", "UK-")),
)


def _mac_str(b: bytes) -> str | None:
    return _norm_mac(":".join(f"{x:02x}" for x in b)) if len(b) == 6 else None


def parse_unifi_reply(data: bytes) -> dict | None:
    """A discovery v1 reply → {mac, ips, macs, hostname, model, short_model, firmware,
    version, uptime}; None if it is not one. A truncated TLV ends the parse (what was
    read before it is kept); unknown types are skipped."""
    if len(data) < 4 or data[0] != 1 or data[1] != 0:
        return None
    size = int.from_bytes(data[2:4], "big")
    body = data[4:4 + size]
    out: dict = {"ips": [], "macs": []}
    i = 0
    while i + 3 <= len(body):
        t, n = body[i], int.from_bytes(body[i + 1:i + 3], "big")
        v = body[i + 3:i + 3 + n]
        if len(v) < n:
            break
        i += 3 + n
        if t == 0x01:
            if mac := _mac_str(v):
                out.setdefault("hwaddr", mac)
        elif t == 0x02 and n == 10:
            mac = _mac_str(v[:6])
            ip = str(ipaddress.IPv4Address(v[6:]))
            if mac and mac not in out["macs"]:
                out["macs"].append(mac)
            if ip not in out["ips"]:
                out["ips"].append(ip)
            out.setdefault("pairs", []).append((mac, ip))
        elif t == 0x0A and n == 4:
            out["uptime"] = int.from_bytes(v, "big")
        elif t in _UNIFI_TEXT:
            text = v.decode("utf-8", errors="replace").strip("\x00 ").strip()
            if text:
                out.setdefault(_UNIFI_TEXT[t], text[:80])
    known = set(out) - {"ips", "macs", "pairs"}
    if not known and not out["macs"]:
        return None  # a header with nothing useful in it
    return out


def unifi_mac(info: dict, ip: str) -> str | None:
    """The MAC of the interface that has `ip`, else the device's hardware address."""
    for mac, addr in info.get("pairs", []):
        if addr == ip and mac:
            return mac
    return info.get("hwaddr") or (info.get("macs") or [None])[0]


def unifi_summary(info: dict) -> dict:
    """What a UniFi reply says about the device, as data (no text): model, short
    model, hostname, firmware, uptime in seconds. Shared by the LAN scan result and
    the `unifi` check's status params."""
    return {k: info[k] for k in ("model", "short_model", "hostname", "firmware", "uptime") if info.get(k) is not None}


def unifi_type(info: dict) -> str | None:
    for text in (info.get("model"), info.get("short_model")):
        t = (text or "").upper()
        for kind, prefixes in UNIFI_TYPES:
            if t.startswith(prefixes):
                return kind
    return None


class _ReplyProtocol(asyncio.DatagramProtocol):
    def __init__(self):
        self.reply: asyncio.Future = asyncio.get_running_loop().create_future()

    def datagram_received(self, data, addr):
        if not self.reply.done():
            self.reply.set_result(data)

    def error_received(self, exc):  # ICMP port unreachable: nothing listens there
        if not self.reply.done():
            self.reply.set_result(None)


async def udp_exchange(ip: str, port: int, payload: bytes, timeout: float) -> tuple[bytes | None, float | None]:
    """Send `payload` to ip:port (connected socket: only that host's reply counts),
    resend once halfway through → (the first reply, its round trip in ms, timed from
    the send that was answered), or (None, None) (timeout, port closed)."""
    loop = asyncio.get_running_loop()
    try:
        transport, proto = await loop.create_datagram_endpoint(_ReplyProtocol, remote_addr=(ip, port))
    except OSError:
        return None, None
    try:
        for _ in range(2):  # UDP: one resend halfway through
            sent = time.perf_counter()
            transport.sendto(payload)
            try:
                data = await asyncio.wait_for(asyncio.shield(proto.reply), timeout / 2)
            except asyncio.TimeoutError:
                continue
            return (data, round((time.perf_counter() - sent) * 1000, 1)) if data else (None, None)
        return None, None
    finally:
        transport.close()


async def udp_query(ip: str, port: int, payload: bytes, timeout: float,
                    sem: asyncio.Semaphore | None = None) -> bytes | None:
    """`udp_exchange` without the timing, optionally bounded by `sem`: the reply or None."""
    if sem is None:
        return (await udp_exchange(ip, port, payload, timeout))[0]
    async with sem:
        return (await udp_exchange(ip, port, payload, timeout))[0]


async def unifi_request(ip: str, timeout: float = UNIFI_TIMEOUT,
                        port: int = UNIFI_PORT) -> tuple[dict | None, float | None]:
    """Ask one host for its Ubiquiti identity → (parsed reply, round trip in ms);
    (None, None) when it does not answer or the reply does not parse. Used by the
    `unifi` check (pollers.poll_unifi); the LAN scan uses `unifi_probe`."""
    data, rtt = await udp_exchange(ip, port, UNIFI_PROBE, timeout)
    info = parse_unifi_reply(data) if data else None
    return (info, rtt) if info else (None, None)


async def unifi_probe(ip: str, sem: asyncio.Semaphore | None = None,
                      timeout: float = UNIFI_TIMEOUT, port: int = UNIFI_PORT) -> dict | None:
    """Ask one host for its Ubiquiti identity; None when it does not answer."""
    data = await udp_query(ip, port, UNIFI_PROBE, timeout, sem)
    return parse_unifi_reply(data) if data else None


# ---------------------------------------------------------------- TP-Link (Tapo / Kasa) discovery
# Tapo and newer Kasa devices answer a 16-byte TDP header on UDP 20002 (the query
# python-kasa used before it added an RSA key) with a 16-byte header and JSON:
# device_type (SMART.TAPOPLUG …), device_model ("P110(FR)"), mac ("78-8C-B5-…"),
# ip. The device's own name (nickname) needs a login, so it is not here.
# Seen on the user's cottage network: three P110 / P110M plugs that showed only
# port 80 answered this over the Tailscale subnet router.
TPLINK_MAX_JSON = 8 * 1024

# device_type suffix → LuNetka type (no smart-plug type: plugs, bulbs, cameras → other)
TPLINK_TYPES = {"HUB": "hub"}


def parse_tplink_reply(data: bytes) -> dict | None:
    """A TDP reply → {brand, kind, model, mac, ip}; None if it is not one."""
    if len(data) < 16 or data[0] != 2:
        return None
    size = int.from_bytes(data[4:6], "big")
    body = data[16:16 + size]
    if not body or size > TPLINK_MAX_JSON or len(body) < size:
        return None
    try:
        msg = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    res = msg.get("result") if isinstance(msg, dict) else None
    if not isinstance(res, dict) or msg.get("error_code", 0) != 0:
        return None
    dtype = str(res.get("device_type") or "").upper()   # SMART.TAPOPLUG, IOT.SMARTPLUGSWITCH …
    model = str(res.get("device_model") or "").strip()[:40]
    if not dtype and not model:
        return None
    kind = dtype.rsplit(".", 1)[-1]                      # TAPOPLUG
    brand = "Tapo" if "TAPO" in kind else "Kasa" if ("KASA" in kind or dtype.startswith("IOT.")) else None
    mac = _norm_mac(str(res.get("mac") or "").replace("-", ":"))
    ip = res.get("ip")
    try:
        ip = str(ipaddress.IPv4Address(ip))
    except (ValueError, TypeError):
        ip = None
    family = next((t for suffix, t in TPLINK_TYPES.items() if kind.endswith(suffix)), None)
    return {"brand": brand, "device_type": dtype or None, "model": model or None, "mac": mac, "ip": ip,
            "type": family}


def tplink_name(info: dict, ip: str) -> str:
    """"Tapo P110 .4": the model without its region, plus the last octet, since a
    home often has several identical plugs."""
    base = re.sub(r"\(.*?\)$", "", info.get("model") or "").strip()
    label = " ".join(x for x in (info.get("brand") or "TP-Link", base) if x)
    return f"{label} .{ip.rsplit('.', 1)[-1]}"


async def tplink_probe(ip: str, sem: asyncio.Semaphore | None = None,
                       timeout: float = UNIFI_TIMEOUT, port: int = TPLINK_PORT) -> dict | None:
    """Ask one host for its TP-Link smart-device identity; None when it does not answer."""
    data = await udp_query(ip, port, TPLINK_PROBE, timeout, sem)
    return parse_tplink_reply(data) if data else None


# ---------------------------------------------------------------- per-host details
async def open_ports(ip: str, sem: asyncio.Semaphore) -> list[int]:
    async def one(port: int):
        async with sem:
            ok, _ = await pollers._tcp_ping(ip, port, PORT_TIMEOUT)
            return port if ok else None
    return sorted(p for p in await asyncio.gather(*(one(p) for p in PROBE_PORTS)) if p)


async def reverse_dns(ip: str) -> str | None:
    try:
        name = (await asyncio.wait_for(asyncio.to_thread(socket.gethostbyaddr, ip), 2))[0]
    except (OSError, asyncio.TimeoutError):
        return None
    return name.rstrip(".") or None


def short_hostname(name: str | None) -> str | None:
    if not name:
        return None
    first = name.split(".")[0]
    return None if re.fullmatch(r"[\d-]+", first) else first


def guess_type(ip: str, ports: list[int], ssdp: dict, hostname: str | None, gateway: str | None,
               mac: str | None = None) -> str:
    """Best guess for the device type; the user can always change it. The MAC
    vendor decides only for vendors that make one kind of thing (Synology →
    NAS) or when nothing else gave a hint; a random MAC means a phone/laptop."""
    vendor = oui.vendor(mac)
    text = " ".join([ssdp.get("deviceType", ""), ssdp.get("manufacturer", ""), ssdp.get("modelName", ""),
                     ssdp.get("friendlyName", ""), ssdp.get("server", ""), hostname or ""]).lower()
    p = set(ports)
    if ip == gateway or "internetgatewaydevice" in text:
        return "router"
    if virtual := oui.virtual_type(mac):
        return virtual
    by_vendor = oui.vendor_type(vendor)
    if by_vendor in ("nas", "pi", "ap"):
        return by_vendor
    guess = _guess_from_services(text, p)
    if guess == "other":
        airplay = 5000 in p or 7000 in p
        # random Wi-Fi address, or an Apple device: a Mac receives AirPlay
        # without the lockdown port (that case is handled above)
        if oui.is_private(mac) or by_vendor == "phone":
            return "laptop" if airplay else "phone"
        if by_vendor:
            return by_vendor
    return guess


def _guess_from_services(text: str, p: set[int]) -> str:
    if 8123 in p or "homeassistant" in text or "home assistant" in text:
        return "pi"
    if "accesspoint" in text or "unifi" in text:
        return "ap"
    if any(k in text for k in ("truenas", "synology", "qnap", "diskstation")):
        return "nas"
    # streaming boxes first (an Apple TV is not a TV set), then TVs: DLNA
    # renderers, smart-TV brands, Samsung's remote API port
    if any(k in text for k in ("apple tv", "appletv", "chromecast", "roku", "fire tv", "firetv", "shield")):
        return "streamer"
    if 8001 in p or any(k in text for k in (
            "mediarenderer", "[tv]", "smart tv", "smarttv", "android tv", "bravia", "webos", "tizen")):
        return "tv"
    # 9100 is also Prometheus' node_exporter and 631 CUPS: a computer with both has SSH as well
    if any(k in text for k in (":printer:", "laserjet", "officejet", "deskjet")) or {631, 9100} <= p and 22 not in p:
        return "printer"
    if 62078 in p:  # Apple lockdown port: iPhone / iPad / Apple TV
        if "mac" in text:
            return "laptop"
        # an Apple TV also receives AirPlay (5000/7000), an iPhone does not
        # (seen on the user's network: Apple TV = 5000 + 62078)
        return "streamer" if 5000 in p or 7000 in p else "phone"
    if any(k in text for k in ("iphone", "ipad", "android")):
        return "phone"
    if any(k in text for k in ("macbook", "laptop")):
        return "laptop"
    # 5000 alone is also AirPlay on Macs, so only 5001 (DSM over HTTPS) or NFS counts
    if 5001 in p or (2049 in p and 3389 not in p):
        return "nas"
    if 8006 in p or 32400 in p:
        return "server"
    if 3389 in p:
        return "desktop"
    if 445 in p and (80 in p or 443 in p):
        return "nas"
    if 22 in p:
        return "server"
    return "other"


def known_names(ip: str, hostname: str | None, ssdp: dict, ubnt: dict | None, tp: dict | None,
                vendor: str | None) -> list[tuple[str, str]]:
    """[(source, name)] for names.rank, from everything but the name probes."""
    info = ssdp if not (ubnt or tp) else {}  # UniFi / TP-Link know their own model better
    return [(source, name) for source, name in (
        ("dns", short_hostname(hostname)),
        ("upnp", ssdp.get("friendlyName")),
        ("unifi", (ubnt or {}).get("hostname")),
        ("tplink", tplink_name(tp, ip) if tp else None),
        ("model", " ".join(x for x in (info.get("manufacturer") or (ubnt and "Ubiquiti"),
                                       info.get("modelName") or (ubnt or {}).get("model")
                                       or (ubnt or {}).get("short_model")) if x)),
        # "Ubiquiti .23": tells two devices of one vendor apart
        ("vendor", f"{vendor[:24].strip()} .{ip.rsplit('.', 1)[-1]}" if vendor else None),
    ) if name]


# ---------------------------------------------------------------- scan job
@dataclass
class ScanJob:
    subnet: str
    gateway: str | None = None
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    state: str = "running"          # running | done | error
    phase: str = "ping"             # ping | ssdp | details | clients | done
    done: int = 0
    total: int = 0
    results: list[dict] = field(default_factory=list)
    error: str | None = None        # issue code: subnet_* | scan_failed
    warning: dict | None = None     # Issue subnet_unreachable: LuNetka has no way into the network
    detail: str | None = None
    nodes: list[dict] = field(default_factory=list)    # the map's nodes, for the parent suggestions
    sources: list[dict] = field(default_factory=list)  # client lists read: [{source, reason, params, at}]
    started: float = field(default_factory=time.time)
    finished: float | None = None

    def view(self) -> dict:
        return {"id": self.id, "subnet": self.subnet, "state": self.state, "phase": self.phase,
                "done": self.done, "total": self.total, "results": self.results, "error": self.error, "detail": self.detail,
                "warning": self.warning, "sources": self.sources,
                "seconds": round((self.finished or time.time()) - self.started, 1)}


async def run_lan_scan(job: ScanJob, ping=None, arp=None, ssdp=None, details=None, unifi=None,
                       tplink=None, clients=None, name_probe=None, community: str | None = None) -> None:
    """Fill `job` in place. The steps can be swapped out (tests); with `details`
    swapped out and no `unifi` / `tplink` / `name_probe`, nothing is sent to the hosts.
    `community`: the user's SNMP community, for devices on the map with SNMP on.
    `clients`: async () → (sightings, source statuses) from the client lists
    (backend/clients.py); the results then carry a suggested parent (parents.py)."""
    ping = ping or (lambda ip: pollers._icmp_ping(ip, PING_TIMEOUT))
    arp = arp or read_arp_cache
    unifi_sem = asyncio.Semaphore(UNIFI_CONCURRENCY)
    if unifi is None and details is None:
        unifi = lambda ip: unifi_probe(ip, unifi_sem)  # noqa: E731
    tplink_sem = asyncio.Semaphore(UNIFI_CONCURRENCY)
    if tplink is None and details is None:
        tplink = lambda ip: tplink_probe(ip, tplink_sem)  # noqa: E731
    if name_probe is None and details is None:
        def name_probe(ips):
            own = route_source(ips[0]) if ips else None
            local = own if own and ipaddress.IPv4Address(own) in parse_subnet(job.subnet) else None
            return names.probe(ips, udp_query, local, {n["address"]: community for n in job.nodes
                                                       if community and n.get("snmp") and n.get("address")})
    try:
        net = parse_subnet(job.subnet)
        hosts = [str(h) for h in net.hosts()]
        job.total = len(hosts)
        sem = asyncio.Semaphore(PING_CONCURRENCY)
        alive: dict[str, dict] = {}

        async def sweep(ip: str):
            async with sem:
                ok, lat = await ping(ip)
            job.done += 1
            if ok:
                alive[ip] = {"latency_ms": lat, "pinged": True}

        async with httpx.AsyncClient() as client:
            ssdp_task = asyncio.create_task(ssdp(client) if ssdp else ssdp_devices(client))
            await asyncio.gather(*(sweep(ip) for ip in hosts))
            job.phase = "ssdp"
            arp_table = await arp()
            upnp = await ssdp_task

        in_net = lambda ip: ipaddress.IPv4Address(ip) in net  # noqa: E731
        for ip in list(arp_table) + list(upnp):
            if in_net(ip):
                alive.setdefault(ip, {"latency_ms": None, "pinged": False})

        job.phase = "details"
        job.done, job.total = 0, len(alive)
        port_sem = asyncio.Semaphore(PORT_CONCURRENCY)

        identified: set[str] = set()

        async def no_unifi():
            return None

        async def describe(ip: str):
            ubnt_call = unifi(ip) if unifi else no_unifi()
            tp_call = tplink(ip) if tplink else no_unifi()
            if details:
                (ports, hostname), ubnt, tp = await asyncio.gather(details(ip), ubnt_call, tp_call)
            else:
                ports, hostname, ubnt, tp = await asyncio.gather(
                    open_ports(ip, port_sem), reverse_dns(ip), ubnt_call, tp_call)
            info = own_info = upnp.get(ip, {})
            mac = arp_table.get(ip)
            if ubnt:  # UniFi identity: fills in what ARP and UPnP did not give
                mac = mac or unifi_mac(ubnt, ip)
                info = {"friendlyName": ubnt.get("hostname"), "manufacturer": "Ubiquiti",
                        "modelName": ubnt.get("model") or ubnt.get("short_model")} | \
                    {k: v for k, v in info.items() if v}
                info = {k: v for k, v in info.items() if v}
            if tp and not ubnt:  # Tapo / Kasa identity
                mac = mac or tp.get("mac")
                info = {"friendlyName": tplink_name(tp, ip), "manufacturer": "TP-Link",
                        "modelName": tp.get("model")} | {k: v for k, v in info.items() if v}
                info = {k: v for k, v in info.items() if v}
            vendor = oui.vendor(mac) or ("Ubiquiti" if ubnt else "TP-Link" if tp else None)
            kind = guess_type(ip, ports, info, hostname, job.gateway, mac)
            if ubnt and ip != job.gateway:
                kind = unifi_type(ubnt) or kind
            elif tp and ip != job.gateway:
                # the TP-Link vendor would otherwise say router/AP; a plug is not one
                kind = tp.get("type") or "other"
            if ubnt or tp:
                identified.add(ip)
            job.done += 1
            r = {
                "ip": ip,
                "mac": mac,
                "vendor": vendor,
                "private_mac": oui.is_private(mac),
                "hostname": hostname,
                "names": [],  # what each source calls it, the best first (names.py)
                "type": kind,
                "manufacturer": info.get("manufacturer") or vendor,
                "model": " ".join(x for x in (info.get("modelName"), info.get("modelNumber")) if x) or None,
                "ports": ports,
                "latency_ms": alive[ip]["latency_ms"],
                "answers_ping": alive[ip]["pinged"],
                # answered UniFi discovery: the UI shows firmware and uptime and proposes the `unifi` check
                "unifi": unifi_summary(ubnt) if ubnt else None,
            }
            names.apply(r, known_names(ip, hostname, own_info, ubnt, tp, vendor))
            return r

        async def no_names():
            return {}, {}

        (asked, types), *results = await asyncio.gather(
            name_probe(list(alive)) if name_probe else no_names(), *(describe(ip) for ip in alive))
        for r in results:
            names.apply(r, asked.get(r["ip"], []))
            kind, sure = types.get(r["ip"], (None, False))
            # the gateway, UniFi and TP-Link devices said themselves what they are
            if kind and r["ip"] != job.gateway and r["ip"] not in identified and (sure or r["type"] == "other"):
                r["type"] = kind
        sightings: list[dict] = []
        if clients:
            job.phase = "clients"
            try:
                sightings, job.sources = await asyncio.wait_for(clients(), CLIENTS_TIMEOUT)
            except Exception:  # the scan itself is still worth showing
                sightings = []
        results = parents.suggest(results, job.nodes, sightings, job.gateway, net)
        job.results = sorted(results, key=lambda r: ipaddress.IPv4Address(r["ip"]))
        job.state, job.phase = "done", "done"
    except SubnetError as e:
        job.state, job.error = "error", str(e)
    except Exception as e:  # never leave a job hanging in "running"
        job.state, job.error, job.detail = "error", "scan_failed", str(e)[:200]
    finally:
        job.finished = time.time()


# ---------------------------------------------------------------- Tailscale
def guess_tailscale_type(os_name: str, hostname: str) -> str:
    o, h = (os_name or "").lower(), (hostname or "").lower()
    if "truenas" in h or re.search(r"\bnas\b", h):
        return "nas"
    if "homeassistant" in h or "home-assistant" in h:
        return "pi"
    if o in ("ios", "android"):
        return "phone"
    if o == "macos":
        return "laptop"
    if o == "windows":
        return "desktop"
    if o in ("linux", "freebsd", "openbsd"):
        return "server"
    return "other"


def tailscale_devices(ts: pollers.TailscaleCache) -> list[dict]:
    out = []
    for d in ts.devices:
        ipv4 = next((ip for ip in d["ips"] if ":" not in ip), d["ips"][0] if d["ips"] else None)
        name = d["name"]
        if name.lower() in ("", "localhost") and d["dns"]:  # iOS often reports "localhost"
            name = d["dns"].split(".")[0]
        out.append({
            "name": name, "hostname": d["dns"], "ip": ipv4, "os": d["os"],
            "online": d["online"], "self": d["self"],
            "type": guess_tailscale_type(d["os"], name),
        })
    return sorted(out, key=lambda x: (not x["self"], x["name"].lower()))


__all__ = ["ScanJob", "SubnetError", "parse_subnet", "run_lan_scan", "suggest_subnets", "tailscale_devices",
           "subnet_reach", "parse_proc_route",
           "guess_type", "guess_tailscale_type", "parse_proc_arp", "parse_arp_an", "parse_description",
           "parse_unifi_reply", "unifi_probe", "unifi_request", "unifi_summary", "unifi_type",
           "parse_tplink_reply", "tplink_probe", "udp_exchange", "udp_query"]
