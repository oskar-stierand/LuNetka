"""The network change log (the bell in the header): what changed in the network, when.

Entries are plain dicts, stored by `History.log` in the `changes` table of
history.sqlite and served (newest first) by `/api/admin/changes`:

    {"kind": code, "node": id | None, "site": id | None, "source": code | None,
     "params": {...codes and values, never UI text}}

Where they come from (each has exactly one source, so nothing is logged twice):

* **State** (`down`, `up`, `reboot`): the alerts' state machine (`alerts.Tracker`)
  in its `log_all` mode, i.e. the same debounce as the alerts (down only after
  `alerts.failures` failed checks in a row, `unknown` carries no information, the
  first sight of a device is a silent baseline), but for every monitored device,
  also those excluded from alerts and when no channel is set up.
* **Watching** (`integration_down`, `integration_up`, `unwatched`): the same state
  machine; an integration stopped answering or refused the key (`params.integration`,
  `reason`, `count` of devices behind it), or a device's entity is gone.
* **Config** (`node_*`, `site_*`, `config_created`): `config_entries` compares the
  config before and after a save. `source` says which part of the UI saved it
  (`SOURCES`); there is one admin, so "who" is "from where". Cosmetic fields (a
  site's width, notes, fields, labels, addresses) are not logged.
* **Addresses** (`address_followed`, `address_found`, `address_updated`): a device was
  found at another IP address by its MAC (backend/addresses.py): LuNetka follows it there,
  offers the change, or the user accepted the offer. `params`: `from`, `to`.
* **Absence** (`absent_long`): a device that may leave the network has been out of it for
  `days` days (backend/absence.py): keep it on the map? `asked` identifies the question.
* **Ports** (`ports_opened`, `ports_closed`): a finished manual port scan with new or
  closed ports against the previous scan of the same address (a device's first
  scan is the baseline and logs nothing).
* **Summaries** (`weekly_summary`): a weekly summary was made (backend/weekly.py),
  with its id, availability and number of outages.
* **Updates** (`update_available`): the daily check (backend/updates.py) saw a newer
  LuNetka than this server; `params`: `version`, `current`. Once per version.
* **Clients** (`client_new`, `clients_new_many`): a client list (backend/clients.py:
  SNMP, UniFi, Home Assistant) shows a MAC address LuNetka has never seen and that is
  not on the map. `client_entries` decides; the MACs already seen are kept in
  history.sqlite (`History.known_clients`). The first successful read of a source is
  its baseline and logs nothing, so turning on an integration is not news. More than
  `CLIENTS_MAX` new devices at once (a new network, a reset) make one
  `clients_new_many` entry instead.

Names are copied into `params` when the entry is made, so an entry about a device
that was renamed or removed later still reads right.
"""
from __future__ import annotations

from .alerts import Event
from .layout import assign_sockets
from .schema import Config, Node

# where a config save came from (PUT /api/admin/config?source=…; import has its own endpoint)
SOURCES = ("settings", "assistant", "wizard", "rename", "map", "import")
STATE_KINDS = ("down", "up", "reboot", "integration_down", "integration_up", "unwatched")
CONFIG_KINDS = ("config_created", "site_added", "site_removed", "site_renamed",
                "node_added", "node_removed", "node_renamed", "node_moved", "node_type_changed",
                "link_changed", "socket_changed", "monitor_changed")
# a device's new address (backend/addresses.py): taken over by itself, offered, confirmed by the user
ABSENCE_KINDS = ("absent_long",)  # out of the network for days (backend/absence.py)
ADDRESS_KINDS = ("address_followed", "address_found", "address_updated")
PORT_KINDS = ("ports_opened", "ports_closed")
# a new weekly summary (backend/weekly.py): source = "weekly" | "manual"
SUMMARY_KINDS = ("weekly_summary",)
# a device the client lists know but LuNetka has never seen (not on the map)
CLIENT_KINDS = ("client_new", "clients_new_many")
# a newer LuNetka is out (backend/updates.py): params version, current; once per version
UPDATE_KINDS = ("update_available",)
KINDS = (STATE_KINDS + CONFIG_KINDS + PORT_KINDS + SUMMARY_KINDS + CLIENT_KINDS + ADDRESS_KINDS + ABSENCE_KINDS
         + UPDATE_KINDS)
