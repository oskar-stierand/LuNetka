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
import json
import os
import re
import shutil
import sys
import time
from dataclasses import dataclass, field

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


async def _icmp_ping(host: str, timeout: float):
    cmd = _ping_cmd(host, timeout)
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        out, _ = await proc.communicate()
        if proc.returncode == 0:
            m = re.search(r"time[=<]([\d.]+)", out.decode(errors="ignore"))
            return True, (round(float(m.group(1)), 1) if m else None)
        return False, None
    except Exception:
        return False, None


async def poll_ping(node: Node, m, ctx: PollContext) -> dict:
    host = m.target or node.address
    if m.port:
        ok, lat = await _tcp_ping(host, m.port, m.timeout)
    else:
        ok, lat = await _icmp_ping(host, m.timeout)
    return result("online", "reachable", lat) if ok else result("down", "unreachable")


# ---------- generic HTTP health ----------
async def poll_http(node: Node, m, ctx: PollContext) -> dict:
    start = time.perf_counter()
    try:
        r = await ctx.http(m.verify_tls).get(m.url, timeout=m.timeout, follow_redirects=True)
    except Exception:
        return result("down", "unreachable")
    lat = round((time.perf_counter() - start) * 1000, 1)
    state = "online" if r.status_code < m.max_status else "down"
    return result(state, "http_status", lat, status=r.status_code)


# ---------- Home Assistant entity state ----------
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
    if r.status_code != 200:
        return result("down", "http_status", status=r.status_code)
    value = r.json().get("state")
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
        return result("unknown", "integration_unreachable", integration="truenas")
    if r.status_code != 200:
        return result("down", "http_status", status=r.status_code)
    version = str(r.json().get("version", ""))[:40]
    return result("online", "truenas_up", version=version)


# ---------- Tailscale (one `tailscale status --json` per cycle, then lookups) ----------
class TailscaleCache:
    def __init__(self):
        self.peers: dict[str, dict] = {}
        self.available = False
        self.error: tuple[str, dict] | None = None  # (reason, params)

    def load_status(self, data: dict) -> None:
        self.peers, self.available, self.error = {}, True, None

        def put(info, *keys):
            for k in keys:
                if k:
                    self.peers[str(k).rstrip(".").lower()] = info

        s = data.get("Self") or {}
        put({"online": True, "relay": s.get("Relay", ""), "self": True},
            s.get("HostName"), s.get("DNSName"), *(s.get("TailscaleIPs") or []))
        for p in (data.get("Peer") or {}).values():
            put({"online": bool(p.get("Online")), "relay": p.get("Relay", "")},
                p.get("HostName"), p.get("DNSName"), *(p.get("TailscaleIPs") or []))

    async def refresh(self) -> None:
        exe = shutil.which("tailscale") or os.environ.get("TAILSCALE_BIN", "/usr/bin/tailscale")
        try:
            proc = await asyncio.create_subprocess_exec(
                exe, "status", "--json",
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
            out, err = await proc.communicate()
        except FileNotFoundError:
            self.available, self.error = False, ("tailscale_cli_missing", {})
            return
        except Exception as e:
            self.available, self.error = False, ("tailscale_error", {"error": str(e)[:200]})
            return
        if proc.returncode != 0:
            self.available = False
            self.error = ("tailscale_error", {"error": err.decode(errors="ignore").strip()[:200]})
            return
        try:
            self.load_status(json.loads(out.decode()))
        except ValueError as e:
            self.available, self.error = False, ("tailscale_error", {"error": str(e)[:200]})

    def lookup(self, target: str) -> dict:
        if not self.available:
            reason, params = self.error or ("tailscale_error", {"error": ""})
            return result("unknown", reason, **params)
        p = self.peers.get(str(target).rstrip(".").lower())
        if not p:
            return result("unknown", "peer_not_found", target=target)
        if p.get("online") or p.get("self"):
            relay = p.get("relay")
            return result("online", "tailscale_relay", relay=relay) if relay else result("online", "tailscale_direct")
        return result("down", "offline")


async def poll_tailscale(node: Node, m, ctx: PollContext) -> dict:
    if ctx.tailscale is None:
        return result("unknown", "tailscale_cli_missing")
    return ctx.tailscale.lookup(m.target or node.address)


POLLERS = {
    "ping": poll_ping,
    "http": poll_http,
    "tailscale": poll_tailscale,
    "home_assistant": poll_home_assistant,
    "truenas": poll_truenas,
}


async def poll_node(node: Node, ctx: PollContext) -> dict:
    m = node.monitor
    if m is None:
        res = result("static", "static")
    else:
        fn = POLLERS.get(m.type)
        try:
            res = await fn(node, m, ctx) if fn else result("unknown", "unknown_monitor", type=m.type)
        except Exception as e:  # a broken poller must never stop the loop
            res = result("unknown", "poll_error", error=str(e)[:200])
    res["updated"] = time.time()
    return res
