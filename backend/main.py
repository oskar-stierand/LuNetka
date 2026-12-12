"""LuNeta — config-driven live network topology map.

Loads a YAML topology, polls each node's `monitor` on a schedule, and serves
both the topology (/api/config) and live statuses (/api/status) to the
self-contained frontend.
"""
import asyncio
import copy
import os
import time
from pathlib import Path

import httpx
import yaml
from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware

from . import pollers

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = Path(os.environ.get("CONFIG_PATH", ROOT / "config.yaml"))
FRONTEND = ROOT / "frontend"

app = FastAPI(title="LuNeta")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

CONFIG = {}
STATUS = {}
TS = pollers.TailscaleCache()


def _nodes_as_dict(cfg):
    nodes = cfg.get("nodes", {})
    if isinstance(nodes, list):
        nodes = {n["id"]: n for n in nodes}
    return nodes


def load_config():
    global CONFIG
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        CONFIG = yaml.safe_load(f) or {}
    return CONFIG


def public_config():
    """Config for the frontend — monitor blocks stripped, nodes as a dict."""
    c = copy.deepcopy(CONFIG)
    nodes = _nodes_as_dict(c)
    for n in nodes.values():
        n.pop("monitor", None)
    c["nodes"] = nodes
    return c


async def poll_once(client):
    nodes = _nodes_as_dict(CONFIG)
    if any((n.get("monitor") or {}).get("type") == "tailscale" for n in nodes.values()):
        await TS.refresh()

    async def do(nid, n):
        m = n.get("monitor")
        if not m:
            res = {"state": "static", "latency_ms": None, "detail": "síťový prvek"}
        else:
            t = m.get("type")
            try:
                if t == "ping":
                    res = await pollers.poll_ping(m)
                elif t == "http":
                    res = await pollers.poll_http(m, client)
                elif t == "tailscale":
                    res = TS.lookup(m.get("target") or m.get("host"))
                elif t == "home_assistant":
                    res = await pollers.poll_home_assistant(m, client)
                elif t == "truenas":
                    res = await pollers.poll_truenas(m, client)
                else:
                    res = {"state": "unknown", "latency_ms": None, "detail": f"neznámý poller: {t}"}
            except Exception as e:
                res = {"state": "unknown", "latency_ms": None, "detail": str(e)[:120]}
        res["updated"] = time.time()
        STATUS[nid] = res

    await asyncio.gather(*[do(nid, n) for nid, n in nodes.items()])


async def poll_loop():
    interval = int(CONFIG.get("refresh_seconds", 30))
    async with httpx.AsyncClient(verify=False) as client:
        while True:
            try:
                await poll_once(client)
            except Exception as e:  # keep the loop alive no matter what
                print("poll error:", e)
            await asyncio.sleep(interval)


@app.on_event("startup")
async def _startup():
    load_config()
    asyncio.create_task(poll_loop())


@app.get("/api/config")
def api_config():
    return JSONResponse(public_config())


@app.get("/api/status")
def api_status():
    return JSONResponse(STATUS)


@app.get("/api/healthz")
def healthz():
    return {"ok": True, "nodes": len(_nodes_as_dict(CONFIG)), "polled": len(STATUS)}


@app.get("/")
def index():
    return FileResponse(FRONTEND / "index.html")
