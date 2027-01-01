"""Where is a found device plugged in? Ranks the evidence from the client lists
(backend/clients.py), the map and the scan into a suggested parent with a
confidence and a reason code. Pure functions: no network, tested with fixtures.

Confidence, strongest first:
  strong  a switch has the MAC on a port of its own (switch_port), an LLDP neighbour
          (lldp_neighbor), or a UniFi controller names the AP or switch (unifi_wifi,
          unifi_switch_port, unifi_wired)
  medium  the MAC is on a switch port together with others: behind a known AP or
          switch there (behind_device), or behind something unmanaged (switch_port_shared);
          a router has it in its ARP table (router_client)
  weak    on the same /24 as a router on the map (same_subnet), or behind the
          scanned network's gateway (gateway)
  guess   a random Wi-Fi MAC or a phone / laptop, and one access point on that
          network (wifi_guess)
The suggestion is only a draft: the user confirms or changes every device before
anything is added, and the additions are saved only from Settings.

A parent is {"node": id} (on the map) or {"ip": ip} (found in the same search).
"""
from __future__ import annotations

import ipaddress
from typing import Any

from . import names, oui

RANK = {"strong": 3, "medium": 2, "weak": 1, "guess": 0}
# within one confidence, the more specific reason first (a switch port says more
# than a router's ARP table, which only says "somewhere on my network")
REASONS = ("switch_port", "unifi_switch_port", "lldp_neighbor", "unifi_wifi", "unifi_wired", "behind_device",
           "switch_port_shared", "router_client", "same_subnet", "gateway", "wifi_guess")
HUB_TYPES = {"router", "modem5g", "switch", "ap", "hub"}
ROUTER_TYPES = {"router", "modem5g"}
MAX_ALTERNATIVES = 3


def _net24(ip: str | None) -> ipaddress.IPv4Network | None:
    try:
        return ipaddress.IPv4Network(f"{ip}/24", strict=False)
    except (ValueError, TypeError):
        return None


def _ip(value: Any) -> str | None:
    try:
        return str(ipaddress.IPv4Address(str(value).strip()))
    except (ValueError, TypeError):
        return None


def _short(name: Any) -> str:
    return str(name or "").split(".")[0].strip().lower()


