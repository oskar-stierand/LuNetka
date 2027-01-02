<p align="center"><img src="frontend/public/favicon.svg" width="112" alt="LuNetka logo: a crescent moon with a small network"></p>

<h1 align="center">LuNetka</h1>

**Tailscale-aware live network topology map with monitoring.**
Set up your network in the browser (it is stored as one readable YAML file);
LuNetka draws it as a tree diagram and checks every device live (online /
down / unknown) on a schedule.

![status: MVP](https://img.shields.io/badge/status-MVP-blue) ![license: AGPL-3.0](https://img.shields.io/badge/license-AGPL--3.0-green)

Website: **[lunetka.com](https://lunetka.com)** (screenshots, install guide, Mac download).

Built for the homelab / self-hoster who wants something nicer than a flat list
of "up/down" hosts — a real topology (routers, switches, APs, the internet
uplink) with link types and speeds, that also understands a **Tailscale
overlay** sitting on top of the physical network. Click a device to see its
history, its link speed and which ports it has open and what runs on them.

> Why not Uptime Kuma / LibreNMS / Homarr? Those are great at uptime,
> SNMP discovery, or dashboards — but none of them give you a hand-shaped,
> config-driven topology tree that is Tailscale-aware and still shows live
> status. That's the gap LuNetka fills.

## What it looks like

![LuNetka map of the built-in demo network: a home site drawn as a tree with link types and speeds, the router and switch showing their ports, devices that are switched off greyed out, a Tailscale group below, and a garden camera open in the side panel with its status, a ping-based link estimate, availability and a 24-hour history with short drops](docs/map-ports.webp)

Each site is its own tree, laid out from the `parent` / `link` of every device.
Lines show the link type (copper cable, fiber, Wi-Fi, mesh, internet / 5G, Tailscale) with its
label, and the dot on each card is the live status. A router or switch with
its port count set shows its sockets ("3/4 ports"), RJ45 jacks and SFP slots
(`ports: {lan: 8, sfp: 2}`): cables end in a LAN jack or a slot,
the uplink in the WAN jack, Wi-Fi devices at the antenna. A NAS can have a port
count too; any other device shows one port for each cable in it. The full-width group at
the bottom is the Tailscale overlay, with links reaching into both sites.
Measured speeds appear on the links ("≈ 133 Mbit", "5 GHz · ≈ 46.1 Mbit"),
a device seen through Tailscale says whether the path is direct or relayed,
and a site LuNetka is not in right now shows "unknown" instead of "down".
Hover a device to highlight its connections; click it for details. The
screenshot shows the built-in demo network (see [Demo](#demo)).

---

## Features

- **Setup in the browser**: on first start a wizard asks for the language,
  the network's name and an admin password, then offers three ways in:
  **find devices** (scan the network and get a proposed map), **load a
  backup**, or **add devices by hand**. Then Tailscale (devices found on the
  LAN are paired with your tailnet devices) and Home Assistant / TrueNAS.
  Everything can be changed later in **Settings**, protected by the admin
  password — no YAML needed (but the YAML file is still there if you prefer
  it).
- **Finds your devices**: a LAN search (ping sweep + ARP + UPnP models +
  an offline MAC vendor table, no root needed, nothing leaves your network) and the list of devices in your tailnet — tick the ones you want
  and they are on the map. LuNetka warns you up front when you ask it to scan
  a network the machine it runs on cannot reach.
  Names come from, in this order: DNS, the client lists (DHCP names from UniFi
  or Home Assistant), UPnP / UniFi / TP-Link, SNMP, mDNS, NetBIOS / LLMNR, the
  model or manufacturer. LuNetka shows where a name comes from and offers the
  other ones it found; names like `ESP_3F2A1B` are used only when there is
  nothing better. mDNS also tells the type of many devices (Apple, Chromecast,
  printers, speakers). mDNS and LLMNR work only in the network LuNetka runs in.
- **Backup & import**: download the configuration as YAML or load one
  (older formats are converted).
- **16 UI languages** (English, Czech, German, Spanish, French, Italian,
  Hungarian, Dutch, Norwegian, Polish, Brazilian Portuguese, Finnish, Japanese,
  Korean, Simplified and Traditional Chinese) with a language
  switcher; another language is one JSON file.
- **Trees that lay themselves out**: every device says where it is plugged in
  (`parent`) and how (`link`) — rows are derived, nothing to arrange by hand.
- **Live status** via pluggable checks — no agents on the monitored hosts:
  - `ping` — ICMP, or TCP-connect if you give it a `port`
  - `http` — HTTP(S) health check with latency
  - `tailscale` — reads tailscaled's status (its socket or the CLI): online + direct-vs-relay;
    where the status cannot be read but the host is in the tailnet (Home Assistant), it
    pings the device's Tailscale IP instead: online or offline, without direct-vs-relay
    (the same goes for the Tailscale line of a device placed in a site)
  - `pangolin` — the Pangolin server answers, and how many of its sites are online
  - `home_assistant` — any HA entity's state via the REST API
  - `truenas` — TrueNAS CE / SCALE system API reachability + version
  - `unifi` — Ubiquiti APs, switches and gateways over the UniFi discovery
    protocol (UDP 10001, no password): model, firmware, uptime, and a reboot
    is noticed when the uptime drops
- **Alerts** — a device is reported down after N failed checks in a row
  (default 3), and back up when it recovers; a `unifi`-checked device that
  restarted is reported too (can be turned off). Channels: **ntfy**, **Telegram**,
  **Home Assistant** notifications and a generic **webhook** (JSON). Set up
  in *Settings → Alerts*, with a test message; single devices can be left out.
  When **Home Assistant** itself stops answering or refuses the token (or
  TrueNAS its key), the devices checked through it become "unknown" and you get
  one message saying how many are not being watched. Use another channel than
  Home Assistant for this: it cannot deliver the news of its own outage.
- **History** — every check's state and latency go to `data/history.sqlite`
  (raw for 7 days, hourly for 90); the device detail shows a sparkline and
  availability for 24 h / 7 d / 30 d. The **Devices** page (`#/devices`, a
  button in the header) lists every device under its location with the same
  latency-and-state chart, its availability and the latency now, for one range
  at a time; a name opens the map with that device's detail (`#/?node=<id>`,
  also usable as a link from elsewhere).
- **Link speed** — a link shows its capacity and measured throughput
  ("1 Gbit · measured 940 Mbit") without typing it: the negotiated rate of the
  LuNetka machine's own NIC / Wi-Fi, the WAN traffic of every router that answers
  over UPnP IGD (shown on the router's card and at the location's name), a
  "Measure connection" test from any browser, and a rough ping-based estimate
  as a fallback; optionally switch ports over SNMP (speed and traffic), the
  NAS NIC through the TrueNAS API, and iperf3 to devices running a server.
  Lines with live traffic counters animate by real traffic. A speed typed in
  the link label always wins. Runtime values live in `data/links.json`.
- **Open ports** — from a device's detail the admin scans its common ports
  (a few seconds) or all 1–65535 (a minute or two). For every open port
  LuNetka shows what it could find out: the service, the version a service
  announces (SSH, FTP…), the web page title, server and redirect, the TLS
  certificate (who it is for, issuer, expiry, self-signed) and known apps
  (Home Assistant, TrueNAS, Proxmox, Synology, Plex, Pi-hole, UniFi, TP-Link
  and more). Web UIs are links, and **Watch** fills in a check for that
  service. The last scan is kept in `data/ports.json`, so the next one marks
  new ports and lists closed ones. A plain TCP connect scan with no nmap and
  no root, only for private and tailnet addresses, one scan at a time.
- **AI assistant (optional, off by default)** — ask about your network in a
  side panel ("Why is the NAS offline?", "Ask AI" from a device's detail).
  It can only read: the configuration, live states, the Tailscale devices,
  and ping a device from the map; it changes nothing. Bring your own Claude
  API key from console.anthropic.com (Settings → AI assistant); Claude Haiku
  5.5 is the default model (a question costs a fraction of a cent), Sonnet
  5.5 and Opus 5.5 can be picked. Each question sends the topology, IP
  addresses and device names to Anthropic.
- **Network review** — the "Review" button (admin) runs fixed rules over the
  topology, the last check and 7 days of history: single points of failure,
  stationary devices on Wi-Fi, Tailscale over a relay, devices without a
  check, frequent outages, cables slower than their label, more cables than
  ports, sites LuNetka cannot reach. Each finding links to its devices. With
  the AI assistant on, "Explain with AI" has it explain the findings and
  suggest what to do; the rules find the problems, the AI only explains.
- **Secrets stay out of config** — credentials live in `data/secrets.yaml`
  (mode 600) or env vars, so `config.yaml` is safe to share or screenshot.
- **Demo network** — "View demo" on the wizard's first screen (or in
  *Settings → General*) shows a made-up example network with simulated live
  data, history and review findings, without touching your own setup. A
  server started with `LUNETKA_DEMO=1` shows only the demo, read-only (see
  [Demo](#demo)).
- **Single container**, `docker compose up`.

## Quick start

With Docker, the published image (`ghcr.io/oskar-stierand/lunetka`, for
amd64 and arm64):

```bash
mkdir lunetka && cd lunetka
curl -fsSLO https://raw.githubusercontent.com/oskar-stierand/lunetka/main/docker-compose.yml
docker compose up -d
```

To update later see [Updating](#updating).

(Or in a clone of this repository, `docker compose up -d --build` builds the
image from source.) On TrueNAS see [Install on TrueNAS](#install-on-truenas).

Open **http://localhost:8467** — the setup wizard starts. To start from the
example instead (it is the demo network,
[`backend/demo/config.yaml`](backend/demo/config.yaml)):

```bash
mkdir -p data
curl -fsSL -o data/config.yaml https://raw.githubusercontent.com/oskar-stierand/lunetka/main/backend/demo/config.yaml   # edit to match your network
docker compose restart
```

Home Assistant / TrueNAS credentials are entered in the wizard or in
Settings → Integrations and stored in `data/secrets.yaml`. Environment
variables still work as a fallback for values not set there: put them in a
`.env` file next to `docker-compose.yml` (it is optional and never belongs in
`config.yaml`):

```bash
HA_URL=http://homeassistant.local:8123
HA_TOKEN=          # HA → Profile → Security → Long-lived access tokens
TRUENAS_URL=http://truenas.local
TRUENAS_KEY=       # TrueNAS → API Keys
# TAILSCALE_BIN=/usr/bin/tailscale   # if tailscale is not on PATH in the container
```

### Forgot the admin password?

On the login page click **Forgot password?**
and then **Create reset code**. LuNetka has no e-mail and no cloud account, so
it proves you run the server instead: it writes a one-time code (valid
15 minutes, used once) to its own log and to `data/password-reset-code.txt`,
never to the browser. Where to find it (the page says the same for your install):

| Install | Where the code is |
|---|---|
| TrueNAS app | Apps → LuNetka → Workloads → the container's logs (View Logs), or the file in the app's data dataset |
| Docker | `docker logs lunetka` (or `docker compose logs`), or the file in the data volume |
| Mac app | menu **Show Data in Finder** → `password-reset-code.txt` |
| Home Assistant app | easier: open LuNetka from the sidebar and set a new password in **Settings → Access** (no code needed); or the app's **Log** tab |
| Run by hand | the terminal where LuNetka runs, or `./data/password-reset-code.txt` |

Enter the code and a new password: you are logged in, every other browser is
logged out, the map and its configuration stay. A request within a minute of
the last one keeps the same code, five wrong codes void it, and a restart voids
it too. (Deleting `data/auth.yaml` still works as a last resort, but then
whoever opens LuNetka first sets the new password.)

**Settings → Access** changes the password, shows until when this browser stays
logged in and logs out every other browser (for a device you lost or that was
not yours). On the login page, **Stay logged in on this device** keeps the
session for 30 days; without it the cookie ends with the browser (12 hours at most).

### Demo

Want to look before you set anything up? On the wizard's first screen (or
later in *Settings → General*) click **View demo**: the map switches to a
made-up network (a home with a switch, NAS and Wi-Fi devices, a cabin behind a
Tailscale subnet router, a few Tailscale devices) with simulated statuses,
link speeds, 30 days of history and network review findings. **Leave demo**
takes you back. Your own configuration, history and secrets are not touched:
the server computes the demo in memory, writes nothing to `data/`, sends no
alerts from it and keeps it out of `/metrics`.

To run a server that shows only the demo (a public demo page), set
`LUNETKA_DEMO=1`:

```bash
docker run -d -p 8467:8467 -e LUNETKA_DEMO=1 ghcr.io/oskar-stierand/lunetka:latest
```

It is read-only: nobody can log in, Settings, device search, checks, port
scans and the speed test are off, and it never polls or writes anything. The
AI assistant stays off unless you give it a key with `LUNETKA_DEMO_AI_KEY`;
then **every visitor** can use it (at your cost), and its tools only see the
demo data. The demo network is
[`backend/demo/config.yaml`](backend/demo/config.yaml).

### Install on TrueNAS

LuNetka is in the TrueNAS app catalog
([apps.truenas.com/catalog/lunetka](https://apps.truenas.com/catalog/lunetka/),
`community` train). Everything is done in the TrueNAS web UI.

1. **Tailscale (only if you use the TrueNAS Tailscale app).** LuNetka reads
   the tailnet status from the Tailscale app's socket, which the app shares
   only when you ask it to. In the paths below replace `tank` with the name of
   your pool:
   - *Datasets* → your pool → *Add Dataset*: name `apps`, Dataset Preset
     *Apps*, Save (skip if you already have one). Under it add one more,
     `tailscale-socket` (preset *Apps*);
   - *Apps* → *Tailscale* → *Edit* → *Storage Configuration* → *Tailscale
     Socket Storage*: Type **Host Path**, Host Path
     `/mnt/tank/apps/tailscale-socket` → *Update*.

   Anything that can open this socket can control the NAS's Tailscale node;
   LuNetka only ever reads its status. You can skip this step: Tailscale
   devices then show "unknown", everything else works.
2. **Install LuNetka.** *Apps* → *Discover Apps* → search for **LuNetka** →
   *Install*. If it is not there, refresh the catalog first (*Discover Apps* →
   *Refresh Catalog*). The defaults work; worth a look:
   - **WebUI Port**: 30688;
   - **Host Network**: leave it on (see *Why host network?* below);
   - **Data Storage**: *ixVolume* lets TrueNAS create the dataset; choose
     *Host Path* to keep the settings, password and history in a dataset of
     your own (preset *Apps*);
   - **Enable Tailscale Socket**: tick it if you did step 1 and enter the same
     Host Path.
3. **Open it.** When the app is *Running*, go to `http://<your-nas>:30688/`.
   The setup wizard starts: pick the language, name your network, set the
   admin password, then let LuNetka find your devices (or load a backup).
   Optional: to show the NAS's network card speed, add a TrueNAS API key in
   *Settings → Integrations* (create it in TrueNAS under your user menu →
   *API Keys*).

#### Custom App from YAML

The other way, for TrueNAS SCALE / Community Edition 24.10 or newer: it gives
you a new release as soon as it is out (or the `edge` image). It is a separate
app with its own data, so do not run it next to the catalog app.

1. Under the dataset `apps` (see step 1 above) add a dataset `lunetka`, preset
   *Apps*. LuNetka keeps its settings, password and history there
   (`/mnt/tank/apps/lunetka`), so they survive updates and reinstalls, and
   your snapshots cover them.
2. *Apps* → *Discover Apps* → the **⋮** menu (top right) → *Install via
   YAML*. Name: `lunetka`. Paste
   [`deploy/truenas-custom-app.yaml`](deploy/truenas-custom-app.yaml) and
   change the lines marked `CHANGE`: your pool in the two paths (delete the
   `tailscale-socket` line if you do not use Tailscale), and the port if 8467
   is taken on your NAS. *Save*.
3. Open `http://<your-nas>:8467/`.

#### Good to know

**Updates.** See [Updating](#updating).

**Is it healthy?** The app shows *Healthy* when LuNetka answers and its checks
are running; if polling gets stuck, `/api/healthz` returns 503 and the app
turns *Unhealthy*. Logs: *Apps* → `lunetka` → *Logs*.

**Why host network?** It lets LuNetka see your LAN like any other device:
the device search, the router's speed over UPnP, the NAS's real network card
speed, and knowing which network it is in all need it. If you prefer a bridge
with a port mapping, untick *Host Network* in the catalog app; the YAML's
comments show the same for the Custom App.

### Install on Home Assistant (preview)

For Home Assistant OS and Supervised installs (amd64 and aarch64). LuNetka
runs as a Home Assistant **app** (formerly "add-on") with a sidebar panel.

[![Open your Home Assistant instance and show LuNetka in the app store.](https://my.home-assistant.io/badges/supervisor_app.svg)](https://my.home-assistant.io/redirect/supervisor_app/?app=83230b16_lunetka&repository_url=https%3A%2F%2Fgithub.com%2Foskar-stierand%2FLuNetka%23home-assistant)

1. Click the button: Home Assistant asks to add the repository and opens
   LuNetka in the app store. Without the button: *Settings → Apps → Install
   app* → the **⋮** menu → *Repositories* → add
   `https://github.com/oskar-stierand/LuNetka#home-assistant` (the
   `home-assistant` branch of this repository, generated from
   [`homeassistant/`](homeassistant/)).
2. Install **LuNetka**, *Start*, turn on *Show in sidebar*.
3. Open **LuNetka** in the sidebar. You are logged in with your Home
   Assistant account (only HA administrators see the panel), so the wizard
   asks for no LuNetka password.

What is different from the other installs:

- **Home Assistant entities and notifications need no token**: LuNetka talks
  to Home Assistant through the Supervisor (`http://supervisor/core`).
- **The map is also at `http://<home-assistant>:8467`** in your network. A
  LuNetka password for that address is set in the panel under *Settings →
  Access*; until then nobody can set it from the network. The app's option
  *Access from the network* turns the address off.
- **Tailscale**: the Tailscale app keeps its socket to itself, so Tailscale
  checks show "unknown". Use ping checks on the `100.x` addresses, and
  *Accept routes* in the Tailscale app for [remote
  sites](#remote-sites-over-tailscale-subnet-router).

More in the app's documentation, [`homeassistant/lunetka/DOCS.md`](homeassistant/lunetka/DOCS.md).

### Install on Synology (experimental)

For DSM 7.2 and later with **Container Manager**, on models with a 64-bit
Intel, AMD or ARM processor. There are two ways; neither has been tried on a
Synology NAS by the project yet, so a report in
[issue #9](https://github.com/oskar-stierand/LuNetka/issues/9) is welcome.

**A project in Container Manager.** The usual way to run a compose file on
DSM:

1. In File Station create the folder `docker/lunetka`.
2. Container Manager → *Project* → *Create*: name `lunetka`, path
   `/docker/lunetka`, source *Create docker-compose.yml*, and paste:

   ```yaml
   services:
     lunetka:
       image: ghcr.io/oskar-stierand/lunetka:latest
       container_name: lunetka
       network_mode: host        # the device search needs to see your LAN
       volumes:
         - ./data:/data
       restart: unless-stopped
   ```
3. Skip the web portal step, finish, and open `http://<nas>:8467`.

To update, open the project and choose *Action → Build* after pulling the
new image under *Image*.

**A package for Package Center (testers wanted).** Each release has a
`lunetka-<version>.spk`
([latest release](https://github.com/oskar-stierand/LuNetka/releases/latest)).
Package Center → *Manual Install* → the file; DSM warns that the publisher is
unknown. The package creates the same project for you, adds LuNetka to the
main menu and removes everything again when you uninstall it. It has never
been installed on a real NAS: what to check and where to report is in
[issue #9](https://github.com/oskar-stierand/LuNetka/issues/9), its source in
[`deploy/synology/`](deploy/synology/).

### Install on UGREEN NAS (UGOS Pro)

For UGREEN NAS models that run Docker: the DXP series (Intel and AMD) and the
DH4300 Plus (ARM64). The DH2300 has no Docker. LuNetka is not in UGREEN's App
Center; it runs as a project of the **Docker** app. These steps follow
UGREEN's own description of Docker projects and have not been tried on a
UGREEN NAS by the project yet, so a note in the
[issues](https://github.com/oskar-stierand/LuNetka/issues) on how it went is
welcome.

1. App Center → install **Docker** and open it.
2. *Project* → *Create*: project name `lunetka`, keep the suggested storage
   path, and paste into the Compose editor:

   ```yaml
   services:
     lunetka:
       image: ghcr.io/oskar-stierand/lunetka:latest
       container_name: lunetka
       network_mode: host        # the device search needs to see your LAN
       volumes:
         - ./data:/data
       restart: unless-stopped
   ```
3. *Deploy*, then open `http://<nas>:8467`.

The data is in the `data` folder of the project's own folder. If the page
does not open, look at the container's *Log* in the Docker app; if the NAS
firewall is on, allow port 8467.

### Updating

Your data (`data/` or the TrueNAS dataset) is never touched by an update, and
older configurations are migrated automatically. Before a bigger jump it does
not hurt to download a backup: *Settings → General → Download configuration*.

**The daily check for a new version.** Once a day (the first time about an
hour after the start) the server downloads one small file,
`update-<install>.json`, from LuNetka's newest release on GitHub. When it names
a newer version, the change log (the bell) and *Settings → General* say so;
nothing is installed by itself. A server that is not on the newest version also
downloads the same file from the release of its own version. That second
request exists only for counting: GitHub shows the project how many times each
release file was downloaded, which tells roughly how many servers run which
version and whether they are Docker, TrueNAS, Home Assistant or Unraid installs.

What is sent: plain GET requests to github.com with the User-Agent `LuNetka`.
GitHub sees your public IP address, as with any download; the project never
does, it only sees the counters. No install identifier and nothing about your
network is sent. Turn it off in *Settings → General → New versions*
(`update_check: false` in `config.yaml`). It never runs in the demo or in a
build that is not a release, and the Mac app has its own updater instead. The
code is `backend/updates.py`.

**Which image tag.** The image is published under three kinds of tags:

| Tag | What it is |
|---|---|
| `latest` | the newest release (`vX.Y.Z`) — the default, recommended |
| `0.9.22` (any version) | exactly that release, never changes |
| `edge` | every change on `main`, built within minutes; for testing |

**Docker Compose**

```bash
docker compose pull && docker compose up -d
```

**TrueNAS, catalog app.** TrueNAS shows *Update* when the catalog has a newer
version: *Apps* → `lunetka` → *Update*. The catalog picks up new releases by
itself, some time after they come out here.

**TrueNAS, Custom App.** The YAML from [Custom App from YAML](#custom-app-from-yaml) has
`pull_policy: always`, so every start checks for a newer image: *Apps* →
`lunetka` → *Restart* (or *Edit* → *Save*; a NAS reboot does the same).
TrueNAS never shows *Update* for a Custom App. **Without `pull_policy: always`**
(an install made from an older copy of the YAML) Docker keeps the image it
pulled at install and a restart changes nothing: add the line in *Edit*, or
write a fixed version instead of `latest` (e.g. `:0.9.22`) and change it in
*Edit* to upgrade.

**What changed.** Every release tag has a GitHub release with its notes
(made from [CHANGELOG.md](CHANGELOG.md)) on the [Releases](../../releases)
page.

**Which version is running?** `/api/healthz` answers with the running version
and state:

```bash
curl http://<your-nas>:8467/api/healthz
# {"ok":true,"version":"0.9.22","state":"ready","nodes":17,...}
```

`version` is the release number, or `edge` for the `edge` image (`dev` when run
from source). If it still shows the old number after a restart, the image was
not pulled (see `pull_policy` above); a hard reload in the browser
(Cmd/Ctrl+Shift+R) makes sure the page is new too.

### Running without root

From 0.9.8 the server runs as an unprivileged user, uid/gid **568** (the
`apps` user of TrueNAS), not as root. Nothing needs to change in your
`docker-compose.yml` or TrueNAS YAML:

- The container still starts as root, but only for a moment: if anything in
  the data directory (`/data`) belongs to someone else (installs from before
  0.9.8 were created as root), it changes the owner to 568:568 once and logs
  `LuNetka: changing the owner of /data to 568:568`. Then it switches to
  568 and keeps only the `NET_RAW` capability, which `ping` needs.
- Another uid/gid: set `PUID` and `PGID` in `environment:`.
- The TrueNAS catalog app starts as root with only `NET_RAW`, `SETUID` and
  `SETGID` and drops to its *User ID* / *Group ID* (`LUNETKA_UID` /
  `LUNETKA_GID`) the same way; it changes no owners.
- If you start the container as a user yourself (`user: "568:568"`), make
  sure that user owns the data directory.
  Ping then works through unprivileged ICMP sockets: Docker allows them in
  its bridge network; with the host network the host decides
  (`sysctl net.ipv4.ping_group_range`, open on most current distributions).
  When the host does not allow it, ping checks show *ping is not allowed on
  this host* instead of marking every device as down.
- If something breaks, `LUNETKA_RUN_AS_ROOT=1` keeps the old behavior (the
  server runs as root) while you report it.

To go back to an older version after the change, nothing has to be undone:
root can read files owned by 568.

### Remote sites over Tailscale (subnet router)

A second site (a cottage, an office, family) is usually behind its own router,
so LuNetka at home cannot reach its devices: they show "unknown", and only
devices that are themselves in your tailnet or that you watch through Home
Assistant entities give a real status. A **Tailscale subnet router** at that
site fixes this: one device there offers its whole LAN to your tailnet, and
LuNetka then pings, checks and scans the remote devices directly, as if they
were at home.

Example: Home Assistant at the cottage (LAN `192.168.50.0/24`) runs the
Tailscale add-on, and LuNetka runs on TrueNAS at home (`192.168.0.0/24`).

1. **Offer the cottage LAN.** In Home Assistant: *Settings → Apps* (add-ons) →
   *Tailscale* → *Configuration* → *Advertise subnet routes*: leave the default
   (`local_subnets`, the add-on offers the LAN Home Assistant is in) or enter
   `192.168.50.0/24`. Save and restart the add-on. Any always-on device at
   the site with Tailscale works the same way (a Linux box with
   `tailscale up --advertise-routes=192.168.50.0/24`, a router with
   Tailscale, an Apple TV).
2. **Approve the route.** In the [Tailscale admin console](https://login.tailscale.com/admin/machines)
   → the Home Assistant machine → **⋯** → *Edit route settings* → tick
   `192.168.50.0/24`. Routes are not used until approved.
3. **Accept routes where LuNetka runs.** On TrueNAS: *Apps* → *Tailscale* →
   *Edit* → tick **Accept Routes** → *Update* (leave *Userspace* off: in
   userspace mode the routes do not reach the system, so the LuNetka container
   would not see them). On a Linux host: `sudo tailscale set --accept-routes`.
   Do **not** accept routes on a device that is itself in `192.168.50.0/24`.
4. **Check it.** From the NAS shell, `ping 192.168.50.1` (or any cottage
   device) should answer. In LuNetka the cottage devices turn green on their
   own addresses within a minute, and *Settings → Find devices* can now scan
   `192.168.50.0/24`. Before the route works the search warns that it cannot
   reach that network.

Good to know:

- **The two LANs must not overlap.** Two sites both on `192.168.0.0/24` cannot
  be routed; renumber one of them (usually in its router's DHCP settings).
- **What works across the route:** ping, HTTP and TCP-port checks, the device
  search (ping sweep and reverse DNS names; UPnP is not seen
  across), the open-port scan, link speed estimates. MAC addresses and vendor
  names are only seen on the local LAN, so remote devices found by the search
  have none.
- The subnet router must be on for the route to work. When it goes off after
  LuNetka has reached the site, the site's devices are reported as down and
  raise alerts: from home, that looks the same as an outage of the whole site.
- The site is "unknown" (no alerts) when LuNetka has never reached it, when
  Tailscale is stopped on LuNetka's own machine, or when that machine has moved
  to another network (a laptop on the road).
- The add-on by default translates addresses (SNAT): the cottage devices see
  the traffic coming from Home Assistant, which is fine for monitoring.

### Services published with Pangolin

[Pangolin](https://pangolin.net) publishes services from a network without open
ports: a connector (Newt) on a device there keeps a tunnel to the Pangolin server.
LuNetka can show the server, a line to each device that runs a connector with the
state of its tunnel, and in a device's detail what is published from it.

1. **Create an API key.** In Pangolin: your organization → *API Keys*. Allow only
   *List Sites* and *List Resources*.
2. **Connect it.** *Settings → Integrations → Pangolin*: the address, the
   organization's ID and the key. From Pangolin 1.29 the dashboard's address is
   enough. An older server needs its Integration API turned on; enter the address
   of that API, ending in `/v1`.
3. **Add the server to the map**: a device of type *Pangolin*, checked by *Pangolin*.
4. **Say where each connector runs.** In the settings of that device → *Advanced* →
   *Pangolin site*: pick the site (`pangolin: <site identifier>` in the config).

Good to know:

- A published service belongs to the device with the target's address. A target on
  `localhost` or with a bare container name belongs to the device that runs the
  connector; for a local site that is the Pangolin server. Anything else is listed on
  the Pangolin device as not matched.
- **The published names, domains and targets are shown only after login.** The state
  of the tunnels is public, like the rest of the map.
- Pangolin is asked at most once a minute, and only reads are made. Its private
  resources and VPN clients are not shown, and a site going offline raises no alert.

### Port

LuNetka listens on **8467** by default (8080 is taken by half of all homelab
apps). Change it with the `LUNETKA_PORT` environment variable, and the bind
address with `LUNETKA_HOST` (default `0.0.0.0`). Both the server and the
container healthcheck follow it.

- **Bridge network** (the default compose file): the port inside the
  container stays as it is; change the host side of `ports:`
  (e.g. `"9123:8467"`), or set `LUNETKA_PORT` and change both sides.
- **Host network** (`network_mode: host`, needed for the LAN search): there
  is no port mapping, LuNetka listens directly on the host, so set
  `LUNETKA_PORT` under `environment:`.
- **Upgrading from a version that used 8080** and want to keep your
  bookmarks? Set `LUNETKA_PORT: "8080"` (and `ports: ["8080:8080"]` in bridge
  mode).

### Behind a reverse proxy (also under a subpath)

LuNetka works at the root of its own (sub)domain and under a subpath such as
`https://home.example.com/lunetka/` with **no extra configuration**: the UI
loads its files and calls the API with relative URLs and routes with `#/…`,
and the backend never redirects. The proxy only has to **strip the prefix**
before passing the request on (LuNetka then sees `/api/...`, not
`/lunetka/api/...`). `/lunetka` without the trailing slash is fixed up in the
browser.

Caddy:

```
home.example.com {
    handle_path /lunetka/* {
        reverse_proxy 192.168.1.10:8467
    }
    redir /lunetka /lunetka/
}
```

Nginx (also usable as a Custom Location in **Nginx Proxy Manager**: location
`/lunetka/`, and in its advanced tab the `proxy_pass` line below):

```nginx
location /lunetka/ {
    proxy_pass http://192.168.1.10:8467/;   # the trailing slash strips /lunetka
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
}
```

Traefik (Docker labels):

```yaml
labels:
  - traefik.http.routers.lunetka.rule=Host(`home.example.com`) && PathPrefix(`/lunetka`)
  - traefik.http.routers.lunetka.middlewares=lunetka-strip
  - traefik.http.middlewares.lunetka-strip.stripprefix.prefixes=/lunetka
  - traefik.http.services.lunetka.loadbalancer.server.port=8467
```

**Tailscale Serve** (HTTPS inside your tailnet, on the machine running LuNetka):

```bash
tailscale serve --bg --set-path /lunetka http://127.0.0.1:8467
```

then open `https://<machine>.<tailnet>.ts.net/lunetka/`. Tailscale Serve strips
the path itself. (Without `--set-path` LuNetka is served at the root.)

**TrueNAS:** TrueNAS apps are reached on their own port
(`http://truenas:30688/`, the Custom App on 8467) and do not serve subpaths themselves. For a subpath
put a reverse-proxy app (Nginx Proxy Manager, Caddy, Traefik) or Tailscale
Serve in front of LuNetka, as above.

**Your own domain and the Host check.** LuNetka answers only under names a
stranger cannot point at it (see [Security](#security)). A domain of yours is
not one of them, so the first time you open LuNetka through the proxy it shows
"This address is new to LuNetka" with the login form: **log in once as the
administrator** and the name is remembered (in `data/hosts.json`) for everyone,
including visitors who only look at the map. If you were logged in under that
name before updating, nothing shows at all. To allow names ahead of time, set
`LUNETKA_ALLOWED_HOSTS` (comma separated, `*.example.com` for all subdomains,
`*` to turn the check off):

```yaml
environment:
  LUNETKA_ALLOWED_HOSTS: "home.example.com"
```

A fresh install has no password to log in with, so run the first setup under
the machine's IP address, or set the variable first. A proxy that passes its
own upstream address as `Host` (Nginx without `proxy_set_header Host`) needs
none of this.

Notes: the login cookie is `HttpOnly`, `SameSite=Strict` and uses path `/`,
so two LuNetka instances under different subpaths of the same host share one
login cookie name (log in to one at a time, or give each its own host name).
The cookie gets the `Secure` flag when LuNetka sees HTTPS; behind a TLS proxy
that means trusting the proxy's `X-Forwarded-Proto`, which uvicorn does for
proxies listed in `FORWARDED_ALLOW_IPS` (e.g. `FORWARDED_ALLOW_IPS=192.168.1.5`;
default only `127.0.0.1`, which covers Tailscale Serve on the same machine).

### Prometheus metrics

LuNetka can serve `/metrics` in the Prometheus text format. It is **off**
until you turn it on in *Settings → Integrations → Prometheus metrics*; while off,
`/metrics` answers 404. You can set a **bearer token** there (or let LuNetka
generate one): it is stored in `secrets.yaml` and never shown again, so copy
it into Prometheus when you save it. Without a token `/metrics` is as public
as the map.

What it reports (per-device labels `node`, `name`, `site`, `type`, `monitor`):

| Metric | Meaning |
|---|---|
| `lunetka_node_up` | 1 online, 0 down; no sample while the state is unknown |
| `lunetka_node_state{state}` | `online` / `down` / `unknown`, the current one is 1 |
| `lunetka_node_latency_seconds` | latency of the last check |
| `lunetka_link_speed_bits_per_second{source}` | negotiated uplink rate (SNMP switch port, router WAN over UPnP, NIC, TrueNAS) |
| `lunetka_link_traffic_bits_per_second{direction,source}` | current traffic (`rx` = towards the device) from SNMP or UPnP counters |
| `lunetka_link_measured_bits_per_second{direction,source}` | last speed test (browser or iperf3), plus `lunetka_link_measured_timestamp_seconds` |
| `lunetka_polls_total`, `lunetka_poll_errors_total`, `lunetka_poll_duration_seconds` | poll cycles, failed cycles, the last cycle's duration |
| `lunetka_last_poll_timestamp_seconds`, `lunetka_last_poll_age_seconds` | when the last cycle finished (all devices are checked together) |
| `lunetka_build_info{version}`, `lunetka_config_ready`, `lunetka_nodes`, `lunetka_start_time_seconds` | the instance itself |

Devices without a check have no `lunetka_node_*` series, only link values.
A scrape only reads what the last poll cycle found; it never runs a check.

Sample `prometheus.yml` (the box in Settings shows one filled in with your
address):

```yaml
scrape_configs:
  - job_name: lunetka
    metrics_path: /metrics
    authorization:            # only with a token
      type: Bearer
      credentials_file: /etc/prometheus/lunetka.token
    static_configs:
      - targets: ['truenas:8467']
```

Behind a reverse proxy under a subpath, scrape through the proxy with the
prefix, e.g. `scheme: https`, `metrics_path: /lunetka/metrics`,
`targets: ['home.example.com']`; the proxy strips `/lunetka` as for the UI and
LuNetka needs no extra setting. The proxy must pass the `Authorization` header
on (Caddy, Nginx, Traefik and Tailscale Serve do by default). Prometheus
scrapes every 15 s by default; LuNetka's values only change once per check
interval (*Settings → General*), so `scrape_interval` equal to that is enough.

### Development (without Docker)

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/uvicorn backend.main:app --reload --port 8467   # backend, data in ./data
cd frontend && npm install && npm run dev                 # UI on http://localhost:5173
```

`npm run build` puts the UI into `frontend/dist`, which the backend then
serves on the same port. Any port works for uvicorn; if it is not 8467, tell
the Vite dev server where the backend is, e.g.
`LUNETKA_API=http://127.0.0.1:8080 npm run dev`.

Tests: `.venv/bin/pytest` and `npm test`; translations:
`npm run check:i18n`.

### macOS app (preview)

A native app for Apple silicon Macs with macOS 13 or newer: the map in its own
window, the network state in the menu bar, Python and everything else inside
the app. A preview `.dmg` (not signed by Apple yet) can be downloaded from
[lunetka.com](https://lunetka.com), or build it yourself:

```bash
macos/build.sh        # → build/LuNetka.app and build/LuNetka-<version>.dmg
```

The build needs the Command Line Tools (`xcode-select --install`) and Node; Xcode
is not needed. Data lives in `~/Library/Application Support/LuNetka`. An app
built on another Mac is blocked by Gatekeeper: right-click it → **Open**, or
System Settings → Privacy & Security → **Open Anyway**. Details:
[docs/macos-app.md](docs/macos-app.md).

The app updates itself (menu bar → **Check for Updates…**). Everyday updates
replace only LuNetka's own code, about 1 MB, signed and checked. A version
that does not start is rolled back. Two channels: **Stable** (release tags)
and **Development** (builds of `main`).

## Configuration

`data/config.yaml` (format version 2). See [`backend/demo/config.yaml`](backend/demo/config.yaml) for a full,
commented example. The shape:

```yaml
version: 2
title: "My network"
language: en                 # default UI language: en cs de es fr it hu nl nb pl pt fi ja ko zh zh-TW
refresh_seconds: 30
absent_days: 14              # optional; ask about a device out of the network for so long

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
    link: {kind: internet, label: "1 Gbit"}   # cable | wifi | internet | virtual | tailscale
    address: 192.168.1.1
    fields: {Model: "..."}   # shown in the detail drawer
    monitor: {type: ping}    # optional; omit = static. Target = address
    always_on: true          # optional; report low availability? Default by type, see below
    dynamic_ip: false        # optional; follow the device to a new address? Default by type, see below
    may_leave: false         # optional; does it leave the network (a phone)? Default by type, see below
  - id: nas
    type: nas
    name: NAS
    parent: router
    link: {kind: cable, label: "1 Gbit"}
    monitor: {type: truenas, verify_tls: false}   # uses TrueNAS credentials

links:                       # only extra connections outside the trees
  - {a: router, b: nas, kind: tailscale}
```

**Always on.** The review reports low availability (under 99 % over 7 days) and
repeated outages only for devices that should run all the time. By default that
is network gear, NAS, servers, Raspberry Pi and smart-home hubs. Computers,
phones, TVs, speakers, printers, appliances and devices of type "Other" (cameras, plugs…)
are not reported until you tick **Should run all the time** in the device's
settings (`always_on: true`); `always_on: false` turns it off for the others.
Outage alerts are separate and do not depend on it.

**Wiring on the map.** Logged in, press **Wiring** at the bottom of the map. The cables hang
loose and can be plugged elsewhere: drag a device or a plug to a free port or another
device, or drag from a free port to a device. You can also tap one and then the other.
To take a cable out, pull its plug and let go over empty space, or tap the cable and press
**Unplug**. Each change is saved at once and can be undone. A device plugged into another location
stays in its own unless you move it there with the button that appears.

**Virtual machines and containers.** One with an IP address of its own (a VM, a Docker
container on a macvlan / ipvlan network) is a device of type *Virtual machine* or
*Container*, connected to the device it runs on. The connection is then *runs on it*
(`link: {kind: virtual}`): it takes no network port of the host. The device search
recognizes most of them by the MAC address (KVM / Unraid, Proxmox, VMware, VirtualBox,
Hyper-V, Xen, Docker up to version 27), but not one that shares the MAC address of its
host (ipvlan); on which host they run is up to you. A container
that shares the address of its host needs no device of its own.

**Mesh Wi-Fi.** Connect each mesh node to the main router (or to the switch or node it
hangs on) and tick **Mesh node** in its settings:
`link: {kind: wifi, mesh: true}`, or `kind: cable` for a wired backhaul. It works with any
brand, for devices of type router or access point. The map marks the nodes "MESH" (filled
in on the main router above them) and draws a Wi-Fi backhaul with a line of its own. A node is not
taken for a second gateway: found devices are not offered a place behind it only because it is
a router. LuNetka does not ask the mesh which node a phone is on: phones roam, and the map shows
them where you connected them.

**DHCP server.** Tick **DHCP server** in the settings of the device that hands out
the IP addresses (`dhcp: true`, usually the router). The map marks it "DHCP" and, when
you are logged in, its detail has **Find devices in its network**: a search of the
/24 network it is in. LuNetka does not ask the server for its list of leases and does
not check that it works.

**Changing addresses (DHCP).** LuNetka recognizes a device by its MAC address.
When a device on a private IPv4 address stops answering, it is looked for by its
MAC address in the ARP cache and the client lists, and in the network LuNetka
itself is in also with a quick sweep (at most every 10 minutes).

- **Phones and laptops** are followed: they are checked at the new address, which
  is kept in `data/addresses.json`. The config does not change. For another device
  tick **The address changes (DHCP)** in its settings (`dynamic_ip: true`);
  `dynamic_ip: false` turns it off.
- **Other devices** are not changed without you: a "!" appears on the map, and the
  change log and the device detail offer **Update** or **Dismiss**.
- When **another device** answers at the address, the state is "unknown" instead of
  a false "online". If it is the same device with a new MAC address, confirm it in
  the detail.

This needs a known MAC address: from the config, or learned while the device
answers in LuNetka's own network. In other networks (over a VPN) a new address is
found only through a client list.

**Devices that leave the network.** A phone that is out is not an outage. Phones
and laptops that do not answer are shown as "not in the network" after 5 minutes:
no alert, and the time does not count into the availability. For another device
tick **Leaves the network** in its settings (`may_leave: true`; `false` turns it
off).

- A phone that is off, or broken, looks the same from the network.
- When a client list (UniFi, Home Assistant, a switch) shows the device, it is
  online. When the access point or router it hangs on is down, the state is unknown.
- After 14 days (`absent_days`, Settings → General) the change log asks whether to
  keep the device on the map.
- When the device was last seen is shown only after login. The history chart is
  public like the map, so it can still be read from there.

Configs in the original MVP format (`groups` / `levels`, links with `k`/`l`)
are converted automatically when loaded and saved in the new format next time.

### Checks

| type | params | needs |
|------|--------|-------|
| `ping` | optional `target` (default: node `address`), `port`, `timeout` | ICMP (or TCP if `port`) reachability from the host running LuNetka |
| `http` | `url`, optional `timeout`, `max_status`, `verify_tls` | — |
| `tailscale` | optional `target` (TS IP or hostname; default: `address`) | tailscaled's socket (`TAILSCALE_SOCKET`, then `/var/run/tailscale/tailscaled.sock`), or the `tailscale` CLI: `TAILSCALE_BIN`, on PATH, in a standard location, or the macOS app; the first that answers is used. In Docker mount the socket directory (compose notes, TrueNAS guide) |
| `home_assistant` | `entity`, optional `down_states` (default `unavailable`, `unknown`, `off`, `none`), `verify_tls` | Home Assistant URL + token |
| `truenas` | optional `verify_tls` | TrueNAS URL + API key |
| `pangolin` | — | Pangolin URL, organization ID + API key ([how to](#services-published-with-pangolin)) |

A node with **no** `monitor` is drawn as a static network element (blue dot) —
perfect for the internet uplink, dumb switches, APs, etc.

> **Where to run it:** ping/http targets must be reachable *from the machine
> running LuNetka*. Running it on an always-on box on your LAN that is also on
> your tailnet (e.g. your NAS) gives every check what it needs.

## Security

- The **map is read-only and open** to anyone who can reach LuNetka (like
  most homelab dashboards) — run it on your LAN / tailnet, not on the internet.
- **Changing anything needs the admin password**, set in the first wizard
  step. Until it is set, whoever opens LuNetka first creates it — so do the
  setup right after installing.
- Passwords are stored as scrypt hashes (`data/auth.yaml`, mode 600); sessions
  are HttpOnly, SameSite=Strict cookies, and every change also needs an
  `X-LuNetka` header (CSRF protection). Failed logins are rate-limited.
- **The `Host` header is checked** against DNS rebinding (a foreign web page
  that reaches LuNetka in your LAN under a forged DNS name, reads the map and,
  before a password exists, sets one). Answered as always: any IP address,
  `localhost`, names without a dot (`truenas`), `*.local`, `*.lan`,
  `*.home.arpa`, `*.internal`, `*.ts.net` and similar local suffixes, the Home
  Assistant sidebar, names in `LUNETKA_ALLOWED_HOSTS`, and names under which an
  administrator has logged in. Under any other name only the login page and
  `/api/healthz` answer; the rest is refused with `403 unknown_host`. See
  [Behind a reverse proxy](#behind-a-reverse-proxy-also-under-a-subpath).
- A forgotten password is reset with a one-time code that only the server's own
  log (and its data folder) shows, so only someone who can reach the server can
  use it; see [Forgot the admin password?](#forgot-the-admin-password).
- Credentials for integrations never leave the server; the UI only shows
  whether one is set.
- **What the server sends out on its own:** one daily check for a new version
  at github.com, which can be turned off; see [Updating](#updating). Everything
  else that leaves your network is something you set up (alert channels, the
  AI assistant, the integrations' own addresses).
- **The server does not run as root.** The image starts as root only to give
  the data directory to uid/gid 568 (TrueNAS's `apps`; change with `PUID` /
  `PGID`), then drops to that user and keeps a single capability, `NET_RAW`,
  for ping. The TrueNAS catalog app does the same. See
  [Running without root](#running-without-root).
- `/metrics` (Prometheus) is off until enabled; with a bearer token set it
  answers 401 to any request without it. The token lives in `secrets.yaml`.
- The AI assistant (if you turn it on) is for the logged-in admin only. Names
  of devices come from the network, so it treats them as data, has only fixed
  read-only tools, and its answers are shown as escaped text.

## Architecture

```
data/config.yaml ─► store (migrate + validate) ─► poll loop ─► checks (ping/http/tailscale/ha/truenas)
data/secrets.yaml ─┤          │                       │ every refresh_seconds
data/auth.yaml ────┘          ├─ GET /api/config      │  {state, issues, config, view}
                              ├─ GET /api/status ◄────┤  {state, reason code, params}
                              ├─ GET /api/history/{id} ◄── data/history.sqlite (SQLite, written each cycle)
                              ├─ /api/speedtest/*  browser speed test (capped) ─► data/links.json
                              │    (+ host NIC, router UPnP IGD, ping estimate → status[id].link)
                              ├─ /metrics  Prometheus (off by default, optional bearer token)
                              └─ /api/admin/*  (session cookie) — save / import / export config,
                                                 test checks, credentials, LAN + Tailscale discovery,
                                                 open-port scan of a device ─► data/ports.json,
                                                 AI assistant (Anthropic API, read-only tools)
   alerts: state changes after N failures ─► ntfy / Telegram / Home Assistant / webhook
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

See [docs/ROADMAP.md](docs/ROADMAP.md) (in Czech). Done: setup in the browser, device
discovery and device search from client lists, TrueNAS app, alerts, history,
link speeds, open ports, the network change log, the Devices page, the AI
assistant (read-only, with config change proposals you confirm), the network
review, repeated outages, the weekly summary, Prometheus metrics and the demo
network, and the app in the TrueNAS catalog. In progress: the macOS app (an
unsigned preview, downloadable from the website) and the Home Assistant app
(preview).

## Contributing

PRs welcome — especially new checks and translations. Keep the dependency
footprint small and credentials out of `config.yaml`. See
[CONTRIBUTING.md](CONTRIBUTING.md) for what a pull request needs.

Contributors agree to a short [Contributor License Agreement](CLA.md) with a
comment in their first pull request: you keep your copyright, and LuNetka with
your work in it stays available under AGPL-3.0-or-later.

## License

Copyright (C) 2026 Oskar Stierand

LuNetka is free software: you can redistribute it and/or modify it under the
terms of the GNU Affero General Public License as published by the Free
Software Foundation, either version 3 of the License, or (at your option) any
later version. It is distributed in the hope that it will be useful, but
WITHOUT ANY WARRANTY; without even the implied warranty of MERCHANTABILITY or
FITNESS FOR A PARTICULAR PURPOSE. See [LICENSE](LICENSE) for the full text.

In short: you may use, study, change and share LuNetka, also commercially.
If you distribute it, or let people use a modified version over a network, you
must offer them the complete source code of your version under the same
license.

Versions released before 2026-12-19 (up to and including 0.9.7) were published
under the MIT License.
