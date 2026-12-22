"""Where LuNetka is: corrections to the raw poll results for a machine that moves.

LuNetka may run on a laptop that leaves home. Every check then goes from where
the laptop is, and a device's home address (192.168.0.x) fails although the
device is fine. Three corrections, applied after polling and the Tailscale
overlay (`apply`):

1. This machine: the node that is the machine LuNetka runs on is online by
   definition, even when its configured home address is not its address now.
2. Tailscale fallback: a device whose own check failed but that is online in
   the tailnet is pinged on its Tailscale IP; if it answers it is online
   (`via_tailscale`), with that latency.
3. Away from a site: when this machine is in none of a site's subnets, no
   device of the site answered on a local address, and this machine has moved
   since the site was last reached (or never reached it), failed checks there
   say nothing about the devices. They become "unknown" (`away_from_site`),
   which neither raises alerts nor counts as downtime in the history.

Two things keep (3) from hiding a real outage:

- **Memory** (`Reached`, `<DATA_DIR>/reached.json`): the networks this machine
  was in when the site last answered. A server that watches a remote site over a
  VPN is never in its subnet; as long as its own networks are still there, a
  silent site is an outage. A laptop that left has lost its home network.
- **The way a check goes** (`route`): a public or Tailscale address, the
  Tailscale state, Home Assistant and TrueNAS work from anywhere. Such a check
  proves nothing about the site's local network when it succeeds, and its
  failure is a real finding wherever this machine is.

Pure decisions live in small functions (`networks_from_*`, `away_sites`) so
they are easy to test; `apply` only wires them together.
"""
from __future__ import annotations

import asyncio
import ipaddress
import json
import logging
import sys
from collections.abc import Awaitable, Callable
from pathlib import Path
from urllib.parse import urlsplit

from . import pollers, tailnet
from .schema import Config, Node
from .store import _atomic_write

log = logging.getLogger("lunetka.presence")

Net = ipaddress.IPv4Network
FALLBACK_TIMEOUT = 2.0  # s for the ping to a Tailscale IP
# the fallback answers "is the device there?", so it applies only when the check
# got no answer; an HTTP 503 or an entity in a down state is a real finding
FALLBACK_REASONS = ("unreachable", "unifi_no_reply")
LOOPBACK = ipaddress.IPv4Interface("127.0.0.1/8")
LOCAL_SUFFIXES = (".local", ".lan", ".home.arpa", ".internal")  # names that only resolve inside a network
VPN = "tailscale"  # in `Reached`: Tailscale was running on this machine


# ------------------------------------------------------------ local networks
def networks_from_ifconfig(text: str) -> list[ipaddress.IPv4Interface]:
    """macOS/BSD `ifconfig` → this machine's IPv4 addresses with their netmask."""
    out = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 4 or parts[0] != "inet" or "netmask" not in parts:
            continue
        mask = parts[parts.index("netmask") + 1]
        try:
            bits = bin(int(mask, 16)).count("1") if mask.startswith("0x") else Net(f"0.0.0.0/{mask}").prefixlen
            out.append(ipaddress.IPv4Interface(f"{parts[1]}/{bits}"))
        except ValueError:
            continue
    return out


def networks_from_proc(route: str) -> list[ipaddress.IPv4Interface]:
    """Linux `/proc/net/route` → directly connected networks (gateway 0, not the
    default route). The table holds no own address, so the network address
    stands in for it; only membership is ever asked."""
    out = []
    for line in route.splitlines()[1:]:
        f = line.split()
        if len(f) < 8:
            continue
        try:
            dest, gw, mask = (int(x, 16) for x in (f[1], f[2], f[7]))
        except ValueError:
            continue
        if dest == 0 or gw != 0:
            continue
        le = lambda v: ipaddress.IPv4Address(int.from_bytes(v.to_bytes(4, "little"), "big"))  # noqa: E731
        try:
            out.append(ipaddress.IPv4Interface(f"{le(dest)}/{bin(mask).count('1')}"))
        except ValueError:
            continue
    return out


