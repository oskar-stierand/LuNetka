"""LuNetka — live network topology map.

Loads the topology from the data directory, polls every node's monitor on a
schedule and serves the topology, live statuses, the setup/admin API and the
built frontend (frontend/dist).

Public (read-only, for the map):
    GET  /api/config  /api/status  /api/healthz  /api/auth
    GET  /api/history/{node_id}?range=24h|7d|30d
    GET  /api/history?id=a&id=b&range=…       (several nodes in one answer)
Demo (public, read-only; the fictional network of backend/demo, simulated, never saved):
    GET  /api/demo/config  /api/demo/status  /api/demo/review  /api/demo/changes
    GET  /api/demo/outages[/{node_id}]  /api/demo/summaries[/{id}]   (pre-written text, no API call)
    GET  /api/demo/history/{node_id}?range=24h|7d|30d
Prometheus (off until enabled in Settings → General; optional bearer token):
    GET  /metrics                  text exposition format, see backend/metrics.py
Browser speed test (public, capped; see backend/speedtest.py):
    GET  /api/speedtest/whoami     which node this browser is
    POST /api/speedtest            start a test → token
    GET  /api/speedtest/{token}/down?bytes=N   random bytes
    POST /api/speedtest/{token}/up             upload body, timed by the server
    POST /api/speedtest/{token}/done           store the result at the client's node
Setup (only while no admin password exists):
    POST /api/setup/password
Session:
    POST /api/login  /api/logout        login {password, remember}
Forgotten password (the code goes only to the server log and DATA_DIR, see backend/auth.py):
    POST /api/password-reset            write a one-time reset code to the log
    POST /api/password-reset/confirm    {code, password} → new password, logged in
Admin (session cookie + `X-LuNetka: 1` header):
    GET/PUT /api/admin/config      full config incl. monitors / replace it (PUT ?source= for the change log)
    GET     /api/admin/changes?after=&before=&limit=  the network change log, newest first (backend/netlog.py)
    POST    /api/admin/check       run one check now (the "Test" button)
    GET/PUT /api/admin/secrets     integration credentials (tokens never returned)
    GET  /api/admin/pangolin/sites  the sites of the connected Pangolin, for a device's settings
    POST    /api/admin/integrations/test
    POST    /api/admin/alerts/test   send a test notification to one alert channel
    POST    /api/admin/password    change the admin password
    POST    /api/admin/logout-others   log out every other browser (new session key, same password)
    POST    /api/admin/iperf3/{node_id}  measure the link to a device running `iperf3 -s`
    GET     /api/admin/review        the network review: rule findings (backend/review.py)
    GET     /api/admin/outages[/{node_id}]  repeated outages of the last 7 days (backend/outages.py)
    GET     /api/admin/summaries      weekly summaries, newest first (backend/weekly.py)
    POST    /api/admin/summaries      make one now (the last 7 days; the AI text if the assistant is on)
    GET     /api/admin/summaries/{id} one summary: facts + text
    POST    /api/admin/summaries/{id}/text  write its AI text (again) {language?}
    POST    /api/admin/assistant/chat    one AI assistant turn, streamed as NDJSON (backend/assistant.py)
    GET     /api/admin/assistant/proposals/{id}?conversation=  a config change proposal (never saved by itself)
    DELETE  /api/admin/assistant/proposals/{id}?conversation=  discard it (marks it; touches nothing else)
    POST    /api/admin/ports/{node_id}   start an open-port scan of the device {mode: common|full}
    GET     /api/admin/ports/{node_id}   the running scan or the last stored one (ports.json)
    DELETE  /api/admin/ports/{node_id}   stop the running scan
    POST    /api/admin/address/{node_id}  answer to a device's new address {action: accept|dismiss, address}
                                   or to another MAC at it {action: adopt, mac} (backend/addresses.py)
    POST    /api/admin/absent/{node_id}   keep a device that is long out of the network, or remove it
                                   {action: keep|remove} (backend/absence.py)

Environment:
    DATA_DIR      where config.yaml, secrets.yaml, auth.yaml, history.sqlite, links.json, ports.json, addresses.json, absence.json, reached.json and summaries.json live (default ./data, /data in Docker)
    CONFIG_PATH   legacy read-only config used when DATA_DIR has none (default ./config.yaml)
    LUNETKA_DEMO  1 = serve only the demo network, read-only (a public demo): every
                  /api/* path answers from backend/demo, admin login and saving are
                  off, nothing is polled, discovered, alerted or written to DATA_DIR
    LUNETKA_DEMO_AI_KEY  with LUNETKA_DEMO: an Anthropic API key that turns the AI
                  assistant on for every visitor (its tools only see demo data)
    LUNETKA_ALLOWED_HOSTS  extra names the server answers to (comma separated,
                  `*.example.com`, `*` = no check); see backend/hosts.py. Addresses,
                  local names and names an admin has logged in under need no entry
    LUNETKA_INSTALL  truenas | docker | macos | homeassistant | manual: where the
                  "Forgot password?" page says the server log is (set by the image, the
                  TrueNAS app, the Home Assistant app and the Mac launcher; unset →
                  homeassistant with a SUPERVISOR_TOKEN, docker inside a container,
                  else manual). homeassistant also turns on Ingress login, the
                  Supervisor's Home Assistant API and the lan_access option
                  (backend/hassio.py)
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import re
import sys
import time
from contextlib import asynccontextmanager
from functools import partial
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx
from fastapi import Body, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError

import yaml

from . import absence, addresses, alerts, assistant, clients, hassio, hosts, metrics, discovery, linkspeed, macs, netlog, outages, pangolin, parents, pollers, portscan, presence, proposals, reboots, review, tailnet, updates, weekly
from .demo import DemoRuntime
from .auth import (COOKIE, MIN_PASSWORD, RESET_FILE, SESSION_SECONDS, SHORT_SESSION_SECONDS, Auth,
                   LoginThrottle, format_code)
from .history import RANGES, History
from .layout import build_view, public_config
from .migrate import migrate
from .speedtest import SpeedTestError, SpeedTests, download_mbit
from .schema import ALERT_CHANNELS, AlertSettings, Config, ConfigError, Issue, Node, parse_config
from .store import LoadResult, Secrets, Store, dump_config

HISTORY_BATCH_MAX = 100  # nodes in one /api/history answer; the device list asks for fewer

ROOT = Path(__file__).resolve().parent.parent
FRONTEND_DIST = ROOT / "frontend" / "dist"
log = logging.getLogger("lunetka")
STALE_FACTOR = 4   # /api/healthz: polling counts as stuck after this many refresh intervals…
OUTAGES_CACHE_S = 60  # the 7-day repeated-outage report is reused this long
STALE_MIN_S = 120  # …but never sooner (a slow cycle with many timeouts is not stuck)


class FrontendFiles(StaticFiles):
    """Built frontend: index.html is always revalidated (new versions show up at once),
    hashed files in /assets are cached for a year."""

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        if path.startswith("assets/"):
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        else:
            response.headers["Cache-Control"] = "no-cache"
        return response


def default_store() -> Store:
    data_dir = Path(os.environ.get("DATA_DIR", ROOT / "data"))
    legacy = Path(os.environ.get("CONFIG_PATH", ROOT / "config.yaml"))
    return Store(data_dir, legacy)


async def _no_overlay() -> dict:
    return {}


def _clients() -> tuple[httpx.AsyncClient, httpx.AsyncClient]:
    return httpx.AsyncClient(), httpx.AsyncClient(verify=False)


class Runtime:
    """Holds the loaded config, the latest statuses and runs the poll loop."""

    def __init__(self, store: Store, linkspeed_enabled: bool = True):
        self.store = store
        self.loaded = LoadResult("setup")
        self.status: dict[str, dict] = {}
        self.last_poll: float | None = None
        self.polls = 0                       # finished cycles (for /metrics)
        self.poll_errors = 0                 # cycles that raised
        self.poll_duration: float | None = None  # seconds, the last finished cycle
        self.started = time.time()
        self.tailscale = pollers.TailscaleCache()
        self.pangolin = pangolin.PangolinCache()
        self.history = History(store.data_dir)
        self.alerts = alerts.Alerts(store)
        self.log_tracker = alerts.Tracker(log_all=True)  # the change log's down / up / reboot (netlog.py)
        self.reached = presence.Reached(store.data_dir)  # where this machine was when a site last answered
        self.reboots = reboots.RebootWatch()   # `unifi` checks: uptime that dropped
        self.linkspeed = linkspeed.LinkSpeed(store.data_dir, enabled=linkspeed_enabled)
        self.linkspeed.on_update = lambda: self.linkspeed.attach(self.status)
        self.macs = macs.MacCache()           # MACs seen in this machine's ARP cache (memory only)
        self.read_arp = discovery.read_arp_cache
        self.addresses = addresses.AddressBook(store.data_dir, enabled=linkspeed_enabled)  # devices whose IP changes
        self.addresses.on_log = self.log_entries
        self.addresses.on_change = self.wake
        self.absence = absence.AbsenceBook(store.data_dir)  # phones and laptops that leave the network
        self.clients = clients.ClientLists()  # client lists for the device search (memory only)
        self._known_clients: tuple[set[str], set[str]] | None = None  # (MACs, sources), see note_clients
        self._clients_touched = 0.0
        self.tz = None                        # the server's local time zone (TZ)
        self._outages: tuple[float, dict] | None = None   # (when, the 7-day report), cached briefly
        self._wake: asyncio.Event | None = None
        self._loop: asyncio.AbstractEventLoop | None = None

    def reload(self, source: str | None = None) -> None:
        """Load the config from disk. `source` (a netlog.SOURCES code): the UI just saved
        it, so what changed goes into the change log."""
        old = self.loaded.config
        self.loaded = self.store.load()
        if source and self.loaded.config is not None:
            try:
                self.history.log(netlog.config_entries(old, self.loaded.config, source))
            except Exception:  # the log must never break a save
                log.exception("change log of a config save failed")
        if self.loaded.state == "error":
            log.warning("config error in %s: %s", self.loaded.source, self.loaded.issues)
        ids = {n.id for n in self.loaded.config.nodes} if self.loaded.config else set()
        self.status = {k: v for k, v in self.status.items() if k in ids}
        if self.loaded.config:
            self.addresses.sync(self.loaded.config)
        self.wake()

    def log_entries(self, entries: list[dict]) -> None:
        try:
            self.history.log(entries)
        except Exception:  # the log must never break what it reports
            log.exception("change log write failed")

    def current_config(self) -> Config | None:
        """The config with the devices that LuNetka follows (DHCP) at their current address:
        for everything that talks to a device, never for saving."""
        return self.addresses.effective(self.loaded.config) if self.loaded.config else None

    def wake(self) -> None:
        """Start the next poll cycle now."""
        if self._wake and self._loop:
            # reload() also runs in the threadpool (sync handlers); an asyncio.Event is not thread-safe
            self._loop.call_soon_threadsafe(self._wake.set)  # poll the new topology right away

    async def poll_once(self, ctx: pollers.PollContext) -> None:
        saved = self.loaded.config
        if saved is None:
            return
        self.addresses.sync(saved)
        cfg = self.addresses.effective(saved)   # what is checked; `saved`: what the user set
        use_ts = tailnet.needs_tailscale(cfg)
        if use_ts:
            await self.tailscale.refresh()
            ctx.tailscale = self.tailscale
        ctx.secrets = self.store.load_secrets()
        ctx.pangolin = partial(self.read_pangolin, ctx)
        ctx.tailnet_pings = {}   # a Tailscale IP is pinged once in a cycle
        # the Tailscale layer: VPN state of physical devices that are in the tailnet
        # (alongside the checks: without a readable status it pings, like a Tailscale check)
        layer = tailnet.overlay_live(cfg, self.tailscale, ctx) if use_ts else _no_overlay()
        *results, overlay, published = await asyncio.gather(
            *(pollers.poll_node(n, ctx) for n in cfg.nodes), layer, self.pangolin_layer(cfg, ctx))
        status = {n.id: r for n, r in zip(cfg.nodes, results)}
        for node_id, vpn in overlay.items():
            status[node_id]["tailscale"] = vpn
        for node_id, layer_ in published.items():
            status[node_id]["pangolin"] = layer_
        # hardware addresses, right after the pings: did the device itself answer, or did DHCP
        # give its address to another one?
        try:
            arp = await self.read_arp()
        except Exception:  # never let the ARP cache break a cycle
            log.debug("ARP cache not readable", exc_info=True)
            arp = {}
        self.addresses.judge(cfg, status, arp)
        # a laptop away from home: this machine, Tailscale fallback, sites it is not in
        nets = await presence.local_networks()
        vpn = self.tailscale.available and self.tailscale.running if use_ts else None
        urls = {"home_assistant": ctx.secrets.ha_url, "truenas": ctx.secrets.truenas_url,
                "pangolin": ctx.secrets.pangolin_url}
        await presence.apply(cfg, status, nets, memory=self.reached, vpn=vpn, urls=urls)
        # an integration that is silent: is it an outage, and is its device on the map?
        services = {"away": presence.services_away(urls, nets, self.reached, vpn),
                    "hosts": presence.service_hosts(cfg, urls)}
        # the MAC shown: the config's, else the device's own from the ARP cache
        self.macs.update(cfg, arp)
        self.macs.seen.update(self.addresses.known_macs())
        macs.attach(cfg, status, self.macs)
        # devices that do not answer at their address are looked for in the background
        missing = self.addresses.conclude(cfg, status)
        self.addresses.save()
        self.addresses.start(cfg, missing, self.read_arp, self.fresh_sightings(), nets,
                             lambda n: pollers.poll_node(n, ctx))
        # a phone that is out is not an outage
        self.log_entries(self.absence.update(cfg, status, {k: r.mac for k, r in self.addresses.records.items() if r.mac},
                                             self.fresh_lists()))
        # link speeds: background work is only started here, never awaited
        await self.linkspeed.refresh(cfg, status, ctx.client, ctx.secrets, ctx.insecure_client)
        self.linkspeed.attach(status)
        # reboots: marks status[id]["reboot"] for this cycle; alerts and history read it
        # (alerts, reboots and the log get the saved config: a followed address is not an edit)
        self.reboots.update(saved, status)
        self.status = status
        await self.alerts.observe(saved, status, **services)
        self.last_poll = time.time()
        self.history.record(absence.recorded(status), self.last_poll)
        try:
            self.history.log(netlog.state_entries(self.log_tracker.update(saved, status, self.last_poll, **services)),
                             self.last_poll)
        except Exception:  # the change log must never break the poll loop
            log.exception("change log evaluation failed")

    async def read_pangolin(self, ctx: pollers.PollContext, force: bool = False) -> pangolin.PangolinCache:
        s = pangolin.settings(ctx.secrets)
        await self.pangolin.refresh(s, ctx.http(s.verify_tls), force)
        return self.pangolin

    async def pangolin_layer(self, cfg: Config, ctx: pollers.PollContext) -> dict[str, dict]:
        """Sites and published resources per device; never breaks a poll cycle."""
        if not pangolin.needed(cfg):
            return {}
        try:
            return pangolin.overlay(cfg, await self.read_pangolin(ctx))
        except Exception:
            log.exception("Pangolin layer failed")
            return {}

    async def run(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._wake = asyncio.Event()
        client, insecure = _clients()
        async with client, insecure:
            ctx = pollers.PollContext(client=client, insecure_client=insecure)
            while True:
                self._wake.clear()
                start = time.perf_counter()
                try:
                    await self.poll_once(ctx)
                    if self.loaded.config is not None:
                        self.polls += 1
                        self.poll_duration = round(time.perf_counter() - start, 3)
                except Exception:  # keep the loop alive no matter what
                    self.poll_errors += 1
                    log.exception("poll cycle failed")
                cfg = self.loaded.config
                with contextlib.suppress(asyncio.TimeoutError):
                    await asyncio.wait_for(self._wake.wait(), cfg.refresh_seconds if cfg else 5)

    def fresh_sightings(self) -> list[dict]:
        """Client list rows recent enough to say where a device is now."""
        return [s for _, rows in self.fresh_lists() for s in rows]

    def fresh_lists(self) -> list[tuple[float, list[dict]]]:
        """The client lists read lately: [(when, rows)]."""
        oldest = time.time() - addresses.LISTS_MAX_AGE
        return [(e["at"], e.get("sightings", [])) for e in self.clients.cache.values() if e.get("at", 0) >= oldest
                and e.get("reason") in ("clients_ok", "clients_partial")]

    async def read_clients(self) -> tuple[list[dict], list[dict]]:
        """Read every configured client list now → (sightings, source statuses)."""
        cfg, s = self.loaded.config, self.store.load_secrets()
        await self.clients.refresh(cfg, s)
        self.note_clients()
        return self.clients.sightings(), self.clients.status(cfg, s)

    def client_devices(self, draft: list[dict] | None = None) -> list[dict]:
        """Every device the client lists know, with a suggested parent and `in_config`.
        `draft`: the editor's unsaved nodes (`draft_nodes`) instead of the saved map."""
        nodes = self.node_dicts(draft)
        devices = parents.suggest([], nodes, self.clients.sightings())
        ips = {n.get("address") for n in nodes if n.get("address")}
        macs_ = {n.get("mac") for n in nodes if n.get("mac")}
        devices = self.addresses.annotate(self.loaded.config, devices)
        for d in devices:
            d["in_config"] = bool(d.get("node")) or bool(d.get("mac") and d["mac"] in macs_) \
                or (d["ip"] in ips and not d.get("not_node"))
        return devices

    def note_clients(self) -> None:
        """After a client list read: log devices never seen before (netlog.client_entries)."""
        try:
            if self._known_clients is None:
                self._known_clients = self.history.known_clients()
            known, baselined = self._known_clients
            ok = {src for src, e in self.clients.cache.items()
                  if e.get("reason") in ("clients_ok", "clients_partial")}
            if not ok:
                return
            entries, seen = netlog.client_entries(self.loaded.config, self.client_devices(), known, baselined, ok)
            self.history.log(entries)
            # every MAC's "last seen" once a day (History forgets MACs away for months), new ones at once
            now = time.time()
            daily = now - self._clients_touched >= 86400
            if daily:
                self._clients_touched = now
            self.history.remember_clients(seen if daily else seen - known, ok - baselined, now)
            known |= seen
            baselined |= ok
        except Exception:
            log.exception("noting new clients failed")

    async def run_clients(self) -> None:
        """Keep the client lists fresh in the background, so Settings can show
        devices that are not on the map yet without a search."""
        while True:
            try:
                cfg = self.loaded.config
                if cfg is not None:
                    await self.clients.refresh(cfg, self.store.load_secrets())
                    self.note_clients()
            except Exception:
                log.exception("client list refresh failed")
            await asyncio.sleep(clients.REFRESH_SECONDS)

    def node_dicts(self, draft: list[dict] | None = None) -> list[dict]:
        """The map's nodes for the device search. `draft`: the editor's unsaved nodes
        (`draft_nodes`) instead of the saved ones; a device LuNetka follows (DHCP) is
        at its current address either way, unless the draft gave it another one."""
        cfg = self.current_config()
        if draft is None:
            return [n.model_dump(mode="json", exclude_none=True) for n in cfg.nodes] if cfg else []
        saved = {n.id: n.address for n in self.loaded.config.nodes} if self.loaded.config else {}
        now = {n.id: n.address for n in cfg.nodes} if cfg else {}
        return [{**d, "address": now[d["id"]]} if d["id"] in now and now[d["id"]] and d.get("address") == saved.get(d["id"])
                else d for d in draft]

    async def check_node(self, node: dict) -> dict:
        """Run a single node's monitor once, outside the loop (the UI's Test button)."""
        spec = {k: node.get(k) for k in ("type", "name", "address", "tailscale", "monitor") if node.get(k) is not None}
        spec.update(id="check", site="check", name=spec.get("name") or "check")
        cfg = parse_config({"version": 2, "sites": [{"id": "check", "name": "check"}], "nodes": [spec]})
        n = cfg.nodes[0]
        client, insecure = _clients()
        async with client, insecure:
            ctx = pollers.PollContext(client=client, insecure_client=insecure,
                                      secrets=self.store.load_secrets())
            if n.monitor and n.monitor.type == "tailscale":
                await self.tailscale.refresh()
                ctx.tailscale = self.tailscale
            ctx.pangolin = partial(self.read_pangolin, ctx, True)
            return await pollers.poll_node(n, ctx)

    def outage_report(self, node: str | None = None) -> dict:
        """Repeated outages of the last 7 days (backend/outages.py). The whole-network report
        is cached for OUTAGES_CACHE_S (the change log asks with every refresh). Reads SQLite:
        call it off the event loop."""
        if node is not None:
            return outages.report(self.loaded.config, self.history, tz=self.tz, node=node)
        now = time.time()
        if self._outages is None or now - self._outages[0] > OUTAGES_CACHE_S:
            self._outages = (now, outages.report(self.loaded.config, self.history, now, self.tz))
        return self._outages[1]

    def review(self) -> dict:
        """The network review (backend/review.py): findings from the config, the last
        poll and the history. Reads SQLite: call it off the event loop."""
        cfg = self.loaded.config
        try:
            uptime = self.history.summary(review.HISTORY_DAYS)
            repeated = self.outage_report()["findings"]
        except Exception:  # a broken history file must not break the review
            log.exception("history summary failed")
            uptime, repeated = {}, []
        return {"checked_at": self.last_poll, "days": review.HISTORY_DAYS,
                "findings": review.run(cfg, self.status, uptime, repeated)}

    def public_config(self) -> dict:
        """Config for the map: monitors reduced to their type."""
        return public_config(self.loaded.config)


