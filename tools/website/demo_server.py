"""Run the demo simulator (backend/demo) on any config, for the website's screenshots.

    .venv/bin/python tools/website/demo_server.py CONFIG.yaml --port 8491 --data /tmp/scratch-data

The demo mode (`LUNETKA_DEMO=1`) simulates live status, history, link speeds and
the change log, but its device profiles are keyed by the ids of the fictional
network in backend/demo/config.yaml. This script changes nothing in the backend:
before the app is created it points `backend.demo.CONFIG_PATH` at the given file
and replaces the demo's tables with ones derived from that config by generic
rules (by device type and link kind), so any network gets a believable day:

- infrastructure always on; desktops, TVs and laptops on at their own hours;
- a 4G/5G modem (type `modem5g`) reconnects at about 03:02 on five nights a week,
  taking its whole site down for 3 minutes (a "same time of day" pattern);
- the first plain Wi-Fi device behind an access point drops off now and then
  ("flapping"), another one loses a minute about once a day;
- the Tailscale picture: the NAS (or the first hub) is the LuNetka host, one
  phone is on a DERP relay, the rest direct;
- link speeds: the router's WAN over UPnP with traffic, the host's NIC, a
  browser test on a laptop and ping-slope estimates on Wi-Fi devices;
- a few config and port changes in the change log, and a weekly summary text.

Nothing is read from or written to the real network; DATA_DIR stays empty.
Never point --data at the real data folder.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

INFRA = {"router", "switch", "ap", "nas", "hub", "pi", "server", "modem5g", "modem"}
LAT = {"router": (0.8, 0.8), "switch": (0.9, 0.8), "ap": (1.6, 1.5), "nas": (0.1, 0.1), "hub": (6.0, 8.0),
       "pi": (2.0, 3.0), "desktop": (3.0, 5.0), "laptop": (5.0, 9.0), "phone": (12.0, 30.0), "tv": (1.4, 1.2),
       "streamer": (1.8, 1.6), "modem5g": (32.0, 18.0)}

# the weekly summary's text, tools/website/summary/<lang>.md, with {flaky}, {blips}, {modem}
# and {site} filled in from the config (English for a language without one)
SUMMARY_DIR = Path(__file__).with_name("summary")


def build_tables(demo, cfg):
    """PROFILES, TAILNET, DEMO_EDITS and the summary text for `cfg`, by generic rules."""
    u = demo._u
    nodes = cfg.node_map()
    kids: dict[str, list] = {}
    for n in cfg.nodes:
        if n.parent:
            kids.setdefault(n.parent, []).append(n.id)
    kind = lambda n: (n.link.kind if n.link else None) or "cable"  # noqa: E731
    profiles: dict[str, dict] = {}
    for n in cfg.nodes:
        if n.monitor is None:
            continue
        p = {"lat": LAT.get(n.type, (4.0, 6.0))}
        if n.type == "desktop":
            p["hours"] = (7 + int(u(n.id, "from") * 4), 24 if u(n.id, "to") < 0.5 else 23)
        elif n.type in ("tv", "streamer"):
            p["hours"] = (16, 24)
        elif n.type == "laptop":
            p["hours"] = (7, 24)
        elif n.type == "modem5g":
            p["nightly"] = (3 * 60 + 2, 3, (0, 1, 3, 4, 5))
        if n.monitor.type == "tailscale" and n.type == "phone":
            p["lat"] = (60.0, 40.0)
        profiles[n.id] = p
    # a plain Wi-Fi device behind an access point is the flaky one; another one blips
    wifi = sorted((n for n in cfg.nodes if n.monitor and kind(n) == "wifi" and n.type in ("other", "camera")
                   and n.parent and nodes[n.parent].type == "ap"), key=lambda n: u(n.id, "pick"))
    wifi = wifi or sorted((n for n in cfg.nodes if n.monitor and kind(n) == "wifi" and n.type not in INFRA),
                          key=lambda n: u(n.id, "pick"))
    flaky = wifi[0] if wifi else None
    blips = wifi[1] if len(wifi) > 1 else None
    if flaky:
        profiles[flaky.id]["flaky"] = True
        profiles[flaky.id]["lat"] = (14.0, 40.0)
    if blips:
        profiles[blips.id]["blips"] = True
    modem = next((n for n in cfg.nodes if n.type == "modem5g" and n.monitor), None)

    # Tailscale: the NAS is this host, one phone relayed, the others direct
    ts = [n for n in cfg.nodes if n.tailscale or (n.monitor and n.monitor.type == "tailscale")]
    host = next((n for n in ts if n.type == "nas"), ts[0] if ts else None)
    phone = next((n for n in ts if n.type == "phone" and n is not host), None)
    tailnet = {}
    for i, n in enumerate(ts):
        name = n.name.lower().replace(" ", "-").replace("[", "").replace("]", "")
        entry = {"HostName": name, "OS": {"phone": "iOS", "laptop": "macOS", "desktop": "windows"}.get(n.type, "linux")}
        if n is host:
            entry["self"] = True
        else:
            entry["CurAddr"] = "" if n is phone else f"198.51.100.{20 + i}:41641"
        tailnet[n.id] = entry

    # a few made-up edits for the change log: (days ago, (hour, minute), entry)
    e = demo.netlog.entry
    site = cfg.site_of
    edits = []
    nas = next((n for n in cfg.nodes if n.type == "nas"), None)
    if nas:
        edits += [(1, (21, 3), e("ports_opened", nas.id, site(nas.id), name=nas.name, ports=[8443, 32400])),
                  (1, (21, 3), e("ports_closed", nas.id, site(nas.id), name=nas.name, ports=[21]))]
    if blips:
        par = nodes[blips.parent]
        edits.append((2, (9, 44), e("node_added", blips.id, site(blips.id), "settings", name=blips.name,
                                    type=blips.type, parent=par.id, parent_name=par.name)))
    if flaky:
        par = nodes[flaky.parent]
        edits.append((1, (20, 15), e("link_changed", flaky.id, site(flaky.id), "assistant", name=flaky.name,
                                     **{"from": "cable", "to": "wifi"})))
    tv = next((n for n in cfg.nodes if n.type in ("tv", "streamer")), None)
    if tv:
        edits.append((0, (8, 5), e("node_renamed", tv.id, site(tv.id), "rename", name=tv.name,
                                   **{"from": "TV", "to": tv.name})))
    router = next((n for n in cfg.nodes if n.type == "router"), None)
    if router:
        edits.append((1, (22, 40), e("client_new", None, site(router.id), name="Galaxy-Tab-S9",
                                     ip=_sibling_ip(router.address, 143), mac="6a:3f:0c:21:9e:44", private=True,
                                     parent=router.id, parent_name=router.name, sources=["upnp"])))
    edits.sort(key=lambda x: (-x[0], x[1]))

    names = {"flaky": flaky.name if flaky else "?", "blips": blips.name if blips else "?",
             "modem": modem.name if modem else "?",
             "site": next((s.name for s in cfg.sites if modem and s.id == site(modem.id)), "?")}
    return profiles, tailnet, edits, names, {"router": router, "nas": nas, "flaky": flaky}


def _sibling_ip(addr: str | None, last: int) -> str:
    parts = (addr or "192.168.0.1").split(".")
    return ".".join(parts[:3] + [str(last)]) if len(parts) == 4 else "192.168.0.143"


def make_link_view(demo, special):
    """What linkspeed would say, for the roles found in the config (not fixed ids)."""
    router, nas = special["router"], special["nas"]

    def link_view(model, nid, t, refresh, online):
        n = model.nodes[nid]
        day0 = (t + demo.LOCAL_OFFSET_S) // 86400 * 86400 - demo.LOCAL_OFFSET_S
        out: dict = {}
        if router and nid == router.id:
            out["negotiated"] = {"mbit": 1000.0, "source": "upnp_wan", "at": t,
                                 "params": {"down_mbit": 1000.0, "up_mbit": 500.0, "access": "Ethernet",
                                            "router": router.address or ""}}
            if online:
                cycle, f = int(t // refresh), demo._daily(t)
                out["traffic"] = {"rx_mbit": round(160 * f * (0.4 + demo._u(nid, "rx", cycle)), 2),
                                  "tx_mbit": round(35 * f * (0.4 + demo._u(nid, "tx", cycle)), 2),
                                  "source": "upnp", "at": t, "params": {"seconds": refresh}}
        elif nas and nid == nas.id:
            out["negotiated"] = {"mbit": 1000.0, "source": "host_ethernet", "at": t, "params": {"iface": "eth0"}}
        if n.type == "laptop":
            at = day0 + 9.5 * 3600
            out["measured"] = {"down_mbit": 412.0, "up_mbit": 188.0, "source": "browser",
                               "at": at if t >= at else at - 86400}
        kind = (n.link.kind if n.link else None) or "cable"
        if kind == "wifi" and n.monitor is not None:
            out["estimate"] = {"mbit": float(int(20 + 260 * demo._u(nid, "est"))), "source": "ping_slope",
                               "at": day0 + 3 * 3600}
        elif n.type == "modem5g":
            out["estimate"] = {"mbit": 180.0, "source": "ping_slope", "at": day0 + 3 * 3600}
        return out or None

    return link_view


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("config", type=Path)
    ap.add_argument("--port", type=int, default=8491)
    ap.add_argument("--data", type=Path, required=True, help="an empty scratch DATA_DIR")
    ap.add_argument("--wizard", action="store_true",
                    help="a normal (not demo) server on the empty DATA_DIR: shows the setup wizard")
    args = ap.parse_args()
    data = args.data.resolve()
    if data == (ROOT / "data").resolve():
        sys.exit("refusing to use the real data folder")
    data.mkdir(parents=True, exist_ok=True)
    os.environ["DATA_DIR"] = str(data)
    os.environ["CONFIG_PATH"] = str(data / "none.yaml")  # no legacy config fallback
    if not args.wizard:
        os.environ["LUNETKA_DEMO"] = "1"

    import yaml
    from backend import demo
    from backend.schema import parse_config

    cfg = parse_config(yaml.safe_load(args.config.read_text(encoding="utf-8")))
    profiles, tailnet, edits, names, special = build_tables(demo, cfg)
    demo.CONFIG_PATH = args.config.resolve()
    demo.PROFILES = profiles
    demo.UNIFI = {}
    demo.TAILNET = tailnet
    demo.DEMO_EDITS = edits
    demo.link_view = make_link_view(demo, special)
    texts = {f.stem: f.read_text(encoding="utf-8").strip() for f in SUMMARY_DIR.glob("*.md")}
    demo.SUMMARY_TEXTS = {k: v.format(**names) for k, v in texts.items()}
    print("profiles:", {k: v for k, v in profiles.items() if len(v) > 1}, file=sys.stderr)
    print("story:", names, file=sys.stderr)

    import uvicorn
    from backend.main import app
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
