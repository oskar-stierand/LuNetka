"""The Pangolin layer on top of the physical map (https://pangolin.net, self-hosted or cloud).

Pangolin publishes services through tunnels: a *site* is a connector (Newt) running on a
device in some network, a *resource* is what is published, with *targets* (address and port)
that a site reaches. This module reads both over Pangolin's Integration API, read only:

    GET <api>/org/<org>/sites        GET <api>/org/<org>/resources

and says for each device on the map (`status[id].pangolin`):

- the state of its site, for the device named by `node.pangolin` (the site's identifier,
  `niceId` in the API); the map draws a line to it from the Pangolin node;
- the resources published from it. A target belongs to
    1. the device with the target's address,
    2. the device that runs the site's connector, when the target is the connector's own
       machine (localhost) or a bare name (a container next to it); a local site has no
       connector, its machine is the Pangolin server (`here`),
    3. nobody: it is listed on the Pangolin node as not matched. Nothing is guessed.

The map is public, the resources are not: `public_status` leaves them out for visitors.

API versions: since 1.29 the API is served under the dashboard's address; older servers have
it on a domain of its own ending in /v1. Lists are paged by page / pageSize, older servers use
limit / offset and do not say which site a target belongs to.
"""
from __future__ import annotations

import asyncio
import ipaddress
import logging
import re
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote, urlsplit

import httpx

from .pollers import result
from .schema import Config
from .store import Secrets

log = logging.getLogger("lunetka.pangolin")

REFRESH_SECONDS = 60     # the lists are read at most this often
REQUEST_TIMEOUT = 5      # s, one request
READ_TIMEOUT = 10        # s, both lists with all their pages: a poll cycle waits for it
PAGE_SIZE = 100
MAX_PAGES = 30
HEALTH = ("unhealthy", "healthy", "unknown")  # the first one any target has is shown


class PangolinError(Exception):
    def __init__(self, code: str, **params: Any):
        self.code, self.params = code, params
        super().__init__(code)


@dataclass(frozen=True)
class Settings:
    url: str | None = None
    org: str | None = None
    key: str | None = None
    verify_tls: bool = True

    @property
    def configured(self) -> bool:
        return bool(self.url and self.org and self.key)


def settings(s: Secrets) -> Settings:
    return Settings(s.pangolin_url, s.pangolin_org, s.pangolin_key, s.pangolin_verify_tls)


def api_base(url: str) -> str:
    """The API's address from what the user typed: the dashboard's (also a link to one of its
    pages: the dashboard is always at the root of its domain), or the API's own."""
    url = url.strip().rstrip("/")
    if "://" not in url:
        url = "https://" + url
    parts = urlsplit(url)
    if parts.path.endswith(("/v1", "/integration")):
        return url
    return f"{parts.scheme}://{parts.netloc}/api/v1/integration"


# ------------------------------------------------------------------ reading
async def _get(client: httpx.AsyncClient, url: str, key: str, params: dict) -> tuple[int, dict]:
    try:
        # no redirects: the key goes only to the server it was entered for
        r = await client.get(url, params=params, timeout=REQUEST_TIMEOUT, follow_redirects=False,
                             headers={"Authorization": f"Bearer {key}", "Accept": "application/json"})
    except (httpx.HTTPError, httpx.InvalidURL, ValueError):
        raise PangolinError("integration_unreachable", integration="pangolin") from None
    if r.is_redirect:  # http:// to https://, or a login page in front of the server
        raise PangolinError("pangolin_redirect")
    if r.status_code == 401:
        raise PangolinError("integration_unauthorized", integration="pangolin")
    if r.status_code == 403:  # a valid key: of another organization, or without the permission
        raise PangolinError("pangolin_forbidden")
    if r.status_code >= 500:
        raise PangolinError("integration_unreachable", integration="pangolin")
    try:
        body = r.json()
    except ValueError:  # the dashboard's web page: an older server without the API there
        body = None
    data = body.get("data") if isinstance(body, dict) else None
    return r.status_code, data if isinstance(data, dict) else {}


