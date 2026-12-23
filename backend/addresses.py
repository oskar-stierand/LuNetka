"""Devices whose IP address changes (DHCP): the MAC address says who a device is,
the IP address only where it was last seen.

A device's address in the config is where LuNetka checks it. A DHCP server may give
that address to somebody else and the device a new one; the check then fails, or worse,
passes for the wrong device. `AddressBook` compares every answer with the ARP cache:

1. **Who answers** (`judge`): another MAC at the address = not this device
   (`other_device`): the check says nothing about it ("unknown": no alert, no down
   time). Only a MAC that the ARP cache has shown before (or shows now at another
   address) counts as the device's own: the MAC in the config can be a chassis address
   that never appears in ARP. A MAC that answers for several addresses (a Wi-Fi
   extender, a sleep proxy) proves nothing.
2. **Where the device is** (`locate`, in the background): after MISSES failed checks
   its MAC is looked up in the ARP cache and in the client lists; now and then every
   address of the local network is touched so that the ARP cache fills up. A hit counts
   only when it answers a ping.
3. **What happens then**: a device with a changing address (`follows`: phones and
   laptops, or `Node.dynamic_ip`) is checked at the new address from now on; the
   config is not rewritten, `effective` gives the poll loop a copy with the current
   addresses. Any other device keeps its address and gets an *offer* (`address_moved`),
   which the user accepts (the config is changed) or dismisses.

State: <DATA_DIR>/addresses.json, {"version": 1, "nodes": {id: {address, mac, seen, …}}}.
A record belongs to the address in the config; when the user changes that, it starts anew.
MAC addresses are visible only in LuNetka's own network; elsewhere only the client
lists (SNMP, UniFi, Home Assistant) can tell where a device is.
"""
from __future__ import annotations

import asyncio
import ipaddress
import json
import logging
import socket
import time
from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from . import macs, netlog, pollers, presence
from .schema import DYNAMIC_IP_TYPES, Config, Node, normalize_mac
from .store import _atomic_write

log = logging.getLogger("lunetka.addresses")

MISSES = 2              # failed checks in a row before a device is looked for
SWEEP_SECONDS = 600     # at most one sweep of a missing device's network in this time
SWEEP_MAX = 512         # addresses; in a larger network only the /24 around the device
SWEEP_WAIT = 1.5        # s for the ARP replies
LISTS_MAX_AGE = 20 * 60  # an older client list says nothing about now
PING_TIMEOUT = 2.0
# the device did not answer at its address ("via_tailscale": it did elsewhere)
NO_ANSWER = (*presence.FALLBACK_REASONS, "via_tailscale")

Arp = dict[str, str]
ReadArp = Callable[[], Awaitable[Arp]]


@dataclass
class Record:
    address: str                  # the address in the config this record belongs to
    mac: str | None = None        # the device's MAC
    seen: bool = False            # …confirmed: the ARP cache has shown it
    current: str | None = None    # a followed device: where it is now (None = at `address`)
    offer: str | None = None      # another device: where it was found
    dismissed: str | None = None  # an offer the user refused
    at: float | None = None       # when `current` / `offer` was set
    # not stored
    misses: int = 0
    swept: float = 0.0
    alive: bool = False           # the offered address answered when last asked
    other: str | None = None      # the MAC that answers at the device's address instead


STORED = ("address", "mac", "seen", "current", "offer", "dismissed", "at")


def follows(n: Node) -> bool:
    """Is a new address of this device taken over by itself?"""
    return n.dynamic_ip if n.dynamic_ip is not None else n.type in DYNAMIC_IP_TYPES


def _same_host(host: str | None, address: str) -> bool:
    return (host or "").strip().lower() == address.strip().lower()


def with_address(n: Node, address: str) -> Node:
    """A copy of the node at another address, its check included."""
    old = n.address or ""
    m = n.monitor
    if m is not None and _same_host(getattr(m, "target", None), old):
        m = m.model_copy(update={"target": address})
    elif m is not None and m.type == "http":
        try:
            u = urlsplit(m.url)
            if _same_host(u.hostname, old):
                user, at, host = u.netloc.rpartition("@")
                port = f":{u.port}" if u.port else ""
                m = m.model_copy(update={"url": urlunsplit(u._replace(netloc=f"{user}{at}{address}{port}"))})
        except ValueError:
            pass
    return n.model_copy(update={"address": address, "monitor": m})


def _watched(n: Node) -> str | None:
    """The device's IPv4 address when its check talks to it, else None."""
    ip = macs._ipv4(n.address)
    if ip is None or n.type in ("internet", "tailscale") or n.monitor is None:
        return None
    return ip if _same_host(presence._check_host(n), ip) and presence._route_of(ip) == "local" else None


