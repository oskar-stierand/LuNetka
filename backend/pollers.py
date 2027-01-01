"""Pollers — given a node and its monitor, return a live status:

    {"state": "online" | "down" | "unknown" | "static",
     "latency_ms": float | None,
     "reason": "<code>",          # translated by the frontend (locales/*.json → reason.<code>)
     "params": {...}}             # values interpolated into the translation

No human-readable text is produced here, so the UI can show it in any language.
Credentials come from `Secrets` (data/secrets.yaml or env), never from config.yaml.

To add a poller: add a monitor model in schema.py, write an async function
here and register it in POLLERS.
"""
from __future__ import annotations

import asyncio
import ipaddress
import json
import os
import re
import shutil
import socket
import sys
import time
import weakref
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

import httpx

from .schema import Node
from .store import Secrets


def result(state: str, reason: str, latency_ms: float | None = None, **params) -> dict:
    return {"state": state, "latency_ms": latency_ms, "reason": reason, "params": params}


@dataclass
class PollContext:
    client: httpx.AsyncClient            # verifies TLS
    insecure_client: httpx.AsyncClient   # for monitors with verify_tls: false
    secrets: Secrets = field(default_factory=Secrets)
    tailscale: "TailscaleCache | None" = None
    # pings of Tailscale IPs already started in this poll cycle (see `tailnet_ping`)
    tailnet_pings: dict = field(default_factory=dict)
    # the Pangolin lists (backend/pangolin.py): `await pangolin()` → the PangolinCache, read again if old
    pangolin: "Callable[[], Awaitable[Any]] | None" = None

    def http(self, verify_tls: bool) -> httpx.AsyncClient:
        return self.client if verify_tls else self.insecure_client


# ---------- ping (TCP connect if a port is given, else system ICMP) ----------
async def _tcp_ping(host: str, port: int, timeout: float):
    start = time.perf_counter()
    try:
        _, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout)
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:
            pass
        return True, round((time.perf_counter() - start) * 1000, 1)
    except Exception:
        return False, None


def _ping_cmd(host: str, timeout: float) -> list[str]:
    # -W is seconds on Linux (iputils/busybox) but milliseconds on macOS/BSD.
    wait = str(max(1, round(timeout * 1000))) if sys.platform == "darwin" else str(max(1, round(timeout)))
    return ["ping", "-c", "1", "-W", wait, host]


def icmp_denied(returncode: int | None, stderr: str) -> bool:
    """Did `ping` fail because this process may not send ICMP at all? An
    unprivileged user needs NET_RAW or a group in net.ipv4.ping_group_range
    (e.g. the TrueNAS catalog app on the host network of a host that does not
    allow unprivileged ping). iputils says so and exits with 2."""
    text = stderr.lower()
    return returncode == 2 and ("cap_net_raw" in text or "operation not permitted" in text
                                or "permission denied" in text)


PING_PARALLEL = 48   # one `ping` process (and two pipes) each: a macOS app may open only 256 files
_ping_slots: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore]" = weakref.WeakKeyDictionary()


def _ping_slot() -> asyncio.Semaphore:
    loop = asyncio.get_running_loop()
    sem = _ping_slots.get(loop)
    if sem is None:
        sem = _ping_slots[loop] = asyncio.Semaphore(PING_PARALLEL)
    return sem


async def _icmp_ping_detail(host: str, timeout: float) -> tuple[bool, float | None, bool]:
    """(answered, latency_ms, denied): `denied` = this machine cannot ping at all
    (ICMP not allowed, no `ping` program, no free file descriptors), which says
    nothing about the device."""
    cmd = _ping_cmd(host, timeout)
    async with _ping_slot():
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                env={**os.environ, "LC_ALL": "C"})  # "time=" is translated in other locales
        except OSError:
            return False, None, True
        try:
            # a name that resolves slowly must not hold the whole poll cycle
            out, err = await asyncio.wait_for(proc.communicate(), timeout + 5)
        except (asyncio.TimeoutError, asyncio.CancelledError) as e:  # leave no process behind
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            if isinstance(e, asyncio.CancelledError):
                raise
            try:
                await asyncio.wait_for(proc.wait(), 2)
            except Exception:
                pass
            return False, None, False
        if proc.returncode == 0:
            m = re.search(r"time[=<]([\d.]+)", out.decode(errors="ignore"))
            return True, (round(float(m.group(1)), 1) if m else None), False
        return False, None, icmp_denied(proc.returncode, err.decode(errors="ignore"))


async def _icmp_ping(host: str, timeout: float):
    ok, lat, _ = await _icmp_ping_detail(host, timeout)
    return ok, lat