async def _list(client: httpx.AsyncClient, url: str, key: str, name: str) -> list[dict]:
    """Every row of a paged list."""
    params: dict = {"page": 1, "pageSize": PAGE_SIZE}
    rows: list[dict] = []
    for _ in range(MAX_PAGES):
        code, data = await _get(client, url, key, params)
        if code == 400 and "page" in params and not rows:  # a version that refuses these
            params = {"limit": PAGE_SIZE, "offset": 0}
            code, data = await _get(client, url, key, params)
        if code != 200 or not isinstance(data.get(name), list):
            raise PangolinError("pangolin_no_api")
        got = [x for x in data[name] if isinstance(x, dict)]
        rows += got
        page = data.get("pagination") if isinstance(data.get("pagination"), dict) else {}
        total = page.get("total")
        if not got or not isinstance(total, int) or len(rows) >= total:
            break
        if "limit" in page or "offset" in params:
            params = {"limit": page.get("limit") or PAGE_SIZE, "offset": len(rows)}
        else:
            params = {**params, "page": params["page"] + 1}
    return rows


def _text(v: Any, limit: int = 200) -> str:
    return v.strip()[:limit] if isinstance(v, str) else ""


def parse_sites(rows: list[dict]) -> list[dict]:
    """[{id, name, type, online}]; `online` None for a local site, which has no tunnel."""
    out = []
    for r in rows:
        if _text(r.get("niceId")):
            kind = _text(r.get("type"))
            out.append({"id": _text(r["niceId"]), "name": _text(r.get("name")) or _text(r["niceId"]), "type": kind,
                        "online": None if kind == "local" else r.get("online") is True})
    return out


def parse_resources(rows: list[dict], sites: list[dict]) -> list[dict]:
    """Enabled resources: [{name, domain, port, ssl, targets: [{host, port, health, site}]}]."""
    by_name: dict[str, set[str]] = {}
    for s in sites:
        by_name.setdefault(s["name"], set()).add(s["id"])

    def site_of(t: dict, r: dict) -> str | None:
        if _text(t.get("siteNiceId")):
            return _text(t["siteNiceId"])
        named = {_text(s.get("siteNiceId")) for s in r.get("sites") or [] if isinstance(s, dict)
                 and s.get("siteName") == t.get("siteName")} - {""}
        named = named or by_name.get(_text(t.get("siteName")), set())
        if len(named) == 1:
            return next(iter(named))
        # an older server names no site: with a single one there is no doubt
        return sites[0]["id"] if len(sites) == 1 and not t.get("siteName") else None

    out = []
    for r in rows:
        if r.get("enabled") is False:
            continue
        targets = [{"host": _text(t.get("ip")).rstrip(".").lower(), "port": t.get("port"),
                    "health": t["healthStatus"] if t.get("healthStatus") in HEALTH else "unknown",
                    "site": site_of(t, r)}
                   for t in r.get("targets") or [] if isinstance(t, dict) and t.get("enabled") is not False]
        out.append({"name": _text(r.get("name")), "domain": _text(r.get("fullDomain")) or None,
                    "port": r.get("proxyPort") if isinstance(r.get("proxyPort"), int) else None,
                    "ssl": r.get("ssl") is True, "targets": [t for t in targets if t["host"]]})
    return out


class PangolinCache:
    """The last lists read (memory only)."""

    def __init__(self) -> None:
        self.sites: list[dict] = []
        self.resources: list[dict] = []
        self.latency: float | None = None
        self.error: PangolinError | None = PangolinError("integration_not_configured", integration="pangolin")
        self._read_for: Settings | None = None
        self._read_at = 0.0
        self._lock = asyncio.Lock()

    async def refresh(self, s: Settings, client: httpx.AsyncClient, force: bool = False) -> None:
        """Read the lists again when they are old or the settings changed. Never raises:
        what went wrong is in `error`, and nothing is known then."""
        async with self._lock:  # the check and the layer ask at the same time
            if not force and s == self._read_for and time.monotonic() - self._read_at < REFRESH_SECONDS - 1:
                return
            self.sites, self.resources, self.latency = [], [], None
            try:
                if not s.configured:
                    raise PangolinError("integration_not_configured", integration="pangolin")
                await asyncio.wait_for(self._read(s, client), READ_TIMEOUT)
                self.error = None
            except PangolinError as e:
                self.error = e
            except asyncio.TimeoutError:
                self.error = PangolinError("integration_unreachable", integration="pangolin")
            except Exception as e:  # an answer of an unexpected shape
                log.warning("Pangolin lists not readable: %s", type(e).__name__)
                self.error = PangolinError("pangolin_no_api")
            self._read_for, self._read_at = s, time.monotonic()

    async def _read(self, s: Settings, client: httpx.AsyncClient) -> None:
        org = f"{api_base(s.url)}/org/{quote(s.org, safe='')}"
        start = time.perf_counter()
        rows = await _list(client, f"{org}/sites", s.key, "sites")
        latency = round((time.perf_counter() - start) * 1000, 1)
        sites = parse_sites(rows)
        resources = parse_resources(await _list(client, f"{org}/resources", s.key, "resources"), sites)
        self.sites, self.resources, self.latency = sites, resources, latency

    def server(self) -> dict:
        """The state of the Pangolin server, for the `pangolin` check."""
        if self.error:
            # like TrueNAS, the server is the device: no answer is an outage, a wrong key is not
            state = "down" if self.error.code == "integration_unreachable" else "unknown"
            return result(state, self.error.code, **self.error.params)
        tunnels = [s for s in self.sites if s["online"] is not None]
        return result("online", "pangolin_up", self.latency, online=sum(s["online"] for s in tunnels),
                      total=len(tunnels))

    def site(self, site_id: str) -> dict:
        if self.error:
            return result("unknown", self.error.code, **self.error.params)
        s = next((x for x in self.sites if x["id"] == site_id), None)
        if s is None:
            return result("unknown", "pangolin_site_unknown")
        if s["online"] is None:
            return result("online", "pangolin_site_local")
        return result("online", "pangolin_site_online") if s["online"] else result("down", "pangolin_site_offline")


