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

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

ID_PATTERN = r"^[a-z0-9][a-z0-9_-]{0,62}$"
Id = Annotated[str, Field(pattern=ID_PATTERN)]

LANGUAGES = ("en", "cs", "de", "es", "fr", "it", "hu", "nl", "nb", "pl", "pt", "fi", "ja", "ko", "zh", "zh-TW")
NODE_TYPES = (
    "internet", "modem5g", "router", "switch", "ap", "hub", "nas", "server",
    "pi", "desktop", "laptop", "phone", "tv", "streamer", "speaker", "printer", "appliance", "vm", "container",
    "tailscale", "pangolin", "other",
)
# "virtual": a virtual machine or a container that runs on its parent; it takes no port there
LINK_KINDS = ("cable", "wifi", "internet", "virtual", "tailscale")
# what a cable is made of (`link.medium`); omitted = copper. Not a link kind: a fiber cable takes a
# port, a speed and a place in the review like any other cable, it only looks different.
CABLE_MEDIA = ("fiber",)
# device types that can have a port count (`Node.ports`); only a router has WAN ports
PORT_TYPES = ("router", "switch", "ap", "nas")
# device types that run all the time unless `Node.always_on` says otherwise. The rest is switched
# off, carried away or sleeps (a PC, a TV, a washing machine), or nothing is known about it
# ("other"). Mirrored in frontend/src/lib/wizard.js (tests/test_always_on.py compares them).
ALWAYS_ON_TYPES = ("modem5g", "router", "switch", "ap", "hub", "nas", "server", "pi", "vm", "container", "pangolin")
# device types that usually get a changing address from DHCP, unless `Node.dynamic_ip` says otherwise:
# LuNetka follows them to a new address by itself (backend/addresses.py). Mirrored in wizard.js.
DYNAMIC_IP_TYPES = ("phone", "laptop")
# device types that leave the network, unless `Node.may_leave` (or `always_on: true`) says otherwise:
# no answer = "not in the network", not an outage (backend/absence.py). Mirrored in wizard.js.
LEAVING_TYPES = ("phone", "laptop")
MAX_LAN_PORTS = 52
# a mesh node (`Link.mesh`) is a router or an access point, connected to the rest of the mesh by
# Wi-Fi or a cable. Mirrored in frontend/src/lib/links.js.
MESH_TYPES = ("router", "ap")
MESH_KINDS = ("cable", "wifi")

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
CableMedium = Literal[CABLE_MEDIA]  # type: ignore[valid-type]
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


class PangolinMonitor(_Model):
    """The Pangolin server: its API answers, and how many sites are online (backend/pangolin.py)."""
    type: Literal["pangolin"]


Monitor = Annotated[
    Union[PingMonitor, HttpMonitor, TailscaleMonitor, HomeAssistantMonitor, TrueNASMonitor, UnifiMonitor,
          PangolinMonitor],
    Field(discriminator="type"),
]
MONITOR_TYPES = ("ping", "http", "tailscale", "home_assistant", "truenas", "unifi", "pangolin")
# checks that talk to an address: the monitor's `target`, else the node's address
TARGET_MONITORS = ("ping", "tailscale", "unifi")


# ---------------------------------------------------------------- topology
class Link(_Model):
    kind: LinkKind = "cable"
    medium: CableMedium | None = None  # only on a cable; None = copper
    # this device is a node of a mesh network and the link is its backhaul. Not a link kind: over
    # Wi-Fi or a cable it stays what it is (ports, speeds, wiring), only its look and role differ.
    mesh: bool | None = None  # None = no, left out of the config
    label: str | None = None
    # switch port of this link (ifName like "Gi1/0/5", ifDescr, or ifIndex): read
    # over SNMP from the parent if it has `snmp`, else from this node
    port: str | None = Field(default=None, max_length=64)
    # number of the parent's socket this cable is plugged into (1..parent.ports.total);
    # omitted = the next free socket, in config order (see layout.assign_sockets)
    socket: int | None = Field(default=None, ge=1, le=MAX_LAN_PORTS)
    # the same at this node's own end: the socket of *its* `ports` the uplink is in (a switch
    # connected through its SFP port); omitted = a router's WAN, else the lowest free socket
    uplink_socket: int | None = Field(default=None, ge=1, le=MAX_LAN_PORTS)

    @field_validator("mesh")
    @classmethod
    def _mesh(cls, v: bool | None) -> bool | None:
        return v or None  # "no" is not written: older versions refuse the field

    @field_validator("socket", "uplink_socket", mode="before")
    @classmethod
    def _not_a_flag(cls, v: Any) -> Any:
        # `socket: true` in a hand-written file would be read as socket 1; a yes/no is not a
        # number, so it means "some socket": the next free one, as when it is left out
        return None if isinstance(v, bool) else v


class ExtraLink(_Model):
    a: Id
    b: Id
    kind: LinkKind = "cable"
    medium: CableMedium | None = None  # only on a cable; None = copper
    label: str | None = None


class Ports(_Model):
    """Physical ports of a router / switch / access point / NAS, drawn as sockets on its card.
    `lan` counts the RJ45 LAN ports, `sfp` the SFP / SFP+ slots, numbered after them
    (8 + 2: sockets 1-8 and 9-10); on a switch, AP or NAS the cable uplink to the parent
    takes one of them. `wan` (router only) takes the router's own uplink instead."""
    lan: int = Field(ge=0, le=MAX_LAN_PORTS)
    sfp: int | None = Field(default=None, ge=0, le=MAX_LAN_PORTS)  # None = none, left out of the config
    wan: int = Field(default=0, ge=0, le=2)

    @property
    def total(self) -> int:
        return self.lan + (self.sfp or 0)

    @model_validator(mode="after")
    def _count(self) -> "Ports":
        if not 1 <= self.total <= MAX_LAN_PORTS:
            raise ValueError(f"lan + sfp must be 1 to {MAX_LAN_PORTS}")
        self.sfp = self.sfp or None  # 0 is not written either: older versions refuse the field
        return self


