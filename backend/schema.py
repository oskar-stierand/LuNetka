"""Configuration model (version 2).
The topology is described by *sites* (one tree each) and *nodes*. Every node
says where it is plugged in (`parent`) and how (`link`); the tree layout is
derived from that, so nobody has to arrange rows by hand. `links` holds only
extra connections that are not part of a tree (typically Tailscale).

Validation happens in two steps:
  1. Pydantic checks shapes and types (`Config.model_validate`).
  2. `semantic_issues()` checks references between objects (parents, sites,
     links, cycles) and returns translatable issue codes.
Both are wrapped by `parse_config()`, which raises `ConfigError`.
"""
from __future__ import annotations

import contextlib

from typing import Annotated, Any, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

ID_PATTERN = r"^[a-z0-9][a-z0-9_-]{0,62}$"
Id = Annotated[str, Field(pattern=ID_PATTERN)]

LANGUAGES = ("en", "cs", "de", "es", "fr", "it", "hu", "nb", "pl", "fi", "ja", "zh")
NODE_TYPES = (
    "internet", "modem5g", "router", "switch", "ap", "hub", "nas", "server",
    "pi", "desktop", "laptop", "phone", "tv", "streamer", "speaker", "printer", "appliance", "tailscale", "other",
)
LINK_KINDS = ("cable", "wifi", "internet", "tailscale")
# device types that can have a port count (`Node.ports`); only a router has WAN ports
PORT_TYPES = ("router", "switch", "ap")
# device types that run all the time unless `Node.always_on` says otherwise. The rest is switched
# off, carried away or sleeps (a PC, a TV, a washing machine), or nothing is known about it
# ("other"). Mirrored in frontend/src/lib/wizard.js (tests/test_always_on.py compares them).
ALWAYS_ON_TYPES = ("modem5g", "router", "switch", "ap", "hub", "nas", "server", "pi")
# device types that usually get a changing address from DHCP, unless `Node.dynamic_ip` says otherwise:
# LuNetka follows them to a new address by itself (backend/addresses.py). Mirrored in wizard.js.
DYNAMIC_IP_TYPES = ("phone", "laptop")
# device types that leave the network, unless `Node.may_leave` (or `always_on: true`) says otherwise:
# no answer = "not in the network", not an outage (backend/absence.py). Mirrored in wizard.js.
LEAVING_TYPES = ("phone", "laptop")
MAX_LAN_PORTS = 52

MAC_PATTERN = r"^[0-9a-f]{2}(:[0-9a-f]{2}){5}$"


def normalize_mac(value: Any) -> str | None:
    """'AA-BB-CC-DD-EE-FF', 'aabb.ccdd.eeff', 'aa:bb:cc:dd:ee:ff' → 'aa:bb:cc:dd:ee:ff';
    None when it is not a 48-bit MAC address."""
    h = "".join(c for c in str(value) if c not in ":-. ").lower()
    if len(h) != 12 or any(c not in "0123456789abcdef" for c in h):
        return None
    return ":".join(h[i:i + 2] for i in range(0, 12, 2))


NodeType = Literal[NODE_TYPES]  # type: ignore[valid-type]
LinkKind = Literal[LINK_KINDS]  # type: ignore[valid-type]
Language = Literal[LANGUAGES]  # type: ignore[valid-type]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---------------------------------------------------------------- monitors
class PingMonitor(_Model):
    """ICMP ping, or a TCP connect when `port` is set. Target defaults to the node's address."""
    type: Literal["ping"]
    target: str | None = None
    port: int | None = Field(default=None, ge=1, le=65535)
    timeout: float = Field(default=2, gt=0, le=30)


class HttpMonitor(_Model):
    type: Literal["http"]
    url: str
    timeout: float = Field(default=5, gt=0, le=60)
    max_status: int = Field(default=400, ge=100, le=600)
    verify_tls: bool = True


class TailscaleMonitor(_Model):
    """Looks the peer up in `tailscale status`. Target defaults to the node's address."""
    type: Literal["tailscale"]
    target: str | None = None