async def local_networks() -> list[ipaddress.IPv4Interface] | None:
    """This machine's IPv4 networks now, or None when they cannot be read (then
    no site is ever treated as away)."""
    if sys.platform.startswith("linux"):
        try:
            with open("/proc/net/route") as f:
                # loopback lives in the kernel's "local" table, not in this file
                return [*networks_from_proc(f.read()), LOOPBACK]
        except OSError:
            return None
    try:
        proc = await asyncio.create_subprocess_exec(
            "ifconfig", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        out, _ = await asyncio.wait_for(proc.communicate(), 5)
    except (OSError, asyncio.TimeoutError):
        return None
    return networks_from_ifconfig(out.decode(errors="ignore"))


# ------------------------------------------------------------ decisions
def _ip(address: str | None) -> ipaddress.IPv4Address | None:
    try:
        ip = ipaddress.ip_address((address or "").strip())
    except ValueError:
        return None
    return ip if ip.version == 4 else None


def host_node(cfg: Config, status: dict[str, dict], nets: list[ipaddress.IPv4Interface] | None) -> str | None:
    """The node that is this machine: Tailscale calls it "this device", or its
    address is one of this machine's addresses now."""
    for n in cfg.nodes:
        if n.type != "tailscale" and ((status.get(n.id) or {}).get("tailscale") or {}).get("reason") == "tailscale_self":
            return n.id
    own = {i.ip for i in nets or [] if not i.ip.is_loopback}
    for n in cfg.nodes:
        ip = _ip(n.address)
        if ip is not None and ip in own and n.type != "tailscale":
            return n.id
    return None


def _check_host(node: Node) -> str | None:
    """The host a ping / unifi / http check talks to; None for the other checks,
    which ask a service (Tailscale, Home Assistant, TrueNAS)."""
    m = node.monitor
    if m is None or m.type not in ("ping", "unifi", "http"):
        return None
    if m.type != "http":
        return m.target or node.address
    try:
        return urlsplit(m.url).hostname
    except ValueError:
        return None


def route(node: Node) -> str:
    """Which way the node's check goes:
      local    a private address, or a name that only a local network knows
      tailnet  a Tailscale address
      service  no address of the device is contacted (Tailscale state, HA, TrueNAS)
      public   a public IP address
      name     any other name; it may lead anywhere, so it proves nothing"""
    host = _check_host(node)
    if host is None:
        return "service"
    if tailnet.looks_tailscale(host):
        return "tailnet"
    host = host.strip().rstrip(".").lower()
    try:
        ip = ipaddress.ip_address(host.split("%")[0])
    except ValueError:
        return "local" if host.endswith(LOCAL_SUFFIXES) else "name"
    return "local" if ip.is_private or ip.is_link_local else "public"


def _networks(nets: list[ipaddress.IPv4Interface] | None) -> set[str]:
    """The networks that say where this machine is (no loopback, no self-assigned address)."""
    return {str(i.network) for i in nets or [] if not i.ip.is_loopback and not i.ip.is_link_local}


def _connected(nets: list[ipaddress.IPv4Interface]) -> bool:
    """Is this machine in any network besides its own Tailscale interface?"""
    return any(ipaddress.IPv4Network(n).network_address not in tailnet.TS_V4 for n in _networks(nets))


class Reached:
    """reached.json: {"version": 1, "sites": {site_id: [network, …]}}, the networks
    this machine was in when a local address of the site last answered (plus
    "tailscale" when Tailscale was running here). Kept on disk so that a restart
    during an outage does not forget it."""

    def __init__(self, data_dir: Path | None = None):
        self.path = Path(data_dir) / "reached.json" if data_dir else None
        self.sites: dict[str, list[str]] = {}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8")) if self.path else {}
        except (OSError, ValueError):
            data = {}
        sites = data.get("sites") if isinstance(data, dict) else None
        for site, nets in (sites.items() if isinstance(sites, dict) else ()):
            if isinstance(nets, list) and all(isinstance(n, str) for n in nets):
                self.sites[site] = nets

    def update(self, cfg: Config, reached: set[str], nets: list[ipaddress.IPv4Interface],
               vpn: bool | None) -> None:
        """Remember where this machine is for the sites reached in this cycle.
        The file is written only when something changed."""
        here = sorted(_networks(nets) | ({VPN} if vpn else set()))
        known = {s.id for s in cfg.sites}
        new = {site: v for site, v in self.sites.items() if site in known}
        if here:
            new.update({site: here for site in reached})
        if new == self.sites:
            return
        self.sites = new
        if self.path:
            try:
                _atomic_write(self.path, json.dumps({"version": 1, "sites": new}, indent=1))
            except OSError:
                log.exception("could not write %s", self.path)

    def moved(self, site: str, nets: list[ipaddress.IPv4Interface], vpn: bool | None) -> bool:
        """Has this machine left a network it was in when the site last answered?
        A new network next to the old ones (another Docker app, a cable besides
        Wi-Fi) is not a move. True for a site never reached: nothing is known.
        `vpn` None = Tailscale was not asked, so its absence means nothing."""
        before = set(self.sites.get(site) or ())
        if vpn is None:
            before.discard(VPN)
        if not before:
            return True
        return bool(before - _networks(nets) - ({VPN} if vpn else set()))


def reached_sites(cfg: Config, status: dict[str, dict], skip: set[str] = frozenset()) -> set[str]:
    """Sites where a check of a local address succeeded in this cycle."""
    group = tailnet.tailnet_group(cfg)
    return {site for n in cfg.nodes
            if n.id not in group and n.id not in skip and route(n) == "local"
            and (status.get(n.id) or {}).get("state") == "online"
            and (site := cfg.site_of(n.id)) is not None}


def away_sites(cfg: Config, status: dict[str, dict], nets: list[ipaddress.IPv4Interface] | None,
               skip: set[str] = frozenset(), memory: Reached | None = None,
               vpn: bool | None = None) -> set[str]:
    """Sites this machine is not in: it has no address in any of the site's
    subnets, no local address of the site answered in this cycle, and it has
    moved since the site last answered (`Reached.moved`). A site with no private
    IPv4 address in its config cannot be judged and is never away; nor is
    anything when `nets` is None."""
    if nets is None:
        return set()
    group = tailnet.tailnet_group(cfg)
    addrs: dict[str, list[ipaddress.IPv4Address]] = {}
    for n in cfg.nodes:
        site = cfg.site_of(n.id)
        if n.id in group or n.id in skip or site is None:
            continue
        for ip in {_ip(n.address), _ip(_check_host(n))} - {None}:
            if ip.is_private:
                addrs.setdefault(site, []).append(ip)
    memory = memory or Reached()
    reached = reached_sites(cfg, status, skip)
    return {site for site, ips in addrs.items()
            if site not in reached and not any(ip in i.network for ip in ips for i in nets)
            and memory.moved(site, nets, vpn)}


# ------------------------------------------------------------ wiring
Ping = Callable[[str, float], Awaitable[tuple[bool, float | None]]]


async def apply(cfg: Config, status: dict[str, dict], nets: list[ipaddress.IPv4Interface] | None,
                ping: Ping = pollers._icmp_ping, memory: Reached | None = None,
                vpn: bool | None = None) -> None:
    """Correct `status` in place (see the module docstring). `vpn`: is Tailscale
    running on this machine (None = not asked)."""
    me = host_node(cfg, status, nets)
    if me and me in status and status[me].get("state") in ("down", "unknown"):
        cfg_node = cfg.node_map()[me]
        if cfg_node.monitor is not None:
            status[me].update(state="online", reason="this_host", params={}, latency_ms=None)

    # sites are judged on what answered on local addresses, before any fallback
    skip = {me} if me else set()
    memory = memory or Reached()
    if nets is not None:
        memory.update(cfg, reached_sites(cfg, status, skip), nets, vpn)
    away = away_sites(cfg, status, nets, skip, memory, vpn)

    group = tailnet.tailnet_group(cfg)
    todo = [(nid, st["tailscale"]["ip"]) for nid, st in status.items()
            if st.get("state") == "down" and st.get("reason") in FALLBACK_REASONS and nid not in group
            and (st.get("tailscale") or {}).get("state") == "online" and st["tailscale"].get("ip")]
    if todo:
        answers = await asyncio.gather(*(ping(ip, FALLBACK_TIMEOUT) for _, ip in todo), return_exceptions=True)
        for (nid, ip), ans in zip(todo, answers):
            if isinstance(ans, tuple) and ans[0]:
                status[nid].update(state="online", reason="via_tailscale", params={"ip": ip}, latency_ms=ans[1])

    if away:
        names = {s.id: s.name for s in cfg.sites}
        # checks that work from anywhere keep their result, unless the fault is here:
        # no network at all, or Tailscale not running on this machine
        conclusive = {"service"}
        if _connected(nets):
            conclusive |= {"public"} | (set() if vpn is False else {"tailnet"})
        for n in cfg.nodes:
            st = status.get(n.id)
            site = cfg.site_of(n.id)
            if st and st.get("state") == "down" and site in away and n.id not in group \
                    and route(n) not in conclusive:
                st.update(state="unknown", reason="away_from_site", params={"site": names.get(site, site)},
                          latency_ms=None)
