"""Hardware (MAC) addresses of the devices on the map, for the detail drawer.

Two sources, in this order:

1. `Node.mac` in the config: written by the device search when it added the
   device (ARP, UniFi or TP-Link discovery) or typed in the device form. It is
   the only source for a device behind another router (a remote site), whose
   MAC never reaches this machine's ARP cache.
2. This machine's ARP cache, read once per poll cycle: the check has just
   pinged the device, so a local device is in it. What was seen is kept in
   memory (`MacCache`), so the address stays known while LuNetka is away from
   the site; it is runtime data like `links.json`, never written into the
   config, and it is learned again after a restart.

`attach` puts `status[id]["mac"] = {mac, vendor, private, source}` on every node
with a known address; the vendor comes from the offline OUI table (backend/oui.py).
A random ("private") Wi-Fi address has no vendor.
"""
from __future__ import annotations

import ipaddress

from . import oui
from .schema import Config, normalize_mac


def _ipv4(address: str | None) -> str | None:
    try:
        ip = ipaddress.ip_address((address or "").strip())
    except ValueError:
        return None
    return str(ip) if ip.version == 4 else None


def entry(mac: str, source: str) -> dict:
    return {"mac": mac, "vendor": None if oui.is_private(mac) else oui.vendor(mac),
            "private": oui.is_private(mac), "source": source}


class MacCache:
    """MACs seen in the ARP cache: node id → (address it was seen at, mac)."""

    def __init__(self):
        self.seen: dict[str, tuple[str, str]] = {}

    def update(self, cfg: Config, arp: dict[str, str]) -> None:
        for n in cfg.nodes:
            ip = _ipv4(n.address)
            if ip is None or n.type in ("internet", "tailscale"):
                continue
            mac = normalize_mac(arp.get(ip) or "")
            if mac:
                self.seen[n.id] = (ip, mac)

    def lookup(self, node_id: str, address: str | None) -> str | None:
        hit = self.seen.get(node_id)
        # a device that moved to another address: the old sighting says nothing
        return hit[1] if hit and hit[0] == _ipv4(address) else None


def attach(cfg: Config, status: dict[str, dict], cache: MacCache | None = None) -> None:
    """Put the known MAC of every node into its status (in place)."""
    for n in cfg.nodes:
        st = status.get(n.id)
        if st is None:
            continue
        if n.mac:
            st["mac"] = entry(n.mac, "config")
        elif cache and (mac := cache.lookup(n.id, n.address)):
            st["mac"] = entry(mac, "arp")