class Index:
    """Lookups over the map's nodes and the found devices."""

    def __init__(self, results: list[dict], nodes: list[dict]):
        self.results = results
        self.nodes = {n["id"]: n for n in nodes}
        self.node_by_mac = {n["mac"]: n for n in nodes if n.get("mac")}
        self.node_by_ip = {n["address"]: n for n in nodes if _ip(n.get("address"))}
        self.node_by_name = {str(n.get("name", "")).strip().lower(): n for n in nodes if n.get("name")}
        self.res_by_ip = {r["ip"]: r for r in results}
        self.res_by_mac = {r["mac"]: r for r in results if r.get("mac")}
        self.res_by_name = {}
        for r in results:
            for x in (r.get("hostname"), r.get("name")):
                if _short(x):
                    self.res_by_name.setdefault(_short(x), r)

    def ref(self, via: dict | None) -> dict | None:
        """A sighting's `via` → a parent ref ({node} or {ip}), or None when it is
        neither on the map nor found."""
        if not via:
            return None
        if via.get("node") in self.nodes:
            return {"node": via["node"]}
        mac, ip = via.get("mac"), _ip(via.get("ip"))
        if mac and mac in self.node_by_mac:
            return {"node": self.node_by_mac[mac]["id"]}
        if ip and ip in self.node_by_ip:
            return {"node": self.node_by_ip[ip]["id"]}
        if mac and mac in self.res_by_mac:
            return {"ip": self.res_by_mac[mac]["ip"]}
        if ip and ip in self.res_by_ip:
            return {"ip": ip}
        name = str(via.get("name") or "").strip().lower()
        if name and name in self.node_by_name:
            return {"node": self.node_by_name[name]["id"]}
        if _short(name) and _short(name) in self.res_by_name:
            return {"ip": self.res_by_name[_short(name)]["ip"]}
        return None

    def name(self, ref: dict | None) -> str:
        if not ref:
            return ""
        if "node" in ref:
            return str(self.nodes[ref["node"]].get("name") or ref["node"])
        r = self.res_by_ip.get(ref["ip"])
        return str((r or {}).get("name") or ref["ip"])

    def type_of(self, ref: dict | None) -> str | None:
        if not ref:
            return None
        if "node" in ref:
            return self.nodes[ref["node"]].get("type")
        return (self.res_by_ip.get(ref["ip"]) or {}).get("type")

    def mac_of(self, ref: dict | None) -> str | None:
        if not ref:
            return None
        if "node" in ref:
            return self.nodes[ref["node"]].get("mac")
        return (self.res_by_ip.get(ref["ip"]) or {}).get("mac")

    def ip_of(self, ref: dict | None) -> str | None:
        if not ref:
            return None
        if "node" in ref:
            return _ip(self.nodes[ref["node"]].get("address"))
        return ref["ip"]

    def is_self(self, ref: dict | None, r: dict) -> bool:
        if not ref:
            return False
        if "ip" in ref:
            return ref["ip"] == r["ip"]
        n = self.nodes[ref["node"]]
        return (_ip(n.get("address")) == r["ip"]) or bool(r.get("mac") and n.get("mac") == r["mac"])

    def infra_macs(self) -> dict[str, dict]:
        """MAC → ref of every AP / switch / router known (map or found)."""
        out: dict[str, dict] = {}
        for n in self.nodes.values():
            if n.get("mac") and (n.get("type") in HUB_TYPES or n.get("hub")):
                out[n["mac"]] = {"node": n["id"]}
        for r in self.results:
            if r.get("mac") and r.get("type") in HUB_TYPES and r["mac"] not in out:
                out[r["mac"]] = {"ip": r["ip"]}
        return out


def _candidate(parent: dict, confidence: str, reason: str, link: str | None = None, at_port: str | None = None,
               port_no: int | None = None, /, **params) -> dict:
    """`params` go to the translation of `reason`; `at_port` / `port_no` to the link."""
    return {"parent": parent, "confidence": confidence, "reason": reason, "params": params,
            "link": link, "port": at_port, "port_no": port_no}


def _mesh_node(n: dict) -> bool:
    """A node of a mesh (`link.mesh`): often a router by type, but not the network's gateway."""
    return bool((n.get("link") or {}).get("mesh"))


def _uplink_markers(ix: Index, switch: dict) -> set[str]:
    """MACs that mark a switch's uplink port: its own parent's and every router's
    (a mesh node is no way out: it can sit on any port of the switch)."""
    out = set()
    if "node" in switch:
        parent = ix.nodes[switch["node"]].get("parent")
        if parent in ix.nodes and ix.nodes[parent].get("mac"):
            out.add(ix.nodes[parent]["mac"])
    for n in ix.nodes.values():
        if n.get("type") in ROUTER_TYPES and n.get("mac") and not _mesh_node(n):
            out.add(n["mac"])
    mesh = {n["mac"] for n in ix.nodes.values() if n.get("mac") and _mesh_node(n)}
    for r in ix.results:
        if r.get("type") in ROUTER_TYPES and r.get("mac") and r["mac"] not in mesh:
            out.add(r["mac"])
    return out


