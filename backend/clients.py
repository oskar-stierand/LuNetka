"""Client lists from network gear, for the device search: who is behind whom and
on which port. Everything here only reads; nothing on a device is changed.

Sources:
  snmp            devices on the map with `snmp: true` (the community from
                  Integrations): the bridge forwarding table of a managed switch
                  (Q-BRIDGE-MIB dot1qTpFdbPort, else BRIDGE-MIB dot1dTpFdbPort:
                  MAC → bridge port → ifIndex → ifName), its LLDP neighbours
                  (LLDP-MIB lldpRemTable) and, on a router, the ARP table
                  (ipNetToMediaPhysAddress)
  unifi           a UniFi Network controller: with a local account the classic API
                  (stat/sta, stat/device: the AP or switch and the switch port of each
                  client); with an API key the official Network API (clients and their
                  uplink device, no port)
  home_assistant  device_tracker entities of router integrations (source_type
                  "router"): MAC, IP and host name, but not which router or port

What none of them can tell: unmanaged switches and most consumer routers have no
MAC → port table, so a device behind them gets a weaker suggestion.

Every source produces *sightings*, plain dicts that backend/parents.py ranks:
  {source, kind, mac, ip, name, via, port, port_no, port_macs, link, ssid, model, dtype}
  kind  fdb      the MAC is in switch `via`'s table on `port` (with `port_macs`, every
                 MAC on that port)
        lldp     switch `via` has an LLDP neighbour on `port` (name, chassis MAC)
        arp      router `via` has the MAC in its ARP table
        uplink   the controller says the client hangs off `via` (an AP or a switch,
                 with `port` for a wired client of the classic API)
        device   the controller's own device (AP, switch, gateway): identity only
        tracker  Home Assistant saw the device on the network: identity only
  via   {"node": id} for a device on the map, else {"mac", "ip", "name"}
"""
from __future__ import annotations

import asyncio
import ipaddress
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

import httpx

from . import snmp
from .schema import Config, normalize_mac

log = logging.getLogger("lunetka.clients")

SOURCES = ("snmp", "unifi", "home_assistant")
REFRESH_SECONDS = 15 * 60     # the background refresh; a device search always reads fresh
SOURCE_TIMEOUT = 25           # a whole source, all its devices together
FDB_LIMIT = 4096              # rows read from one table (GETNEXT, one row per request)
MAX_CLIENTS = 2000

# ------------------------------------------------------------------ SNMP OIDs
DOT1D_BASE_PORT_IFINDEX = "1.3.6.1.2.1.17.1.4.1.2"      # bridge port → ifIndex
DOT1D_TP_FDB_PORT = "1.3.6.1.2.1.17.4.3.1.2"            # .{mac 6} → bridge port
DOT1Q_TP_FDB_PORT = "1.3.6.1.2.1.17.7.1.2.2.1.2"        # .{fdb id}.{mac 6} → bridge port
IP_NET_TO_MEDIA_PHYS = "1.3.6.1.2.1.4.22.1.2"           # .{ifIndex}.{a.b.c.d} → MAC
LLDP_REM_CHASSIS_SUBTYPE = "1.0.8802.1.1.2.1.4.1.1.4"   # .{time}.{local port}.{index}; 4 = MAC
LLDP_REM_CHASSIS_ID = "1.0.8802.1.1.2.1.4.1.1.5"
LLDP_REM_PORT_DESC = "1.0.8802.1.1.2.1.4.1.1.8"
LLDP_REM_SYS_NAME = "1.0.8802.1.1.2.1.4.1.1.9"


def mac_bytes(value: Any) -> str | None:
    """Six raw bytes (an SNMP OCTET STRING) → aa:bb:cc:dd:ee:ff."""
    if isinstance(value, (bytes, bytearray)) and len(value) == 6:
        mac = ":".join(f"{b:02x}" for b in value)
        return None if mac in ("00:00:00:00:00:00", "ff:ff:ff:ff:ff:ff") else mac
    return None


