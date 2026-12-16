"""The Tailscale layer on top of the physical map.

A device lives where it physically is (its site tree). If it is also in the
tailnet, the map draws a Tailscale line from the tailnet node to it and shows
its VPN state next to its own status. Which device is which:

- `node.tailscale` set explicitly (Tailscale IP or MagicDNS name), or
- automatically, when the device's `address` is its Tailscale IP / MagicDNS
  name (a sure match, e.g. a remote device only reachable over the VPN).

Devices whose *name* matches a tailnet device ("True NAS" ~ "truenas") are only
suggested (`matches()`), as are duplicates: the same tailnet device drawn both
in a site and in the Tailscale group. The user confirms those in Settings.
"""
from __future__ import annotations

import ipaddress
import re

from .pollers import TailscaleCache
from .schema import Config, Node

TS_V4 = ipaddress.ip_network("100.64.0.0/10")
TS_V6 = ipaddress.ip_network("fd7a:115c:a1e0::/48")


def looks_tailscale(address: str | None) -> bool:
    """A Tailscale IP or a MagicDNS name."""
    if not address:
        return False
    a = address.strip().rstrip(".").lower()
    if a.endswith(".ts.net"):
        return True
    try:
        ip = ipaddress.ip_address(a)
    except ValueError:
        return False
    return ip in (TS_V4 if ip.version == 4 else TS_V6)


def needs_tailscale(cfg: Config) -> bool:
    """Whether the poll loop has to ask Tailscale at all."""
    return any((n.monitor and n.monitor.type == "tailscale") or n.tailscale or looks_tailscale(n.address)
               for n in cfg.nodes)


def tailnet_group(cfg: Config) -> set[str]:
    """Ids of Tailscale nodes and everything hanging below them (the Tailscale group)."""
    out = {n.id for n in cfg.nodes if n.type == "tailscale"}
    grew = True
    while grew:
        grew = False
        for n in cfg.nodes:
            if n.parent in out and n.id not in out:
                out.add(n.id)
                grew = True
    return out


def tailnet_node(cfg: Config) -> str | None:
    return next((n.id for n in cfg.nodes if n.type == "tailscale"), None)


def _ipv4(dev: dict) -> str | None:
    return next((ip for ip in dev["ips"] if ":" not in ip), dev["ips"][0] if dev["ips"] else None)


def identity(node: Node, ts: TailscaleCache) -> tuple[str, str] | None:
    """(key, how) of a physical node in the tailnet: how = explicit | address."""
    if node.tailscale:
        return node.tailscale, "explicit"
    if node.address and ts.device(node.address):
        return node.address, "address"
    return None


def overlay(cfg: Config, ts: TailscaleCache) -> dict[str, dict]:
    """VPN state of every physical device that is in the tailnet:
    {node_id: {state, reason, params, ip, via, how}}."""
    group = tailnet_group(cfg)
    via = tailnet_node(cfg)
    out = {}
    for n in cfg.nodes:
        if n.id in group:
            continue
        ident = identity(n, ts)
        if not ident:
            continue
        key, how = ident
        dev = ts.device(key)
        out[n.id] = {**ts.lookup(key), "ip": _ipv4(dev) if dev else key, "via": via, "how": how}
    return out


def _norm(text: str | None) -> str:
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


def _keys(dev: dict) -> set[str]:
    short = dev["dns"].split(".")[0] if dev["dns"] else None
    return {k.lower() for k in (dev["name"], dev["dns"], short, *dev["ips"]) if k}


def _short(name: str | None) -> str:
    return _norm((name or "").split(".")[0])


def pair(candidates: list[dict], ts: TailscaleCache) -> list[tuple[dict, dict, str]]:
    """Match devices (map nodes, or wizard rows from a LAN scan) to tailnet devices:
    [(candidate, tailnet device, how)]. A candidate is {id, address, tailscale, name,
    hostname}. `how`, surest first:
      explicit  the candidate names the tailnet device (`tailscale`)
      address   its address is the device's Tailscale IP / MagicDNS name
      lan       its LAN address is where the tailnet device connects from
      hostname  its DNS host name is the tailnet device's host name
      name      its name looks like the tailnet device's name ("True NAS" ~ "truenas")
    Each tailnet device and each candidate is paired at most once."""
    addr = lambda c: str(c.get("address") or "").strip().lower()  # noqa: E731
    out, taken = [], set()
    for dev in ts.devices:
        keys = _keys(dev)
        names = {_norm(dev["name"]), _short(dev["dns"])} - {""}
        lan = {a.lower() for a in dev.get("lan") or ()}
        free = [c for c in candidates if c["id"] not in taken]
        found = (next(((c, "explicit") for c in free if c.get("tailscale") and ts.device(c["tailscale"]) is dev), None)
                 or next(((c, "address") for c in free if addr(c) and addr(c) in keys), None)
                 or next(((c, "lan") for c in free if addr(c) and addr(c) in lan), None)
                 or next(((c, "hostname") for c in free if _short(c.get("hostname")) in names), None)
                 or next(((c, "name") for c in free if _norm(c.get("name")) in names), None))
        if found:
            taken.add(found[0]["id"])
            out.append((found[0], dev, found[1]))
    return out


def peer_view(dev: dict) -> dict:
    return {"name": dev["name"], "ip": _ipv4(dev), "dns": dev["dns"], "online": dev["online"]}


def matches(cfg: Config, ts: TailscaleCache) -> list[dict]:
    """Physical devices that are (or look like) tailnet devices, for Settings:
    [{node, peer: {name, ip, dns, online}, match: explicit|address|lan|hostname|name, linked, duplicate}].
    `linked`: already part of the Tailscale layer (nothing to confirm).
    `duplicate` is a node in the Tailscale group that stands for the same device."""
    group = tailnet_group(cfg)
    physical = [{"id": n.id, "address": n.address, "tailscale": n.tailscale, "name": n.name}
                for n in cfg.nodes if n.id not in group and n.type != "tailscale"]
    grouped = [n for n in cfg.nodes if n.id in group and n.type != "tailscale"]
    out = []
    for cand, dev, how in pair(physical, ts):
        keys = _keys(dev)
        dup = next((g.id for g in grouped
                    if {str(g.address or "").lower(), str(g.tailscale or "").lower(),
                        str(getattr(g.monitor, "target", "") or "").lower()} & keys), None)
        out.append({"node": cand["id"], "match": how, "linked": how in ("explicit", "address"), "duplicate": dup,
                    "peer": peer_view(dev)})
    return out


def wizard_pairs(devices: list[dict], ts: TailscaleCache) -> list[dict]:
    """The first-run wizard's pairing: devices from its LAN scan
    [{key, address, name, hostname}] → [{key, match, peer}]. Nothing is saved;
    the wizard shows them and the user picks which to connect."""
    cands = [{"id": str(d.get("key") or i), "address": d.get("address"), "name": d.get("name"),
              "hostname": d.get("hostname"), "tailscale": d.get("tailscale")}
             for i, d in enumerate(devices) if isinstance(d, dict)]
    return [{"key": c["id"], "match": how, "peer": peer_view(dev)} for c, dev, how in pair(cands, ts)]