async def poll_ping(node: Node, m, ctx: PollContext) -> dict:
    host = m.target or node.address
    if m.port:
        ok, lat = await _tcp_ping(host, m.port, m.timeout)
    else:
        ok, lat, denied = await _icmp_ping_detail(host, m.timeout)
        if denied:
            return result("unknown", "icmp_not_permitted")
    return result("online", "reachable", lat) if ok else result("down", "unreachable")


# ---------- generic HTTP health ----------
async def poll_http(node: Node, m, ctx: PollContext) -> dict:
    start = time.perf_counter()
    try:
        # only the status line and the headers: the body may never end (a camera's MJPEG
        # stream, server-sent events), and httpx's timeout is per read, not for the whole
        async with ctx.http(m.verify_tls).stream("GET", m.url, timeout=m.timeout, follow_redirects=True) as r:
            status = r.status_code
    except Exception:
        return result("down", "unreachable")
    lat = round((time.perf_counter() - start) * 1000, 1)
    state = "online" if status < m.max_status else "down"
    return result(state, "http_status", lat, status=status)


# ---------- Home Assistant entity state ----------
# An error of Home Assistant itself says nothing about the device behind the entity, so it
# is "unknown"; that the devices are not watched is reported once per integration (alerts.py).
async def poll_home_assistant(node: Node, m, ctx: PollContext) -> dict:
    base, token = ctx.secrets.ha_url, ctx.secrets.ha_token
    if not base or not token:
        return result("unknown", "integration_not_configured", integration="home_assistant")
    down = [s.lower() for s in m.down_states]
    try:
        r = await ctx.http(m.verify_tls).get(
            f"{base.rstrip('/')}/api/states/{m.entity}",
            headers={"Authorization": f"Bearer {token}"}, timeout=6)
    except Exception:
        return result("unknown", "integration_unreachable", integration="home_assistant")
    if r.status_code in (401, 403):
        return result("unknown", "integration_unauthorized", integration="home_assistant")
    if r.status_code == 404:  # renamed or removed in Home Assistant
        return result("unknown", "entity_not_found", entity=m.entity)
    try:
        value = r.json().get("state") if r.status_code == 200 else None
        answered = r.status_code == 200
    except (ValueError, AttributeError):  # another page than Home Assistant's API
        answered = False
    if not answered:  # 502 / 503 from a proxy while Home Assistant restarts, a redirect, …
        return result("unknown", "integration_unreachable", integration="home_assistant")
    state = "down" if (value is None or str(value).lower() in down) else "online"
    return result(state, "entity_state", entity=m.entity, value=str(value))


# ---------- TrueNAS (CE / SCALE REST API) ----------
async def poll_truenas(node: Node, m, ctx: PollContext) -> dict:
    base, key = ctx.secrets.truenas_url, ctx.secrets.truenas_key
    if not base or not key:
        return result("unknown", "integration_not_configured", integration="truenas")
    try:
        r = await ctx.http(m.verify_tls).get(
            f"{base.rstrip('/')}/api/v2.0/system/info",
            headers={"Authorization": f"Bearer {key}"}, timeout=8)
    except Exception:
        # unlike an entity behind Home Assistant, this device is the service itself
        return result("down", "integration_unreachable", integration="truenas")
    if r.status_code in (401, 403):  # it runs, only the key is wrong
        return result("unknown", "integration_unauthorized", integration="truenas")
    if r.status_code != 200:
        return result("down", "http_status", status=r.status_code)
    version = str(r.json().get("version", ""))[:40]
    return result("online", "truenas_up", version=version)


# ---------- Tailscale (one status read per cycle, then lookups) ----------
# Two ways to read the status:
# - tailscaled's LocalAPI over its unix socket (`GET /localapi/v0/status`, the same
#   JSON as `tailscale status --json`). This is how a container reaches Tailscale
#   running elsewhere on the host, e.g. the TrueNAS Tailscale app sharing its
#   socket directory as a host path, mounted into LuNetka at /var/run/tailscale.
#   No CLI binary is needed in the image, and there is no CLI/daemon version skew.
# - the `tailscale` CLI. Where it may live: PATH, Linux packages, Homebrew, and
#   the macOS app (which bundles the CLI inside the app without putting it on PATH).
SOCKET_PREFIX = "socket:"
TAILSCALE_SOCKETS = (
    "/var/run/tailscale/tailscaled.sock",
    "/run/tailscale/tailscaled.sock",
)
TAILSCALE_TIMEOUT = 10.0  # s; a hung daemon must never stall the poll loop
TAILSCALE_CANDIDATES = (
    "/usr/bin/tailscale",
    "/usr/local/bin/tailscale",
    "/opt/homebrew/bin/tailscale",
    "/Applications/Tailscale.app/Contents/MacOS/Tailscale",
)


