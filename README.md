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

## What it looks like

![LuNeta map: two sites (a home and a cottage) drawn as trees with link types and speeds, and a Tailscale overlay at the bottom connecting devices across both](docs/map-preview.webp)

Each site is its own tree, laid out from the `parent` / `link` of every device.
Lines show the link type (cable, Wi-Fi, internet / 5G, Tailscale) with its
label, and the dot on each card is the live status. The full-width group at
the bottom is the Tailscale overlay, with links reaching into both sites.
Hover a device to highlight its connections; click it for details. The
map is drawn from `config.example.yaml`, plus two extra Tailscale devices.

---

## Features

- **Setup in the browser**: on first start a wizard asks a few simple
  questions (locations, internet, router, important devices, Tailscale,
  Home Assistant / TrueNAS) and draws the map. Everything can be changed
  later in **Settings**, protected by an admin password — no YAML needed
  (but the YAML file is still there if you prefer it).
- **Finds your devices**: a LAN search (ping sweep + ARP + UPnP names and
  models, no root needed, nothing leaves your network) and the list of devices
  in your tailnet — tick the ones you want and they are on the map.
- **Backup & import**: download the configuration as YAML or load one
  (older formats are converted).
- **English and Czech UI** with a language switcher; more languages are one
  JSON file each.
- **Trees that lay themselves out**: every device says where it is plugged in
  (`parent`) and how (`link`) — rows are derived, nothing to arrange by hand.
- **Live status** via pluggable checks — no agents on the monitored hosts:
  - `ping` — ICMP, or TCP-connect if you give it a `port`
  - `http` — HTTP(S) health check with latency
  - `tailscale` — reads `tailscale status --json`: online + direct-vs-relay
  - `home_assistant` — any HA entity's state via the REST API
  - `truenas` — TrueNAS CE / SCALE system API reachability + version
- **History** — every check's state and latency go to `data/history.sqlite`
  (raw for 7 days, hourly for 90); the device detail shows a sparkline and
  availability for 24 h / 7 d / 30 d.
- **Link speed** — a link shows its capacity and measured throughput
  ("1 Gbit · measured 940 Mbit") without typing it: the negotiated rate of the
  LuNeta machine's own NIC / Wi-Fi, the router's WAN traffic over UPnP IGD, a
  "Measure connection" test from any browser, and a rough ping-based estimate
  as a fallback; optionally switch ports over SNMP (speed and traffic), the
  NAS NIC through the TrueNAS API, and iperf3 to devices running a server.
  Lines with live traffic counters animate by real traffic. A speed typed in
  the link label always wins. Runtime values live in `data/links.json`.
- **Secrets stay out of config** — credentials live in `data/secrets.yaml`
  (mode 600) or env vars, so `config.yaml` is safe to share or screenshot.
- **Single container**, `docker compose up`.

## Quick start

```bash
git clone https://github.com/oskar-stierand/LuNeta.git
cd LuNeta
docker compose up -d
```

Open **http://localhost:8467** — the setup wizard starts. To start from the
example instead:

```bash
mkdir -p data && cp config.example.yaml data/config.yaml   # edit to match your network
docker compose restart
```

Home Assistant / TrueNAS credentials are entered in the wizard or in
Settings → Integrations and stored in `data/secrets.yaml`. Environment
variables from `.env` (see `.env.example`) still work as a fallback.

**Forgot the admin password?** Delete `data/auth.yaml` and reload the page —
you will be asked to create a new one. The map and its configuration stay.

### Port

LuNeta listens on **8467** by default (8080 is taken by half of all homelab
apps). Change it with the `LUNETA_PORT` environment variable, and the bind
address with `LUNETA_HOST` (default `0.0.0.0`). Both the server and the
container healthcheck follow it.

- **Bridge network** (the default compose file): the port inside the
  container stays as it is; change the host side of `ports:`
  (e.g. `"9123:8467"`), or set `LUNETA_PORT` and change both sides.
- **Host network** (`network_mode: host`, needed for the LAN search): there
  is no port mapping, LuNeta listens directly on the host, so set
  `LUNETA_PORT` under `environment:`.
