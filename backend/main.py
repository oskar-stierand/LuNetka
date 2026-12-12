"""LuNeta — live network topology map.

Loads the topology from the data directory, polls every node's monitor on a
schedule and serves the topology (/api/config), live statuses (/api/status)
and the built frontend (frontend/dist).

Environment:
    DATA_DIR      where config.yaml and secrets.yaml live (default ./data, /data in Docker)
    CONFIG_PATH   legacy read-only config used when DATA_DIR has none (default ./config.yaml)
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import pollers
from .layout import build_view
from .store import LoadResult, Store

ROOT = Path(__file__).resolve().parent.parent
FRONTEND_DIST = ROOT / "frontend" / "dist"
log = logging.getLogger("luneta")


def default_store() -> Store:
    data_dir = Path(os.environ.get("DATA_DIR", ROOT / "data"))
    legacy = Path(os.environ.get("CONFIG_PATH", ROOT / "config.yaml"))
    return Store(data_dir, legacy)


class Runtime:
    """Holds the loaded config, the latest statuses and runs the poll loop."""

    def __init__(self, store: Store):
        self.store = store
        self.loaded = LoadResult("setup")
        self.status: dict[str, dict] = {}
        self.last_poll: float | None = None
        self.tailscale = pollers.TailscaleCache()

    def reload(self) -> None:
        self.loaded = self.store.load()
        if self.loaded.state == "error":
            log.warning("config error in %s: %s", self.loaded.source, self.loaded.issues)
        ids = {n.id for n in self.loaded.config.nodes} if self.loaded.config else set()
        self.status = {k: v for k, v in self.status.items() if k in ids}

    async def poll_once(self, ctx: pollers.PollContext) -> None:
        cfg = self.loaded.config
        if cfg is None:
            return
        if any(n.monitor and n.monitor.type == "tailscale" for n in cfg.nodes):
            await self.tailscale.refresh()
            ctx.tailscale = self.tailscale
        ctx.secrets = self.store.load_secrets()
        results = await asyncio.gather(*(pollers.poll_node(n, ctx) for n in cfg.nodes))
        self.status = {n.id: r for n, r in zip(cfg.nodes, results)}
        self.last_poll = time.time()

    async def run(self) -> None:
        async with httpx.AsyncClient() as client, httpx.AsyncClient(verify=False) as insecure:
            ctx = pollers.PollContext(client=client, insecure_client=insecure)
            while True:
                try:
                    await self.poll_once(ctx)
                except Exception:  # keep the loop alive no matter what
                    log.exception("poll cycle failed")
                cfg = self.loaded.config
                await asyncio.sleep(cfg.refresh_seconds if cfg else 5)

    def public_config(self) -> dict:
        """Config for the browser: monitors reduced to their type."""
        cfg = self.loaded.config
        if cfg is None:
            return {}
        data = cfg.model_dump(mode="json", exclude_none=True)
        for n in data["nodes"]:
            if "monitor" in n:
                n["monitor"] = {"type": n["monitor"]["type"]}
        return data


def create_app(store: Store | None = None, start_polling: bool = True) -> FastAPI:
    runtime = Runtime(store or default_store())

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        runtime.reload()
        task = asyncio.create_task(runtime.run()) if start_polling else None
        yield
        if task:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    app = FastAPI(title="LuNeta", lifespan=lifespan)
    app.state.runtime = runtime

    @app.get("/api/config")
    def api_config():
        ld = runtime.loaded
        return JSONResponse({
            "state": ld.state,
            "issues": ld.issues,
            "migrated": ld.migrated,
            "config": runtime.public_config(),
            "view": build_view(ld.config) if ld.config else None,
        })

    @app.get("/api/status")
    def api_status():
        return JSONResponse(runtime.status)

    @app.get("/api/healthz")
    def healthz():
        cfg = runtime.loaded.config
        age = round(time.time() - runtime.last_poll, 1) if runtime.last_poll else None
        return {"ok": True, "state": runtime.loaded.state,
                "nodes": len(cfg.nodes) if cfg else 0,
                "polled": len(runtime.status), "last_poll_age_s": age}

    if FRONTEND_DIST.is_dir():
        app.mount("/", StaticFiles(directory=FRONTEND_DIST, html=True), name="frontend")
    else:
        @app.get("/", response_class=HTMLResponse)
        def no_frontend():
            return ("<h1>LuNeta</h1><p>The frontend is not built. Run "
                    "<code>npm ci && npm run build</code> in <code>frontend/</code>, "
                    "or use the Vite dev server (<code>npm run dev</code>).</p>")

    return app


app = create_app()