class HomeAssistantMonitor(_Model):
    type: Literal["home_assistant"]
    entity: str
    down_states: list[str] = Field(default_factory=lambda: ["unavailable", "unknown", "off", "none"])
    verify_tls: bool = True


class TrueNASMonitor(_Model):
    type: Literal["truenas"]
    verify_tls: bool = True         # set false for a self-signed certificate


class UnifiMonitor(_Model):
    """Ubiquiti gear (UniFi APs, switches, gateways; airMAX): the UniFi discovery
    request on UDP 10001, the same one the device search sends. No password: the
    reply carries model, firmware and uptime, and an uptime that drops means the
    device rebooted (backend/reboots.py). Target defaults to the node's address."""
    type: Literal["unifi"]
    target: str | None = None
    timeout: float = Field(default=2, gt=0, le=30)


Monitor = Annotated[
    Union[PingMonitor, HttpMonitor, TailscaleMonitor, HomeAssistantMonitor, TrueNASMonitor, UnifiMonitor],
    Field(discriminator="type"),
]
MONITOR_TYPES = ("ping", "http", "tailscale", "home_assistant", "truenas", "unifi")
# checks that talk to an address: the monitor's `target`, else the node's address
TARGET_MONITORS = ("ping", "tailscale", "unifi")


# ---------------------------------------------------------------- topology
class Link(_Model):
    kind: LinkKind = "cable"
    label: str | None = None
    # switch port of this link (ifName like "Gi1/0/5", ifDescr, or ifIndex): read
    # over SNMP from the parent if it has `snmp`, else from this node
    port: str | None = Field(default=None, max_length=64)
    # number of the parent's LAN socket this cable is plugged into (1..parent.ports.lan);
    # omitted = the next free socket, in config order (see layout.assign_sockets)
    socket: int | None = Field(default=None, ge=1, le=MAX_LAN_PORTS)


class ExtraLink(_Model):
    a: Id
    b: Id
    kind: LinkKind = "cable"
    label: str | None = None


class Ports(_Model):
    """Physical ports of a router / switch / access point, drawn as sockets on its card.
    `lan` counts every LAN port; on a switch or AP the cable uplink to the parent
    takes one of them. `wan` (router only) takes the router's own uplink instead."""
    lan: int = Field(ge=1, le=MAX_LAN_PORTS)
    wan: int = Field(default=0, ge=0, le=2)


class Site(_Model):
    id: Id
    name: str
    position: Literal["top", "bottom"] = "top"
    width: int | None = Field(default=None, ge=200, le=4000)  # px on the map; omitted = as wide as its rows


class Node(_Model):
    id: Id
    type: NodeType = "other"
    name: str
    site: Id | None = None          # required for nodes without a parent; children inherit
    address: str | None = None      # IP or hostname; default target for ping/tailscale
    parent: Id | None = None        # where this node is plugged in
    link: Link | None = None        # how it is plugged in (defaults to a cable)
    meta: str | None = None         # one-line subtitle on the card
    hub: bool = False               # highlight as a central element
    fields: dict[str, str] = Field(default_factory=dict)  # shown in the detail drawer
    monitor: Monitor | None = None  # omitted = static element
    tailscale: str | None = None    # the device's Tailscale IP or MagicDNS name, if it is in the tailnet
    snmp: bool = False              # managed switch/router: read port speeds and traffic over SNMP v2c
    iperf3: bool = False            # runs `iperf3 -s`: LuNetka can measure the link to it
    # should run all the time: low availability and repeated outages are reported (backend/review.py);
    # None = by the type (ALWAYS_ON_TYPES)
    always_on: bool | None = None
    # the address changes (DHCP): follow the device to a new one by its MAC instead of asking
    # (backend/addresses.py); None = by the type (DYNAMIC_IP_TYPES)
    dynamic_ip: bool | None = None
    # normally leaves the network: no answer is not an outage (backend/absence.py);
    # None = by the type (LEAVING_TYPES)
    may_leave: bool | None = None
    ports: Ports | None = None      # router / switch / AP: port count, drawn as sockets on the card
    # hardware address, usually filled by the device search (ARP, UniFi / TP-Link discovery);
    # stored as aa:bb:cc:dd:ee:ff, any common spelling is accepted (see normalize_mac)
    mac: str | None = Field(default=None, pattern=MAC_PATTERN)

    @field_validator("mac", mode="before")
    @classmethod
    def _mac(cls, v: Any) -> Any:
        if v is None or (isinstance(v, str) and not v.strip()):
            return None
        return normalize_mac(v) or v  # an unreadable value fails the pattern above