def _suffix(oid: str, prefix: str) -> list[int]:
    try:
        return [int(x) for x in oid[len(prefix) + 1:].split(".")]
    except ValueError:
        return []


def parse_fdb(rows: dict[str, Any], prefix: str) -> dict[str, int]:
    """A walk of dot1dTpFdbPort or dot1qTpFdbPort → {mac: bridge port}. The MAC is the
    last six numbers of the index (Q-BRIDGE puts the VLAN's FDB id in front); port 0
    (the switch itself or unknown) is left out. A MAC learned in two VLANs keeps the
    first port seen."""
    out: dict[str, int] = {}
    for oid, port in rows.items():
        idx = _suffix(oid, prefix)
        if len(idx) < 6 or not isinstance(port, int) or port <= 0 or any(not 0 <= x <= 255 for x in idx[-6:]):
            continue
        mac = ":".join(f"{x:02x}" for x in idx[-6:])
        if mac != "00:00:00:00:00:00":
            out.setdefault(mac, port)
    return out


def parse_arp_table(rows: dict[str, Any]) -> dict[str, str]:
    """A walk of ipNetToMediaPhysAddress → {ip: mac}."""
    out: dict[str, str] = {}
    for oid, value in rows.items():
        idx = _suffix(oid, IP_NET_TO_MEDIA_PHYS)
        mac = mac_bytes(value)
        if len(idx) == 5 and mac and all(0 <= x <= 255 for x in idx[1:]):
            out[".".join(map(str, idx[1:]))] = mac
    return out


def parse_lldp(names: dict[str, Any], chassis: dict[str, Any], subtypes: dict[str, Any],
               ports: dict[str, Any] | None = None) -> list[dict]:
    """lldpRemTable columns → [{local_port, name, mac, port_desc}] (one per neighbour)."""
    rows: dict[tuple, dict] = {}

    def row(oid: str, prefix: str) -> dict | None:
        idx = _suffix(oid, prefix)
        return rows.setdefault(tuple(idx[1:3]), {"local_port": idx[1]}) if len(idx) == 3 else None

    for oid, v in names.items():
        if (r := row(oid, LLDP_REM_SYS_NAME)) is not None:
            text = v.decode(errors="replace") if isinstance(v, (bytes, bytearray)) else str(v or "")
            r["name"] = text.strip("\x00 ").strip()[:80] or None
    for oid, v in chassis.items():
        if (r := row(oid, LLDP_REM_CHASSIS_ID)) is not None:
            r["chassis"] = v
    for oid, v in subtypes.items():
        if (r := row(oid, LLDP_REM_CHASSIS_SUBTYPE)) is not None:
            r["subtype"] = v
    for oid, v in (ports or {}).items():
        if (r := row(oid, LLDP_REM_PORT_DESC)) is not None:
            text = v.decode(errors="replace") if isinstance(v, (bytes, bytearray)) else str(v or "")
            r["port_desc"] = text.strip("\x00 ").strip()[:64] or None
    out = []
    for r in rows.values():
        mac = mac_bytes(r.pop("chassis", None)) if r.pop("subtype", 4) == 4 else None
        r["mac"] = mac
        if r.get("name") or mac:
            out.append({"local_port": r["local_port"], "name": r.get("name"), "mac": mac,
                        "port_desc": r.get("port_desc")})
    return sorted(out, key=lambda x: x["local_port"])


def switch_sightings(node_id: str, own_mac: str | None, fdb: dict[str, int], base: dict[int, int],
                     if_names: dict[int, str], lldp: list[dict]) -> list[dict]:
    """The forwarding table and LLDP neighbours of one switch → sightings."""
    def port_name(bport: int) -> str:
        return str(if_names.get(base.get(bport, bport)) or bport)

    by_port: dict[int, list[str]] = {}
    for mac, bport in fdb.items():
        if mac != own_mac:
            by_port.setdefault(bport, []).append(mac)
    out = []
    for bport, macs in sorted(by_port.items()):
        for mac in macs:
            out.append({"source": "snmp", "kind": "fdb", "via": {"node": node_id}, "mac": mac,
                        "port": port_name(bport), "port_no": bport, "port_macs": sorted(macs)})
    for n in lldp:
        out.append({"source": "snmp", "kind": "lldp", "via": {"node": node_id}, "mac": n["mac"],
                    "name": n["name"], "port": port_name(n["local_port"]), "port_no": n["local_port"]})
    return out