# ------------------------------------------------------------------ the layer
def needed(cfg: Config) -> bool:
    """Whether the poll loop has to ask Pangolin at all."""
    return any(n.type == "pangolin" or n.pangolin or (n.monitor and n.monitor.type == "pangolin") for n in cfg.nodes)


def _beside_connector(host: str) -> bool:
    """Is a target the connector's own machine, or a container next to it?"""
    if host == "host.docker.internal":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return bool(re.fullmatch(r"[a-z0-9_-]+", host))


def overlay(cfg: Config, cache: PangolinCache) -> dict[str, dict]:
    """{node id: {state, reason, params, via, site, resources}}: `state` … `site` for a device
    that runs a site's connector, `resources` where something is published from."""
    via = next((n.id for n in cfg.nodes if n.type == "pangolin"), None)
    names = {s["id"]: s["name"] for s in cache.sites}
    local = {s["id"] for s in cache.sites if s["online"] is None}
    out: dict[str, dict] = {}
    connector: dict[str, str] = {}
    by_address: dict[str, list[str]] = {}
    for n in cfg.nodes:
        if n.address and n.type != "pangolin":
            by_address.setdefault(n.address.strip().rstrip(".").lower(), []).append(n.id)
        if n.pangolin:
            connector.setdefault(n.pangolin, n.id)
            st = cache.site(n.pangolin)
            out[n.id] = {"state": st["state"], "reason": st["reason"], "params": st["params"], "via": via,
                         "site": names.get(n.pangolin, n.pangolin)}

    def device(target: dict) -> tuple[str | None, bool]:
        """(node, matched); what matches nothing goes to the Pangolin node."""
        runs = connector.get(target["site"])
        if _beside_connector(target["host"]):
            return runs or via, bool(runs) or target["site"] in local
        found = by_address.get(target["host"], [])
        if len(found) > 1 and runs:  # two locations with the same network: the one of the site
            found = [i for i in found if cfg.site_of(i) == cfg.site_of(runs)]
        return (found[0], True) if len(found) == 1 else (via, False)

    for r in cache.resources:
        places: dict[tuple[str | None, bool], list[dict]] = {}
        for t in r["targets"]:
            places.setdefault(device(t), []).append(t)
        for (node, matched), targets in (places or {(via, False): []}).items():
            if node is None:
                continue
            health = next((h for h in HEALTH if any(t["health"] == h for t in targets)), "unknown")
            here = {"here": True} if matched and node == via else {}  # it runs on the Pangolin server
            out.setdefault(node, {}).setdefault("resources", []).append(here | {
                "name": r["name"], "domain": r["domain"], "port": r["port"], "ssl": r["ssl"], "health": health,
                "targets": [f"{t['host']}:{t['port']}" if t["port"] else t["host"] for t in targets]})
    return out


PUBLIC = ("state", "reason", "params", "via")


def public_status(status: dict[str, dict]) -> dict[str, dict]:
    """For visitors who are not logged in: is the tunnel up, not what is published through it."""
    out = {}
    for nid, st in status.items():
        if "pangolin" in st:
            layer = {k: v for k, v in st["pangolin"].items() if k in PUBLIC}
            st = {k: v for k, v in st.items() if k != "pangolin"} | ({"pangolin": layer} if layer else {})
        out[nid] = st
    return out