def _fdb_candidate(ix: Index, s: dict, r: dict, infra: dict[str, dict], lldp: dict) -> dict | None:
    switch = ix.ref(s["via"])
    if not switch or ix.is_self(switch, r):
        return None
    sw_name = ix.name(switch)
    macs = [m for m in s.get("port_macs") or [s["mac"]] if m != ix.mac_of(switch)]
    others = [m for m in macs if m != r.get("mac")]
    key = (str(switch), s.get("port_no"))
    neighbour = lldp.get(key, False)  # False: no LLDP neighbour; None: one that is not known
    sw_parent = ix.nodes.get(switch.get("node", ""), {}).get("parent")
    if _uplink_markers(ix, switch) & set(others) or (
            neighbour and sw_parent in ix.nodes and str(neighbour) == str(ix.ref({"node": sw_parent}))):
        return None  # the switch's uplink: the device is somewhere upstream
    if not others or (neighbour and ix.is_self(neighbour, r)):
        return _candidate(switch, "strong", "switch_port", "cable", s.get("port"), s.get("port_no"),
                          switch=sw_name, port=s.get("port"))
    mine_infra = r.get("type") in HUB_TYPES
    other_infra = [infra[m] for m in others if m in infra and not ix.is_self(infra[m], r)]
    if neighbour and not ix.is_self(neighbour, r) and all(str(neighbour) != str(x) for x in other_infra):
        other_infra.append(neighbour)
    elif neighbour is None:
        mine_infra = False  # an unknown neighbour sits in the socket
    if mine_infra and not other_infra:
        # an AP or switch with its own clients behind it: it is the one in the socket
        return _candidate(switch, "strong", "switch_port", "cable", s.get("port"), s.get("port_no"),
                          switch=sw_name, port=s.get("port"))
    if len(other_infra) == 1 and not mine_infra:
        dev = other_infra[0]
        return _candidate(dev, "medium", "behind_device", None, None, None,
                          device=ix.name(dev), switch=sw_name, port=s.get("port"))
    return _candidate(switch, "medium", "switch_port_shared", "cable", s.get("port"), None,
                      switch=sw_name, port=s.get("port"), count=len(macs))


def sightings_for(r: dict, sightings: list[dict]) -> list[dict]:
    """What the client lists say about one found device: by MAC, else by IP; an
    LLDP neighbour also by its system name."""
    names = {x for x in (_short(r.get("hostname")), _short(r.get("name"))) if x}
    out = []
    for s in sightings:
        if r.get("mac") and s.get("mac"):
            hit = s["mac"] == r["mac"]
        else:
            hit = _ip(s.get("ip")) == r["ip"]
        if not hit and s.get("kind") == "lldp" and _short(s.get("name")) in names:
            hit = True
        if hit:
            out.append(s)
    return out


def candidates(ix: Index, r: dict, sightings: list[dict], aps_by_net: dict) -> list[dict]:
    out: list[dict] = []
    infra = ix.infra_macs()
    mine = sightings_for(r, sightings)
    lldp = {(str(ix.ref(s["via"])), s.get("port_no")): ix.ref({"mac": s.get("mac"), "name": s.get("name")})
            for s in sightings if s.get("kind") == "lldp"}
    for s in mine:
        kind = s.get("kind")
        if kind == "fdb":
            c = _fdb_candidate(ix, s, r, infra, lldp)
            if c:
                out.append(c)
        elif kind == "lldp":
            switch = ix.ref(s["via"])
            if not switch or ix.is_self(switch, r):
                continue
            parent_of_switch = ix.nodes.get(switch.get("node", ""), {}).get("parent")
            if parent_of_switch in ix.nodes and ix.is_self({"node": parent_of_switch}, r):
                continue  # the neighbour is the switch's own parent
            out.append(_candidate(switch, "strong", "lldp_neighbor", "cable", s.get("port"), s.get("port_no"),
                                  switch=ix.name(switch), port=s.get("port")))
        elif kind == "uplink":
            via = ix.ref(s.get("via"))
            if not via or ix.is_self(via, r):
                continue
            if s.get("link") == "wifi":
                out.append(_candidate(via, "strong", "unifi_wifi", "wifi", ap=ix.name(via), ssid=s.get("ssid") or ""))
            elif s.get("port"):
                out.append(_candidate(via, "strong", "unifi_switch_port", "cable", s.get("port"), s.get("port_no"),
                                      switch=ix.name(via), port=s.get("port")))
            else:
                out.append(_candidate(via, "strong", "unifi_wired", "cable", device=ix.name(via)))
        elif kind == "arp":
            router = ix.ref(s.get("via"))
            if router and not ix.is_self(router, r):
                out.append(_candidate(router, "medium", "router_client", router=ix.name(router)))
    # weak: the network's router (on the map, else the scanned gateway)
    net = _net24(r["ip"])
    for n in ix.nodes.values():
        if n.get("type") in ROUTER_TYPES and not _mesh_node(n) and _net24(n.get("address")) == net and not ix.is_self({"node": n["id"]}, r):
            out.append(_candidate({"node": n["id"]}, "weak", "same_subnet", router=ix.name({"node": n["id"]})))
    # guess: a Wi-Fi device and the only access point on its network
    wifi_link = any(s.get("link") == "wifi" for s in mine)
    wifi_type = r.get("type") in ("phone", "laptop")
    if (r.get("private_mac") or wifi_type or wifi_link) and r.get("type") not in HUB_TYPES:
        aps = [a for a in aps_by_net.get(net, []) if not ix.is_self(a, r)]
        if len(aps) == 1:
            why = "private_mac" if r.get("private_mac") else "client_list" if wifi_link else "type"
            out.append(_candidate(aps[0], "guess", "wifi_guess", "wifi", ap=ix.name(aps[0]), why=why))
    return out