Walker = Callable[[str, str, str], Awaitable[dict[str, Any]]]


async def default_walker(host: str, community: str, prefix: str) -> dict[str, Any]:
    raw = prefix != snmp.IF_NAME
    return await snmp.walk(host, community, prefix, limit=FDB_LIMIT, raw=raw, timeout=1.5, retries=1)


async def snmp_node(node, community: str, walker: Walker = default_walker) -> list[dict]:
    """Sightings from one device on the map with `snmp: true`."""
    host = node.address
    out: list[dict] = []
    if node.type in ("router", "modem5g"):
        for ip, mac in parse_arp_table(await walker(host, community, IP_NET_TO_MEDIA_PHYS)).items():
            out.append({"source": "snmp", "kind": "arp", "via": {"node": node.id}, "mac": mac, "ip": ip})
    fdb = parse_fdb(await walker(host, community, DOT1Q_TP_FDB_PORT), DOT1Q_TP_FDB_PORT)
    if not fdb:
        fdb = parse_fdb(await walker(host, community, DOT1D_TP_FDB_PORT), DOT1D_TP_FDB_PORT)
    lldp = parse_lldp(await walker(host, community, LLDP_REM_SYS_NAME),
                      await walker(host, community, LLDP_REM_CHASSIS_ID),
                      await walker(host, community, LLDP_REM_CHASSIS_SUBTYPE),
                      await walker(host, community, LLDP_REM_PORT_DESC))
    if fdb or lldp:
        base = {k: v for k, v in snmp.column(await walker(host, community, DOT1D_BASE_PORT_IFINDEX),
                                             DOT1D_BASE_PORT_IFINDEX).items() if isinstance(v, int)}
        names = {k: str(v) for k, v in snmp.column(await walker(host, community, snmp.IF_NAME),
                                                   snmp.IF_NAME).items()}
        out += switch_sightings(node.id, node.mac, fdb, base, names, lldp)
    return out


# ------------------------------------------------------------------ UniFi controller
@dataclass
class UnifiSettings:
    url: str | None = None
    api_key: str | None = None
    username: str | None = None
    password: str | None = None
    site: str = "default"
    verify_tls: bool = False     # controllers ship a self-signed certificate

    @property
    def configured(self) -> bool:
        return bool(self.url and (self.api_key or (self.username and self.password)))


class SourceError(Exception):
    """code: integration_unreachable | integration_unauthorized | http_status | clients_bad_reply"""

    def __init__(self, code: str, **params):
        super().__init__(code)
        self.code, self.params = code, params


def _check(r: httpx.Response) -> Any:
    if r.status_code in (401, 403):
        raise SourceError("integration_unauthorized")
    if r.status_code != 200:
        raise SourceError("http_status", status=r.status_code)
    try:
        return r.json()
    except ValueError:
        raise SourceError("clients_bad_reply") from None


def _unifi_dtype(kind: str | None, model: str | None = None) -> str | None:
    k = (kind or "").lower()
    if k in ("uap",):
        return "ap"
    if k in ("usw",):
        return "switch"
    if k in ("ugw", "udm", "uxg"):
        return "router"
    from .discovery import unifi_type  # model prefixes (UAP, USW, UDM …)
    return unifi_type({"model": model}) if model else None