def same_origin(a: Any, b: Any) -> bool:
    """Do two addresses name the same server (scheme, host and port)? A stored token, key
    or password belongs to the server it was saved for: it is used with an address from
    a request only when this says yes, otherwise anyone with an admin session could have
    it sent to a server of their own. Unreadable addresses are never the same."""
    def origin(url: Any) -> tuple | None:
        url = str(url or "").strip()
        if not url or "\\" in url or any(c.isspace() or ord(c) < 32 for c in url):
            return None
        if "://" not in url:
            url = "https://" + url  # as the ntfy channel reads an address without a scheme
        try:
            p = urlsplit(url)
            port = p.port
        except ValueError:
            return None
        scheme = p.scheme.lower()
        if not p.hostname:
            return None
        return scheme, p.hostname.lower().rstrip("."), port or {"http": 80, "https": 443}.get(scheme)
    oa = origin(a)
    return oa is not None and oa == origin(b)


def address_moved(old: Any, new: Any) -> bool:
    """Saving `new` over `old` points an integration at another server (or at none)."""
    old, new = str(old or "").strip(), str(new or "").strip()
    return old != new and not same_origin(old, new)


MAX_BODY = 2_000_000
# the browser speed test uploads tens of megabytes on purpose; it has caps of its own
_BODY_UNLIMITED = re.compile(r"/api/speedtest/[^/]+/up$")