def _aps_by_net(ix: Index) -> dict:
    """The access points of each network, for the Wi-Fi guess. A network with a mesh has none:
    its clients roam between the main router and the nodes, so there is nothing to guess."""
    out: dict = {}
    for n in ix.nodes.values():
        if n.get("type") == "ap" and _net24(n.get("address")):
            out.setdefault(_net24(n["address"]), []).append({"node": n["id"]})
    known = {ix.ip_of(a) for aps in out.values() for a in aps}
    for r in ix.results:
        if r.get("type") == "ap" and r["ip"] not in known:
            out.setdefault(_net24(r["ip"]), []).append({"ip": r["ip"]})
    for n in ix.nodes.values():
        if _mesh_node(n):
            out.pop(_net24(n.get("address")), None)
    return out


def _socket(ix: Index, c: dict) -> int | None:
    """The parent's socket for a device found on a switch port: only for a device
    found directly on the port, a parent on the map with a port count, and a socket
    no other device is pinned to."""
    if c["reason"] not in ("switch_port", "lldp_neighbor", "unifi_switch_port") or "node" not in c["parent"]:
        return None
    no = c.get("port_no")
    p = ix.nodes[c["parent"]["node"]]
    ports = p.get("ports") or {}
    lan = (ports.get("lan") or 0) + (ports.get("sfp") or 0)
    if not isinstance(no, int) or not 1 <= no <= lan:
        return None
    taken = {(n.get("link") or {}).get("socket") for n in ix.nodes.values() if n.get("parent") == p["id"]}
    taken.add((p.get("link") or {}).get("uplink_socket"))
    return None if no in taken else no


def _enrich(r: dict, mine: list[dict]) -> None:
    """Fill what the scan could not see from the client lists: the MAC (routed
    networks have no ARP entry), a name (DHCP / controller), the sources."""
    r["seen_by"] = sorted({s["source"] for s in mine})
    if not r.get("mac"):
        mac = next((s["mac"] for s in mine if s.get("mac")), None)
        if mac:
            r["mac"] = mac
            r["vendor"] = r.get("vendor") or oui.vendor(mac)
            r["private_mac"] = oui.is_private(mac)
    names.apply(r, [("client_list", s["name"]) for s in mine if s.get("name") and s.get("kind") != "lldp"])


def _type_from_lists(mine: list[dict]) -> str | None:
    return next((s["dtype"] for s in mine if s.get("dtype")), None)