CLIENTS_MAX = 10  # new devices in one read that still get an entry each


def entry(kind: str, node: str | None = None, site: str | None = None, source: str | None = None,
          **params) -> dict:
    assert kind in KINDS, kind
    return {"kind": kind, "node": node, "site": site, "source": source,
            "params": {k: v for k, v in params.items() if v is not None}}


# ------------------------------------------------------------------ state
def state_entries(events: list[Event]) -> list[dict]:
    """alerts.Tracker events → log entries."""
    out = []
    for e in events:
        if e.kind == "up":
            out.append(entry("up", e.node, e.site, name=e.name,
                             duration_s=round(e.duration_s) if e.duration_s is not None else None))
        elif e.kind == "reboot":
            out.append(entry("reboot", e.node, e.site, name=e.name,
                             previous_uptime_s=round(e.previous_uptime_s) if e.previous_uptime_s is not None else None))
        elif e.kind == "integration_down":
            out.append(entry(e.kind, integration=e.integration, reason=e.status.get("reason"), count=len(e.devices)))
        elif e.kind == "integration_up":
            out.append(entry(e.kind, integration=e.integration,
                             duration_s=round(e.duration_s) if e.duration_s is not None else None))
        elif e.kind == "unwatched":
            out.append(entry(e.kind, e.node, e.site, name=e.name, reason=e.status.get("reason"),
                             entity=(e.status.get("params") or {}).get("entity")))
        else:
            out.append(entry("down", e.node, e.site, name=e.name, reason=e.status.get("reason")))
    return out


# ------------------------------------------------------------------ config
def _parent_ref(cfg: Config, n: Node) -> tuple[str | None, str | None]:
    """(id, name) of what a node hangs on: its parent, or for a root its site."""
    if n.parent:
        p = cfg.node_map().get(n.parent)
        return n.parent, p.name if p else n.parent
    site = next((s for s in cfg.sites if s.id == n.site), None)
    return None, site.name if site else n.site


def _monitor(n: Node) -> str | None:
    return n.monitor.type if n.monitor else None


def config_entries(old: Config | None, new: Config, source: str | None) -> list[dict]:
    """What a config save changed, as log entries (sites first, then devices in config order)."""
    source = source if source in SOURCES else None
    if old is None:
        return [entry("config_created", source=source, sites=len(new.sites), nodes=len(new.nodes))]
    out: list[dict] = []
    old_sites = {s.id: s for s in old.sites}
    new_sites = {s.id: s for s in new.sites}
    for s in new.sites:
        o = old_sites.get(s.id)
        if o is None:
            out.append(entry("site_added", site=s.id, source=source, name=s.name))
        elif o.name != s.name:
            out.append(entry("site_renamed", site=s.id, source=source, name=s.name, **{"from": o.name, "to": s.name}))
    for s in old.sites:
        if s.id not in new_sites:
            out.append(entry("site_removed", site=s.id, source=source, name=s.name))

    # replugging on the map also numbers the ports of the cables that stayed where they were
    # (frontend/src/lib/wiring.js, keepOthers): nothing happened to those
    was, now = (assign_sockets(old), assign_sockets(new)) if source == "map" else ({}, {})
    old_nodes = old.node_map()
    new_ids = {n.id for n in new.nodes}
    for n in new.nodes:
        site = new.site_of(n.id)
        o = old_nodes.get(n.id)
        if o is None:
            pid, pname = _parent_ref(new, n)
            out.append(entry("node_added", n.id, site, source, name=n.name, type=n.type,
                             parent=pid, parent_name=pname))
            continue
        base = {"name": n.name}
        if o.name != n.name:
            out.append(entry("node_renamed", n.id, site, source, **base, **{"from": o.name, "to": n.name}))
        if o.type != n.type:
            out.append(entry("node_type_changed", n.id, site, source, **base, **{"from": o.type, "to": n.type}))
        (op, oname), (np_, nname) = _parent_ref(old, o), _parent_ref(new, n)
        # plugged into another device, or a root moved to another site (a parent's
        # own move is that parent's entry, not one for every device behind it)
        if o.parent != n.parent or (not n.parent and o.site != n.site):
            out.append(entry("node_moved", n.id, site, source, **base, from_parent=op, to_parent=np_,
                             from_name=oname, to_name=nname))
        ok, nk = _link_look(o), _link_look(n)
        if n.parent and o.parent and ok != nk:
            out.append(entry("link_changed", n.id, site, source, **base, **{"from": ok, "to": nk}))
        os_, ns = (o.link.socket if o.link else None), (n.link.socket if n.link else None)
        if os_ != ns and o.parent == n.parent and not (source == "map" and was.get(n.id) == now.get(n.id)):
            out.append(entry("socket_changed", n.id, site, source, **base, parent_name=nname,
                             **{"from": os_, "to": ns}))
        if _monitor(o) != _monitor(n):
            out.append(entry("monitor_changed", n.id, site, source, **base, **{"from": _monitor(o), "to": _monitor(n)}))
    for o in old.nodes:
        if o.id not in new_ids:
            out.append(entry("node_removed", o.id, old.site_of(o.id), source, name=o.name, type=o.type))
    return out


