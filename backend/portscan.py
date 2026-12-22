"""Open-port scan of one device, started by the admin from the device drawer.

1. TCP connect scan (pure asyncio, no nmap, no root): the common ports or all
   1–65535, bounded concurrency and short timeouts.
2. For each open port, find out what listens there: a well-known service name,
   the greeting the service sends by itself (SSH version, FTP/SMTP banner), the
   TLS certificate (who it is for, who issued it, when it expires) and for web
   servers the status, `Server` header, page title, redirect target and the
   login realm. Known applications (Home Assistant, TrueNAS, Proxmox, …) are
   recognised from those texts and sent as codes.
3. The last scan of each device is kept in `<DATA_DIR>/ports.json` (runtime
   data, like links.json), and a new scan reports which ports are new and
   which closed since then.

Only private, loopback, link-local and Tailscale (100.64.0.0/10) addresses may
be scanned, and only one scan runs at a time. The scan is visible to the
target (firewalls may log it).
"""
from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import json
import os
import re
import socket
import ssl
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import httpx

MODES = ("common", "full")
CONNECT_TIMEOUT = {"common": 0.8, "full": 0.5}
MAX_CONCURRENCY = 256
IDENTIFY_CONCURRENCY = 8
BANNER_WAIT = 1.2
TLS_TIMEOUT = 2.5
HTTP_TIMEOUT = 4.0
HTTP_MAX_BYTES = 64 * 1024
MAX_OPEN = 300          # more open ports than this: something answers everything (stop identifying)
TAILNET = ipaddress.ip_network("100.64.0.0/10")
SIX_TO_FOUR = ipaddress.ip_network("2002::/16")

# port → service name (also the list scanned in "common" mode)
SERVICES = {
    21: "ftp", 22: "ssh", 23: "telnet", 25: "smtp", 53: "dns", 80: "http", 81: "http", 88: "kerberos",
    110: "pop3", 111: "rpcbind", 135: "msrpc", 139: "netbios", 143: "imap", 389: "ldap", 443: "https",
    445: "smb", 465: "smtps", 515: "lpd", 548: "afp", 554: "rtsp", 587: "smtp", 631: "ipp", 636: "ldaps",
    853: "dns-over-tls", 873: "rsync", 993: "imaps", 995: "pop3s", 1080: "socks", 1194: "openvpn",
    1400: "sonos", 1433: "mssql", 1880: "node-red", 1883: "mqtt", 1900: "upnp", 2049: "nfs",
    2375: "docker", 2376: "docker-tls", 3000: "http", 3001: "http", 3128: "http-proxy", 3306: "mysql",
    3389: "rdp", 3493: "nut", 4443: "https", 5000: "http", 5001: "https", 5060: "sip", 5222: "xmpp",
    5355: "llmnr", 5357: "wsd", 5432: "postgresql", 5555: "adb", 5601: "http", 5900: "vnc", 6052: "http", 6379: "redis",
    6443: "kubernetes", 7000: "airplay", 7443: "https", 7878: "http", 8000: "http", 8001: "http",
    8006: "https", 8007: "https", 8008: "http", 8009: "chromecast", 8080: "http", 8081: "http",
    8083: "http", 8086: "influxdb", 8088: "http", 8089: "http", 8090: "http", 8096: "http", 8123: "http",
    8181: "http", 8200: "http", 8291: "winbox", 8384: "http", 8443: "https", 8448: "matrix",
    8686: "http", 8728: "routeros-api", 8880: "http", 8888: "http", 8920: "https", 8989: "http",
    9000: "http", 9001: "http", 9090: "http", 9091: "http", 9100: "jetdirect", 9200: "http",
    9443: "https", 9696: "http", 10000: "http", 11211: "memcached", 18555: "webrtc", 25565: "minecraft", 27017: "mongodb",
    32400: "http", 49152: "upnp", 62078: "apple-lockdown",
}
COMMON_PORTS = tuple(sorted(SERVICES))
# ports where we send no-wait probes right away (a web server never greets first)
# raw print ports: whatever is written to them comes out on paper (nmap skips them too)
NO_PROBE_PORTS = {515, *range(9100, 9108)}
WEB_PORTS = {p for p, s in SERVICES.items() if s in ("http", "https", "http-proxy")}
# a port alone is a strong hint when nothing else identified the application
PORT_APPS = {8123: "home_assistant", 8006: "proxmox", 8007: "proxmox_backup", 32400: "plex", 8096: "jellyfin",
             1880: "node_red", 6052: "esphome", 8384: "syncthing", 9091: "transmission", 8989: "sonarr",
             7878: "radarr", 9696: "prowlarr", 8686: "lidarr", 18555: "go2rtc"}