class Site(_Model):
    id: Id
    name: str
    position: Literal["top", "bottom"] = "top"
    width: int | None = Field(default=None, ge=200, le=4000)  # px on the map; omitted = as wide as its rows

    @model_validator(mode="after")
    def _named(self) -> "Site":
        if not self.name.strip():
            self.name = self.id  # a box without a title cannot be told from the others
        return self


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
    # the Pangolin site whose connector (Newt) runs on this device: the site's identifier (`niceId`)
    pangolin: str | None = Field(default=None, max_length=200)
    snmp: bool = False              # managed switch/router: read port speeds and traffic over SNMP v2c
    iperf3: bool = False            # runs `iperf3 -s`: LuNetka can measure the link to it
    dhcp: bool = False              # hands out the IP addresses of its network (a role to show, not checked)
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

    @model_validator(mode="after")
    def _tidy(self) -> "Node":
        """What older versions and hand-written files may hold and nothing can show; put
        right on load instead of refused, so a file that loaded yesterday loads today."""
        if not self.name.strip():
            self.name = self.id  # a card without a name: nothing to click or search
        if self.link is not None and self.link.socket is not None and not self.parent:
            self.link.socket = None  # a socket is the parent's; without a parent there is none
        return self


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
    # once a day ask GitHub whether a newer LuNetka is out (backend/updates.py says what is sent)
    update_check: bool = True
    sites: list[Site] = Field(default_factory=list)
    nodes: list[Node] = Field(default_factory=list)
    links: list[ExtraLink] = Field(default_factory=list)
    alerts: AlertSettings = Field(default_factory=AlertSettings)

    @model_validator(mode="after")
    def _tidy_links(self) -> "Config":
        """Drop extra links from a device to itself and repeats of the same link (same two
        devices in either order, same kind, medium and label): the map draws one line for
        them anyway, and the editor would show rows that do nothing."""
        seen: set[tuple] = set()
        kept = []
        for ln in self.links:
            key = (frozenset((ln.a, ln.b)), ln.kind, ln.medium, ln.label)
            if ln.a != ln.b and key not in seen:
                seen.add(key)
                kept.append(ln)
        if len(kept) != len(self.links):
            self.links = kept
        return self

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
MAX_ISSUE_PARAM = 500


def _param(v: Any) -> Any:
    if v is None or isinstance(v, (bool, int)) or (isinstance(v, float) and v == v and abs(v) != float("inf")):
        return v
    return str(v)[:MAX_ISSUE_PARAM]


class Issue(dict):
    """A translatable validation problem: {"code", "params", "path"}."""

    def __init__(self, code: str, path: str = "", **params: Any):
        # params end up in JSON and in a sentence: a value taken from raw YAML can be anything
        # (a name that YAML read as a date made /api/config answer 500 for good)
        super().__init__(code=code, path=str(path), params={k: _param(v) for k, v in params.items()})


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
                    node = str(raw.get("name") or raw.get("id") or "")[:120]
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

    # link.medium: only a cable is made of something
    for i, n in enumerate(cfg.nodes):
        if n.link and n.link.medium and n.link.kind != "cable":
            issues.append(Issue("medium_not_cable", f"nodes.{i}.link.medium", node=n.name))
    for i, ln in enumerate(cfg.links):
        if ln.medium and ln.kind != "cable":
            issues.append(Issue("medium_not_cable", f"links.{i}.medium",
                                node=nodes[ln.a].name if ln.a in nodes else ln.a))

    # link.mesh: the backhaul of a mesh router or access point
    for i, n in enumerate(cfg.nodes):
        if n.link and n.link.mesh:
            if n.type not in MESH_TYPES:
                issues.append(Issue("mesh_wrong_type", f"nodes.{i}.link.mesh", node=n.name))
            elif n.link.kind not in MESH_KINDS:
                issues.append(Issue("mesh_wrong_link", f"nodes.{i}.link.mesh", node=n.name))

    # pinned sockets: only on a cable into a device with a port count, within its ports,
    # one cable per socket. First the devices' own ends (link.uplink_socket) ...
    taken: dict[tuple[str, int], str] = {}
    for i, n in enumerate(cfg.nodes):
        sock = n.link.uplink_socket if n.link else None
        if sock is None or not n.parent or n.parent not in nodes:
            continue
        p = f"nodes.{i}.link.uplink_socket"
        who = {"node": n.name, "parent": n.name}  # the port is on the device itself
        if n.link.kind not in ("cable", "internet"):
            issues.append(Issue("socket_not_cable", p, node=n.name))
        elif n.ports is None or n.type not in PORT_TYPES:
            issues.append(Issue("socket_without_ports", p, **who))
        elif sock > n.ports.total:
            issues.append(Issue("socket_out_of_range", p, **who, socket=sock, max=n.ports.total))
        else:
            taken[(n.id, sock)] = nodes[n.parent].name
    # ... then the parents' ends (link.socket)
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
        elif sock > parent.ports.total:
            issues.append(Issue("socket_out_of_range", p, **who, socket=sock, max=parent.ports.total))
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