# ---------------------------------------------------------------- alerts
ALERT_CHANNELS = ("ntfy", "telegram", "home_assistant", "webhook")
AlertChannel = Literal[ALERT_CHANNELS]  # type: ignore[valid-type]


class AlertSettings(_Model):
    """When and where to send notifications. Channel credentials (ntfy topic URL
    and token, Telegram bot token, webhook URL) live in secrets.yaml, not here."""
    channels: list[AlertChannel] = Field(default_factory=list)  # empty = alerts off
    failures: int = Field(default=3, ge=1, le=20)  # failed checks in a row before "down"
    recovery: bool = True               # also report when a device is back
    reboot: bool = True                 # report a device that restarted (`unifi` check: its uptime dropped)
    exclude: list[Id] = Field(default_factory=list)  # monitored devices that never alert
    language: Language | None = None    # message language; default = Config.language
    ha_service: str | None = Field(default=None, pattern=r"^(notify\.)?[a-z0-9_]+$")
    verify_tls: bool = True             # for Home Assistant, ntfy and webhook targets
    weekly_summary: bool = False        # also send the weekly summary (backend/weekly.py) to the channels


class Config(_Model):
    version: Literal[2] = 2
    title: str = "My network"
    language: Language = "en"
    refresh_seconds: int = Field(default=30, ge=5, le=3600)
    # ask about a device that has been out of the network for so long; None = 14 (backend/absence.py)
    absent_days: int | None = Field(default=None, ge=1, le=365)
    sites: list[Site] = Field(default_factory=list)
    nodes: list[Node] = Field(default_factory=list)
    links: list[ExtraLink] = Field(default_factory=list)
    alerts: AlertSettings = Field(default_factory=AlertSettings)

    def node_map(self) -> dict[str, Node]:
        return {n.id: n for n in self.nodes}

    def site_of(self, node_id: str) -> str | None:
        """Site of a node: its own, or inherited from the nearest ancestor."""
        nodes = self.node_map()
        seen: set[str] = set()
        cur = nodes.get(node_id)
        while cur is not None and cur.id not in seen:
            if cur.site:
                return cur.site
            seen.add(cur.id)
            cur = nodes.get(cur.parent) if cur.parent else None
        return None


# ---------------------------------------------------------------- errors
class Issue(dict):
    """A translatable validation problem: {"code", "params", "path"}."""

    def __init__(self, code: str, path: str = "", **params: Any):
        super().__init__(code=code, path=path, params=params)


class ConfigError(Exception):
    def __init__(self, issues: list[Issue]):
        self.issues = issues
        super().__init__("; ".join(f"{i['code']} at {i['path']}" for i in issues))


def _pydantic_issues(err: ValidationError, data: dict | None = None) -> list[Issue]:
    out = []
    for e in err.errors():
        loc = e["loc"]
        path = ".".join(str(p) for p in loc)
        if e["type"] == "missing":
            # a missing value of a device (e.g. a Home Assistant check without an
            # entity): name the device and the field, not the pydantic path
            node = None
            if len(loc) > 1 and loc[0] == "nodes" and isinstance(loc[1], int):
                with contextlib.suppress(Exception):
                    raw = data["nodes"][loc[1]]
                    node = raw.get("name") or raw.get("id")
            out.append(Issue("field_required", path, node=node or "?", field=str(loc[-1])))
        else:
            out.append(Issue("invalid_field", path, message=e["msg"]))
    return out


