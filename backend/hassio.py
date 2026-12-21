"""LuNetka as a Home Assistant app (formerly "add-on"), see homeassistant/.

Everything here is off unless the server runs under the HA Supervisor:
LUNETKA_INSTALL=homeassistant (set by the app's config.yaml) or, failing that,
a SUPERVISOR_TOKEN in the environment (the Supervisor gives one to every app).

- **Ingress** (the sidebar panel): the Supervisor proxies every request from
  172.30.32.2 and adds X-Remote-User-Id for the Home Assistant user it
  authenticated. The panel is admin-only (`panel_admin: true`), so such a
  request counts as LuNetka's admin with no LuNetka password. Requests from
  anywhere else (the LAN at http://<ha>:8467) still need the password.
  The peer address is the TCP peer as uvicorn sees it: uvicorn only rewrites it
  from X-Forwarded-For for FORWARDED_ALLOW_IPS, which the app sets to nothing,
  so no local process can pose as the Supervisor.
- **Home Assistant API without a token**: with `homeassistant_api: true` the
  Supervisor proxies Core at http://supervisor/core with SUPERVISOR_TOKEN. Used
  when Settings → Integrations has no Home Assistant URL/token of its own.
- **App options** (`/data/options.json`, written by the Supervisor):
  `lan_access` (default true). Off: only the Supervisor (Ingress) and the
  container's own loopback (the healthcheck) are answered.
"""
from __future__ import annotations

import ipaddress
import json
import os
from pathlib import Path

INGRESS_PEER = "172.30.32.2"
CORE_URL = "http://supervisor/core"


def active() -> bool:
    """Is this server the Home Assistant app?"""
    kind = os.environ.get("LUNETKA_INSTALL", "").strip().lower()
    if kind:
        return kind == "homeassistant"
    return bool(os.environ.get("SUPERVISOR_TOKEN"))


def supervisor_token() -> str | None:
    if not active():
        return None
    return os.environ.get("SUPERVISOR_TOKEN", "").strip() or None


def core_api() -> tuple[str, str] | None:
    """(url, token) of Home Assistant Core through the Supervisor, if available."""
    token = supervisor_token()
    return (CORE_URL, token) if token else None


def options(data_dir: Path) -> dict:
    """The app's options from the Supervisor (empty outside the app or if unreadable)."""
    if not active():
        return {}
    try:
        data = json.loads((Path(data_dir) / "options.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def lan_access(data_dir: Path) -> bool:
    return options(data_dir).get("lan_access", True) is not False


def from_ingress(peer: str | None, headers) -> bool:
    """A request the Supervisor proxied for an authenticated Home Assistant user."""
    return (active() and peer == INGRESS_PEER
            and bool((headers.get("x-remote-user-id") or "").strip()))


def allowed_without_lan(peer: str | None) -> bool:
    """With lan_access off: the Supervisor and loopback (the image's healthcheck)."""
    if peer == INGRESS_PEER:
        return True
    try:
        return ipaddress.ip_address(peer or "").is_loopback
    except ValueError:
        return False
