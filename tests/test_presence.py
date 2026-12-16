"""Corrections for a LuNetka that moves: this machine, Tailscale fallback, away from a site."""
import asyncio
import ipaddress

from backend import presence
from backend.pollers import result
from backend.schema import parse_config

IFCONFIG = """lo0: flags=8049<UP,LOOPBACK,RUNNING,MULTICAST> mtu 16384
\tinet 127.0.0.1 netmask 0xff000000
en0: flags=8863<UP,BROADCAST,SMART,RUNNING,SIMPLEX,MULTICAST> mtu 1500
\tinet6 fe80::1%en0 prefixlen 64 secured scopeid 0xb
\tinet 172.16.202.176 netmask 0xfffffc00 broadcast 172.16.203.255
utun4: flags=8051<UP,POINTOPOINT,RUNNING,MULTICAST> mtu 1280
\tinet 100.70.30.4 --> 100.70.30.4 netmask 0xffffffff
"""
PROC_ROUTE = """Iface\tDestination\tGateway \tFlags\tRefCnt\tUse\tMetric\tMask\t\tMTU\tWindow\tIRTT
eth0\t00000000\t0100A8C0\t0003\t0\t0\t0\t00000000\t0\t0\t0
eth0\t0000A8C0\t00000000\t0001\t0\t0\t0\t00FFFFFF\t0\t0\t0
"""
WORK = presence.networks_from_ifconfig(IFCONFIG)
HOME = [ipaddress.IPv4Interface("192.168.0.165/24")]


def cfg():
    return parse_config({"version": 2, "sites": [{"id": "home", "name": "Home"}],
                         "nodes": [
                             {"id": "router", "name": "Router", "site": "home", "address": "192.168.0.1",
                              "monitor": {"type": "ping"}},
                             {"id": "nas", "name": "NAS", "parent": "router", "address": "192.168.0.10",
                              "tailscale": "100.70.30.14", "monitor": {"type": "ping"}},
                             {"id": "mac", "name": "Mac", "parent": "router", "address": "192.168.0.165",
                              "monitor": {"type": "ping"}},
                             {"id": "tv", "name": "TV", "parent": "router", "address": "192.168.0.20",
                              "monitor": {"type": "ping"}},
                             {"id": "ts", "name": "Tailscale", "type": "tailscale", "site": "home"},
                             {"id": "phone", "name": "Phone", "parent": "ts", "address": "100.70.30.5",
                              "monitor": {"type": "tailscale"}},
                         ]})


def down_everywhere(ts_nas="online", ts_mac="tailscale_self"):
    st = {n: result("down", "unreachable") for n in ("router", "nas", "mac", "tv")}
    st["ts"] = result("static", "static")
    st["phone"] = result("down", "offline")
    st["nas"]["tailscale"] = {**result(ts_nas, "tailscale_relay" if ts_nas == "online" else "offline"),
                              "ip": "100.70.30.14"}
    st["mac"]["tailscale"] = {**result("online", ts_mac), "ip": "100.70.30.4"}
    return st


def run(c, st, nets, answers=None):
    asked = []

    async def ping(ip, timeout):
        asked.append(ip)
        return (answers or {}).get(ip, (False, None))

    asyncio.run(presence.apply(c, st, nets, ping=ping))
    return asked


def test_networks_from_ifconfig_and_proc():
    assert [str(i) for i in WORK] == ["127.0.0.1/8", "172.16.202.176/22", "100.70.30.4/32"]
    assert [str(i.network) for i in presence.networks_from_proc(PROC_ROUTE)] == ["192.168.0.0/24"]


def test_away_from_home_corrects_everything():
    st = down_everywhere()
    asked = run(cfg(), st, WORK, {"100.70.30.14": (True, 41.5)})
    assert st["mac"]["state"] == "online" and st["mac"]["reason"] == "this_host"
    assert st["nas"] == {**st["nas"], "state": "online", "reason": "via_tailscale", "latency_ms": 41.5,
                         "params": {"ip": "100.70.30.14"}}
    for n in ("router", "tv"):
        assert st[n]["state"] == "unknown" and st[n]["reason"] == "away_from_site"
        assert st[n]["params"] == {"site": "Home"}
    assert st["phone"]["state"] == "down"  # tailnet devices are judged by Tailscale only
    assert asked == ["100.70.30.14"]


def test_tailscale_fallback_needs_an_answer():
    st = down_everywhere()
    run(cfg(), st, WORK)  # the ping over Tailscale fails too
    assert st["nas"]["state"] == "unknown" and st["nas"]["reason"] == "away_from_site"


def test_offline_in_tailnet_is_not_pinged():
    st = down_everywhere(ts_nas="down")
    assert run(cfg(), st, WORK) == []


def test_at_home_a_failure_is_a_failure():
    st = down_everywhere()
    st["router"] = result("online", "reachable", 2.0)
    run(cfg(), st, HOME)
    assert st["tv"]["state"] == "down" and st["tv"]["reason"] == "unreachable"
    # even when nothing answers, being in the subnet means the failures are real
    st = down_everywhere()
    run(cfg(), st, HOME)
    assert st["router"]["state"] == "down"


def test_a_site_reached_over_a_route_is_not_away():
    st = down_everywhere()
    st["router"] = result("online", "reachable", 30.0)  # e.g. a subnet router
    run(cfg(), st, WORK)
    assert st["tv"]["state"] == "down"


def test_unreadable_networks_change_nothing_but_the_fallbacks():
    st = down_everywhere()
    run(cfg(), st, None)
    assert st["tv"]["state"] == "down" and st["mac"]["reason"] == "this_host"


def test_host_found_by_address_without_tailscale():
    st = down_everywhere(ts_mac="tailscale_direct")
    assert presence.host_node(cfg(), st, HOME) == "mac"
    assert presence.host_node(cfg(), st, WORK) is None


def test_linux_networks_include_loopback(monkeypatch, tmp_path):
    """/proc/net/route has no loopback route (it is in the "local" table), but
    127.0.0.1 is always this machine: a device there is never "away"."""
    import asyncio
    import builtins

    route = tmp_path / "route"
    route.write_text("Iface\tDestination\tGateway\tFlags\tRefCnt\tUse\tMetric\tMask\n"
                     "eth0\t0000A8C0\t00000000\t0001\t0\t0\t0\t00FFFFFF\n")
    real_open = builtins.open
    monkeypatch.setattr(presence.sys, "platform", "linux")
    monkeypatch.setattr(builtins, "open", lambda p, *a, **k: real_open(route if p == "/proc/net/route" else p, *a, **k))
    nets = asyncio.run(presence.local_networks())
    assert ipaddress.ip_address("127.0.0.1") in nets[-1].network
    assert ipaddress.ip_address("192.168.0.7") in nets[0].network