def parse_unifi_classic(clients: list, devices: list) -> list[dict]:
    """stat/sta + stat/device of the classic controller API → sightings."""
    devs = {}
    out: list[dict] = []
    for d in devices if isinstance(devices, list) else []:
        mac = normalize_mac(d.get("mac") or "")
        if not mac:
            continue
        dev = {"mac": mac, "ip": d.get("ip") or None, "name": d.get("name") or d.get("model") or None}
        devs[mac] = dev
        out.append({"source": "unifi", "kind": "device", **dev, "model": d.get("model") or None,
                    "dtype": _unifi_dtype(d.get("type"), d.get("model"))})
    for d in devices if isinstance(devices, list) else []:
        mac = normalize_mac(d.get("mac") or "")
        up = d.get("uplink") if isinstance(d.get("uplink"), dict) else {}
        up_mac = normalize_mac(up.get("uplink_mac") or "")
        if mac and up_mac:
            port = up.get("uplink_remote_port")
            wired = up.get("type") != "wireless"
            out.append({"source": "unifi", "kind": "uplink", "mac": mac, "ip": d.get("ip") or None,
                        "name": d.get("name") or None, "via": devs.get(up_mac) or {"mac": up_mac},
                        "port": str(port) if wired and port else None,
                        "port_no": port if wired and isinstance(port, int) else None,
                        "link": "cable" if wired else "wifi"})
    for c in clients if isinstance(clients, list) else []:
        mac = normalize_mac(c.get("mac") or "")
        if not mac:
            continue
        base = {"source": "unifi", "kind": "uplink", "mac": mac, "ip": c.get("ip") or None,
                "name": c.get("name") or c.get("hostname") or None}
        if c.get("is_wired") is False and c.get("ap_mac"):
            ap = normalize_mac(c["ap_mac"])
            out.append({**base, "via": devs.get(ap) or {"mac": ap}, "link": "wifi",
                        "ssid": c.get("essid") or None})
        elif c.get("sw_mac"):
            sw = normalize_mac(c["sw_mac"])
            port = c.get("sw_port")
            out.append({**base, "via": devs.get(sw) or {"mac": sw}, "link": "cable",
                        "port": str(port) if port else None, "port_no": port if isinstance(port, int) else None})
        else:
            out.append({**base, "kind": "tracker", "link": "cable" if c.get("is_wired") else None})
    return out


def parse_unifi_official(clients: list, devices: list) -> list[dict]:
    """Network API (integration/v1) clients + devices → sightings. No ports here."""
    devs: dict[str, dict] = {}
    out: list[dict] = []
    for d in devices if isinstance(devices, list) else []:
        mac = normalize_mac(d.get("macAddress") or "")
        if not mac:
            continue
        dev = {"mac": mac, "ip": d.get("ipAddress") or None, "name": d.get("name") or d.get("model") or None}
        devs[str(d.get("id"))] = dev
        out.append({"source": "unifi", "kind": "device", **dev, "model": d.get("model") or None,
                    "dtype": _unifi_dtype(None, d.get("model"))})
    for c in clients if isinstance(clients, list) else []:
        mac = normalize_mac(c.get("macAddress") or "")
        if not mac or c.get("type") == "VPN":
            continue
        via = devs.get(str(c.get("uplinkDeviceId")))
        link = "wifi" if c.get("type") == "WIRELESS" else "cable" if c.get("type") == "WIRED" else None
        base = {"source": "unifi", "mac": mac, "ip": c.get("ipAddress") or None, "name": c.get("name") or None,
                "link": link}
        out.append({**base, "kind": "uplink", "via": via} if via else {**base, "kind": "tracker"})
    return out


async def unifi_sightings(s: UnifiSettings, client: httpx.AsyncClient) -> list[dict]:
    """Read the controller. A local account wins over an API key: only the classic
    API it opens tells the switch port."""
    base = s.url.rstrip("/")
    try:
        if s.username and s.password:
            return await _unifi_classic(base, s, client)
        return await _unifi_official(base, s, client)
    except SourceError:
        raise
    except httpx.HTTPError:
        raise SourceError("integration_unreachable", integration="unifi") from None