def tailscale_candidates() -> list[str]:
    """Every way to read the status, in order: TAILSCALE_SOCKET, the standard
    tailscaled sockets (as `socket:<path>`), then the CLI: TAILSCALE_BIN,
    `tailscale` on PATH, the known full paths. No duplicates; paths that do not
    exist are skipped (the two variables are kept as given)."""
    out: list[str] = []

    def add(path: str | None) -> None:
        if path and path not in out:
            out.append(path)

    env_sock = os.environ.get("TAILSCALE_SOCKET")
    if env_sock:
        add(SOCKET_PREFIX + env_sock)
    for c in TAILSCALE_SOCKETS:
        if os.path.exists(c):
            add(SOCKET_PREFIX + c)
    add(os.environ.get("TAILSCALE_BIN"))
    add(shutil.which("tailscale"))
    for c in TAILSCALE_CANDIDATES:
        if os.access(c, os.X_OK):
            add(c)
    return out


async def _localapi_status(path: str) -> tuple[dict | None, str | None]:
    """GET /localapi/v0/status over tailscaled's unix socket. The host name must
    be `local-tailscaled.sock` (tailscaled rejects others). A missing socket
    raises FileNotFoundError, like a missing CLI."""
    if not os.path.exists(path):
        raise FileNotFoundError(path)
    try:
        async with httpx.AsyncClient(transport=httpx.AsyncHTTPTransport(uds=path),
                                     timeout=TAILSCALE_TIMEOUT) as c:
            r = await c.get("http://local-tailscaled.sock/localapi/v0/status")
    except Exception as e:
        return None, (str(e) or type(e).__name__)[:200]
    if r.status_code != 200:
        return None, (r.text.strip() or f"HTTP {r.status_code}")[:200]
    return _status_json(r.content)


def cli_env() -> dict[str, str]:
    """Environment for the Tailscale CLI. The binary inside Tailscale.app is both
    the GUI app and the CLI: without SHLVL (set by every shell) it starts as the
    app and never answers. A server started by launchd or by LuNetka.app has no
    shell around it, so SHLVL is set here."""
    env = dict(os.environ)
    env.setdefault("SHLVL", "1")
    return env


