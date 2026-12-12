# LuNeta

**Config-driven, Tailscale-aware live network topology map.**
Describe your network in one YAML file; LuNeta draws it as a pretty tree
diagram and polls every node live (online / down / unknown) on a schedule.

![status: MVP](https://img.shields.io/badge/status-MVP-blue) ![license: MIT](https://img.shields.io/badge/license-MIT-green)

Built for the homelab / self-hoster who wants something nicer than a flat list
of "up/down" hosts — a real topology (routers, switches, APs, the internet
uplink) with link types and speeds, that also understands a **Tailscale
overlay** sitting on top of the physical network.

> Why not Uptime Kuma / LibreNMS / Homarr? Those are great at uptime,
> SNMP discovery, or dashboards — but none of them give you a hand-shaped,
> config-driven topology tree that is Tailscale-aware and still shows live
> status. That's the gap LuNeta fills.

---

## Features (MVP)

- **One YAML file** describes nodes, groups (trees), and links.
- **Live status** via pluggable pollers — no agents on the monitored hosts:
  - `ping` — ICMP, or TCP-connect if you give it a `port`
  - `http` — HTTP(S) health check with latency
  - `tailscale` — reads `tailscale status --json`: online + direct-vs-relay
  - `home_assistant` — any HA entity's state via the REST API
  - `truenas` — TrueNAS CE / SCALE system API reachability + version
- **Tree topology** rendered in the browser: hover to highlight a branch,
  click a node for details, link labels show type (RJ45 / WiFi / 5G /
  Tailscale) and speed.
- **Secrets stay out of config** — tokens live in `.env`, so `config.yaml`
  is safe to share or screenshot.
- **Single container**, `docker compose up`.

## Quick start

```bash
git clone https://github.com/oskar-stierand/LuNeta.git
cd LuNeta
cp config.example.yaml config.yaml   # edit to match your network
cp .env.example .env                 # fill in HA/TrueNAS creds if you use them
docker compose up -d
```

Open **http://localhost:8080**.

### Run without Docker

```bash
pip install -r requirements.txt
cp config.example.yaml config.yaml
uvicorn backend.main:app --host 0.0.0.0 --port 8080
```

## Configuration

See `config.example.yaml` for a full, commented example. The shape:

```yaml
title: "My network"
refresh_seconds: 30

groups:                      # the trees
  - id: home
    label: "🏠 Home"
    region: top              # top (side-by-side) | bottom (full width)
    levels:                  # each inner list = one row, root first
      - [internet]
      - [router]
      - [nas, laptop]

nodes:
  - id: router
    type: router             # picks the icon (router/switch/ap/nas/pi/...)
    name: "Main router"
    meta: "192.168.1.1"
    fields: {Model: "...", IP: "192.168.1.1"}   # shown in the detail drawer
    monitor: {type: ping, target: "192.168.1.1"}   # optional; omit = static
  - id: nas
    type: nas
    monitor: {type: truenas}                        # uses TRUENAS_URL/KEY
  - id: laptop
    type: laptop
    monitor: {type: tailscale, target: "100.x.y.z"} # by Tailscale IP or hostname

links:
  - {a: router, b: nas,    k: cable, l: "1 Gbit"}   # k: cable|wifi|net|ts
  - {a: router, b: laptop, k: wifi,  l: "WiFi 6"}
```

### Pollers

| type | params | needs |
|------|--------|-------|
| `ping` | `target`, optional `port`, `timeout` | ICMP (or TCP if `port`) reachability from the host running LuNeta |
| `http` | `url`, optional `timeout`, `max_status` | — |
| `tailscale` | `target` (TS IP or hostname) | `tailscale` CLI reachable in the container (see compose notes) |
| `home_assistant` | `entity`, optional `down_states` | `HA_URL` + `HA_TOKEN` in `.env` |
| `truenas` | — | `TRUENAS_URL` + `TRUENAS_KEY` in `.env` |

A node with **no** `monitor` is drawn as a static network element (blue dot) —
perfect for the internet uplink, dumb switches, APs, etc.

> **Where to run it:** ping/http targets must be reachable *from the machine
> running LuNeta*. Running it on an always-on box on your LAN that is also on
> your tailnet (e.g. your NAS) gives every poller what it needs.

## Architecture

```
config.yaml ──► FastAPI backend ──► pollers (ping/http/tailscale/ha/truenas)
                      │                     │ run every refresh_seconds
                      ├─ GET /api/config    │
                      └─ GET /api/status ◄──┘ (in-memory status cache)
                             ▲
          frontend/index.html (self-contained; draws tree, polls /api/status)
```

## Adding a poller

1. Write `async def poll_x(m, client=None)` in `backend/pollers.py` returning
   `{"state": "...", "latency_ms": ..., "detail": "..."}`.
2. Wire it into `poll_once()` in `backend/main.py`.
3. Reference it from a node's `monitor: {type: x, ...}`.

## Roadmap

- [ ] History / sparklines per node (latency over time)
- [ ] Alerting (webhook / ntfy / Telegram on state change)
- [ ] SNMP poller for switch port status
- [ ] Auto-discovery seed from `tailscale status`
- [ ] Config editor in the UI
- [ ] Prometheus `/metrics` endpoint

## Contributing

PRs welcome — especially new pollers. Keep the dependency footprint small and
secrets in env vars. MIT licensed.

## License

MIT — see [LICENSE](LICENSE).