def semantic_issues(cfg: Config) -> list[Issue]:
    issues: list[Issue] = []
    site_ids: set[str] = set()
    for i, s in enumerate(cfg.sites):
        if s.id in site_ids:
            issues.append(Issue("duplicate_id", f"sites.{i}.id", id=s.id))
        site_ids.add(s.id)

    nodes: dict[str, Node] = {}
    for i, n in enumerate(cfg.nodes):
        if n.id in nodes:
            issues.append(Issue("duplicate_id", f"nodes.{i}.id", id=n.id))
        nodes[n.id] = n

    for i, n in enumerate(cfg.nodes):
        p = f"nodes.{i}"
        if n.site and n.site not in site_ids:
            issues.append(Issue("site_not_found", f"{p}.site", node=n.id, site=n.site))
        if n.parent:
            if n.parent == n.id:
                issues.append(Issue("parent_is_self", f"{p}.parent", node=n.id))
            elif n.parent not in nodes:
                issues.append(Issue("parent_not_found", f"{p}.parent", node=n.id, parent=n.parent))
        elif not n.site:
            issues.append(Issue("node_without_site", f"{p}.site", node=n.id))
        m = n.monitor
        if m is not None and m.type in TARGET_MONITORS and not (
                m.target or n.address or (m.type == "tailscale" and n.tailscale)):
            issues.append(Issue("monitor_needs_target", f"{p}.monitor", node=n.id, monitor=m.type))
        if n.ports is not None:
            if n.type not in PORT_TYPES:
                issues.append(Issue("ports_wrong_type", f"{p}.ports", node=n.id))
            elif n.ports.wan and n.type != "router":
                issues.append(Issue("ports_wan_router_only", f"{p}.ports.wan", node=n.id))
        for feature in ("snmp", "iperf3"):
            if getattr(n, feature) and not n.address:
                issues.append(Issue("feature_needs_address", f"{p}.{feature}", node=n.id, feature=feature))

    # pinned sockets (link.socket): only on a cable into a parent with a port count,
    # within its LAN ports, one device per socket
    taken: dict[tuple[str, int], str] = {}
    for i, n in enumerate(cfg.nodes):
        sock = n.link.socket if n.link else None
        if sock is None or not n.parent or n.parent not in nodes:
            continue
        p = f"nodes.{i}.link.socket"
        parent = nodes[n.parent]
        # names, not ids: the message is read next to the device form
        who = {"node": n.name, "parent": parent.name}
        if n.link.kind != "cable":
            issues.append(Issue("socket_not_cable", p, node=n.name))
        elif parent.ports is None or parent.type not in PORT_TYPES:
            issues.append(Issue("socket_without_ports", p, **who))
        elif sock > parent.ports.lan:
            issues.append(Issue("socket_out_of_range", p, **who, socket=sock, max=parent.ports.lan))
        elif (parent.id, sock) in taken:
            issues.append(Issue("socket_taken", p, **who, socket=sock, other=taken[(parent.id, sock)]))
        else:
            taken[(parent.id, sock)] = n.name

    # cycles in parent chains
    reported: set[str] = set()
    for n in cfg.nodes:
        chain: list[str] = []
        cur: Node | None = n
        while cur is not None and cur.parent and cur.parent in nodes:
            if cur.id in chain:
                cyc = chain[chain.index(cur.id):]
                if not reported.intersection(cyc):
                    issues.append(Issue("parent_cycle", "nodes", nodes=" → ".join(cyc + [cur.id])))
                    reported.update(cyc)
                break
            chain.append(cur.id)
            cur = nodes[cur.parent]

    for i, ln in enumerate(cfg.links):
        for end in ("a", "b"):
            nid = getattr(ln, end)
            if nid not in nodes:
                issues.append(Issue("link_node_not_found", f"links.{i}.{end}", node=nid))
    # unknown ids in alerts.exclude are ignored (a deleted device needs no cleanup)
    if "home_assistant" in cfg.alerts.channels and not cfg.alerts.ha_service:
        issues.append(Issue("alert_ha_service_missing", "alerts.ha_service"))
    return issues


def parse_config(data: Any) -> Config:
    """Validate raw (already migrated) data; raise ConfigError with all issues."""
    if not isinstance(data, dict):
        raise ConfigError([Issue("not_a_mapping")])
    try:
        cfg = Config.model_validate(data)
    except ValidationError as e:
        raise ConfigError(_pydantic_issues(e, data)) from None
    issues = semantic_issues(cfg)
    if issues:
        raise ConfigError(issues)
    return cfg
