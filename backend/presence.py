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
3. Away from a site: when this machine is in none of a site's subnets and no
   device of the site answered on its home address, failed checks there say
   nothing about the devices. They become "unknown" (`away_from_site`), which
   neither raises alerts nor counts as downtime in the history.

Pure decisions live in small functions (`networks_from_*`, `away_sites`) so
they are easy to test; `apply` only wires them together.
"""
from __future__ import annotations

import asyncio
import ipaddress
import sys
from collections.abc import Awaitable, Callable

from . import pollers, tailnet
from .schema import Config

Net = ipaddress.IPv4Network
FALLBACK_TIMEOUT = 2.0  # s for the ping to a Tailscale IP
# the fallback answers "is the device there?", so it applies only when the check
# got no answer; an HTTP 503 or an entity in a down state is a real finding
FALLBACK_REASONS = ("unreachable", "unifi_no_reply")
LOOPBACK = ipaddress.IPv4Interface("127.0.0.1/8")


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


def away_sites(cfg: Config, status: dict[str, dict], nets: list[ipaddress.IPv4Interface] | None,
               skip: set[str] = frozenset()) -> set[str]:
    """Sites this machine is not in: it has no address in any of the site's
    subnets, and no device of the site answered on its own (non-Tailscale)
    address in this cycle. A site with no private IPv4 address in its config
    cannot be judged and is never away; nor is anything when `nets` is None."""
    if nets is None:
        return set()
    group = tailnet.tailnet_group(cfg)
    addrs: dict[str, list[ipaddress.IPv4Address]] = {}
    reached: set[str] = set()
    for n in cfg.nodes:
        if n.id in group or n.id in skip:
            continue
        site = cfg.site_of(n.id)
        ip = _ip(n.address)
        if site is None or n.address is None or tailnet.looks_tailscale(n.address):
            continue
        if ip is not None and ip.is_private:
            addrs.setdefault(site, []).append(ip)
        if n.monitor is not None and (status.get(n.id) or {}).get("state") == "online":
            reached.add(site)
    return {site for site, ips in addrs.items()
            if site not in reached and not any(ip in i.network for ip in ips for i in nets)}


# ------------------------------------------------------------ wiring
Ping = Callable[[str, float], Awaitable[tuple[bool, float | None]]]


async def apply(cfg: Config, status: dict[str, dict], nets: list[ipaddress.IPv4Interface] | None,
                ping: Ping = pollers._icmp_ping) -> None:
    """Correct `status` in place (see the module docstring)."""
    me = host_node(cfg, status, nets)
    if me and me in status and status[me].get("state") in ("down", "unknown"):
        cfg_node = cfg.node_map()[me]
        if cfg_node.monitor is not None:
            status[me].update(state="online", reason="this_host", params={}, latency_ms=None)

    # sites are judged on what answered on home addresses, before any fallback
    away = away_sites(cfg, status, nets, skip={me} if me else set())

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
        for n in cfg.nodes:
            st = status.get(n.id)
            site = cfg.site_of(n.id)
            if st and st.get("state") == "down" and site in away and n.id not in group:
                st.update(state="unknown", reason="away_from_site", params={"site": names.get(site, site)},
                          latency_ms=None)