class BodyLimit:
    """Refuse request bodies over MAX_BODY (413, code request_too_large). Nothing LuNetka
    receives is larger (the biggest is a config import, 1 MB of YAML), and without a limit
    the public endpoints (login, password reset) read whatever is sent into memory.
    By Content-Length when there is one; otherwise counted while it is read."""

    def __init__(self, app, limit: int = MAX_BODY):
        self.app, self.limit = app, limit

    async def _refuse(self, send) -> None:
        body = json.dumps({"error": "request_too_large",
                           "issues": [Issue("request_too_large", max_mb=self.limit // 1_000_000)]}).encode()
        await send({"type": "http.response.start", "status": 413,
                    "headers": [(b"content-type", b"application/json"),
                                (b"content-length", str(len(body)).encode()), (b"connection", b"close")]})
        await send({"type": "http.response.body", "body": body})

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http" or _BODY_UNLIMITED.search(scope.get("path") or ""):
            await self.app(scope, receive, send)
            return
        length = dict(scope.get("headers") or []).get(b"content-length", b"").decode("latin-1")
        if length.isdigit() and int(length) > self.limit:
            await self._refuse(send)
            return
        got = 0
        over = started = False

        async def limited_receive():
            nonlocal got, over
            if over:
                return {"type": "http.disconnect"}
            msg = await receive()
            if msg["type"] == "http.request":
                got += len(msg.get("body") or b"")
                if got > self.limit:
                    over = True  # the app sees a closed connection and reads no further
                    return {"type": "http.disconnect"}
            return msg

        async def limited_send(msg) -> None:
            nonlocal started
            if over and not started:
                return  # whatever the app says about its broken body: the answer is the 413 below
            started = started or msg["type"] == "http.response.start"
            await send(msg)

        try:
            await self.app(scope, limited_receive, limited_send)
        except Exception:
            if not over:
                raise
        if over and not started:
            await self._refuse(send)


async def test_integration(kind: str, url: str | None, credential: str | None, verify_tls: bool) -> dict:
    if not url or not credential:
        return pollers.result("unknown", "integration_not_configured", integration=kind)
    path = {"home_assistant": "/api/", "truenas": "/api/v2.0/system/info"}[kind]
    async with httpx.AsyncClient(verify=verify_tls) as client:
        start = time.perf_counter()
        try:
            r = await client.get(url.rstrip("/") + path, timeout=8,
                                 headers={"Authorization": f"Bearer {credential}"})
        except Exception:
            return pollers.result("down", "integration_unreachable", integration=kind)
    lat = round((time.perf_counter() - start) * 1000, 1)
    if r.status_code in (401, 403):
        return pollers.result("down", "integration_unauthorized", lat, integration=kind)
    if r.status_code != 200:
        return pollers.result("down", "http_status", lat, status=r.status_code)
    params: dict[str, Any] = {"integration": kind}
    if kind == "truenas":
        with contextlib.suppress(Exception):
            params["version"] = str(r.json().get("version", ""))[:40]
    return pollers.result("online", "integration_ok", lat, **params)


async def test_unifi(u: clients.UnifiSettings) -> dict:
    """The UniFi controller's Test button: how many clients it lists."""
    if not u.configured:
        return pollers.result("unknown", "integration_not_configured", integration="unifi")
    start = time.perf_counter()
    try:
        async with httpx.AsyncClient(verify=u.verify_tls) as client:
            found = await asyncio.wait_for(clients.unifi_sightings(u, client), clients.SOURCE_TIMEOUT)
    except clients.SourceError as e:
        return pollers.result("down", e.code, **{"integration": "unifi", **e.params})
    except asyncio.TimeoutError:
        return pollers.result("down", "integration_unreachable", integration="unifi")
    lat = round((time.perf_counter() - start) * 1000, 1)
    count = sum(1 for x in found if x["kind"] in ("uplink", "tracker"))
    return pollers.result("online", "clients_ok", lat, integration="unifi", count=count)


MAX_DRAFT_NODES = 2000


def draft_nodes(raw: Any) -> list[dict] | None:
    """The map's nodes as the Settings editor has them right now, unsaved (`nodes` of a
    search request), for the parent suggestions: a switch added a minute ago already
    counts as a parent. None: nothing usable was sent, so the saved map is used.
    A node is taken as the schema reads it (the MAC in one spelling); one that is
    half filled in keeps the fields a suggestion needs, as text. Never saved."""
    if not isinstance(raw, list):
        return None
    out: list[dict] = []
    seen: set[str] = set()
    for d in raw[:MAX_DRAFT_NODES]:
        if not isinstance(d, dict) or not isinstance(d.get("id"), str) or not d["id"] or d["id"] in seen:
            continue
        try:
            node = Node.model_validate(d).model_dump(mode="json", exclude_none=True)
        except Exception:  # work in progress: a missing name, a MAC being typed
            node = {k: d[k].strip() for k in ("id", "name", "type", "parent", "site", "address")
                    if isinstance(d.get(k), str) and d[k].strip()}
            node.setdefault("name", node["id"])
        seen.add(node["id"])
        out.append(node)
    return out


def _issues_response(issues: list[Issue], status: int = 422) -> JSONResponse:
    return JSONResponse({"issues": issues}, status_code=status)


def assistant_settings(s: Secrets) -> assistant.Settings:
    model = s.assistant_model if s.assistant_model in assistant.MODELS else assistant.DEFAULT_MODEL
    return assistant.Settings(enabled=s.assistant_enabled, model=model, api_key=s.assistant_key)


INSTALLS = ("truenas", "docker", "macos", "homeassistant", "manual")


def install_kind() -> str:
    """How this server was installed, so the "Forgot password?" page can say where
    its log is: LUNETKA_INSTALL (the Dockerfile, the TrueNAS app and the Mac
    launcher set it), else a container guess, else "manual"."""
    kind = os.environ.get("LUNETKA_INSTALL", "").strip().lower()
    if kind in INSTALLS:
        return kind
    if hassio.active():
        return "homeassistant"
    return "docker" if Path("/.dockerenv").exists() else "manual"


def version() -> str:
    """The version this server was built as (the release workflow sets it), "dev" from source."""
    return os.environ.get("LUNETKA_VERSION", "").strip()[:40] or "dev"


def reset_notice(code: str, expires: int) -> str:
    """The text written to the log and to DATA_DIR/password-reset-code.txt."""
    until = time.strftime("%Y-%m-%d %H:%M", time.localtime(expires))
    line = "=" * 64
    return (f"{line}\n"
            f"LuNetka password reset code: {format_code(code)}\n"
            f"Valid until {until} (15 minutes), once. Enter it on the login page\n"
            f"under \"Forgot password?\" together with a new password.\n"
            f"Did not ask for it? Ignore it: the password stays the same.\n"
            f"{line}\n")


def demo_env() -> bool:
    """LUNETKA_DEMO=1: the server runs only the demo network (see the module docstring)."""
    return os.environ.get("LUNETKA_DEMO", "").strip().lower() in ("1", "true", "yes", "on")


def demo_assistant_settings(s: Secrets) -> assistant.Settings:
    """The assistant of a LUNETKA_DEMO server: the stored one if it is on, else
    LUNETKA_DEMO_AI_KEY. Off when neither is set."""
    stored = assistant_settings(s)
    if stored.ready:
        return stored
    key = os.environ.get("LUNETKA_DEMO_AI_KEY", "").strip() or None
    return assistant.Settings(enabled=bool(key), model=assistant.DEFAULT_MODEL, api_key=key)


def create_app(store: Store | None = None, start_polling: bool = True,
               assistant_client: Any = None, demo_only: bool | None = None,
               demo: DemoRuntime | None = None) -> FastAPI:
    """`assistant_client`: a factory api_key → Anthropic client (tests pass a fake).
    `demo_only`: serve only the demo network (default: the LUNETKA_DEMO variable).
    `demo`: the demo runtime (tests pass one with a fixed clock)."""
    store = store or default_store()
    demo_only = demo_env() if demo_only is None else demo_only
    # the demo network (backend/demo): in memory only, computed on request, never saved
    demo_rt = demo or DemoRuntime()
    runtime = demo_rt if demo_only else Runtime(store, linkspeed_enabled=start_polling)
    if demo_only:  # the assistant's tools only ever see the demo, and its `ping` sends nothing
        ai = assistant.Assistant(demo_rt, lambda: demo_assistant_settings(store.load_secrets()),
                                 client_factory=assistant_client or assistant.default_client_factory,
                                 ping=demo_rt.ping)
    scans: dict[str, discovery.ScanJob] = {}

    def latest_scan() -> dict | None:
        """The newest finished device search (the assistant's get_search_results)."""
        done = [j for j in scans.values() if j.state == "done"]
        if not done:
            return None
        job = max(done, key=lambda j: j.started)
        return {**job.view(), "gateway": job.gateway}

    if not demo_only:
        ai = assistant.Assistant(runtime, lambda: assistant_settings(store.load_secrets()),
                                 client_factory=assistant_client or assistant.default_client_factory,
                                 search_results=latest_scan)
    # weekly summaries (backend/weekly.py): always Haiku, the same key and client as the chat
    summaries = None if demo_only else weekly.Weekly(
        runtime, store.data_dir, lambda: assistant_settings(store.load_secrets()), ai._client)
    # the daily check for a newer release (backend/updates.py); not in the demo
    update_check = updates.UpdateCheck(
        store.data_dir, off=demo_only,
        enabled=lambda: bool(runtime.loaded.config and runtime.loaded.config.update_check),
        notify=lambda latest, current: runtime.history.log(
            [netlog.entry("update_available", version=latest, current=current)]))
    speedtests = SpeedTests()
    auth = Auth(store.data_dir)
    throttle = LoginThrottle()
    scan_tasks: set[asyncio.Task] = set()
    port_store = portscan.PortStore(store.data_dir)
    port_jobs: dict[str, portscan.PortScanJob] = {}   # node id → latest scan started since the app started
    port_tasks: dict[str, asyncio.Task] = {}

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if demo_only:  # nothing to load, poll or close: the demo is computed on request
            yield
            return
        runtime.reload()
        tasks = [asyncio.create_task(runtime.run()), asyncio.create_task(runtime.run_clients()),
                 asyncio.create_task(summaries.run()),
                 asyncio.create_task(update_check.run())] if start_polling else []
        yield
        for task in tasks:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        for t in list(port_tasks.values()):
            t.cancel()
        # a message that is just being sent ("the router is down") is not cut off, but a
        # channel that hangs must not hold the stop either
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(runtime.alerts.drain(), alerts.DRAIN_SECONDS)
        await runtime.linkspeed.close()
        await runtime.addresses.close()
        runtime.absence.save()   # "last seen" up to now
        runtime.history.close()

    app = FastAPI(title="LuNetka", lifespan=lifespan)
    app.state.runtime = runtime
    app.state.demo = demo_rt
    app.state.assistant = ai
    app.state.summaries = summaries
    app.state.update_check = update_check
    app.state.auth = auth
    app.add_middleware(BodyLimit)

    # The Home Assistant app with "Access from the network" off: only the Supervisor
    # (Ingress) and loopback (the healthcheck) are answered. The app restarts when
    # its options change, so they are read once.
    if not demo_only and hassio.active() and not hassio.lan_access(store.data_dir):
        @app.middleware("http")
        async def ingress_only(request: Request, call_next):
            if not hassio.allowed_without_lan(request.client.host if request.client else None):
                return JSONResponse({"error": "lan_access_disabled"}, status_code=403)
            return await call_next(request)

    # The Host header (backend/hosts.py): a name that a stranger can point at this
    # machine (DNS rebinding) gets only the login, until an admin has used it. A public
    # demo has nothing to protect; the Supervisor's Ingress carries Home Assistant's name.
    host_check = hosts.HostCheck(store.data_dir)
    app.state.hosts = host_check
    if not demo_only:
        @app.middleware("http")
        async def known_host(request: Request, call_next):
            ok, name = host_check.allowed(request.headers.get("host"))
            if not ok and hassio.active() and (request.client.host if request.client else None) == hassio.INGRESS_PEER:
                ok = True
            if not ok and name and auth.verify_token(request.cookies.get(COOKIE)):
                host_check.trust(name)   # only an admin has a session under this name
                ok = True
            request.state.known_host = ok
            if not ok and hosts.guarded(request.url.path):
                return JSONResponse({"error": "unknown_host", "host": name or ""}, status_code=403)
            return await call_next(request)

    # ------------------------------------------------------------ helpers
    def peer(request: Request) -> str | None:
        return request.client.host if request.client else None

    def ingress(request: Request) -> bool:
        """Opened from Home Assistant's sidebar: HA already logged this admin in."""
        return not demo_only and hassio.from_ingress(peer(request), request.headers)

    def logged_in(request: Request) -> bool:
        return ingress(request) or auth.verify_token(request.cookies.get(COOKIE))

    def start_session(request: Request, response: Response, remember: bool = True,
                      expires: int | None = None) -> None:
        """Set the session cookie. remember=False: a cookie that ends with the browser
        session (and a token of SHORT_SESSION_SECONDS). `expires`: re-issue after the
        key changed (password change, "log out other browsers") keeping the expiry."""
        now = int(time.time())
        if expires is not None:
            remember = expires - now > SHORT_SESSION_SECONDS
            token = auth.issue_token(expires=expires)
        else:
            token = auth.issue_token(seconds=SESSION_SECONDS if remember else SHORT_SESSION_SECONDS)
            expires = auth.token_expires(token)
        response.set_cookie(COOKIE, token, max_age=(expires - now) if remember else None, httponly=True,
                            samesite="strict", secure=request.url.scheme == "https", path="/")

    def csrf(request: Request) -> None:
        if request.headers.get("x-lunetka") != "1":
            raise HTTPException(403, "missing X-LuNetka header")

    def admin(request: Request) -> None:
        if demo_only:  # a public demo: no admin, nothing can be changed
            raise HTTPException(403, "demo_read_only")
        if not logged_in(request):
            raise HTTPException(401, "login required")
        if request.method not in ("GET", "HEAD"):
            csrf(request)

    def not_demo() -> None:
        """Endpoints that write, measure or log in: off on a LUNETKA_DEMO server."""
        if demo_only:
            raise HTTPException(403, "demo_read_only")

    # ------------------------------------------------------------ public
    def config_view(rt) -> JSONResponse:
        ld = rt.loaded
        return JSONResponse({
            "state": ld.state,
            "issues": ld.issues,
            "migrated": ld.migrated,
            "config": rt.public_config(),
            "view": build_view(ld.config) if ld.config else None,
            "demo": rt is demo_rt,
        })

    def history_view(rt, node_id: str, range: str) -> dict:
        cfg = rt.loaded.config
        if cfg is None or not any(n.id == node_id for n in cfg.nodes):
            raise HTTPException(404, "node not found")
        if range not in RANGES:
            raise HTTPException(400, "unknown range")
        return {"node": node_id, **rt.history.query(node_id, range)}

    def history_many(rt, ids: list[str], range: str) -> dict:
        """Several nodes at once, for the device list: one request per screen of rows
        instead of one per row. Ids that are not on the map are left out."""
        cfg = rt.loaded.config
        if range not in RANGES:
            raise HTTPException(400, "unknown range")
        if len(ids) > HISTORY_BATCH_MAX:
            raise HTTPException(400, "too many nodes")
        known = {n.id for n in cfg.nodes} if cfg else set()
        return {"range": range,
                "nodes": {i: {"node": i, **rt.history.query(i, range)} for i in dict.fromkeys(ids) if i in known}}

    @app.get("/api/config")
    def api_config():
        return config_view(runtime)

    @app.get("/api/status")
    def api_status(request: Request):
        return JSONResponse(runtime.status if logged_in(request)
                            else pangolin.public_status(absence.public_status(runtime.status)))

    @app.get("/api/history/{node_id}")
    def api_history(node_id: str, range: str = "24h"):
        """State and latency series of one node plus availability for 24h / 7d / 30d."""
        return history_view(runtime, node_id, range)

    @app.get("/api/history")
    def api_history_many(id: list[str] = Query(default=[]), range: str = "24h"):
        """The same as /api/history/{node_id} for several nodes: ?id=a&id=b."""
        return history_many(runtime, id, range)

    # ------------------------------------------------------------ demo (always public, read-only)
    # The in-app "View demo": the same views over the demo runtime. Nothing here reads
    # or writes DATA_DIR, and the demo has no poll loop, alerts or /metrics.
    @app.get("/api/demo/config")
    def demo_config():
        return config_view(demo_rt)

    @app.get("/api/demo/status")
    def demo_status():
        return JSONResponse(demo_rt.status)

    @app.get("/api/demo/history/{node_id}")
    def demo_history(node_id: str, range: str = "24h"):
        return history_view(demo_rt, node_id, range)

    @app.get("/api/demo/history")
    def demo_history_many(id: list[str] = Query(default=[]), range: str = "24h"):
        return history_many(demo_rt, id, range)

    @app.get("/api/demo/changes")
    def demo_changes(after: int | None = None, before: int | None = None, limit: int = Query(200, ge=1, le=1000)):
        """The demo's change log (public: the data is fictional)."""
        return changes_view(demo_rt, after, before, limit)

    @app.get("/api/demo/outages")
    def demo_outages():
        """Repeated outages of the demo (public: fictional data)."""
        return outages_view(demo_rt, None)

    @app.get("/api/demo/outages/{node_id}")
    def demo_outages_node(node_id: str):
        return outages_view(demo_rt, node_id)

    @app.get("/api/demo/summaries")
    def demo_summaries(language: str = "en"):
        """The demo's weekly summary (facts of the simulation, a pre-written text)."""
        return {"summaries": [weekly.brief(demo_rt.summary(language))], "ai": {"ready": False, "demo": True}}

    @app.get("/api/demo/summaries/{summary_id}")
    def demo_summary(summary_id: str, language: str = "en"):
        s = demo_rt.summary(language)
        if s["id"] != summary_id:
            raise HTTPException(404, "summary not found")
        return s

    @app.get("/api/demo/review")
    def demo_review():
        """The network review of the demo (public: the data is fictional)."""
        return demo_rt.review()

    @app.get("/api/healthz")
    def healthz():
        """200 while healthy, 503 when the poll loop is stuck: a config is loaded
        but no cycle finished for STALE_FACTOR × refresh_seconds (at least
        STALE_MIN_S), counted from start-up when none finished yet. The Docker
        HEALTHCHECK (`curl -f`) then marks the container unhealthy."""
        cfg = runtime.loaded.config
        now = time.time()
        age = round(now - runtime.last_poll, 1) if runtime.last_poll else None
        limit = max(STALE_MIN_S, STALE_FACTOR * cfg.refresh_seconds) if cfg else None
        # the demo has no loop that could get stuck: its status is computed on request
        stale = not demo_only and bool(cfg) and now - (runtime.last_poll or runtime.started) > limit
        body = {"ok": not stale, "version": version(), "state": runtime.loaded.state,
                "nodes": len(cfg.nodes) if cfg else 0,
                "polled": len(runtime.status), "last_poll_age_s": age, "stale_after_s": limit,
                "linkspeed": {} if demo_only else runtime.linkspeed.diag, "demo": demo_only}
        return JSONResponse(body, status_code=503) if stale else body

    @app.get("/metrics")
    def prometheus_metrics(request: Request):
        """404 while disabled (nothing to discover), 401 with a wrong or missing token."""
        if demo_only:  # never mixes the demo into a scrape (and a demo has nothing to watch)
            raise HTTPException(404, "metrics disabled")
        s = store.load_secrets()
        if not s.metrics_enabled:
            raise HTTPException(404, "metrics disabled")
        if not metrics.token_ok(s.metrics_token, request.headers.get("authorization")):
            raise HTTPException(401, "bearer token required", headers={"WWW-Authenticate": 'Bearer realm="lunetka"'})
        return Response(metrics.render(runtime), media_type=metrics.CONTENT_TYPE,
                        headers={"Cache-Control": "no-store"})

    # ------------------------------------------------------------ browser speed test
    def client_ip(request: Request) -> str:
        return linkspeed.normalize_ip(request.client.host if request.client else "")

    async def client_node(ip: str) -> tuple[str | None, bool]:
        cfg = runtime.current_config()
        local = linkspeed.is_local_client(ip, runtime.linkspeed.own)
        if cfg is None:
            return None, local
        node = await linkspeed.node_for_ip(cfg, runtime.status, ip, linkspeed.resolve_host)
        host = linkspeed.find_host_node(cfg, runtime.status, runtime.linkspeed.own)
        if node is None and local:
            node = host
        # e.g. this machine's Tailscale address: still the machine talking to itself
        return node, local or (node is not None and node == host)

    def panel_info(request: Request) -> dict:
        """The Home Assistant sidebar panel (Ingress): every request comes from the
        Supervisor's address, so the device behind the browser is unknown, and an
        upload is buffered by the Supervisor (16 MiB at most) before LuNetka sees
        it, so its timing says nothing. There the test measures the download only
        and stores nothing; `direct_port` is where the full test works (None with
        "Access from the network" off)."""
        if not ingress(request):
            return {"panel": False, "direct_port": None}
        try:
            port = int(os.environ.get("LUNETKA_PORT", "8467"))
        except ValueError:
            port = 8467
        return {"panel": True, "direct_port": port if hassio.lan_access(store.data_dir) else None}

    def speedtest_error(e: SpeedTestError) -> JSONResponse:
        code = {"speedtest_unknown": 404, "speedtest_too_large": 413}.get(e.code, 429)
        headers = {"Retry-After": str(e.retry_after)} if e.retry_after else None
        return JSONResponse({"error": e.code, "retry_after": e.retry_after}, status_code=code, headers=headers)

    @app.get("/api/speedtest/whoami", dependencies=[Depends(not_demo)])
    async def speedtest_whoami(request: Request):
        ip = client_ip(request)
        info = panel_info(request)
        node, local = (None, False) if info["panel"] else await client_node(ip)
        return {"ip": ip, "node": node, "local": local, **info}

    @app.post("/api/speedtest", dependencies=[Depends(not_demo), Depends(csrf)])
    async def speedtest_start(request: Request):
        ip = client_ip(request)
        try:
            t = speedtests.start(ip)
        except SpeedTestError as e:
            return speedtest_error(e)
        info = panel_info(request)
        node, local = (None, False) if info["panel"] else await client_node(ip)
        return {"token": t.token, "node": node, "local": local, "down_max": speedtests.down_max,
                "up_max": 0 if info["panel"] else speedtests.up_max,
                "seconds": speedtests.stream_seconds, **info}

    @app.get("/api/speedtest/{token}/down", dependencies=[Depends(not_demo)])
    def speedtest_down(request: Request, token: str, bytes: int = Query(25_000_000, ge=1)):
        try:
            t = speedtests.get(token, client_ip(request))
        except SpeedTestError as e:
            return speedtest_error(e)
        return StreamingResponse(speedtests.download(t, bytes), media_type="application/octet-stream",
                                 headers={"Cache-Control": "no-store", "Content-Encoding": "identity"})

    @app.post("/api/speedtest/{token}/up", dependencies=[Depends(not_demo), Depends(csrf)])
    async def speedtest_up(request: Request, token: str):
        try:
            t = speedtests.get(token, client_ip(request))
            length = request.headers.get("content-length")
            return await speedtests.upload(t, request.stream(), int(length) if length and length.isdigit() else None)
        except SpeedTestError as e:
            return speedtest_error(e)

    @app.post("/api/speedtest/{token}/done", dependencies=[Depends(not_demo), Depends(csrf)])
    async def speedtest_done(request: Request, token: str, data: dict = Body(default={})):
        ip = client_ip(request)
        try:
            t = speedtests.finish(token, ip)
        except SpeedTestError as e:
            return speedtest_error(e)
        down = download_mbit(t, data.get("down_bytes", 0), data.get("down_seconds", 0))
        info = panel_info(request)
        node, local = (None, False) if info["panel"] else await client_node(ip)
        stored = False
        # a test from this machine to itself only measures the loopback: shown, not stored
        if node and not local and (down or t.up_mbit):
            value = runtime.linkspeed.set_measured(node, down, t.up_mbit)
            stored = True
            if node in runtime.status:
                runtime.status[node]["link"] = runtime.linkspeed.view(node)
            log.info("speed test from %s (%s): down %s, up %s Mbit/s", ip, node, value["down_mbit"], value["up_mbit"])
        return {"node": node, "local": local, "stored": stored, "down_mbit": down,
                "up_mbit": None if info["panel"] else t.up_mbit, **info}

    @app.get("/api/auth")
    def api_auth(request: Request):
        if demo_only:  # a public demo: nobody logs in; the AI is open to all when a key is set
            return {"password_set": True, "logged_in": False, "min_password": MIN_PASSWORD,
                    "assistant": demo_assistant_settings(store.load_secrets()).ready, "demo": True,
                    "install": install_kind(), "version": version()}
        expires = auth.token_expires(request.cookies.get(COOKIE))
        via_ha = ingress(request)
        out = {"password_set": auth.password_set(), "logged_in": via_ha or expires is not None,
               "min_password": MIN_PASSWORD,
               # the map shows the "AI" button only when this is true (and the user is logged in)
               "assistant": assistant_settings(store.load_secrets()).ready, "demo": False,
               # where the server log is (the "Forgot password?" page explains how to read it)
               "install": install_kind(), "version": version()}
        if not getattr(request.state, "known_host", True):
            # an unknown name (backend/hosts.py): the frontend explains it and offers the login
            out.update(host_ok=False, host=hosts.host_name(request.headers.get("host")) or "")
        if via_ha:  # no LuNetka session to show or end: Home Assistant owns it
            out["ingress"] = True
        elif expires is not None:
            out["session_expires"] = expires
        return out

    # ------------------------------------------------------------ setup + session
    @app.post("/api/setup/password", dependencies=[Depends(not_demo), Depends(csrf)])
    def setup_password(request: Request, response: Response, password: str = Body(..., embed=True)):
        if auth.password_set():
            raise HTTPException(409, "password already set")
        if hassio.active() and not ingress(request):
            # the Home Assistant app: whoever reaches port 8467 first must not claim the
            # admin; the first password is set from the HA panel (Settings → Access)
            raise HTTPException(403, "set_password_in_home_assistant")
        try:
            auth.set_password(password)
        except ValueError as e:
            return _issues_response([Issue(str(e), min=MIN_PASSWORD)])
        start_session(request, response)
        return {"ok": True}

    def too_many(wait: int) -> JSONResponse:
        return JSONResponse({"error": "too_many_attempts", "retry_after": wait}, status_code=429,
                            headers={"Retry-After": str(wait)})

    @app.post("/api/login", dependencies=[Depends(not_demo), Depends(csrf)])
    def login(request: Request, response: Response, password: str = Body(...),
              remember: bool = Body(True)):
        client = request.client.host if request.client else "?"
        wait = throttle.retry_after(client)
        if wait:
            return too_many(wait)
        if not auth.verify_password(password):
            throttle.failed(client)
            return JSONResponse({"error": "wrong_password"}, status_code=401)
        throttle.succeeded(client)
        start_session(request, response, remember=remember)
        return {"ok": True}

    @app.post("/api/password-reset", dependencies=[Depends(not_demo), Depends(csrf)])
    def password_reset_request():
        """Write a one-time reset code to the server log and DATA_DIR. Anyone may ask;
        only someone who can read the server's output can use it."""
        if not auth.password_set():
            raise HTTPException(409, "no password set")
        code, expires = auth.create_reset_code()
        if code:  # None: an earlier one is still valid and stays (it is in the log and the file)
            text = reset_notice(code, expires)
            try:
                auth.write_reset_file(text)
            except OSError as e:  # the log still has it
                log.warning("cannot write %s: %s", RESET_FILE, e)
            # straight to stderr: the "lunetka" logger has no handler of its own, and
            # this must show in `docker logs`, the TrueNAS app log and the Mac app's log
            print("\n" + text, file=sys.stderr, flush=True)
        return {"ok": True, "expires": expires, "file": RESET_FILE, "install": install_kind()}

    @app.post("/api/password-reset/confirm", dependencies=[Depends(not_demo), Depends(csrf)])
    def password_reset_confirm(request: Request, response: Response, code: str = Body(...),
                               password: str = Body(...)):
        client = "reset:" + (request.client.host if request.client else "?")
        wait = throttle.retry_after(client)
        if wait:
            return too_many(wait)
        try:
            auth.use_reset_code(code, password, client=client[6:])
        except ValueError as e:
            if str(e) == "password_too_short":
                return _issues_response([Issue("password_too_short", min=MIN_PASSWORD)])
            throttle.failed(client)
            return JSONResponse({"error": "reset_code_invalid"}, status_code=401)
        throttle.succeeded(client)
        log.warning("the admin password was reset with a reset code (from %s)", client[6:])
        start_session(request, response)  # set_password rotated the key: every other browser is out
        return {"ok": True}

    @app.post("/api/logout", dependencies=[Depends(csrf)])
    def logout(response: Response):
        response.delete_cookie(COOKIE, path="/")
        return {"ok": True}

    # ------------------------------------------------------------ admin
    @app.get("/api/admin/config", dependencies=[Depends(admin)])
    def admin_get_config():
        ld = runtime.loaded
        cfg = ld.config.model_dump(mode="json", exclude_none=True) if ld.config else None
        return {"state": ld.state, "issues": ld.issues, "config": cfg}

    @app.put("/api/admin/config", dependencies=[Depends(admin)])
    def admin_put_config(data: dict = Body(...), source: str = Query("settings")):
        """Save the whole config. `source` says which part of the UI saved it (the change
        log's netlog.SOURCES: settings, assistant, wizard, rename, map)."""
        try:
            migrated, _ = migrate(data)
            cfg = parse_config(migrated)
            store.save(cfg)
        except ConfigError as e:
            return _issues_response(e.issues)
        except (KeyError, TypeError, ValueError, AttributeError) as e:  # a file migrate() cannot read
            return _issues_response([Issue("migration_failed", message=str(e)[:200])])
        runtime.reload(source if source in netlog.SOURCES else "settings")
        return {"ok": True, "yaml": dump_config(cfg)}

    @app.put("/api/admin/sites/{site_id}/width", dependencies=[Depends(admin)])
    def admin_site_width(site_id: str, width: int | None = Body(None, embed=True)):
        """Width of a location's box on the map (dragged on the map); null = automatic."""
        cfg = runtime.loaded.config
        if cfg is None or not any(x.id == site_id for x in cfg.sites):
            raise HTTPException(404, "site not found")
        data = cfg.model_dump(mode="json", exclude_none=True)
        for x in data["sites"]:
            if x["id"] == site_id:
                if width:
                    x["width"] = max(200, min(4000, int(width)))
                else:
                    x.pop("width", None)
        try:
            new = parse_config(data)
            store.save(new)
        except ConfigError as e:
            return _issues_response(e.issues)
        runtime.reload()
        return {"ok": True}

    @app.post("/api/admin/check", dependencies=[Depends(admin)])
    async def admin_check(node: dict = Body(..., embed=True)):
        try:
            return await runtime.check_node(node)
        except ConfigError as e:
            return _issues_response(e.issues)

    @app.get("/api/admin/config/export", dependencies=[Depends(admin)])
    def admin_export_config():
        ld = runtime.loaded
        if not ld.config:
            raise HTTPException(409, "no valid configuration to export")
        return Response(dump_config(ld.config), media_type="application/x-yaml",
                        headers={"Content-Disposition": 'attachment; filename="lunetka-config.yaml"'})

    @app.post("/api/admin/config/import", dependencies=[Depends(admin)])
    def admin_import_config(data: dict = Body(...)):
        """Check an uploaded YAML file ({yaml, apply:false}) and, if asked, replace
        the configuration with it ({apply:true})."""
        text = data.get("yaml")
        if not isinstance(text, str) or len(text) > 1_000_000:
            return _issues_response([Issue("yaml_error", message="")])
        try:
            raw = yaml.safe_load(text)
        except RecursionError:  # thousands of nested brackets: not a configuration
            return _issues_response([Issue("yaml_error", message="nested too deeply")])
        except yaml.YAMLError as e:
            line = getattr(getattr(e, "problem_mark", None), "line", None)
            where = f" (line {line + 1})" if line is not None else ""
            return _issues_response([Issue("yaml_error", message=f"{getattr(e, 'problem', '') or e}{where}"[:200])])
        if not isinstance(raw, dict):
            return _issues_response([Issue("not_a_mapping")])
        try:
            migrated_data, migrated = migrate(raw)
            cfg = parse_config(migrated_data)
        except ConfigError as e:
            return _issues_response(e.issues)
        except (KeyError, TypeError, ValueError, AttributeError, RecursionError) as e:  # a file migrate() cannot read
            return _issues_response([Issue("migration_failed", message=str(e)[:200])])
        summary = {"title": cfg.title, "sites": len(cfg.sites), "nodes": len(cfg.nodes),
                   "links": len(cfg.links), "migrated": migrated}
        if data.get("apply"):
            store.save(cfg)
            runtime.reload("import")
        return {"ok": True, "applied": bool(data.get("apply")), "summary": summary}

    # ------------------------------------------------------------ discovery
    @app.get("/api/admin/discover/subnets", dependencies=[Depends(admin)])
    def admin_discover_subnets(address: list[str] = Query(default=[])):
        """Subnets worth scanning: around the given addresses (the wizard's routers),
        the routers in the saved configuration, and this machine."""
        addrs = list(address)
        if runtime.loaded.config:
            addrs += [n.address for n in runtime.loaded.config.nodes if n.type == "router" and n.address]
        return discovery.suggest_subnets(addrs)

    def reach_view(net) -> dict:
        """Can LuNetka's host see this network? `issues` carries subnet_unreachable."""
        r = discovery.subnet_reach(net)
        issues = [Issue("subnet_unreachable", "subnet", subnet=str(net), host=r["host"] or "")] \
            if r["reach"] == "unreachable" else []
        return {"subnet": str(net), **r, "issues": issues}

    @app.get("/api/admin/discover/reach", dependencies=[Depends(admin)])
    def admin_discover_reach(subnet: str = Query(...)):
        """Checked before a scan, so the UI can warn about a network the scan cannot see."""
        try:
            net = discovery.parse_subnet(subnet)
        except discovery.SubnetError as e:
            return _issues_response([Issue(str(e), "subnet")])
        return reach_view(net)

    @app.post("/api/admin/discover/lan", dependencies=[Depends(admin)])
    async def admin_discover_lan(data: dict = Body(...)):
        try:
            net = discovery.parse_subnet(data.get("subnet", ""))
        except discovery.SubnetError as e:
            return _issues_response([Issue(str(e), "subnet")])
        if any(j.state == "running" for j in scans.values()):
            return _issues_response([Issue("scan_running")], 409)
        gateway = data.get("gateway") or None
        # `nodes`: the editor's unsaved map, so what was added a minute ago can be a parent
        job = discovery.ScanJob(subnet=str(net), gateway=gateway,
                                nodes=runtime.node_dicts(draft_nodes(data.get("nodes"))))
        job.warning = next(iter(reach_view(net)["issues"]), None)
        # keep only the latest few jobs
        for old in sorted(scans.values(), key=lambda j: j.started)[:-4]:
            scans.pop(old.id, None)
        scans[job.id] = job
        task = asyncio.create_task(discovery.run_lan_scan(
            job, clients=runtime.read_clients, community=runtime.store.load_secrets().snmp_community))
        scan_tasks.add(task)
        task.add_done_callback(scan_tasks.discard)
        return job.view()

    @app.get("/api/admin/discover/lan/{job_id}", dependencies=[Depends(admin)])
    def admin_discover_lan_job(job_id: str):
        job = scans.get(job_id)
        if not job:
            raise HTTPException(404, "scan not found")
        view = job.view()
        if view.get("results"):
            view["results"] = runtime.addresses.annotate(runtime.loaded.config, view["results"])
        return view

    @app.get("/api/admin/discover/clients", dependencies=[Depends(admin)])
    async def admin_discover_clients(refresh: bool = False):
        """Devices the client lists know (SNMP, UniFi controller, Home Assistant), with a
        suggested parent each, without a scan; `new` counts those not on the map."""
        return await client_list(refresh, None)

    @app.post("/api/admin/discover/clients", dependencies=[Depends(admin)])
    async def admin_discover_clients_draft(data: dict = Body(...)):
        """The same against the editor's unsaved map (`nodes`): parents and "on the map"
        follow the work in progress. Reads only; nothing is saved."""
        return await client_list(data.get("refresh") is True, draft_nodes(data.get("nodes")))

    async def client_list(refresh: bool, draft: list[dict] | None) -> dict:
        cfg, s = runtime.loaded.config, store.load_secrets()
        if refresh:
            await runtime.clients.refresh(cfg, s)
            runtime.note_clients()
        devices = runtime.client_devices(draft)
        for d in devices:
            # no search ran here: "did not answer the search" would be wrong
            d["seen_only"], d["answers_ping"] = False, None
        return {"sources": runtime.clients.status(cfg, s), "devices": devices,
                "new": sum(not d["in_config"] for d in devices)}

    @app.get("/api/admin/tailscale/matches", dependencies=[Depends(admin)])
    async def admin_tailscale_matches():
        """Devices on the map that are (or look like) tailnet devices: what Settings
        offers to link or merge."""
        cfg = runtime.loaded.config
        await runtime.tailscale.refresh()
        ts = runtime.tailscale
        if not ts.available:
            reason, params = ts.error or ("tailscale_error", {"error": ""})
            return {"available": False, "reason": reason, "params": params, "matches": []}
        return {"available": True, "matches": tailnet.matches(cfg, ts) if cfg else []}

    @app.post("/api/admin/tailscale/pair", dependencies=[Depends(admin)])
    async def admin_tailscale_pair(data: dict = Body(...)):
        """The wizard's devices (not saved yet) that are also in the tailnet."""
        devices = data.get("devices")
        if not isinstance(devices, list):
            return _issues_response([Issue("invalid_field", "devices", message="devices")])
        await runtime.tailscale.refresh()
        ts = runtime.tailscale
        if not ts.available:
            reason, params = ts.error or ("tailscale_error", {"error": ""})
            return {"available": False, "reason": reason, "params": params, "pairs": []}
        return {"available": True, "pairs": tailnet.wizard_pairs(devices[:2000], ts)}

    @app.get("/api/admin/pangolin/sites", dependencies=[Depends(admin)])
    async def admin_pangolin_sites():
        """The sites of the Pangolin organization, for the picker in a device's settings."""
        s = pangolin.settings(store.load_secrets())
        async with httpx.AsyncClient(verify=s.verify_tls) as client:
            await runtime.pangolin.refresh(s, client)
        e = runtime.pangolin.error
        if e:
            return {"available": False, "reason": e.code, "params": e.params, "sites": []}
        return {"available": True, "sites": runtime.pangolin.sites}

    @app.get("/api/admin/discover/tailscale", dependencies=[Depends(admin)])
    async def admin_discover_tailscale():
        await runtime.tailscale.refresh()
        ts = runtime.tailscale
        if not ts.available:
            reason, params = ts.error or ("tailscale_error", {"error": ""})
            return {"available": False, "reason": reason, "params": params, "devices": []}
        return {"available": True, "devices": discovery.tailscale_devices(ts)}

    def secrets_view(s: Secrets) -> dict:
        al = s.alerts
        ntfy, tg, wh = al.get("ntfy") or {}, al.get("telegram") or {}, al.get("webhook") or {}
        hook = urlsplit(wh.get("url") or "")
        return {"snmp": {"community_set": bool(s.snmp_community)},
                "unifi": {"url": s.unifi_url, "username": s.unifi_user, "site": s.unifi_site,
                          "verify_tls": s.unifi_verify_tls, "api_key_set": bool(s.unifi_key),
                          "password_set": bool(s.unifi_password)},
                "pangolin": {"url": s.pangolin_url, "org": s.pangolin_org, "verify_tls": s.pangolin_verify_tls,
                             "api_key_set": bool(s.pangolin_key)},
                "home_assistant": {"url": s.ha_url, "token_set": bool(s.ha_token)},
                "truenas": {"url": s.truenas_url, "api_key_set": bool(s.truenas_key)},
                "assistant": {"enabled": s.assistant_enabled, "api_key_set": bool(s.assistant_key),
                              "model": assistant_settings(s).model, "models": list(assistant.MODELS)},
                "metrics": {"enabled": s.metrics_enabled, "token_set": bool(s.metrics_token)},
                # the ntfy topic URL and the Telegram chat id are shown (the user needs them
                # to subscribe); tokens and the webhook URL (often a credential itself) are not
                "alerts": {"ntfy": {"url": ntfy.get("url"), "token_set": bool(ntfy.get("token"))},
                           "telegram": {"chat_id": tg.get("chat_id"), "bot_token_set": bool(tg.get("bot_token"))},
                           "webhook": {"url_set": bool(wh.get("url")),
                                       # host only: netloc would show a "user:password@" part
                                       "url_hint": f"{hook.scheme}://{hook.hostname}/…" if hook.hostname else None}}}

    ALERT_SECRET_FIELDS = {"ntfy": ("url", "token"), "telegram": ("bot_token", "chat_id"), "webhook": ("url",)}

    def merge_alert_secrets(cur: dict, data: dict) -> dict:
        """Same rule as the other secrets: missing/null keeps, "" clears."""
        out = {k: dict(v) for k, v in cur.items()}
        # the ntfy token belongs to the server it was saved for: another server (or none)
        # without a token of its own gets none
        ntfy = data.get("ntfy") if isinstance(data.get("ntfy"), dict) else {}
        if ntfy.get("url") is not None and not str(ntfy.get("token") or "").strip() \
                and address_moved((out.get("ntfy") or {}).get("url"), ntfy["url"]):
            out.get("ntfy", {}).pop("token", None)
        for ch, fields in ALERT_SECRET_FIELDS.items():
            given = data.get(ch) if isinstance(data.get(ch), dict) else {}
            for f in fields:
                value = given.get(f)
                if value is None:
                    continue
                value = str(value).strip()
                if value:
                    out.setdefault(ch, {})[f] = value
                else:
                    out.get(ch, {}).pop(f, None)
        return {k: v for k, v in out.items() if v}

    @app.get("/api/admin/secrets", dependencies=[Depends(admin)])
    def admin_get_secrets():
        return secrets_view(store.load_secrets())

    @app.put("/api/admin/secrets", dependencies=[Depends(admin)])
    def admin_put_secrets(data: dict = Body(...)):
        """Fields left out (or null) keep their value; an empty string clears it.
        A token, key or password stays only with the server it was saved for: when an
        address moves to another server (scheme, host or port) and its credential is not
        sent along, the stored one is cleared instead of being used there."""
        cur = store.load_secrets_file()
        ha = data.get("home_assistant") if isinstance(data.get("home_assistant"), dict) else {}
        tn = data.get("truenas") if isinstance(data.get("truenas"), dict) else {}
        uf = data.get("unifi") if isinstance(data.get("unifi"), dict) else {}
        pg = data.get("pangolin") if isinstance(data.get("pangolin"), dict) else {}
        for url_attr, new_url, credentials in (
                ("ha_url", ha.get("url"), (("ha_token", ha.get("token")),)),
                ("truenas_url", tn.get("url"), (("truenas_key", tn.get("api_key")),)),
                ("pangolin_url", pg.get("url"), (("pangolin_key", pg.get("api_key")),)),
                ("unifi_url", uf.get("url"), (("unifi_key", uf.get("api_key")),
                                              ("unifi_password", uf.get("password"))))):
            if new_url is not None and address_moved(getattr(cur, url_attr), new_url):
                for attr, sent in credentials:
                    if sent is None:
                        setattr(cur, attr, None)
        for attr, value in (("ha_url", ha.get("url")), ("ha_token", ha.get("token")),
                            ("truenas_url", tn.get("url")), ("truenas_key", tn.get("api_key")),
                            ("pangolin_url", pg.get("url")), ("pangolin_org", pg.get("org")),
                            ("pangolin_key", pg.get("api_key"))):
            if value is not None:
                setattr(cur, attr, str(value).strip() or None)
        if isinstance(data.get("alerts"), dict):
            cur.alerts = merge_alert_secrets(cur.alerts, data["alerts"])
        community = (data.get("snmp") or {}).get("community") if isinstance(data.get("snmp"), dict) else None
        if community is not None:
            cur.snmp_community = str(community).strip() or None
        for attr, key in (("unifi_url", "url"), ("unifi_key", "api_key"), ("unifi_user", "username"),
                          ("unifi_password", "password"), ("unifi_site", "site")):
            if uf.get(key) is not None:
                setattr(cur, attr, str(uf[key]).strip() or None)
        if uf.get("verify_tls") is not None:
            cur.unifi_verify_tls = uf["verify_tls"] is True
        if pg.get("verify_tls") is not None:
            cur.pangolin_verify_tls = pg["verify_tls"] is not False
        ai_data = data.get("assistant") if isinstance(data.get("assistant"), dict) else {}
        if ai_data.get("api_key") is not None:
            cur.assistant_key = str(ai_data["api_key"]).strip() or None
        if ai_data.get("enabled") is not None:
            cur.assistant_enabled = ai_data["enabled"] is True
        if ai_data.get("model") is not None:
            if not isinstance(ai_data["model"], str) or ai_data["model"] not in assistant.MODELS:
                raise HTTPException(400, "unknown model")
            cur.assistant_model = ai_data["model"]
        mx = data.get("metrics") if isinstance(data.get("metrics"), dict) else {}
        if mx.get("enabled") is not None:
            cur.metrics_enabled = mx["enabled"] is True
        if mx.get("token") is not None:
            cur.metrics_token = str(mx["token"]).strip() or None
        store.save_secrets(cur)
        return secrets_view(store.load_secrets())

    @app.post("/api/admin/integrations/test", dependencies=[Depends(admin)])
    async def admin_test_integration(data: dict = Body(...)):
        kind = data.get("integration")
        s = store.load_secrets()
        if kind == "assistant":  # the key typed in the form wins over the stored one
            return await ai.test_key(data.get("token") or s.assistant_key,
                                     data.get("model") or assistant_settings(s).model)
        if kind == "unifi":  # typed values win over the stored ones
            u = clients.unifi_settings(s)
            # ... but a stored key or password goes only to the stored controller
            kept_home = bool(data.get("url")) and not same_origin(data["url"], u.url) \
                and bool(u.api_key or u.password)
            if kept_home:
                u.api_key = u.password = None
            for attr, key in (("url", "url"), ("api_key", "token"), ("username", "username"),
                              ("password", "password"), ("site", "site")):
                if data.get(key):
                    setattr(u, attr, str(data[key]).strip())
            if data.get("verify_tls") is not None:
                u.verify_tls = data["verify_tls"] is True
            if kept_home and not u.configured:
                return pollers.result("unknown", "integration_credential_needed", integration="unifi")
            return await test_unifi(u)
        if kind == "pangolin":
            have = pangolin.settings(s)
            url, key = str(data.get("url") or have.url or "").strip(), data.get("token")
            if not key:  # the stored key goes only to the server it was saved for
                if have.key and have.url != url and not same_origin(url, have.url):
                    return pollers.result("unknown", "integration_credential_needed", integration="pangolin")
                key = have.key
            typed = pangolin.Settings(url, str(data.get("org") or have.org or "").strip(), key,
                                      data.get("verify_tls", have.verify_tls) is not False)
            probe = pangolin.PangolinCache()
            async with httpx.AsyncClient(verify=typed.verify_tls) as client:
                await probe.refresh(typed, client)
            return probe.server()
        if kind not in ("home_assistant", "truenas"):
            raise HTTPException(400, "unknown integration")
        stored_url, stored = (s.ha_url, s.ha_token) if kind == "home_assistant" else (s.truenas_url, s.truenas_key)
        url, cred = data.get("url") or stored_url, data.get("token")
        if not cred:
            # the stored token (in the Home Assistant app also the Supervisor's) is tried only
            # against the address it belongs to; for another one it has to be typed again
            if data.get("url") and stored and not same_origin(url, stored_url):
                return pollers.result("unknown", "integration_credential_needed", integration=kind)
            cred = stored
        return await test_integration(kind, url, cred, bool(data.get("verify_tls", True)))

    @app.post("/api/admin/alerts/test", dependencies=[Depends(admin)])
    async def admin_test_alert(data: dict = Body(...)):
        """Send a test message to one channel. `alerts` (the unsaved settings from the
        form) and `secrets` (values typed but not saved yet) override the stored ones."""
        channel = data.get("channel")
        if channel not in ALERT_CHANNELS:
            raise HTTPException(400, "unknown channel")
        cfg = runtime.loaded.config or Config()
        if isinstance(data.get("alerts"), dict):
            try:
                cfg = cfg.model_copy(update={"alerts": AlertSettings.model_validate(data["alerts"])})
            except ValidationError:
                return _issues_response([Issue("invalid_field", "alerts", message="alerts")])
        secrets = store.load_secrets()
        if isinstance(data.get("secrets"), dict):
            typed = {ch: {k: v for k, v in (vals or {}).items() if v} for ch, vals in data["secrets"].items()
                     if ch in ALERT_SECRET_FIELDS and isinstance(vals, dict)}
            secrets.alerts = merge_alert_secrets(secrets.alerts, typed)
        return await runtime.alerts.test(cfg, channel, secrets)

    @app.get("/api/admin/integrations/home_assistant/entities", dependencies=[Depends(admin)])
    async def admin_ha_entities(verify_tls: bool = True):
        """Entities of the connected Home Assistant, for picking a device's entity."""
        s = store.load_secrets()
        if not s.ha_url or not s.ha_token:
            return {"available": False, "reason": "integration_not_configured", "entities": []}
        try:
            async with httpx.AsyncClient(verify=verify_tls) as client:
                r = await client.get(s.ha_url.rstrip("/") + "/api/states", timeout=10,
                                     headers={"Authorization": f"Bearer {s.ha_token}"})
        except Exception:
            return {"available": False, "reason": "integration_unreachable", "entities": []}
        if r.status_code in (401, 403):
            return {"available": False, "reason": "integration_unauthorized", "entities": []}
        if r.status_code != 200:
            return {"available": False, "reason": "http_status", "status": r.status_code, "entities": []}
        try:
            states = r.json()
        except ValueError:  # a web page instead of the API (wrong URL, a captive portal)
            return {"available": False, "reason": "integration_unreachable", "entities": []}
        out = []
        for e in states if isinstance(states, list) else []:
            if not isinstance(e, dict):
                continue
            eid = e.get("entity_id")
            if not eid:
                continue
            name = (e.get("attributes") or {}).get("friendly_name") or ""
            out.append({"id": eid, "name": str(name)[:120], "state": str(e.get("state", ""))[:40]})
        out.sort(key=lambda x: x["id"])
        return {"available": True, "entities": out}

    @app.post("/api/admin/iperf3/{node_id}", dependencies=[Depends(admin)])
    async def admin_iperf3(node_id: str):
        cfg = runtime.current_config()
        node = cfg.node_map().get(node_id) if cfg else None
        if node is None:
            raise HTTPException(404, "node not found")
        if not node.iperf3 or not node.address:
            return JSONResponse({"reason": "iperf3_not_enabled", "params": {}}, status_code=409)
        res = await runtime.linkspeed.measure_iperf3(node_id, node.address.strip())
        if node_id in runtime.status:
            runtime.status[node_id]["link"] = runtime.linkspeed.view(node_id)
        return res

    # ------------------------------------------------------------ a device long out of the network
    @app.post("/api/admin/absent/{node_id}", dependencies=[Depends(admin)])
    def admin_absent(node_id: str, body: dict = Body(...)):
        """The answer to "keep it on the map?" {action: keep|remove}. Only while the question
        waits (409): a device that came back meanwhile is not removed. What is plugged into a
        removed device moves up to its parent."""
        cfg, action = runtime.loaded.config, body.get("action")
        if cfg is None or node_id not in cfg.node_map():
            raise HTTPException(404, "node not found")
        if action not in ("keep", "remove"):
            raise HTTPException(400, "unknown action")
        if not runtime.absence.waiting(node_id):
            return JSONResponse({"error": "absence_answered"}, status_code=409)
        if action == "keep":
            runtime.absence.keep(node_id, runtime.status.get(node_id))
            return {"ok": True}
        try:
            store.save(parse_config(proposals.apply_operations(
                cfg.model_dump(mode="json", exclude_none=True), [{"op": "remove_node", "id": node_id}])))
        except ConfigError as e:
            return _issues_response(e.issues)
        runtime.reload("settings")
        return {"ok": True}

    # ------------------------------------------------------------ a device's new address
    @app.post("/api/admin/address/{node_id}", dependencies=[Depends(admin)])
    async def admin_address(node_id: str, body: dict = Body(...)):
        """The user's answer. `address` / `mac` is the one the browser showed: when something
        else was found meanwhile, nothing happens (409)."""
        cfg, book, action = runtime.loaded.config, runtime.addresses, body.get("action")
        if cfg is None or node_id not in cfg.node_map():
            raise HTTPException(404, "node not found")
        gone = JSONResponse({"error": "address_offer_gone"}, status_code=409)
        if action == "accept":
            res = book.accept(cfg, node_id, body.get("address"))
            if res is None:
                return gone
            store.save(res[0])
            runtime.log_entries([res[1]])
        elif action == "dismiss":
            if not book.dismiss(node_id, body.get("address")):
                return gone
            st = runtime.status.get(node_id)
            if st:
                book.attach(node_id, st)
                if st.get("reason") == "address_moved":
                    st.update(reason="unreachable", params={})
            return {"ok": True}
        elif action == "adopt":
            new = book.adopt(cfg, node_id, body.get("mac"))
            if new is None:
                return gone
            if new is not cfg:
                store.save(new)
        else:
            raise HTTPException(400, "unknown action")
        runtime.reload()
        runtime.status.pop(node_id, None)   # checked again right away
        return {"ok": True}

    # ------------------------------------------------------------ open-port scan
    def port_node(node_id: str):
        cfg = runtime.current_config()
        node = cfg.node_map().get(node_id) if cfg else None
        if node is None:
            raise HTTPException(404, "node not found")
        return cfg, node

    @app.post("/api/admin/ports/{node_id}", dependencies=[Depends(admin)])
    async def admin_port_scan(node_id: str, body: dict = Body(default={})):
        cfg, node = port_node(node_id)
        mode = body.get("mode", "common")
        if mode not in portscan.MODES:
            return _issues_response([Issue("port_scan_mode")])
        if any(j.state == "running" for j in port_jobs.values()):
            return _issues_response([Issue("port_scan_running")], 409)
        try:
            target = await portscan.resolve_target(node.address or node.tailscale)
        except portscan.TargetError as e:
            return _issues_response([Issue(str(e))])
        job = portscan.PortScanJob(node_id, target, mode)
        port_jobs[node_id] = job
        keep = {n.id for n in cfg.nodes}

        async def run():
            await portscan.run_scan(job, previous=port_store.get(node_id))
            if job.state == "done":
                port_store.save(job, keep)
                if runtime.loaded.config is not None:
                    runtime.history.log(netlog.port_entries(runtime.loaded.config, node_id, job.new, job.closed))

        port_tasks[node_id] = asyncio.create_task(run())
        port_tasks[node_id].add_done_callback(lambda _t: port_tasks.pop(node_id, None))
        return job.view()

    @app.get("/api/admin/ports/{node_id}", dependencies=[Depends(admin)])
    async def admin_port_result(node_id: str):
        port_node(node_id)
        job = port_jobs.get(node_id)
        last = port_store.get(node_id)
        if job:  # always newer than the stored scan (stored ones come from finished jobs)
            view = job.view()
            if job.state != "done" and last:
                view["last"] = last  # a stopped / failed scan keeps showing the previous result
            return view
        return {**last, "state": "done", "phase": "done"} if last else {"node": node_id, "state": "none"}

    @app.delete("/api/admin/ports/{node_id}", dependencies=[Depends(admin)])
    async def admin_port_cancel(node_id: str):
        port_node(node_id)
        task = port_tasks.get(node_id)
        if task:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        return await admin_port_result(node_id)

    # ------------------------------------------------------------ change log (the bell)
    def changes_view(rt, after: int | None, before: int | None, limit: int) -> dict:
        """The log page plus `repeats`: {device: outages in 7 days} of devices with repeated
        outages (backend/outages.py), for the "repeats" mark on their down entries."""
        out = rt.history.changes(after=after, before=before, limit=limit)
        try:
            out["repeats"] = outages.repeats(rt.outage_report())
        except Exception:  # the log itself must still load
            log.exception("repeated outages failed")
            out["repeats"] = {}
        return out

    def outages_view(rt, node_id: str | None) -> dict:
        cfg = rt.loaded.config
        if node_id is not None and (cfg is None or node_id not in cfg.node_map()):
            raise HTTPException(404, "node not found")
        rep = rt.outage_report(node_id)
        ids = {i for f in rep["findings"] for i in f["nodes"]} | set(rep["nodes"])
        return {**rep, "names": {n.id: n.name for n in cfg.nodes if n.id in ids} if cfg else {}}

    @app.get("/api/admin/changes", dependencies=[Depends(admin)])
    def admin_changes(after: int | None = None, before: int | None = None, limit: int = Query(200, ge=1, le=1000)):
        """The network change log, newest first (backend/netlog.py): {entries, more}.
        `after` = only newer than this id (live updates), `before` = older (paging)."""
        return changes_view(runtime, after, before, limit)

    @app.get("/api/admin/outages", dependencies=[Depends(admin)])
    async def admin_outages():
        """Repeated outages of the last 7 days: {days, start, end, findings, nodes, names}."""
        return await asyncio.to_thread(outages_view, runtime, None)

    @app.get("/api/admin/outages/{node_id}", dependencies=[Depends(admin)])
    async def admin_outages_node(node_id: str):
        """One device: its findings, numbers and outages (newest first, `episodes`)."""
        return await asyncio.to_thread(outages_view, runtime, node_id)

    # ------------------------------------------------------------ newer version
    @app.get("/api/admin/update", dependencies=[Depends(admin)])
    def admin_update():
        """{supported, enabled, current, install, latest, newer, checked_at}: what the daily
        check (backend/updates.py) last saw. Asks nothing itself."""
        return update_check.state()

    # ------------------------------------------------------------ weekly summaries
    @app.get("/api/admin/summaries", dependencies=[Depends(admin)])
    def admin_summaries():
        """{summaries: [{id, kind, created, start, end, has_text, availability, outages}], ai: {ready, model}}."""
        return {"summaries": [weekly.brief(s) for s in summaries.store.all()], "ai": summaries.ai_state()}

    @app.post("/api/admin/summaries", dependencies=[Depends(admin)])
    async def admin_make_summary():
        """Make a summary of the last 7 days now (with the AI text when the assistant is on)."""
        try:
            return await summaries.make("manual")
        except assistant.AssistantError as e:
            return JSONResponse({"error": e.reason, "params": e.params}, status_code=409)

    @app.get("/api/admin/summaries/{summary_id}", dependencies=[Depends(admin)])
    def admin_summary(summary_id: str):
        s = summaries.store.get(summary_id)
        if s is None:
            raise HTTPException(404, "summary not found")
        return s

    @app.post("/api/admin/summaries/{summary_id}/text", dependencies=[Depends(admin)])
    async def admin_summary_text(summary_id: str, data: dict = Body(default={})):
        """Write the AI text of a stored summary (again); `language` switches its language."""
        lang = data.get("language") if isinstance(data.get("language"), str) else None
        s = await summaries.rewrite(summary_id, lang)
        if s is None:
            raise HTTPException(404, "summary not found")
        return s

    @app.get("/api/admin/review", dependencies=[Depends(admin)])
    def admin_review():
        """The network review: {checked_at, days, findings: [{code, severity, nodes, params}]}."""
        return runtime.review()

    def chat_access(request: Request) -> None:
        """The AI chat: admins; on a LUNETKA_DEMO server every visitor (on demo data;
        the assistant itself answers "off" when no key is set)."""
        if demo_only:
            csrf(request)
        else:
            admin(request)

    @app.post("/api/admin/assistant/chat", dependencies=[Depends(chat_access)])
    async def admin_assistant_chat(data: dict = Body(...)):
        """One turn of the AI chat. Body: {message, conversation?, node?, language?}.
        Streams NDJSON events; errors are events too (the HTTP status is always 200)."""
        def text(key: str) -> str | None:
            v = data.get(key)
            return v if isinstance(v, str) and v else None

        async def events():
            async for ev in ai.chat(text("message") or "", conversation=text("conversation"),
                                    node=text("node"), language=text("language") or "en"):
                yield json.dumps(ev, ensure_ascii=False) + "\n"

        return StreamingResponse(events(), media_type="application/x-ndjson",
                                 headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

    @app.get("/api/admin/assistant/proposals/{proposal_id}", dependencies=[Depends(chat_access)])
    def admin_assistant_proposal(proposal_id: str, conversation: str = Query(...)):
        """A config change proposal of the AI chat: {id, state, changes, warnings, names,
        config}. Read-only: Settings loads `config` as unsaved changes and the user saves
        it with PUT /api/admin/config. 404 once it expired or for another chat."""
        view = ai.proposal_view(proposal_id, conversation)
        if view is None:
            raise HTTPException(404, "proposal not found")
        return view

    @app.delete("/api/admin/assistant/proposals/{proposal_id}", dependencies=[Depends(chat_access)])
    def admin_assistant_discard(proposal_id: str, conversation: str = Query(...)):
        """Discard: only marks the proposal (the config is not touched)."""
        if not ai.discard_proposal(proposal_id, conversation):
            raise HTTPException(404, "proposal not found")
        return {"ok": True}

    @app.post("/api/admin/password", dependencies=[Depends(admin)])
    def admin_password(request: Request, response: Response,
                       current: str = Body(""), new: str = Body(...)):
        # from the HA panel the user is a Home Assistant admin already: no current
        # password needed (it may not exist yet, or be the one that was forgotten)
        if not ingress(request) and not auth.verify_password(current):
            return JSONResponse({"error": "wrong_password"}, status_code=401)
        expires = auth.token_expires(request.cookies.get(COOKIE))
        try:
            auth.set_password(new)  # rotates the session key → other browsers are logged out
        except ValueError as e:
            return _issues_response([Issue(str(e), min=MIN_PASSWORD)])
        start_session(request, response, expires=expires)
        return {"ok": True}

    @app.post("/api/admin/logout-others", dependencies=[Depends(admin)])
    def admin_logout_others(request: Request, response: Response):
        """Every other browser has to log in again; this one stays (same expiry)."""
        expires = auth.token_expires(request.cookies.get(COOKIE))
        if not auth.password_set():  # Home Assistant Ingress without a LuNetka password: no sessions to end
            raise HTTPException(409, "no_password")
        auth.rotate_sessions()
        start_session(request, response, expires=expires)
        return {"ok": True}

    # ------------------------------------------------------------ frontend
    if FRONTEND_DIST.is_dir():
        app.mount("/", FrontendFiles(directory=FRONTEND_DIST, html=True), name="frontend")
    else:
        @app.get("/", response_class=HTMLResponse)
        def no_frontend():
            return ("<h1>LuNetka</h1><p>The frontend is not built. Run "
                    "<code>npm ci && npm run build</code> in <code>frontend/</code>, "
                    "or use the Vite dev server (<code>npm run dev</code>).</p>")

    return app


app = create_app()
