"""Pollers — given a node's `monitor` config, return a live status dict:
    {"state": "online"|"down"|"unknown", "latency_ms": float|None, "detail": str}

Add a new source by writing a poll_* function (or a lookup) and wiring it in
backend/main.py:poll_once(). Secrets come from environment variables so the
shareable config.yaml never contains credentials.
"""
import asyncio
import json
import os
import re
import shutil
import time


# ---------- ping (TCP connect if a port is given, else system ICMP) ----------
async def _tcp_ping(host: str, port: int, timeout: float):
    start = time.perf_counter()
    try:
        reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout)
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:
            pass
        return True, round((time.perf_counter() - start) * 1000, 1)
    except Exception:
        return False, None


async def _icmp_ping(host: str, timeout: float):
    cmd = ["ping", "-c", "1", "-W", str(max(1, int(timeout))), host]
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL
        )
        out, _ = await proc.communicate()
        if proc.returncode == 0:
            m = re.search(r"time[=<]([\d.]+)", out.decode(errors="ignore"))
            return True, (float(m.group(1)) if m else None)
        return False, None
    except Exception:
        return False, None


async def poll_ping(m: dict):
    host = m.get("target") or m.get("host")
    timeout = float(m.get("timeout", 2))
    port = m.get("port")
    if port:
        ok, lat = await _tcp_ping(host, int(port), timeout)
    else:
        ok, lat = await _icmp_ping(host, timeout)
    detail = f"{lat} ms" if lat is not None else ("dosažitelný" if ok else "nedosažitelný")
    return {"state": "online" if ok else "down", "latency_ms": lat, "detail": detail}


# ---------- generic HTTP health ----------
async def poll_http(m: dict, client):
    url = m.get("url")
    timeout = float(m.get("timeout", 5))
    max_status = int(m.get("max_status", 400))
    start = time.perf_counter()
    try:
        r = await client.get(url, timeout=timeout, follow_redirects=True)
        lat = round((time.perf_counter() - start) * 1000, 1)
        ok = r.status_code < max_status
        return {"state": "online" if ok else "down", "latency_ms": lat,
                "detail": f"HTTP {r.status_code} · {lat} ms"}
    except Exception:
        return {"state": "down", "latency_ms": None, "detail": "nedosažitelný"}


# ---------- Home Assistant entity state ----------
async def poll_home_assistant(m: dict, client):
    base, token = os.environ.get("HA_URL"), os.environ.get("HA_TOKEN")
    if not base or not token:
        return {"state": "unknown", "latency_ms": None, "detail": "HA_URL/HA_TOKEN nenastaveno"}
    entity = m.get("entity")
    down = [s.lower() for s in m.get("down_states", ["unavailable", "unknown", "off", "none"])]
    try:
        r = await client.get(f"{base.rstrip('/')}/api/states/{entity}",
                             headers={"Authorization": f"Bearer {token}"}, timeout=6)
        if r.status_code != 200:
            return {"state": "down", "latency_ms": None, "detail": f"HTTP {r.status_code}"}
        st = r.json().get("state")
        state = "down" if (st is None or str(st).lower() in down) else "online"
        return {"state": state, "latency_ms": None, "detail": f"{entity} = {st}"}
    except Exception:
        return {"state": "unknown", "latency_ms": None, "detail": "HA nedosažitelné"}


# ---------- TrueNAS (TrueNAS CE / SCALE API) ----------
async def poll_truenas(m: dict, client):
    base, key = os.environ.get("TRUENAS_URL"), os.environ.get("TRUENAS_KEY")
    if not base or not key:
        return {"state": "unknown", "latency_ms": None, "detail": "TRUENAS_URL/TRUENAS_KEY nenastaveno"}
    try:
        r = await client.get(f"{base.rstrip('/')}/api/v2.0/system/info",
                             headers={"Authorization": f"Bearer {key}"}, timeout=8)
        if r.status_code != 200:
            return {"state": "down", "latency_ms": None, "detail": f"HTTP {r.status_code}"}
        info = r.json()
        return {"state": "online", "latency_ms": None,
                "detail": f"up · {str(info.get('version', ''))[:20]}"}
    except Exception:
        return {"state": "unknown", "latency_ms": None, "detail": "TrueNAS nedosažitelné"}


# ---------- Tailscale (one `tailscale status --json` per cycle, then lookups) ----------
class TailscaleCache:
    def __init__(self):
        self.peers = {}
        self.available = False
        self.err = None

    async def refresh(self):
        exe = shutil.which("tailscale") or os.environ.get("TAILSCALE_BIN", "/usr/bin/tailscale")
        try:
            proc = await asyncio.create_subprocess_exec(
                exe, "status", "--json",
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
            out, err = await proc.communicate()
            if proc.returncode != 0:
                self.available = False
                self.err = (err.decode(errors="ignore")[:200]) or "tailscale status selhal"
                return
            data = json.loads(out.decode())
            self.peers, self.available, self.err = {}, True, None

            def put(info, *keys):
                for k in keys:
                    if k:
                        self.peers[str(k).rstrip(".")] = info

            s = data.get("Self") or {}
            sinfo = {"online": True, "relay": s.get("Relay", ""), "name": s.get("HostName"), "self": True}
            put(sinfo, s.get("HostName"), s.get("DNSName"), *(s.get("TailscaleIPs") or []))
            for _, p in (data.get("Peer") or {}).items():
                info = {"online": bool(p.get("Online")), "relay": p.get("Relay", ""), "name": p.get("HostName")}
                put(info, p.get("HostName"), p.get("DNSName"), *(p.get("TailscaleIPs") or []))
        except FileNotFoundError:
            self.available, self.err = False, "tailscale CLI nenalezeno v kontejneru"
        except Exception as e:
            self.available, self.err = False, str(e)[:200]

    def lookup(self, target: str):
        if not self.available:
            return {"state": "unknown", "latency_ms": None, "detail": self.err or "tailscale nedostupné"}
        p = self.peers.get(str(target).rstrip("."))
        if not p:
            return {"state": "unknown", "latency_ms": None, "detail": "peer nenalezen"}
        if p.get("online") or p.get("self"):
            relay = p.get("relay")
            return {"state": "online", "latency_ms": None, "detail": ("direct" if not relay else f"relay {relay}")}
        return {"state": "down", "latency_ms": None, "detail": "offline"}