# (app code, needles) — first match wins, so specific before generic
APPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    # Tailscale's whois page names the device that asks ("Your device is
    # truenas"), so it must win before that name is taken for an app
    ("tailscale", ("this is my tailscale device",)),
    ("home_assistant", ("home assistant", "home-assistant")),
    ("proxmox_backup", ("proxmox backup server",)),
    ("proxmox", ("proxmox",)),
    ("truenas", ("truenas", "freenas", "ixsystems")),
    ("synology", ("synology", "diskstation")),
    ("qnap", ("qnap",)),
    ("unraid", ("unraid",)),
    ("openmediavault", ("openmediavault",)),
    ("plex", ("plex media server", "x-plex", "plex web")),
    ("jellyfin", ("jellyfin",)),
    ("emby", ("emby",)),
    ("pihole", ("pi-hole", "pihole")),
    ("adguard", ("adguard",)),
    ("portainer", ("portainer",)),
    ("unifi", ("unifi",)),
    ("omada", ("omada",)),
    ("mikrotik", ("routeros", "mikrotik")),
    ("opnsense", ("opnsense",)),
    ("pfsense", ("pfsense",)),
    ("openwrt", ("openwrt", "luci-static")),
    ("fritzbox", ("fritz!box", "fritzbox")),
    ("tplink", ("tp-link", "tplink")),  # certificate "tplinkwifi.net", Server "TP-LINK/…"
    ("asuswrt", ("asuswrt", "asus router")),
    ("grafana", ("grafana",)),
    ("prometheus", ("prometheus",)),
    ("node_red", ("node-red",)),
    ("esphome", ("esphome",)),
    ("zigbee2mqtt", ("zigbee2mqtt",)),
    ("frigate", ("frigate",)),
    ("octoprint", ("octoprint",)),
    ("nextcloud", ("nextcloud",)),
    ("immich", ("immich",)),
    ("vaultwarden", ("vaultwarden", "bitwarden")),
    ("uptime_kuma", ("uptime kuma",)),
    ("nginx_proxy_manager", ("nginx proxy manager",)),
    ("traefik", ("traefik",)),
    ("cockpit", ("cockpit",)),
    ("webmin", ("webmin",)),
    ("syncthing", ("syncthing",)),
    ("qbittorrent", ("qbittorrent",)),
    ("transmission", ("transmission web", "x-transmission-session-id")),
    ("sonarr", ("sonarr",)),
    ("radarr", ("radarr",)),
    ("prowlarr", ("prowlarr",)),
    ("lidarr", ("lidarr",)),
    ("cups", ("cups",)),
    ("lunetka", ("lunetka",)),
)


class TargetError(ValueError):
    """Carries an issue code: port_scan_no_address | port_scan_unresolved | port_scan_not_private."""


def service_name(port: int) -> str | None:
    if port in SERVICES:
        return SERVICES[port]
    with contextlib.suppress(OSError):
        return socket.getservbyport(port, "tcp")
    return None