- **Upgrading from a version that used 8080** and want to keep your
  bookmarks? Set `LUNETA_PORT: "8080"` (and `ports: ["8080:8080"]` in bridge
  mode).

### Behind a reverse proxy (also under a subpath)

LuNeta works at the root of its own (sub)domain and under a subpath such as
`https://home.example.com/luneta/` with **no extra configuration**: the UI
loads its files and calls the API with relative URLs and routes with `#/…`,
and the backend never redirects. The proxy only has to **strip the prefix**
before passing the request on (LuNeta then sees `/api/...`, not
`/luneta/api/...`). `/luneta` without the trailing slash is fixed up in the
browser.

Caddy:

```
home.example.com {
    handle_path /luneta/* {
        reverse_proxy 192.168.1.10:8467
    }
    redir /luneta /luneta/
}
```

Nginx (also usable as a Custom Location in **Nginx Proxy Manager**: location
`/luneta/`, and in its advanced tab the `proxy_pass` line below):

```nginx
location /luneta/ {
    proxy_pass http://192.168.1.10:8467/;   # the trailing slash strips /luneta
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
}
```

Traefik (Docker labels):

```yaml
labels:
  - traefik.http.routers.luneta.rule=Host(`home.example.com`) && PathPrefix(`/luneta`)
  - traefik.http.routers.luneta.middlewares=luneta-strip
  - traefik.http.middlewares.luneta-strip.stripprefix.prefixes=/luneta
  - traefik.http.services.luneta.loadbalancer.server.port=8467
```

**Tailscale Serve** (HTTPS inside your tailnet, on the machine running LuNeta):

```bash
tailscale serve --bg --set-path /luneta http://127.0.0.1:8467
```

then open `https://<machine>.<tailnet>.ts.net/luneta/`. Tailscale Serve strips
the path itself. (Without `--set-path` LuNeta is served at the root.)

**TrueNAS:** TrueNAS apps are reached on their own port
(`http://truenas:8467/`) and do not serve subpaths themselves. For a subpath
put a reverse-proxy app (Nginx Proxy Manager, Caddy, Traefik) or Tailscale
Serve in front of LuNeta, as above.

Notes: the login cookie is `HttpOnly`, `SameSite=Strict` and uses path `/`,
so two LuNeta instances under different subpaths of the same host share one
login cookie name (log in to one at a time, or give each its own host name).
The cookie gets the `Secure` flag when LuNeta sees HTTPS; behind a TLS proxy
that means trusting the proxy's `X-Forwarded-Proto`, which uvicorn does for
proxies listed in `FORWARDED_ALLOW_IPS` (e.g. `FORWARDED_ALLOW_IPS=192.168.1.5`;
default only `127.0.0.1`, which covers Tailscale Serve on the same machine).

### Development (without Docker)

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/uvicorn backend.main:app --reload --port 8467   # backend, data in ./data
cd frontend && npm install && npm run dev                 # UI on http://localhost:5173
```

`npm run build` puts the UI into `frontend/dist`, which the backend then
serves on the same port. Any port works for uvicorn; if it is not 8467, tell
the Vite dev server where the backend is, e.g.
`LUNETA_API=http://127.0.0.1:8080 npm run dev`.

Tests: `.venv/bin/pytest` and `npm test`; translations:
`npm run check:i18n`.

## Configuration

`data/config.yaml` (format version 2). See `config.example.yaml` for a full,
commented example. The shape:

```yaml
version: 2
title: "My network"
language: en                 # default UI language: en | cs
refresh_seconds: 30

sites:                       # one tree each
  - {id: home, name: "🏠 Home"}
  - {id: vpn,  name: "Tailscale", position: bottom}   # bottom = full width

nodes:
  - id: internet
    type: internet           # picks the icon (router/switch/ap/nas/pi/server/...)
    name: Internet
    site: home               # needed only for devices without a parent
  - id: router
    type: router
    name: Main router
    parent: internet         # where it is plugged in
    link: {kind: internet, label: "1 Gbit"}   # cable | wifi | internet | tailscale
    address: 192.168.1.1
    fields: {Model: "..."}   # shown in the detail drawer
    monitor: {type: ping}    # optional; omit = static. Target = address
  - id: nas
    type: nas
    name: NAS
    parent: router
    link: {kind: cable, label: "1 Gbit"}
    monitor: {type: truenas, verify_tls: false}   # uses TrueNAS credentials

links:                       # only extra connections outside the trees
  - {a: router, b: nas, kind: tailscale}
```