async def _unifi_official(base: str, s: UnifiSettings, client: httpx.AsyncClient) -> list[dict]:
    h = {"X-API-KEY": s.api_key or "", "Accept": "application/json"}
    root = f"{base}/proxy/network/integration/v1"
    sites = _check(await client.get(f"{root}/sites", headers=h, timeout=10)).get("data") or []
    site = next((x for x in sites if x.get("internalReference") == s.site), sites[0] if sites else None)
    if not site:
        raise SourceError("clients_bad_reply")

    async def all_of(what: str) -> list:
        items: list = []
        while len(items) < MAX_CLIENTS:
            page = _check(await client.get(f"{root}/sites/{site['id']}/{what}", headers=h, timeout=10,
                                           params={"offset": len(items), "limit": 200}))
            data = page.get("data") or []
            items += data
            if not data or len(items) >= int(page.get("totalCount") or 0):
                break
        return items

    return parse_unifi_official(await all_of("clients"), await all_of("devices"))


async def _unifi_classic(base: str, s: UnifiSettings, client: httpx.AsyncClient) -> list[dict]:
    login = {"username": s.username, "password": s.password}
    # UniFi OS (UDM, Cloud Key Gen2, UniFi OS Server): /api/auth/login, API under /proxy/network
    r = await client.post(f"{base}/api/auth/login", json=login, timeout=10)
    prefix, logout = f"{base}/proxy/network", f"{base}/api/auth/logout"
    if r.status_code == 404:  # the classic self-hosted controller
        r = await client.post(f"{base}/api/login", json=login, timeout=10)
        prefix, logout = base, f"{base}/api/logout"
    if r.status_code in (400, 401, 403):
        raise SourceError("integration_unauthorized", integration="unifi")
    _check(r)
    h = {"X-CSRF-Token": r.headers["x-csrf-token"]} if r.headers.get("x-csrf-token") else {}
    try:
        sta = _check(await client.get(f"{prefix}/api/s/{s.site}/stat/sta", headers=h, timeout=15))
        dev = _check(await client.get(f"{prefix}/api/s/{s.site}/stat/device", headers=h, timeout=15))
    finally:
        try:
            await client.post(logout, headers=h, timeout=5)
        except httpx.HTTPError:
            pass
    return parse_unifi_classic((sta.get("data") or [])[:MAX_CLIENTS], dev.get("data") or [])


# ------------------------------------------------------------------ Home Assistant
def parse_ha_trackers(states: list) -> list[dict]:
    """device_tracker entities of router integrations that are at home → sightings."""
    out = []
    for e in states if isinstance(states, list) else []:
        eid = str(e.get("entity_id") or "")
        a = e.get("attributes") or {}
        if not eid.startswith("device_tracker.") or a.get("source_type") != "router" or e.get("state") != "home":
            continue
        mac = normalize_mac(a.get("mac") or "")
        ip = a.get("ip") or None
        if not mac and not ip:
            continue
        wired = a.get("is_wired")
        out.append({"source": "home_assistant", "kind": "tracker", "mac": mac, "ip": ip,
                    "name": a.get("host_name") or a.get("hostname") or a.get("friendly_name") or None,
                    "link": "cable" if wired is True else "wifi" if (wired is False or a.get("essid")) else None})
    return out[:MAX_CLIENTS]


async def ha_sightings(url: str, token: str, client: httpx.AsyncClient) -> list[dict]:
    try:
        r = await client.get(url.rstrip("/") + "/api/states", timeout=10,
                             headers={"Authorization": f"Bearer {token}"})
    except httpx.HTTPError:
        raise SourceError("integration_unreachable", integration="home_assistant") from None
    if r.status_code in (401, 403):
        raise SourceError("integration_unauthorized", integration="home_assistant")
    return parse_ha_trackers(_check(r))


# ------------------------------------------------------------------ collecting
def unifi_settings(secrets) -> UnifiSettings:
    return UnifiSettings(url=secrets.unifi_url, api_key=secrets.unifi_key, username=secrets.unifi_user,
                         password=secrets.unifi_password, site=secrets.unifi_site or "default",
                         verify_tls=bool(secrets.unifi_verify_tls))


