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


def matches(cfg: Config, ts: TailscaleCache) -> list[dict]:
    """Physical devices that are (or look like) tailnet devices, for Settings:
    [{node, peer: {name, ip, dns, online}, match: explicit|address|name, linked, duplicate}].
    `duplicate` is a node in the Tailscale group that stands for the same device."""
    group = tailnet_group(cfg)
    physical = [n for n in cfg.nodes if n.id not in group and n.type != "tailscale"]
    grouped = [n for n in cfg.nodes if n.id in group and n.type != "tailscale"]
    out, taken = [], set()
    for dev in ts.devices:
        keys = _keys(dev)
        names = {_norm(dev["name"]), _norm(dev["dns"].split(".")[0] if dev["dns"] else "")} - {""}
        found = None
        for n in physical:
            if n.tailscale and ts.device(n.tailscale) is dev:
                found = (n, "explicit")
            elif n.address and n.address.strip().lower() in keys:
                found = (n, "address")
            if found:
                break
        if not found:
            found = next(((n, "name") for n in physical if n.id not in taken and _norm(n.name) in names), None)
        if not found:
            continue
        node, how = found
        taken.add(node.id)
        dup = next((g.id for g in grouped
                    if {str(g.address or "").lower(), str(g.tailscale or "").lower(),
                        str(getattr(g.monitor, "target", "") or "").lower()} & keys), None)
        out.append({"node": node.id, "match": how, "linked": how != "name", "duplicate": dup,
                    "peer": {"name": dev["name"], "ip": _ipv4(dev), "dns": dev["dns"], "online": dev["online"]}})
    return out