def allowed_ip(ip: str) -> bool:
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    a = getattr(a, "ipv4_mapped", None) or a   # ::ffff:8.8.8.8 is 8.8.8.8
    if a.version == 6 and a in SIX_TO_FOUR:    # 2002::/16 wraps a public IPv4 address
        return False
    if a.is_multicast or a.is_unspecified or str(a) == "255.255.255.255":
        return False
    return a.is_private or a.is_loopback or a.is_link_local or (a.version == 4 and a in TAILNET)


async def resolve_target(host: str | None) -> str:
    """The IP to scan for a node's address (or Tailscale name). Every address the
    name resolves to must be allowed, so a name cannot point the scan outside."""
    host = (host or "").strip()
    if not host:
        raise TargetError("port_scan_no_address")
    try:
        ipaddress.ip_address(host)
        ips = [host]
    except ValueError:
        try:
            infos = await asyncio.wait_for(
                asyncio.to_thread(socket.getaddrinfo, host, None, 0, socket.SOCK_STREAM), 5)
        except (OSError, asyncio.TimeoutError):
            raise TargetError("port_scan_unresolved") from None
        ips = list(dict.fromkeys(i[4][0] for i in infos))
        ips.sort(key=lambda ip: ":" in ip)  # IPv4 first
    if not ips:
        raise TargetError("port_scan_unresolved")
    if not all(allowed_ip(ip) for ip in ips):
        raise TargetError("port_scan_not_private")
    return ips[0]