def client_only(sightings: list[dict], results: list[dict], net: ipaddress.IPv4Network | None) -> list[dict]:
    """Devices a client list knows that the scan did not find (asleep, blocking
    ping, or no scan at all when `net` is None): new result rows."""
    have_ip = {r["ip"] for r in results}
    have_mac = {r["mac"] for r in results if r.get("mac")}
    out: dict[str, dict] = {}
    for s in sightings:
        ip = _ip(s.get("ip"))
        if not ip or s.get("kind") == "lldp" or ip in have_ip or (s.get("mac") and s["mac"] in have_mac):
            continue
        if net is not None and ipaddress.IPv4Address(ip) not in net:
            continue
        addr = ipaddress.IPv4Address(ip)
        if not addr.is_private or addr.is_loopback:
            continue
        r = out.setdefault(ip, {"ip": ip, "mac": None, "vendor": None, "private_mac": False, "hostname": None,
                                "name": ip, "name_from": "ip", "names": [], "type": "other", "manufacturer": None, "model": None,
                                "ports": [], "latency_ms": None, "answers_ping": False, "unifi": None,
                                "seen_only": True})
        if s.get("mac") and not r["mac"]:
            r["mac"] = s["mac"]
            r["vendor"] = r["manufacturer"] = oui.vendor(s["mac"])
            r["private_mac"] = oui.is_private(s["mac"])
        if s.get("model") and not r["model"]:
            r["model"] = s["model"]
    for r in out.values():
        if r["private_mac"]:
            r["type"] = "phone"
        elif (v := oui.virtual_type(r["mac"]) or oui.vendor_type(r["vendor"])):
            r["type"] = v
    return sorted(out.values(), key=lambda x: ipaddress.IPv4Address(x["ip"]))


def suggest(results: list[dict], nodes: list[dict], sightings: list[dict], gateway: str | None = None,
            net: ipaddress.IPv4Network | None = None, add_unseen: bool = True) -> list[dict]:
    """Add `suggestion` (the best candidate, or None), `alternatives` and `seen_by` to
    each result; with `add_unseen`, append the devices only the client lists know.
    Returns the full list."""
    if add_unseen:
        results = results + client_only(sightings, results, net)
    for r in results:  # identities first: a MAC learned here can match a switch port below
        by_ip = [s for s in sightings if _ip(s.get("ip")) == r["ip"] and s.get("kind") != "lldp"]
        _enrich(r, by_ip or sightings_for(r, sightings))
        mine = sightings_for(r, sightings)
        r["seen_by"] = sorted({s["source"] for s in mine + by_ip})
        dtype = _type_from_lists(mine)
        if dtype and (r.get("type") in (None, "other") or r.get("seen_only")):
            r["type"] = dtype
    ix = Index(results, nodes)
    aps = _aps_by_net(ix)
    gw = _ip(gateway)
    if not (gw and gw in ix.res_by_ip):
        # no gateway given (or not found): the one router the search found, if it is new
        found_routers = [x["ip"] for x in results if x.get("type") in ROUTER_TYPES and x["ip"] not in ix.node_by_ip]
        gw = found_routers[0] if len(found_routers) == 1 else None
    for r in results:
        cands = candidates(ix, r, sightings, aps)
        if gw and gw != r["ip"] and gw in ix.res_by_ip and gw not in ix.node_by_ip and _net24(gw) == _net24(r["ip"]):
            cands.append(_candidate({"ip": gw}, "weak", "gateway", router=ix.name({"ip": gw})))
        best: dict[str, dict] = {}
        for c in cands:  # one candidate per parent: its strongest
            k = str(c["parent"])
            if k not in best or (RANK[c["confidence"]], -REASONS.index(c["reason"])) > (
                    RANK[best[k]["confidence"]], -REASONS.index(best[k]["reason"])):
                best[k] = c
        ranked = sorted(best.values(), key=lambda c: (-RANK[c["confidence"]], REASONS.index(c["reason"])))
        for c in ranked:
            c["socket"] = _socket(ix, c)
            c.pop("port_no", None)
        r["suggestion"] = ranked[0] if ranked else None
        r["alternatives"] = ranked[1:1 + MAX_ALTERNATIVES]
    return results


__all__ = ["suggest", "candidates", "client_only", "RANK"]