def sweep_targets(ip: str, nets: list[ipaddress.IPv4Interface] | None) -> list[str]:
    """The addresses around `ip` in a network this machine is in ([] = it is in none)."""
    a = ipaddress.IPv4Address(ip)
    for i in nets or []:
        if a in i.network and not i.ip.is_loopback:
            net = i.network
            if net.num_addresses > SWEEP_MAX:
                net = ipaddress.IPv4Network(f"{ip}/24", strict=False)
            return [str(h) for h in net.hosts()]
    return []


async def touch(targets: list[str]) -> None:
    """One empty UDP datagram (the discard port) to each address: the system has to ask
    for its MAC first, which is all that is wanted here."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.setblocking(False)
        for i, ip in enumerate(targets):
            try:
                s.sendto(b"", (ip, 9))
            except OSError:
                pass
            if i % 32 == 31:
                await asyncio.sleep(0.02)
    await asyncio.sleep(SWEEP_WAIT)


class AddressBook:
    """`on_log(entries)`: change log entries; `on_change()`: a followed device moved, poll
    again. `ping` and `touch` are replaced in tests."""

    def __init__(self, data_dir: Path | None = None, enabled: bool = True):
        self.path = Path(data_dir) / "addresses.json" if data_dir else None
        self.enabled = enabled    # look for missing devices in the background
        self.on_log: Callable[[list[dict]], None] = lambda entries: None
        self.on_change: Callable[[], None] = lambda: None
        self.ping = pollers._icmp_ping
        self.touch = touch
        self.task: asyncio.Task | None = None
        self.records: dict[str, Record] = {}
        self._saved = ""
        self._read()

    # ------------------------------------------------------------ storage
    def _read(self) -> None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8")) if self.path else {}
        except (OSError, ValueError):
            return
        nodes = data.get("nodes") if isinstance(data, dict) else None
        for nid, r in (nodes.items() if isinstance(nodes, dict) else ()):
            if isinstance(r, dict) and isinstance(r.get("address"), str):
                known = {f.name for f in fields(Record)} & set(STORED)
                rec = Record(**{k: v for k, v in r.items() if k in known})
                rec.mac = normalize_mac(rec.mac or "")
                for k in ("current", "offer", "dismissed"):
                    setattr(rec, k, macs._ipv4(v) if isinstance(v := getattr(rec, k), str) else None)
                self.records[nid] = rec
        self._saved = self._dump()

    def _dump(self) -> str:
        nodes = {nid: {k: v for k, v in asdict(r).items() if k in STORED and v not in (None, False)}
                 for nid, r in self.records.items()}
        return json.dumps({"version": 1, "nodes": nodes}, indent=1)

    def save(self) -> None:
        """Write the file when something changed."""
        text = self._dump()
        if text == self._saved or not self.path:
            return
        try:
            _atomic_write(self.path, text)
            self._saved = text
        except OSError:
            log.exception("could not write %s", self.path)

    # ------------------------------------------------------------ the config
    def sync(self, cfg: Config) -> None:
        """Records of the devices in the config; a changed address or MAC starts anew."""
        out: dict[str, Record] = {}
        for n in cfg.nodes:
            ip = macs._ipv4(n.address)
            if ip is None or n.type in ("internet", "tailscale"):
                continue
            rec = self.records.get(n.id)
            if rec is None or rec.address != ip or (n.mac and rec.mac != n.mac):
                rec = Record(ip, mac=n.mac)
            if rec.current and not follows(n):  # following was turned off: the user decides
                rec.offer, rec.current = rec.current, None
            out[n.id] = rec
        self.records = out

    def effective(self, cfg: Config) -> Config:
        """The config with followed devices at their current address (never saved)."""
        moved = {nid: r.current for nid, r in self.records.items() if r.current}
        if not moved:
            return cfg
        return cfg.model_copy(update={"nodes": [
            with_address(n, moved[n.id]) if n.id in moved else n for n in cfg.nodes]})

    # ------------------------------------------------------------ one poll cycle
    def judge(self, cfg: Config, status: dict[str, dict], arp: Arp) -> None:
        """Before presence.py: is it the device that answered? `cfg` is the effective one."""
        count = Counter(arp.values())
        for n in cfg.nodes:
            rec, ip, st = self.records.get(n.id), _watched(n), status.get(n.id)
            if rec is None or ip is None or st is None:
                continue
            rec.other = None
            if st.get("state") != "online":
                continue
            mac = normalize_mac(arp.get(ip) or "")
            if mac is None or (mac != rec.mac and count[mac] > 1):
                continue
            if rec.mac is None or mac == rec.mac:
                rec.mac, rec.seen = mac, True
            elif rec.seen or count[rec.mac]:
                rec.other, rec.seen = mac, True
                st.update(state="down", reason="other_device", params={}, latency_ms=None)

    def known_macs(self) -> dict[str, tuple[str, str]]:
        """{node id: (address, mac)} for macs.MacCache: the device's own, not a stranger's."""
        return {nid: (r.current or r.address, r.mac) for nid, r in self.records.items() if r.mac and r.seen}

    def conclude(self, cfg: Config, status: dict[str, dict]) -> set[str]:
        """After presence.py: final texts, `status[id]["address"]`, and which devices are missing."""
        missing = set()
        for n in cfg.nodes:
            rec, st = self.records.get(n.id), status.get(n.id)
            if rec is None or st is None:
                continue
            if _watched(n):
                if st.get("reason") in NO_ANSWER:
                    rec.misses += 1
                    if rec.mac and rec.misses >= MISSES:
                        missing.add(n.id)
                    if rec.offer and rec.alive and st.get("state") == "down":
                        st.update(state="down", reason="address_moved", params={"address": rec.offer})
                    elif st.get("reason") == "other_device":
                        st["state"] = "unknown"
                elif st.get("state") == "online":
                    rec.misses, rec.offer, rec.dismissed, rec.alive = 0, None, None, False
                else:
                    rec.misses = 0
            self.attach(n.id, st)
        return missing

    def attach(self, node_id: str, st: dict) -> None:
        rec = self.records.get(node_id)
        view: dict = {}
        if rec and rec.current:
            view.update(current=rec.current, configured=rec.address, at=rec.at)
        if rec and rec.offer:
            view["offer"] = {"address": rec.offer, "at": rec.at}
        if rec and rec.other:
            view["other"] = macs.entry(rec.other, "arp")
        if view:
            st["address"] = view
        else:
            st.pop("address", None)

    # ------------------------------------------------------------ looking for a device
    def start(self, cfg: Config, missing: set[str], read_arp: ReadArp, sightings: list[dict],
              nets: list[ipaddress.IPv4Interface] | None) -> None:
        """Look for missing devices in the background (one search at a time)."""
        if self.enabled and missing and (self.task is None or self.task.done()):
            self.task = asyncio.create_task(self._run(cfg, missing, read_arp, sightings, nets))

    async def _run(self, *args) -> None:
        try:
            await self.locate(*args)
        except Exception:  # never more than a missed chance
            log.exception("looking for devices with a new address failed")

    async def close(self) -> None:
        if self.task and not self.task.done():
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)

    async def locate(self, cfg: Config, missing: set[str], read_arp: ReadArp, sightings: list[dict],
                     nets: list[ipaddress.IPv4Interface] | None) -> None:
        nodes = [n for n in cfg.nodes if n.id in missing]
        found = await self._search(cfg, nodes, read_arp, sightings)
        now, targets, swept = time.time(), {}, []
        for n in nodes:
            rec = self.records.get(n.id)
            if n.id not in found and rec and now - rec.swept >= SWEEP_SECONDS:
                around = sweep_targets(n.address, nets)
                targets.update(dict.fromkeys(around))
                if around:
                    rec.swept = now
                    swept.append(n)
        if targets:
            await self.touch(list(targets))
            found.update(await self._search(cfg, swept, read_arp, []))
        entries, moved = [], False
        for n in nodes:
            rec = self.records.get(n.id)
            ip = found.get(n.id)
            # the config may have changed while this ran
            if rec is None or (rec.current or rec.address) != n.address:
                continue
            rec.alive = ip is not None and ip == (rec.offer or ip)
            if ip is None:
                continue
            log_it = {"name": n.name, "from": n.address, "to": ip}
            if follows(n):
                rec.current = None if ip == rec.address else ip
                rec.offer, rec.other, rec.misses, rec.at = None, None, 0, time.time()
                entries.append(netlog.entry("address_followed", n.id, cfg.site_of(n.id), **log_it))
                moved = True
            elif ip not in (rec.offer, rec.dismissed):
                rec.offer, rec.dismissed, rec.alive, rec.at = ip, None, True, time.time()
                entries.append(netlog.entry("address_found", n.id, cfg.site_of(n.id), **log_it))
        self.save()
        if entries:
            self.on_log(entries)
        if moved or entries:
            self.on_change()

    async def _search(self, cfg: Config, nodes: list[Node], read_arp: ReadArp,
                      sightings: list[dict]) -> dict[str, str]:
        """{node id: address} of the devices whose MAC answers at exactly one other address."""
        arp = await read_arp()
        listed: dict[str, set[str]] = {}
        for s in sightings:
            if s.get("mac") and (ip := macs._ipv4(s.get("ip"))):
                listed.setdefault(s["mac"], set()).add(ip)
        candidates = {}
        for n in nodes:
            rec = self.records.get(n.id)
            if rec is None or not rec.mac:
                continue
            ips = {ip for ip, mac in arp.items() if mac == rec.mac} | listed.get(rec.mac, set())
            ips |= {rec.address, rec.offer} - {None}   # back home, or still where it was found
            # another entry of the map for the same machine (a service, a second address)
            taken = {o.address for o in cfg.nodes if o.id != n.id and o.address != n.address
                     and (r := self.records.get(o.id)) and r.mac in (None, rec.mac)}
            ips = {ip for ip in ips - taken - {n.address} if presence._route_of(ip) == "local"}
            if ips:
                candidates[n.id] = (rec.mac, ips)
        asked = sorted({ip for _, ips in candidates.values() for ip in ips})
        if not asked:
            return {}
        answers = await asyncio.gather(*(self.ping(ip, PING_TIMEOUT) for ip in asked), return_exceptions=True)
        up = {ip for ip, a in zip(asked, answers) if isinstance(a, tuple) and a[0]}
        arp = await read_arp()
        out = {}
        for nid, (mac, ips) in candidates.items():
            # in our own network the ARP cache has the last word, elsewhere the client list
            good = [ip for ip in ips & up if arp.get(ip) == mac or (ip not in arp and ip in listed.get(mac, ()))]
            if len(good) == 1:
                out[nid] = good[0]
        return out

    # ------------------------------------------------------------ the device search
    def annotate(self, cfg: Config | None, devices: list[dict]) -> list[dict]:
        """Search results + `node` (the device on the map this is, by the MAC and the current
        address), `node_moved` (its MAC is known, its address in the config is another one)
        and `not_node` (who the config expects here, but is elsewhere)."""
        nodes = [(n, r) for n in (cfg.nodes if cfg else []) if (r := self.records.get(n.id))]
        by_mac: dict[str, set[str]] = {}
        for d in devices:
            if d.get("mac"):
                by_mac.setdefault(d["mac"], set()).add(d["ip"])
        out = []
        for d in devices:
            ip, mac = d["ip"], d.get("mac")
            here = lambda r: (r.current or r.address) == ip  # noqa: E731
            mine = [(n, r) for n, r in nodes if mac and r.mac == mac]
            hit = next(((n, r) for n, r in mine if here(r)), None) or next(iter(mine), None)
            extra: dict = {}
            if hit is None:
                at = [(n, r) for n, r in nodes if here(r)]
                gone = [n for n, r in at if mac and r.mac and r.mac != mac and by_mac.get(r.mac, set()) - {ip}]
                if gone:
                    extra["not_node"] = [n.id for n in gone]
                hit = next(((n, r) for n, r in at if n not in gone), None)
            if hit:
                n, r = hit
                extra["node"] = n.id
                if mac and r.mac == mac and not follows(n) and r.address != ip and r.address not in by_mac[mac] \
                        and by_mac[mac] == {ip}:
                    extra["node_moved"] = True
            out.append({**d, **extra})
        return out

    # ------------------------------------------------------------ the user's answer
    def accept(self, cfg: Config, node_id: str, address: str | None) -> tuple[Config, dict] | None:
        """The config with the offered address (and the MAC that proves it) + the log entry."""
        n, rec = cfg.node_map().get(node_id), self.records.get(node_id)
        if n is None or rec is None or not rec.offer or address != rec.offer:
            return None
        new = with_address(n, rec.offer)
        if not new.mac:
            new = new.model_copy(update={"mac": rec.mac})
        entry = netlog.entry("address_updated", n.id, cfg.site_of(n.id), name=n.name,
                             **{"from": n.address, "to": rec.offer})
        self.records[node_id] = Record(rec.offer, mac=new.mac, seen=rec.seen)
        self.save()
        return cfg.model_copy(update={"nodes": [new if x.id == node_id else x for x in cfg.nodes]}), entry

    def dismiss(self, node_id: str, address: str | None) -> bool:
        rec = self.records.get(node_id)
        if rec is None or not rec.offer or address != rec.offer:
            return False
        rec.dismissed, rec.offer, rec.alive = rec.offer, None, False
        self.save()
        return True

    def adopt(self, cfg: Config, node_id: str, mac: str | None) -> Config | None:
        """"It is this device": the MAC that answers is its new one (a new network card, a
        phone with a new random address). Returns the config, changed only when it holds a MAC."""
        n, rec = cfg.node_map().get(node_id), self.records.get(node_id)
        if n is None or rec is None or not rec.other or normalize_mac(mac or "") != rec.other:
            return None
        self.records[node_id] = Record(rec.address, mac=rec.other, seen=True, current=rec.current, at=rec.at)
        self.save()
        if not n.mac:
            return cfg
        new = n.model_copy(update={"mac": rec.other})
        return cfg.model_copy(update={"nodes": [new if x.id == node_id else x for x in cfg.nodes]})