def _link_look(n: Node) -> str:
    """What the link is called in the UI (`link.<code>`): its kind, or "fiber" for a fiber cable,
    "mesh" / "mesh_cable" for the backhaul of a mesh node."""
    if n.link is None:
        return "cable"  # the default
    if n.link.mesh:
        return "mesh" if n.link.kind == "wifi" else "mesh_cable"
    return n.link.medium or n.link.kind


# ------------------------------------------------------------------ ports
def port_entries(cfg: Config, node_id: str, opened: list[int], closed: list[int]) -> list[dict]:
    n = cfg.node_map().get(node_id)
    if n is None:
        return []
    site = cfg.site_of(node_id)
    out = []
    if opened:
        out.append(entry("ports_opened", node_id, site, name=n.name, ports=sorted(opened)))
    if closed:
        out.append(entry("ports_closed", node_id, site, name=n.name, ports=sorted(closed)))
    return out


# ------------------------------------------------------------------ clients
def client_entries(cfg: Config | None, devices: list[dict], known: set[str], baselined: set[str],
                   ok_sources: set[str]) -> tuple[list[dict], set[str]]:
    """Devices from the client lists (`parents.suggest` output with `in_config`) →
    (log entries, MACs to remember).

    known: MACs seen before; baselined: sources that had a successful read before;
    ok_sources: sources whose read just succeeded. A device is new when it has a MAC
    nobody saw before, is not on the map, and a source that already had its baseline
    lists it. Every MAC of a successful source is remembered, also those on the map."""
    nodes = cfg.node_map() if cfg else {}
    remember: set[str] = set()
    new: list[dict] = []
    for d in devices:
        mac = d.get("mac")
        sources = set(d.get("seen_by") or ())
        if not mac or not sources & ok_sources:
            continue
        remember.add(mac)
        if mac in known or d.get("in_config") or not sources & baselined:
            continue
        new.append(d)
    if len(new) > CLIENTS_MAX:
        return [entry("clients_new_many", count=len(new))], remember
    out = []
    for d in new:
        parent = ((d.get("suggestion") or {}).get("parent") or {}).get("node")
        p = nodes.get(parent) if parent else None
        named = d.get("name_from") not in (None, "ip")
        out.append(entry("client_new", site=cfg.site_of(parent) if p and cfg else None,
                         name=d.get("name") if named else None, ip=d.get("ip"), mac=d["mac"],
                         vendor=d.get("vendor"), private=True if d.get("private_mac") else None,
                         parent=parent if p else None, parent_name=p.name if p else None,
                         sources=sorted(set(d.get("seen_by") or ()))))
    return out, remember