def concurrency() -> int:
    """Stay well below the open-file limit (macOS shells default to 256)."""
    try:
        import resource
        soft = resource.getrlimit(resource.RLIMIT_NOFILE)[0]
        if soft == resource.RLIM_INFINITY or soft < 0:
            soft = 1 << 16
    except (ImportError, OSError, ValueError):
        soft = 1024
    return max(16, min(MAX_CONCURRENCY, (soft - 64) // 2))


# ---------------------------------------------------------------- probes
async def _connect(ip: str, port: int, timeout: float) -> bool:
    try:
        _, w = await asyncio.wait_for(asyncio.open_connection(ip, port), timeout)
    except (OSError, asyncio.TimeoutError):
        return False
    w.close()
    with contextlib.suppress(Exception):
        await asyncio.wait_for(w.wait_closed(), 1)
    return True


def clean_banner(data: bytes) -> str | None:
    """First readable line of what a service sent, or None for binary data."""
    text = data.decode("utf-8", errors="replace")
    line = next((x.strip() for x in text.splitlines() if x.strip()), "")
    if not line:
        return None
    printable = sum(ch.isprintable() for ch in line) / len(line)
    return line[:160] if printable > 0.9 else None


async def read_banner(ip: str, port: int, wait: float = BANNER_WAIT) -> str | None:
    try:
        r, w = await asyncio.wait_for(asyncio.open_connection(ip, port), 2)
    except (OSError, asyncio.TimeoutError):
        return None
    try:
        data = await asyncio.wait_for(r.read(512), wait)
    except (OSError, asyncio.TimeoutError):
        data = b""
    finally:
        w.close()
        with contextlib.suppress(Exception):
            await asyncio.wait_for(w.wait_closed(), 1)
    return clean_banner(data) if data else None


def _name(rdn_seq, key: str) -> str | None:
    for rdn in rdn_seq or ():
        for k, v in rdn:
            if k == key:
                return v
    return None


def decode_cert(der: bytes, now: float | None = None) -> dict | None:
    """The interesting parts of a DER certificate, with the standard library only
    (CPython's certificate decoder needs a file)."""
    fd, path = tempfile.mkstemp(suffix=".pem")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(ssl.DER_cert_to_PEM_cert(der))
        raw = ssl._ssl._test_decode_cert(path)  # noqa: SLF001 — no public API decodes a cert without verifying it
    except Exception:
        return None
    finally:
        with contextlib.suppress(OSError):
            os.unlink(path)
    subject, issuer = raw.get("subject"), raw.get("issuer")
    out = {
        "subject": _name(subject, "commonName") or _name(subject, "organizationName"),
        "issuer": _name(issuer, "organizationName") or _name(issuer, "commonName"),
        "self_signed": subject == issuer,
        "names": [v for k, v in raw.get("subjectAltName", ()) if k in ("DNS", "IP Address")][:8],
    }
    with contextlib.suppress(Exception):
        expires = ssl.cert_time_to_seconds(raw["notAfter"])
        out["expires"] = time.strftime("%Y-%m-%d", time.gmtime(expires))
        out["days_left"] = int((expires - (now or time.time())) // 86400)
    return out


async def tls_probe(ip: str, port: int) -> dict | None:
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    try:
        _, w = await asyncio.wait_for(
            asyncio.open_connection(ip, port, ssl=ctx, server_hostname="", ssl_handshake_timeout=TLS_TIMEOUT),
            TLS_TIMEOUT + 0.5)
    except (OSError, asyncio.TimeoutError, ssl.SSLError, ValueError):
        return None
    try:
        der = w.get_extra_info("ssl_object").getpeercert(binary_form=True)
    except Exception:
        der = None
    finally:
        w.close()
        with contextlib.suppress(Exception):
            await asyncio.wait_for(w.wait_closed(), 1)
    return (await asyncio.to_thread(decode_cert, der) if der else None) or {}


_TITLE = re.compile(rb"<title[^>]*>(.*?)</title>", re.I | re.S)
_REALM = re.compile(r'realm="([^"]{1,120})"', re.I)


_BOILERPLATE = re.compile(r"\b(found|moved|redirect|error|not found|forbidden|unauthori[sz]ed|bad request|"
                         r"not implemented|unavailable)\b|^\d{3}\b", re.I)


def parse_http(status: int, headers: httpx.Headers, body: bytes) -> dict:
    out: dict = {"status": status}
    if headers.get("server"):
        out["server"] = headers["server"][:120]
    if headers.get("location"):
        out["location"] = headers["location"][:200]
    if m := _REALM.search(headers.get("www-authenticate", "")):
        out["realm"] = m.group(1)
    if m := _TITLE.search(body):
        title = re.sub(r"\s+", " ", m.group(1).decode("utf-8", errors="replace")).strip()
        title = re.sub(r"&amp;", "&", title)
        # "302 Found", "Error response": the server's stock page says nothing about the app
        if title and not (status >= 300 and _BOILERPLATE.search(title)):
            out["title"] = title[:120]
    return out


async def _get(client: httpx.AsyncClient, url: str) -> tuple[httpx.Response, bytes]:
    async with client.stream("GET", url, timeout=HTTP_TIMEOUT) as r:
        body = b""
        async for chunk in r.aiter_bytes():
            body += chunk
            if len(body) >= HTTP_MAX_BYTES:
                break
    return r, body[:HTTP_MAX_BYTES]


def same_origin(base: str, location: str) -> str | None:
    """The redirect target when it stays on the same scheme, host and port."""
    target = urljoin(base, location)
    a, b = urlsplit(base), urlsplit(target)
    try:
        origin = [(u.scheme, u.hostname, u.port or {"http": 80, "https": 443}.get(u.scheme)) for u in (a, b)]
    except ValueError:  # a malformed port in the Location header
        return None
    return target if origin[0] == origin[1] else None


async def http_probe(client: httpx.AsyncClient, ip: str, port: int, scheme: str) -> tuple[dict, str, str] | None:
    """(parsed response, headers text, body text) or None. One redirect on the
    same origin is followed (TrueNAS: / → /ui/), so the title is the app's."""
    host = f"[{ip}]" if ":" in ip else ip
    url = f"{scheme}://{host}:{port}/"
    try:
        r, body = await _get(client, url)
    except Exception:
        return None
    info = parse_http(r.status_code, r.headers, body)
    head = " ".join(f"{k}: {v}" for k, v in r.headers.items())
    text = body.decode("utf-8", errors="replace")
    nxt = same_origin(url, info["location"]) if 300 <= r.status_code < 400 and info.get("location") else None
    if nxt:
        with contextlib.suppress(Exception):
            r2, body2 = await _get(client, nxt)
            info2 = parse_http(r2.status_code, r2.headers, body2)
            for k in ("title", "realm", "server"):
                if k in info2:
                    info.setdefault(k, info2[k])
            head += " " + " ".join(f"{k}: {v}" for k, v in r2.headers.items())
            text = body2.decode("utf-8", errors="replace") + " " + text
    return info, head, text


def recognise(port: int, *texts: str) -> str | None:
    """The first text that names a known app wins: title / headers / certificate
    before the page body (a dashboard may mention other apps in its scripts)."""
    for text in texts:
        text = (text or "").lower()
        for app, needles in APPS:
            if any(n in text for n in needles):
                return app
    return PORT_APPS.get(port)


def wants_tls(res: tuple[dict, str, str]) -> bool:
    """A TLS server answering a plain request: "400 … sent to HTTPS port"."""
    info, _, body = res
    return info["status"] == 400 and any(k in body.lower() for k in ("https", "ssl", "tls"))


async def identify(ip: str, port: int, client: httpx.AsyncClient) -> dict:
    out: dict = {"port": port, "service": service_name(port)}
    text, body = "", ""
    if port in NO_PROBE_PORTS:
        return out
    banner = None if port in WEB_PORTS else await read_banner(ip, port)
    if banner and not banner.startswith("HTTP/"):
        out["banner"] = banner
        if banner.startswith("SSH-"):
            out["service"] = "ssh"
        text = banner
    else:
        # TLS first where it is expected; elsewhere plain HTTP first (a plain
        # server would make the TLS handshake wait for its timeout), and TLS
        # only when plain HTTP fails or the server says "use HTTPS"
        tls = res = None
        if SERVICES.get(port) == "https":
            tls = await tls_probe(ip, port)
            res = await http_probe(client, ip, port, "https" if tls is not None else "http")
        else:
            res = await http_probe(client, ip, port, "http")
            if res is None or wants_tls(res):
                tls = await tls_probe(ip, port)
                if tls is not None:
                    res = await http_probe(client, ip, port, "https") or res
        scheme = "https" if tls is not None else "http"
        if tls is not None:
            out["tls"] = tls
            text += f" {tls.get('subject') or ''} {tls.get('issuer') or ''}"
        if res:
            out["http"], head, body = res
            out["http"]["scheme"] = scheme
            text += " ".join(["", out["http"].get("title", ""), out["http"].get("realm", ""), head])
            if out["service"] is None:  # 1900 stays "upnp" even though it speaks HTTP
                out["service"] = scheme
    app = recognise(port, text, body)
    if app:
        out["app"] = app
    return out


# ---------------------------------------------------------------- the job
@dataclass
class PortScanJob:
    node_id: str
    target: str
    mode: str = "common"
    state: str = "running"      # running | done | cancelled | error
    phase: str = "scan"         # scan | identify | done
    done: int = 0
    total: int = 0
    ports: list[dict] = field(default_factory=list)
    new: list[int] = field(default_factory=list)
    closed: list[int] = field(default_factory=list)
    previous_at: float | None = None
    error: str | None = None
    started: float = field(default_factory=time.time)
    finished: float | None = None

    def view(self) -> dict:
        return {"node": self.node_id, "target": self.target, "mode": self.mode, "state": self.state,
                "phase": self.phase, "done": self.done, "total": self.total, "ports": self.ports,
                "new": self.new, "closed": self.closed, "previous_at": self.previous_at, "error": self.error,
                "at": self.finished or self.started,
                "seconds": round((self.finished or time.time()) - self.started, 1)}


def port_list(mode: str) -> list[int]:
    if mode == "full":
        common = set(COMMON_PORTS)  # the likely ones first, so results show up early
        return list(COMMON_PORTS) + [p for p in range(1, 65536) if p not in common]
    return list(COMMON_PORTS)


WEB_PAIRS = ((80, 443), (8080, 8443))


def share_apps(ports: list[dict]) -> None:
    """The plain and the TLS port of one web UI (80/443, 8080/8443) are the same
    app: a single-page UI (TrueNAS, TP-Link) has no title in its HTML, so often
    only the certificate on the TLS port names it."""
    by_port = {p["port"]: p for p in ports}
    for a, b in WEB_PAIRS:
        pa, pb = by_port.get(a), by_port.get(b)
        if not (pa and pb and "http" in pa and "http" in pb):
            continue
        app = pa.get("app") or pb.get("app")
        if app:
            pa.setdefault("app", app)
            pb.setdefault("app", app)


def diff(previous: dict | None, job: PortScanJob) -> None:
    """New / closed ports against the last stored scan of the same address. A
    "common" scan can only say a port closed if that port was in its list."""
    if not previous or previous.get("target") != job.target:
        return
    before = {p["port"] for p in previous.get("ports", [])}
    now = {p["port"] for p in job.ports}
    scanned = set(port_list(job.mode))
    job.new = sorted(now - before)
    job.closed = sorted(p for p in before - now if p in scanned)
    job.previous_at = previous.get("at")


async def run_scan(job: PortScanJob, ports: list[int] | None = None, previous: dict | None = None,
                   connect=None, identify_one=None) -> None:
    """Fill `job` in place; the steps can be swapped out (tests)."""
    connect = connect or _connect
    ports = ports if ports is not None else port_list(job.mode)
    timeout = CONNECT_TIMEOUT.get(job.mode, 0.8)
    job.total = len(ports)
    found: list[int] = []
    try:
        queue = iter(ports)

        async def worker():
            for port in queue:
                if await connect(job.target, port, timeout):
                    found.append(port)
                job.done += 1

        await asyncio.gather(*(worker() for _ in range(min(concurrency(), len(ports)) or 1)))
        found.sort()
        job.phase, job.done, job.total = "identify", 0, min(len(found), MAX_OPEN)
        sem = asyncio.Semaphore(IDENTIFY_CONCURRENCY)
        async with httpx.AsyncClient(verify=False, follow_redirects=False,
                                     headers={"User-Agent": "LuNetka port scan"}) as client:
            async def one(port: int) -> dict:
                async with sem:
                    try:
                        res = await (identify_one(job.target, port) if identify_one
                                     else identify(job.target, port, client))
                    except Exception:
                        res = {"port": port, "service": service_name(port)}
                job.done += 1
                return res
            details = await asyncio.gather(*(one(p) for p in found[:MAX_OPEN]))
        share_apps(details)
        job.ports = list(details) + [{"port": p, "service": service_name(p)} for p in found[MAX_OPEN:]]
        job.finished = time.time()
        diff(previous, job)
        job.state, job.phase = "done", "done"
    except asyncio.CancelledError:
        job.state = "cancelled"
        raise
    except Exception:
        job.state, job.error = "error", "port_scan_failed"
    finally:
        job.finished = job.finished or time.time()


# ---------------------------------------------------------------- storage
class PortStore:
    """`<DATA_DIR>/ports.json`: {node_id: last finished scan}."""

    def __init__(self, data_dir: Path):
        self.path = Path(data_dir) / "ports.json"

    def load(self) -> dict[str, dict]:
        try:
            data = json.loads(self.path.read_text())
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def get(self, node_id: str) -> dict | None:
        return self.load().get(node_id)

    def save(self, job: PortScanJob, keep: set[str] | None = None) -> None:
        data = self.load()
        data[job.node_id] = {k: v for k, v in job.view().items() if k not in ("phase", "done", "total", "error")}
        if keep is not None:  # forget devices that are no longer on the map
            data = {k: v for k, v in data.items() if k in keep}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, indent=1))
        os.replace(tmp, self.path)