async def _tailscale_status(exe: str) -> tuple[dict | None, str | None]:
    """Read the status from `exe`: a `socket:<path>` (LocalAPI) or a CLI to run
    as `<exe> status --json` → (data, None) on success, (None, error) otherwise.
    A missing executable or socket raises FileNotFoundError."""
    if exe.startswith(SOCKET_PREFIX):
        return await _localapi_status(exe[len(SOCKET_PREFIX):])
    try:
        proc = await asyncio.create_subprocess_exec(
            exe, "status", "--json", env=cli_env(),
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    except FileNotFoundError:
        raise
    except Exception as e:
        return None, str(e)[:200]
    try:
        out, err = await asyncio.wait_for(proc.communicate(), TAILSCALE_TIMEOUT)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        return None, f"no answer in {TAILSCALE_TIMEOUT:.0f} s"
    if proc.returncode != 0:
        return None, (err.decode(errors="ignore").strip() or f"exit code {proc.returncode}")[:200]
    return _status_json(out)


def _status_json(raw: bytes) -> tuple[dict | None, str | None]:
    try:
        data = json.loads(raw.decode())
    except ValueError as e:
        return None, f"invalid JSON: {e}"[:200]
    if not isinstance(data, dict):
        return None, "invalid JSON: not an object"
    return data, None


def lan_endpoints(d: dict) -> list[str]:
    """Private IPv4 addresses a tailnet device connects from (`Addrs`, `CurAddr`:
    "ip:port" UDP endpoints): its address in the local network. Tailscale's own
    status has no MAC addresses, so this and the name are what pairs a tailnet
    device with a device found by a LAN scan."""
    out = []
    for ep in [*(d.get("Addrs") or []), d.get("CurAddr") or ""]:
        host = str(ep).rsplit(":", 1)[0] if ep and not str(ep).startswith("[") else ""
        try:
            ip = ipaddress.IPv4Address(host)
        except ValueError:
            continue
        if ip.is_private and not ip.is_loopback and ip not in ipaddress.IPv4Network("100.64.0.0/10") \
                and str(ip) not in out:
            out.append(str(ip))
    return out


class TailscaleCache:
    def __init__(self):
        self.peers: dict[str, dict] = {}
        self.available = False
        self.error: tuple[str, dict] | None = None  # (reason, params)
        self.exe: str | None = None  # the CLI that worked last time
        self.devices: list[dict] = []
        # tailscaled's BackendState on this host: Running, or Stopped / NeedsLogin /
        # NeedsMachineAuth / Starting. The status JSON still lists the last known
        # peers when it is not running, so their Online flags must not be trusted.
        self.state = "Running"

    @property
    def running(self) -> bool:
        return self.state == "Running"

    def load_status(self, data: dict) -> None:
        self.peers, self.available, self.error = {}, True, None
        self.devices = []  # for the import list: one entry per device
        self.state = str(data.get("BackendState") or "Running")
        running = self.running

        def put(info, *keys):
            for k in keys:
                # "localhost" is what phones report as their host name: it names no one device
                if k and str(k).rstrip(".").lower() != "localhost":
                    self.peers[str(k).rstrip(".").lower()] = info

        # `Relay` is the peer's home DERP region and is always set. The connection
        # is direct when `CurAddr` (the peer's current UDP endpoint) is set;
        # otherwise traffic goes through the DERP relay.
        def device(d: dict, is_self: bool) -> dict:
            dev = {
                "name": d.get("HostName") or "", "dns": (d.get("DNSName") or "").rstrip(".") or None,
                "ips": list(d.get("TailscaleIPs") or []), "os": d.get("OS") or "",
                "online": running and (is_self or bool(d.get("Online"))), "self": is_self,
                "lan": lan_endpoints(d)}
            self.devices.append(dev)
            return dev

        def keys(d: dict, dev: dict):
            short = dev["dns"].split(".")[0] if dev["dns"] else None
            return d.get("HostName"), dev["dns"], short, *(d.get("TailscaleIPs") or [])

        s = data.get("Self") or {}
        if s:
            dev = device(s, True)
            put({"online": running, "self": True, "dev": dev}, *keys(s, dev))
        for p in (data.get("Peer") or {}).values():
            dev = device(p, False)
            put({"online": bool(p.get("Online")), "direct": bool(p.get("CurAddr")), "relay": p.get("Relay", ""),
                 "dev": dev}, *keys(p, dev))

    def device(self, key: str | None) -> dict | None:
        """The tailnet device known under `key` (Tailscale IP, MagicDNS name or host name)."""
        if not key or not self.available:
            return None
        p = self.peers.get(str(key).rstrip(".").lower())
        return p["dev"] if p else None

    async def refresh(self) -> None:
        """Try every candidate until one returns valid status JSON; remember it
        so the next cycles start with the one that worked."""
        candidates = tailscale_candidates()
        if self.exe in candidates:
            candidates.remove(self.exe)
            candidates.insert(0, self.exe)
        last_error: str | None = None
        for exe in candidates:
            try:
                data, error = await _tailscale_status(exe)
            except FileNotFoundError:
                continue
            if data is not None:
                self.exe = exe
                self.load_status(data)
                return
            last_error = error
        self.exe = None
        self.available = False
        if last_error is None:  # nothing could even be started
            self.error = ("tailscale_cli_missing", {})
        else:
            self.error = ("tailscale_error", {"error": last_error})

    def lookup(self, target: str) -> dict:
        if not self.available:
            reason, params = self.error or ("tailscale_error", {"error": ""})
            return result("unknown", reason, **params)
        p = self.peers.get(str(target).rstrip(".").lower())
        if not p:
            return result("unknown", "peer_not_found", target=target)
        if not self.running:
            # this host is off the tailnet: it is down itself, and nothing is known of the others
            return result("down" if p.get("self") else "unknown", "tailscale_stopped", backend=self.state)
        if p.get("self"):
            return result("online", "tailscale_self")
        if not p.get("online"):
            return result("down", "offline")
        if p.get("direct"):
            return result("online", "tailscale_direct")
        return result("online", "tailscale_relay", relay=p.get("relay") or "DERP")


TAILNET_V4 = ipaddress.IPv4Network("100.64.0.0/10")
TAILNET_PING_TIMEOUT = 2.0  # a Tailscale check has no timeout setting; as a ping check's default


def _tailnet_ip(value) -> str | None:
    try:
        ip = ipaddress.IPv4Address(str(value or "").strip())
    except ValueError:
        return None
    return str(ip) if ip in TAILNET_V4 else None


def _routes_over_tailnet(ip: str) -> bool:
    """Whether this machine would send to `ip` from a Tailscale address of its own,
    i.e. it is in a tailnet itself. Connecting a UDP socket sends nothing; it only
    asks the system which route and source address it would use (this also sees
    Tailscale's own routing table on Linux, which /proc/net/route does not list)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect((ip, 9))
            return _tailnet_ip(s.getsockname()[0]) is not None
    except OSError:
        return False


async def _tailnet_ping(ip: str) -> dict | None:
    if not _routes_over_tailnet(ip):
        return None
    ok, lat, denied = await _icmp_ping_detail(ip, TAILNET_PING_TIMEOUT)
    if denied:
        return None
    return result("online", "tailscale_ping", lat) if ok else result("down", "tailscale_ping_down")


async def tailnet_ping(ip: str, ctx: PollContext | None = None) -> dict | None:
    """Online or down by a ping of a Tailscale IP, for when Tailscale's status cannot
    be read. None when a ping would say nothing: this machine is in no tailnet (it
    would not send to `ip` from a Tailscale address), or it may not ping at all.
    Within one poll cycle (`ctx`) an IP is pinged once: a device's own Tailscale
    check and its Tailscale line on the map (`tailnet.overlay_live`) share the answer."""
    if ctx is None:
        return await _tailnet_ping(ip)
    task = ctx.tailnet_pings.get(ip)
    if task is None:
        task = ctx.tailnet_pings[ip] = asyncio.ensure_future(_tailnet_ping(ip))
    return dict(await task or {}) or None


async def _tailscale_by_ping(node: Node, m, unavailable: dict, ctx: PollContext | None = None) -> dict:
    """Tailscale's status cannot be read here (the Home Assistant Tailscale app
    keeps its socket to itself), but the host may still be in the tailnet. Then a
    ping of the device's Tailscale IP tells online from offline; only "direct or
    relayed" stays unknown. Without a Tailscale IP to ping, or when this machine
    is in no tailnet, a silent ping would say nothing: the answer stays `unavailable`."""
    ip = next((a for a in map(_tailnet_ip, (m.target, node.tailscale, node.address)) if a), None)
    return (await tailnet_ping(ip, ctx) if ip else None) or unavailable


async def poll_tailscale(node: Node, m, ctx: PollContext) -> dict:
    if ctx.tailscale is None:
        return await _tailscale_by_ping(node, m, result("unknown", "tailscale_cli_missing"), ctx)
    if not ctx.tailscale.available:
        return await _tailscale_by_ping(node, m, ctx.tailscale.lookup(""), ctx)
    return ctx.tailscale.lookup(m.target or node.tailscale or node.address)


# ---------- UniFi discovery (UDP 10001, no password) ----------
async def poll_unifi(node: Node, m, ctx: PollContext) -> dict:
    """The discovery v1 request the device search sends (discovery.unifi_request).
    A reply = online, latency = its round trip; params carry model, short model,
    hostname, firmware and uptime (seconds) as data. No reply = down. Reboots are
    found from the uptime between cycles, in backend/reboots.py, not here: a
    poller keeps no state."""
    from . import discovery  # discovery imports this module; import at call time
    info, rtt = await discovery.unifi_request(m.target or node.address, timeout=m.timeout, port=discovery.UNIFI_PORT)
    if info is None:
        return result("down", "unifi_no_reply")
    return result("online", "unifi_up", rtt, **discovery.unifi_summary(info))


async def poll_pangolin(node: Node, m, ctx: PollContext) -> dict:
    if ctx.pangolin is None:
        return result("unknown", "integration_not_configured", integration="pangolin")
    return (await ctx.pangolin()).server()


POLLERS = {
    "ping": poll_ping,
    "http": poll_http,
    "tailscale": poll_tailscale,
    "home_assistant": poll_home_assistant,
    "truenas": poll_truenas,
    "unifi": poll_unifi,
    "pangolin": poll_pangolin,
}


# A check has its own timeouts, but they are per step (a connect, one read, one DNS
# lookup). The poll cycle waits for all checks, so each one also gets a limit for the
# whole: its timeout and this much on top (queueing for a ping slot included).
CHECK_MARGIN = 30.0   # s
CHECK_TIMEOUT = 10.0  # s, for a check without a timeout of its own


async def poll_node(node: Node, ctx: PollContext) -> dict:
    m = node.monitor
    if m is None:
        res = result("static", "static")
    else:
        fn = POLLERS.get(m.type)
        try:
            res = await asyncio.wait_for(fn(node, m, ctx), getattr(m, "timeout", CHECK_TIMEOUT) + CHECK_MARGIN) \
                if fn else result("unknown", "unknown_monitor", type=m.type)
        except asyncio.TimeoutError:  # no answer in time is no answer
            res = result("down", "unreachable")
        except Exception as e:  # a broken poller must never stop the loop
            res = result("unknown", "poll_error", error=str(e)[:200])
    res["updated"] = time.time()
    return res