def configured_sources(cfg: Config | None, secrets) -> list[str]:
    out = []
    if cfg and any(n.snmp and n.address for n in cfg.nodes):
        out.append("snmp")
    if unifi_settings(secrets).configured:
        out.append("unifi")
    if secrets.ha_url and secrets.ha_token:
        out.append("home_assistant")
    return out


@dataclass
class ClientLists:
    """The latest sightings of every source (memory only), refreshed in the
    background every REFRESH_SECONDS and on every device search."""
    cache: dict[str, dict] = field(default_factory=dict)   # source → {at, sightings, reason, params}
    walker: Walker = default_walker
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    async def _one(self, source: str, cfg: Config, secrets) -> tuple[list[dict], dict | None]:
        """(sightings, {devices} that failed when only some SNMP devices answered)"""
        if source == "snmp":
            community = secrets.snmp_community or "public"
            nodes = [n for n in cfg.nodes if n.snmp and n.address]
            results = await asyncio.gather(*(snmp_node(n, community, self.walker) for n in nodes),
                                           return_exceptions=True)
            out = [s for r in results if isinstance(r, list) for s in r]
            failed = [n.name for n, r in zip(nodes, results) if isinstance(r, BaseException)]
            if failed and len(failed) == len(nodes):
                raise SourceError("clients_snmp_failed", devices=", ".join(failed))
            return out, ({"devices": ", ".join(failed)} if failed else None)
        if source == "unifi":
            s = unifi_settings(secrets)
            async with httpx.AsyncClient(verify=s.verify_tls) as client:
                return await unifi_sightings(s, client), None
        async with httpx.AsyncClient() as client:
            return await ha_sightings(secrets.ha_url, secrets.ha_token, client), None

    async def refresh(self, cfg: Config | None, secrets, sources: list[str] | None = None) -> None:
        wanted = configured_sources(cfg, secrets)
        if sources is not None:
            wanted = [s for s in wanted if s in sources]
        async with self._lock:
            for gone in set(self.cache) - set(configured_sources(cfg, secrets)):
                self.cache.pop(gone, None)

            async def run(source: str):
                try:
                    found, partial = await asyncio.wait_for(self._one(source, cfg, secrets), SOURCE_TIMEOUT)
                    entry = {"sightings": found, "reason": "clients_partial" if partial else "clients_ok",
                             "params": {"count": len(found), **(partial or {})}}
                except SourceError as e:
                    entry = {"sightings": (self.cache.get(source) or {}).get("sightings", []),
                             "reason": e.code, "params": {"integration": source, **e.params}}
                except asyncio.TimeoutError:
                    entry = {"sightings": (self.cache.get(source) or {}).get("sightings", []),
                             "reason": "integration_unreachable", "params": {"integration": source}}
                except Exception as e:  # a broken source never breaks a search
                    log.warning("client list %s failed: %s", source, e)
                    entry = {"sightings": [], "reason": "clients_failed",
                             "params": {"integration": source, "error": str(e)[:120]}}
                entry["at"] = time.time()
                self.cache[source] = entry

            await asyncio.gather(*(run(s) for s in wanted))

    def sightings(self) -> list[dict]:
        return [s for e in self.cache.values() for s in e.get("sightings", [])]

    def status(self, cfg: Config | None, secrets) -> list[dict]:
        out = []
        for source in configured_sources(cfg, secrets):
            e = self.cache.get(source)
            out.append({"source": source, "at": e["at"] if e else None,
                        "reason": e["reason"] if e else "clients_pending",
                        "params": e["params"] if e else {}})
        return out


__all__ = ["ClientLists", "UnifiSettings", "SourceError", "configured_sources", "mac_bytes", "parse_fdb",
           "parse_arp_table", "parse_lldp", "switch_sightings", "snmp_node", "parse_unifi_classic",
           "parse_unifi_official", "unifi_sightings", "parse_ha_trackers", "ha_sightings", "unifi_settings"]