Configs in the original MVP format (`groups` / `levels`, links with `k`/`l`)
are converted automatically when loaded and saved in the new format next time.

### Checks

| type | params | needs |
|------|--------|-------|
| `ping` | optional `target` (default: node `address`), `port`, `timeout` | ICMP (or TCP if `port`) reachability from the host running LuNeta |
| `http` | `url`, optional `timeout`, `max_status`, `verify_tls` | — |
| `tailscale` | optional `target` (TS IP or hostname; default: `address`) | the `tailscale` CLI: on PATH, in a standard location, or the macOS app — all are tried in turn and the first that answers is used (`TAILSCALE_BIN` is tried first). In Docker see the compose notes |
| `home_assistant` | `entity`, optional `down_states`, `verify_tls` | Home Assistant URL + token |
| `truenas` | optional `verify_tls` | TrueNAS URL + API key |

A node with **no** `monitor` is drawn as a static network element (blue dot) —
perfect for the internet uplink, dumb switches, APs, etc.

> **Where to run it:** ping/http targets must be reachable *from the machine
> running LuNeta*. Running it on an always-on box on your LAN that is also on
> your tailnet (e.g. your NAS) gives every check what it needs.

## Security

- The **map is read-only and open** to anyone who can reach LuNeta (like
  most homelab dashboards) — run it on your LAN / tailnet, not on the internet.
- **Changing anything needs the admin password**, set in the first wizard
  step. Until it is set, whoever opens LuNeta first creates it — so do the
  setup right after installing.
- Passwords are stored as scrypt hashes (`data/auth.yaml`, mode 600); sessions
  are HttpOnly, SameSite=Strict cookies, and every change also needs an
  `X-LuNeta` header (CSRF protection). Failed logins are rate-limited.
- Credentials for integrations never leave the server; the UI only shows
  whether one is set.

## Architecture

```
data/config.yaml ─► store (migrate + validate) ─► poll loop ─► checks (ping/http/tailscale/ha/truenas)
data/secrets.yaml ─┤          │                       │ every refresh_seconds
data/auth.yaml ────┘          ├─ GET /api/config      │  {state, issues, config, view}
                              ├─ GET /api/status ◄────┤  {state, reason code, params}
                              ├─ GET /api/history/{id} ◄── data/history.sqlite (SQLite, written each cycle)
                              ├─ /api/speedtest/*  browser speed test (capped) ─► data/links.json
                              │    (+ host NIC, router UPnP IGD, ping estimate → status[id].link)
                              └─ /api/admin/*  (session cookie) — save / import / export config,
                                                 test checks, credentials, LAN + Tailscale discovery
                                       ▲
              frontend (Svelte, frontend/dist) — draws the trees, translates reason codes
```

Statuses carry a **reason code** (`unreachable`, `tailscale_relay`, …) instead
of text; the UI translates it (`frontend/src/locales/*.json`).

## Adding a check

1. Add a monitor model in `backend/schema.py` (and to the `Monitor` union).
2. Write `async def poll_x(node, monitor, ctx)` in `backend/pollers.py`
   returning `result(state, reason, latency_ms, **params)`; register it in `POLLERS`.
3. Add translations for its reason codes to every file in `frontend/src/locales/`
   (`tests/test_i18n.py` fails otherwise).

## Roadmap

See [ROADMAP.md](ROADMAP.md). Next up: a first-run setup UI to build the
topology and monitors in the browser (no YAML editing), then packaging as a
TrueNAS app, alerting and history.

## Contributing

PRs welcome — especially new checks and translations. Keep the dependency
footprint small and credentials out of `config.yaml`. MIT licensed.

## License

MIT — see [LICENSE](LICENSE).
