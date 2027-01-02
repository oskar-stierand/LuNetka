# Changelog: LuNetka

This file is the project's memory. It records **what** was built, **when** and
**why**, in enough detail that anyone, human or AI model, can understand the
context and history of LuNetka without reading the whole git log or the
conversations that produced it.

**Rules for writing it** (also in `CLAUDE.md`):
- Every commit adds an entry at the top: date and time (local time, Europe/Prague),
  short commit hash, what changed, and **why** (the reason or decision behind it).
- Write down decisions and their alternatives ("chose X instead of Y because…"),
  known limitations, and what was verified and what was not.
- Fill in the commit hash only after the commit (in the next commit, or with
  `git commit --amend` before pushing). Until then use `(this commit)`.
- Newest at the top. The language of the entries is English (like the code);
  Czech UI texts are quoted as they are.

---

## Project overview (read this first)

**LuNetka** is a self-hosted live map of a home network. It draws a topology tree
(internet → router → switch / AP → devices) for one or more locations, plus a
**Tailscale** group, and shows live status for each device (ping, HTTP, Tailscale,
Home Assistant entity, TrueNAS API). Target user: a homelab owner. Target
deployment: a 24/7 **TrueNAS app** (Docker); see `docs/ROADMAP.md`.

**Goal of the product:** after installation the user opens the browser, a
simple wizard asks a few basic questions (in English or Czech) and the map is
ready, with no YAML editing. Everything can then be changed in Settings.

**Stack:**
- Backend: Python 3.12, FastAPI, Pydantic v2, httpx, PyYAML.
- Frontend: Svelte 5 (runes) + Vite, no UI library, hash routing (`#/`,
  `#/settings`, `#/login`, `#/log`, `#/devices`, `#/?node=<id>`), i18n catalogs `frontend/src/locales/{en,cs}.json`.
- Packaging: multi-stage Dockerfile (node build → python slim), `docker-compose.yml`,
  data in a `DATA_DIR` volume (`/data`). The server runs as uid/gid 568, not
  root (`deploy/docker-entrypoint.sh`); the TrueNAS catalog app is in
  `deploy/truenas-catalog/`. A native macOS app (Swift shell + bundled Python)
  is built by `macos/build.sh`, see `docs/macos-app.md`.
- CI (GitHub Actions): pytest, `npm test`, `npm run check:i18n`, frontend build,
  docker build.

**Map of the code:**

| Path | Purpose |
|---|---|
| `backend/schema.py` | Config v2 model (sites, nodes with parent + link, extra links, monitors as a discriminated union), semantic validation → translatable `Issue` codes |
| `backend/migrate.py` | v1 (groups/levels) → v2 conversion on load |
| `backend/layout.py` | `build_view(cfg)`: derives levels of each site's tree and the edges for the frontend |
| `backend/store.py` | `DATA_DIR` storage: `config.yaml`, `secrets.yaml` (mode 600), atomic writes + `.bak`; env fallback for secrets |
| `backend/pollers.py` | Checks (ping/TCP, http, tailscale, home_assistant, truenas, unifi) → `{state, reason, params, latency_ms}`; `TailscaleCache` (CLI discovery, `status --json`) |
| `backend/pangolin.py` | Pangolin: its sites and published resources over the Integration API (`PangolinCache`), matched to the devices → `status[id].pangolin`; `public_status` keeps the resources from visitors who are not logged in |
| `backend/history.py` | Status history in `<DATA_DIR>/history.sqlite`: raw samples (7 d) + hourly aggregates (90 d) + events (reboots, 90 d) + the change log (`changes`, 90 d / 10 000 rows), written off the event loop; series, availability and last reboot for `/api/history/{id}` |
| `backend/netlog.py` | Network change log (the bell): entries from the alerts' `Tracker(log_all=True)` (down / up / reboot), config diffs before/after a save (with the UI source) and manual port-scan changes; `/api/admin/changes` |
| `backend/reboots.py` | Reboot detection for `unifi` checks: the uptime dropped between two replies (not after an announced outage) → `status[id]["reboot"]` for alerts and history |
| `backend/linkspeed.py` | Link speed per node uplink: host NIC rate (macOS/Linux parsers), router WAN + traffic over UPnP IGD, ping-slope estimate; `<DATA_DIR>/links.json`; attached to `/api/status` as `status[id].link` |
| `backend/snmp.py` | Minimal SNMP v2c client (GET/GETNEXT, BER) on the standard library; IF-MIB port speed / status / octet counters |
| `backend/metrics.py` | Prometheus `/metrics` (off until enabled, optional bearer token): hand-written text exposition from the in-memory statuses, link view and poll counters |
| `backend/speedtest.py` | Browser speed test ("Změřit spojení"): tokens, concurrency/cooldown/byte/time caps, download stream and timed upload |
| `backend/auth.py` | Admin password (scrypt), signed session cookie (30 days or a browser session), "log out other browsers", one-time reset codes for a forgotten password (memory only, shown only in the server log and `DATA_DIR/password-reset-code.txt`), login throttling |
| `backend/assistant.py` | AI assistant (phase 6): read tools + `propose_changes`, the streamed tool loop over the Anthropic API, in-memory conversations; `/api/admin/assistant/chat`, `/api/admin/assistant/proposals/{id}` |
| `backend/outages.py` | Repeated outages (phase 6): outage episodes and reboots from the change log, the rules (≥3 own outages in 7 days, a time-of-day pattern, devices behind a common parent that stayed up, repeated reboots); merged into the review, the drawer, the change-log badge and the summary; `/api/admin/outages[/{id}]` |
| `backend/updates.py` | The daily check for a newer release on GitHub (`update-<install>.json`), the `update_available` change log entry and what it sends; state in `<DATA_DIR>/update.json`; `/api/admin/update` |
| `backend/weekly.py` | Weekly summary (phase 6): facts of a week from the history and the change log, one Claude Haiku 5.5 call that writes the text, alert-channel delivery, `<DATA_DIR>/summaries.json` (last 12), the Monday 7:00 scheduler; `/api/admin/summaries[/{id}[/text]]` |
| `backend/proposals.py` | AI config change proposals: structured operations applied to a copy of the config, validated by the schema, diff + review warnings, in-memory store per conversation (never writes) |
| `backend/portscan.py` | Open-port scan of one device from the drawer (asyncio TCP connect, banners, HTTP title/server/realm, TLS certificate, known-app codes); last scan per device in `<DATA_DIR>/ports.json` with new/closed ports |
| `backend/macs.py` | MAC address per node for the drawer: `Node.mac` from the config, else what the ARP cache saw (memory only), with the OUI vendor → `status[id].mac` |
| `backend/oui.py`, `oui.tsv.gz` | Offline MAC-vendor lookup from the IEEE MA-L registry; `backend/update_oui.py` rebuilds the table (run by hand, kept out of the image) |
| `backend/absence.py` | Phones and laptops that leave the network: "not in the network" instead of an outage, a question after 14 days; keeps `<DATA_DIR>/absence.json` |
| `backend/addresses.py` | Devices whose IP address changes: recognized by MAC, looked for when they stop answering, followed (phones, laptops) or offered to the user; keeps `<DATA_DIR>/addresses.json` |
| `backend/names.py` | Names of found devices: the order of the sources, made-up names last; mDNS, LLMNR, NetBIOS and SNMP sysName probes |
| `backend/discovery.py` | LAN scan (ping sweep + ARP + UPnP/SSDP + reverse DNS + ports → type guess), can this host see a subnet (`subnet_reach`), Tailscale device list |
| `backend/clients.py` | Client lists for the device search, read only: SNMP (switch MAC → port table, LLDP, router ARP), UniFi Controller (classic API with an account, official API with a key), Home Assistant router trackers; `ClientLists` cache refreshed every 15 min |
| `backend/parents.py` | Suggested parent of each found device from the client lists, the map and the scan: confidence (strong / medium / weak / guess) + reason code + port / socket |
| `frontend/src/components/Logo.svelte` | The LuNetka mark (same drawing as `frontend/public/favicon.svg`) |
| `backend/presence.py` | Corrections for where LuNetka runs: this machine is online, ping over Tailscale as a fallback, a site this machine has left is "unknown"; remembers in `<DATA_DIR>/reached.json` from which networks each site was last reached |
| `backend/tailnet.py` | Tailscale layer: which physical devices are in the tailnet (`overlay` → `status[id].tailscale`), pairing devices with tailnet devices (`pair`: Settings' `matches`, the wizard's `wizard_pairs`) |
| `backend/hosts.py` | The `Host` header check against DNS rebinding: which names are answered (addresses, local names, `LUNETKA_ALLOWED_HOSTS`, names an admin has logged in under, kept in `<DATA_DIR>/hosts.json`); under any other name only the login |
| `backend/demo/` | Demo mode: the fictional network (`config.yaml`, also the example config the README points to) and `DemoRuntime`, a deterministic simulation of statuses, links and history served under `/api/demo/*` or, with `LUNETKA_DEMO=1`, as the whole server |
| `backend/main.py` | FastAPI app: public `/api/config`, `/api/status`, `/api/history/{id}`, `/api/healthz`, `/api/auth`; setup/login; `/api/admin/*`; poll loop (`Runtime`); serves the built frontend |
| `frontend/src/App.svelte` | Screen routing: loading / wizard / login / settings / map / error |
| `frontend/src/components/setup/*` | First-run wizard |
| `frontend/src/components/settings/*` | Settings editor (devices, sites, links, general + backup, integrations, password) |
| `frontend/src/components/discover/*` | LAN scan, client lists, the review grouped by suggested parent (`FoundReview`), Tailscale list (reused by the wizard and Settings) |
| `frontend/src/lib/*` | API client, i18n, pure helpers (`wizard.js`, `editing.js`, `discover.js`, `tailnet.js`, `flow.js`, `ids.js`, `history.js`, `ports.js`, `sites.js` location cards, `sockets.js` ports on the cards, `links.js` link looks (copper / fiber / …), `route.js` lines around the cards, `wiring.js` + `rope.js` the wiring mode and its hanging cables, `access.js` login / reset-code helpers, `mac.js`, `rename.js`, `proposals.js` AI change cards and draft loading, `zoom.js` map zoom and pan, `netlog.js` change log read/unread, filters, day groups, folding, `summary.js` weekly summary tiles and notes, `devices.js` the device list's groups, deep link and request queue) tested with `node --test` |
| `website/`, `tools/website/` | The site `lunetka.com` in 16 languages: static pages generated from `page.html` + `strings/<lang>.json` by `build.py`, checked by `check.py` (also in pytest); `shots.mjs` + `demo_server.py` retake the screenshots per language (see `website/README.md`) |
| `tools/traffic_log.py`, `tools/traffic_report.py` | GitHub traffic and release-file download counters kept in the git-ignored `stats/` (run daily by a launchd agent on the owner's Mac); the report turns them into running servers a day by install kind and version |
| `tools/release_notes.py` | GitHub release text of a `v*` tag from `CHANGELOG.md` (the version entry's summary + every entry title since the previous tag), used by `release.yml` and `macos.yml` |
| `macos/` | The macOS app: Swift/AppKit shell (`Sources/LuNetka`: map window, menu-bar extra, backend supervision, data import), `launcher.py` (uvicorn + parent watchdog), `build.sh` (bundled Python 3.12 and iperf3, checks, signing, `.dmg`), icons and en/cs strings |
| `tests/` | pytest: config, store, pollers, API, auth, admin API, discovery, history, i18n coverage |

**Principles that hold throughout:**
- The backend never sends human-readable text. It sends **codes**
  (`reason` for statuses, `Issue.code` for validation) with params, and the
  frontend translates them. `tests/test_i18n.py` checks that every code has a
  translation in every language.
- Secrets (HA token, TrueNAS key) stay on the server; the UI only sees
  "is set / is not set".
- The map is public and read-only; every change needs the admin password plus
  the `X-LuNetka: 1` header (CSRF).
- No extra dependencies when the standard library is enough (scrypt, SSDP,
  ARP), so the image stays small and needs no root.
- Commits and pushes happen only when the user asks for them.


## 2027-01-02 19:35: Rockstor: the Rock-on is submitted to the registry (this commit)

**What.** The Rock-on went to `rockstor/rockon-registry` at the author's request: issue
561 "add LuNetka" and pull request 562 (`lunetka.json` plus a line in `root.json`), from
the fork `oskar-stierand/rockon-registry`, branch `561-add-LuNetka`.
`deploy/rockstor/README.md` now links both and no longer gives the wrong place in
`root.json`.

**Why.** The README said the line belongs between `linkwarden` and `luanti`; "luanti"
sorts before "lunetka", so it belongs after `luanti`. The same slip was in the first
commit of the fork's branch and was amended before the branch was pushed. The pull
request text says what the test did not cover (the package instead of the installer
image, the API instead of clicks in the Web-UI, no amd64, no `rockon-validator`) and that
an AI assistant prepared and tested it: a reviewer who finds that out later trusts the
rest less.

**Verified.** The pull request is open and mergeable, has the two files and closes issue
561; `root.json` in the branch is sorted. pytest 978, `npm test` 316/0, `check:i18n`
clean, build OK.

**Limitations.** Review is one maintainer's; earlier submissions took from days to about
six weeks. The fork's clone is in `~/Downloads/rockon-registry` for changes he may ask for.

## 2027-01-02 19:21: Rockstor: a Rock-on profile, tested on Rockstor 5.5.6 (`16a843f`)

**What.** `deploy/rockstor/lunetka.json` is a Rock-on profile in the format of
`rockstor/rockon-registry`: the image from ghcr.io, `--net host`, one Share at `/data`,
the Web-UI button on port 8467 (`[must be 8467]`), no environment fields.
`deploy/rockstor/README.md` says what it sets, how to use it today as a local Rock-on
(`/opt/rockstor/rockons-metastore/`), what was tested and how a submission goes.
`tests/test_rockstor_rockon.py` guards the format norms (last paragraph of the
description, bracketed labels, 2-space indent).

**Why.** Rockstor was the next catalog from the research with no popularity or age gate
that could be tested end to end without owning hardware. The profile follows the
NetAlertX Rock-on, the registry's precedent for a LAN scanner on the host network. No
environment fields: the Rock-on form has no defaults, so every field is one the user must
fill, and LuNetka's defaults (port 8467, uid/gid 568) are right as they are; the entrypoint
chowns the Share itself, so no owner has to be set in Rockstor. No `cap_add`: Docker's
default set has `NET_RAW`, which is all the entrypoint keeps.

**Verified.** In a throwaway arm64 virtual machine (deleted afterwards): Rockstor 5.5.6-0
from Rockstor's package repository on openSUSE Leap 16.1, Docker 29.7.2, LuNetka 0.9.22.
Rockstor listed the profile; install gave `installed`/`started` with host network,
`unless-stopped` and `/mnt2/lunetka-data:/data`; the server runs as 568:568 with only
`NET_RAW`; the web answers 200 on 8467; the first password was set; the device search
saw the subnet as local and found the gateway with its MAC; stop, start, a reboot and
uninstall (Share kept) behaved. pytest 978, `npm test` 316/0, `check:i18n` clean, build OK.

**Limitations.** Everything went through the API that Rockstor's Web-UI calls; the Web-UI
itself (install form, Web-UI button) was not clicked. Not Rockstor's installer image: its
first boot asks questions on the console, so the machine was plain Leap with the
`rockstor` package, which needed the root moved to btrfs and disk serial numbers faked
with a udev rule. amd64, a real LAN and the `rockon-validator` tool are not covered.
Nothing was submitted to Rockstor's registry (their rule: an issue first, then a pull
request that links it); that is the author's decision.

## 2027-01-02 18:55: Four more languages: Dutch, Brazilian Portuguese, Korean, Traditional Chinese (`2679397`)

**What.** LuNetka and lunetka.com are in 16 languages. New codes: `nl`, `pt` (Brazilian
Portuguese, shown as "Português (Brasil)"), `ko`, `zh-TW` ("中文（繁體）").
- **App:** `frontend/src/locales/{nl,pt,ko,zh-TW}.json` (all keys), registered in
  `frontend/src/lib/i18n.svelte.js` and `LANGUAGES` in `backend/schema.py`. A browser set
  to `zh-TW`, `zh-HK`, `zh-MO` or any `zh-Hant` tag gets Traditional Chinese; other
  `zh` tags keep Simplified.
- **Backend:** alert texts in `backend/alerts.py` (`TEXTS`) and the language names for the
  AI assistant and the weekly summary (`assistant.LANGUAGE_NAMES`).
- **Website:** `tools/website/strings/` and `summary/` for the four languages, pages
  `website/{nl,pt,ko,zh-TW}/`, their own screenshots in `website/img/<code>/`; the 12
  existing pages get the new languages in the switcher and `hreflang` (`pt-BR`,
  `zh-Hant`). `build.py`: `HTML_LANG` (the `/pt/` page says `lang="pt-BR"`). `check.py`
  no longer assumes two-letter codes.
- **Mac app:** native strings in `macos/Resources/{nl,pt-BR,ko,zh-Hant}.lproj`
  (menus, dialogs, updater, the Local Network prompt); `build.sh` copies every `.lproj`
  and `Info.plist.in` lists them. The app's help text about the reset code quotes the
  menu items in the same words.
- **Home Assistant app:** `translations/{nl,pt-BR,ko,zh-Hant}.yaml` (the one option).
- **Docs:** README, CONTRIBUTING, the pull request template, `docs/macos-app.md`,
  `website/README.md` say 16 languages.

**Why.** The user asked which languages were worth adding and chose these four: Brazil has
a large self-hosting community with little English, the Netherlands and Belgium are the
home of Home Assistant, Taiwan is NAS country (Synology, QNAP), and Korea complements
Japanese and Chinese. `pt` rather than `pt-BR` as the code keeps URLs and files short;
the label and `lang`/`hreflang` say it is Brazilian. `zh-TW` is a Taiwan localisation
(vocabulary, punctuation), not a character conversion of `zh`. Native Mac strings were
added for these four on the user's request; the 10 older languages other than Czech still
fall back to English there.

**Verified.** pytest 977, `npm test` 316/0, `check:i18n` clean for 15 files, build OK,
`tools/website/check.py` 16 pages OK. Each translation passed a key, placeholder and HTML
tag comparison with English. On a scratch copy the app was switched to each new language
(texts shown, no raw keys, the right `<html lang>`); the `zh-TW` and `pt` pages were
opened from a local preview. `plutil -lint` passes for the eight `.strings` files. The
screenshots were taken from the same config as in December (`tools/website/shots.mjs`).

**Limitations.**
- The translations were written by AI agents, not native speakers; only the Dutch one got
  a second read-through by its author, and only a sample was read in review.
- Menu paths of other products (Home Assistant, Synology DSM, macOS "Open Anyway") in the
  new languages are from memory, not checked on those systems.
- The Mac app was not built or started with the new `.lproj` folders.
- The new screenshots show today's app, the other twelve sets the app of 20 Dec 2026.
- The website has no language detection: a visitor picks the language in the menu.

## 2027-01-02 18:29: Website: a UGREEN NAS card and a button, in all 12 languages (`e3fc814`)

**What.** `tools/website/page.html` has a card `install-ugreen` between Synology and the
Mac app: which models it is for (DXP series, DH4300 Plus), the steps App Center → Docker →
Project → Create → Deploy, the compose text with a Copy button, a sentence that the steps
were not tried on a UGREEN NAS, and a link to the README's UGREEN section. The top row of
buttons has "UGREEN" with the "beta" tag after Synology. Four new strings (`ugreen_*`) in
each of the 12 `tools/website/strings/<lang>.json`; the badge reuses `synology_badge`
("testers wanted"). The 12 pages are rebuilt.

**Why.** The author asked for the card after the README section of the previous entry. The
compose text is on the page itself, because the steps are short enough that nobody should
have to go to GitHub for them; the README stays the longer version. The button at the top
was added without being asked, after the Synology card was missed for having none.

**Verified.** `tools/website/check.py`: 12 pages OK; pytest 977, `npm test` 316/0,
`check:i18n` clean, build OK. In the browser: the Czech page at desktop width and the
Japanese card at phone width; the copied text is the compose file with its indentation.

**Limitations.** The names of the UGOS Pro screens ("App Center", "Project", "Create",
"Deploy") are in English in every language, as UGREEN's article has them; how UGOS Pro
shows them in other languages is not known. The eleven translations were written without
a native reader. The top row now has six buttons and wraps to two rows on a wide screen;
the second row and the row on a phone were not looked at. Not on the server yet
(`lunetka-web-2027-01-02_1829.zip` on the author's Desktop).

## 2027-01-02 18:26: Website: a Synology button in the top row; README: install on UGREEN NAS (`9d48a0a`)

**What.**
- `tools/website/page.html`: the row of buttons under the first screen has "Synology"
  with the small "beta" tag, between the Home Assistant and the Mac button; it jumps to
  the Synology card. The 12 pages are rebuilt. No new strings.
- `README.md`: a section "Install on UGREEN NAS (UGOS Pro)": the Docker app from App
  Center, Project → Create, the compose file (host network, `./data`), Deploy; which
  models run Docker (DXP series, DH4300 Plus; not the DH2300).

**Why.** The Synology card added an hour earlier could only be found by scrolling; the
other ready-made installs each have a button at the top, and the author missed this one at
once. The tag is the existing "beta", because "testers wanted" does not fit into a button;
the card keeps the exact wording.
UGREEN has had an app store open to outside developers since May 2026, but it is no way
for LuNetka now: publishing needs identity and address papers and a physical UGREEN NAS
with a registered serial number, a package bundles the image as a tar file per
architecture and is reviewed for every version, its documentation discourages the host
network, and a package cannot even be installed by hand without a developer authorization
from UGREEN for that one device. With no UGREEN device on the project's side, the Docker
app's compose projects are the one usable way, so the README describes that.

**Verified.** `tools/website/check.py`: 12 pages OK; the button row looked at in the
browser on the Czech page at desktop width (one row). The previous upload is live:
lunetka.com, /cs/ and /ja/ have the Synology card. pytest 977, `npm test` 316/0,
`check:i18n` clean, build OK.

**Limitations.** The UGREEN steps follow UGREEN's own article on Docker projects and were
not tried on a UGREEN NAS; the README says so. The website has no UGREEN card. The pages
with the button are not on the server yet (`lunetka-web-2027-01-02_1825.zip` on the
author's Desktop).

## 2027-01-02 18:21: Website: a Synology card in the install section, in all 12 languages (`1387def`)

**What.** `tools/website/page.html` has a new card `install-synology` between Home
Assistant and the Mac app: a badge "testers wanted", what the package is, a download
button to the latest release, the manual install in Package Center, a sentence that nobody
has installed it on a real Synology NAS yet, and links to issue #9 and to the README's
Synology section. Seven new strings (`synology_*`) in each of the 12
`tools/website/strings/<lang>.json`; the 12 pages in `website/` are rebuilt.

**Why.** The package can only be tested by a user who finds it by themselves (see the
previous entry), and the website is where most visitors arrive. The card says plainly
that the package is untried, so that nobody takes it for a finished way to install. The
badge is "testers wanted" and not the existing "beta": beta would promise more than is
known. The link to the issue is an ordinary paragraph link, because two `.more` links in
one card each take `margin-top: auto` and the first one floated in the middle of the card.

**Verified.** `tools/website/check.py`: 12 pages OK (same ids, links and images in every
language, "LuNetka" not declined); pytest 977, `npm test` 316/0, `check:i18n` clean, build
OK. Looked at in the browser: the German page at phone width after the layout fix.

**Limitations.** The eleven translations were written without a native reader. The names
of DSM's own screens ("Centrum balíčků", "Paket-Zentrum", "套件中心"…) follow Synology's
localization from memory and were not compared with a real DSM; the Hungarian one is the
least certain. Finnish keeps the English names, as DSM has no Finnish. The wide layout was
not looked at again after the fix. The pages are not on the server yet: the upload is by
FTP from a ZIP on the author's Desktop (`lunetka-web-2027-01-02_1820.zip`).

## 2027-01-02 18:13: Synology: the package is attached to each release and the README asks for testers (`6c60fa1`)

**What.**
- `.github/workflows/release.yml`: a step "Synology package (experimental)" builds
  `lunetka-<version>.spk` with `deploy/synology/build.py` and attaches it to the release
  (after the release exists, before the update-check files; skipped for a pre-release tag,
  whose version `build.py` would refuse).
- `README.md`: a section "Install on Synology (experimental)" with two ways: a project in
  Container Manager from a compose file, and the package, with a link to the download and
  to issue #9.
- `deploy/synology/README.md`: the status says how a tester finds the package.
- Outside the repository: `lunetka-0.9.22.spk` was attached to the existing release
  v0.9.22 by hand, and issue #9 "Synology package: testers wanted" (pinned, label
  `help wanted`) holds the nine-step test and says what to report.

**Why.** There is no Synology NAS on the project's side, so the package can only be tested
by a user, and the author does not want to approach people one by one. A tester has to find
the package by themselves: it must be one click to download (source files that need a
build are not), visible where a Synology owner lands (the README), and it must be clear
where the result goes (one pinned issue). The compose way is listed first, because it does
not depend on the package working. Waiting with all of this until the package is tested
was the alternative, and it cannot be tested without it.

**Verified.** The release asset is there and the image tag `0.9.22` its compose file names
exists; the workflow file parses; the new step's two commands ran locally with the same
arguments. pytest 977, `npm test` 316/0, `check:i18n` clean, build OK.

**Limitations.** The workflow step itself first runs with the next release. The Container
Manager steps in the README are written from knowledge of DSM, not clicked through; the
section says that neither way has been tried. The website does not mention Synology yet
(12 language versions; to go with the next release).

## 2027-01-02 18:06: Synology: an experimental package that runs LuNetka as a Container Manager project (`6912ed0`)

**What.** New `deploy/synology/`:
- `package/`: the source of a Synology `.spk`. `INFO.in` (needs DSM 7.2 and Container
  Manager 20.10.23-1432, `arch="noarch"`, port 8467 with `checkport`), `conf/resource` with
  the `docker-project` resource (project `lunetka` from `target/app`), `conf/privilege`
  (`run-as: package`), `target/app/compose.yaml` (the image pinned to the package's version,
  host network, data in `/var/packages/lunetka/var/data`), `target/ui/` (the entry in DSM's
  main menu and its icons), the lifecycle scripts (only `start-stop-status` does anything:
  it asks `/api/healthz`) and the Package Center icons.
- `build.py`: builds `dist/lunetka-<version>.spk` with Python alone. `BUILD` in
  `version="X.Y.Z-BUILD"` is X·1000000 + Y·1000 + Z.
- `README.md`: what the package sets, what is not known, a nine-step checklist for the
  first test on a NAS, and the ways to distribute it later.
- `tests/test_synology_package.py`: the layout of the `.spk`, INFO, the project.

**Why.** Synology has the largest user base of the NAS systems surveyed and no catalog a
Docker app can be submitted to: SynoCommunity takes native cross-compiled packages only and
Container Manager has no list of templates. Since DSM 7.2.1 a package may hand a compose
file to Container Manager (the "Docker Project" worker in Synology's developer guide), which
is the only way to an install without writing compose by hand. PeerBanHelper ships such a
package, with the host network, and was the model.
Decisions: data in the package's own folder and not in a shared folder, because shared
folders on DSM are governed by ACLs and a container that drops to its own user often
cannot write there (the entrypoint's `chown` to 568:568 needs plain Unix permissions);
the image pinned to the package's version instead of `:latest`, so a package and what it
runs belong together; a build in Python instead of Synology's `pkgscripts-ng` toolkit,
because an `.spk` is a plain tar and the toolkit needs a chroot environment of several
gigabytes; no install wizard, no port-config and no shared-folder resource, to keep what
cannot be tested here as small as possible.

**Verified.** The `.spk` builds, has the layout of Synology's developer guide (INFO,
`package.tgz`, `scripts/`, `conf/`, both icons; owner root, scripts 755), and its compose
file passes `docker compose config`. pytest 977 (three new), `npm test` 316/0,
`check:i18n` clean, build OK.

**Limitations.** Never installed on DSM: there is no Synology NAS to test on and DSM cannot
be run in a virtual machine legally. Unknown until someone runs the checklist: whether
Package Center accepts the file, whether Container Manager may mount the package folder,
whether ping works after the drop from root, what happens to the data on an upgrade and an
uninstall. Therefore the package is not attached to the releases and not mentioned in the
main README. The daily update check would advise such an install to pull the image, which
is wrong for a package; a `synology` install kind is the fix once the package works.

## 2027-01-02 17:20: Tests: the update check's retry test no longer fails at random (`38efd20`)

**What.** `tests/test_updates.py::test_failed_check_is_retried_hourly_then_daily` checks
the wait before the first check by its place (it must lie in `FIRST_AFTER` …
`FIRST_AFTER + FIRST_JITTER`) and sorts only the later waits into "hour" and "day". No
change in `backend/updates.py`.

**Why.** The test told the waits apart by their length, but the first wait (3600–5400 s)
overlaps the retry (3600–4200 s). Whenever the random first wait came out under 4200 s,
about one run in three, it was taken for a retry and the test failed ("At index 0 diff:
'hour' != 'first'"). The code was right; only the test's reading of it was ambiguous.
Pinning the random source in the test was the alternative; judging the first wait by its
place is simpler and leaves the real jitter in the test.

**Verified.** `tests/test_updates.py` run 40 times in a row: no failure (before: 2 of 6);
pytest 974, `npm test` 316/0, `check:i18n` clean, build OK.

## 2027-01-02 17:16: OpenMediaVault: a compose example for the plugin's "Add from example" list (`031572d`)

**What.** New `deploy/openmediavault/`: the folder `lunetka/` with the four files the
list of examples of the `openmediavault-compose` plugin asks for (the icon `lunetka`, a
256×256 PNG made from `docs/brand/logo-512.png`; `lunetka.yml`; `lunetka.env`; `readme`)
and a `README.md` with what the example sets, how it was tested and how to submit it.
The example uses the host network, no extra capability, `PUID` 1000 / `PGID` 100 and
`:latest`, with the Tailscale socket as a commented mount. No code changed.

**Why.** A survey of the app catalogs of other NAS and home-server systems (research
notes outside the repo) found OpenMediaVault to be the one catalog LuNetka can enter now:
no popularity or age threshold, four small files, examples of 8-star apps merged within a
day, and the plugin reads the list live from GitHub, so nothing has to be updated per
release. The rest is either closed or gated (Proxmox community-scripts: 1,000 stars and
6 months; Umbrel closes "still early" apps; Runtipi takes no new apps; awesome-selfhosted
only 4 months after the first release, so from about 2027-04-22), has a stalled queue
(CasaOS / ZimaOS, Cosmos), needs hardware and identity papers (UGREEN), or is dead
(Amahi). The settings follow the Unraid template; 1000:100 is what other examples in that
list use. `LUNETKA_INSTALL` stays `docker`: a value of its own would need backend support
and nothing on OpenMediaVault depends on it.

**Verified.** In a throwaway virtual machine (Debian 13, arm64) with openmediavault
8.11.0-3, openmediavault-compose 8.2.11, Docker 29.10.2 and LuNetka 0.9.22: the file was
stored through the plugin's RPC the way "Add from example" stores it and started with the
plugin's Up. The plugin replaced `CHANGE_TO_COMPOSE_DATA_PATH` and passed the environment
file; the container came up healthy on the host network; the server ran as 1000:100 with
only `NET_RAW`; the data belonged to 1000:100; the page answered on 8467; the device
search saw the subnet as local and found the gateway with its MAC address; the container
came back after a restart of Docker. pytest 973 passed and 1 failed:
`tests/test_updates.py::test_failed_check_is_retried_hourly_then_daily` from the previous
commit fails in about one run of three on its own (2 of 6 here) and does not touch these
files; `npm test` 316/0, `check:i18n` clean, build OK.

**Limitations.** Not tested on amd64, in a real home LAN (the machine sat behind NAT),
through the plugin's web pages, or with the Tailscale mount. Nothing has been submitted
to the OpenMediaVault repository yet; the pull request is the author's to write. The
README's installation section does not mention OpenMediaVault yet.

## 2027-01-02 16:50: Update check: a failed check is retried, logged, and Settings shows when it last worked (`3abe25a`)

**What.**
- `backend/updates.py`: a check that could not read the newest version is tried again
  about an hour later (`RETRY_AFTER` 3600 s plus up to `RETRY_JITTER` 600 s), at most
  `RETRIES` = 3 times in a row; then the daily rhythm returns. `UpdateCheck.failed` says
  whether the last check failed; a check that is switched off is not a failure.
- Every failure writes one warning to the log: the HTTP status, the type of the connection
  error, or that the answer was not a version file (only its size, never its content).
- Settings → General shows "Last checked: <date and time>" under the version state
  (`update.checked`, 12 languages), for both "newest version" and "a new version is out".

**Why.** A Home Assistant install on 0.9.21 still said "this server runs the newest
version" 17 hours after 0.9.22 was out. The check itself works (run by hand as that install
it read 0.9.22 and made the notice), so that day's check had failed on the network, and
nothing said so: the failure was silent by design, the next try was a day away, and
Settings showed the previous day's answer with no date. One short outage therefore cost up
to two days without the notice. Retrying hourly without a limit was rejected: behind a
firewall it would write a warning every hour for ever. Three tries cover a short outage.

**Verified.** Three new tests (the rhythm of retries and the return to daily, the log lines
without the foreign answer, a switched-off check is no failure); pytest 974, `npm test`
316/0, `check:i18n` clean, build OK. On a scratch copy with a day-old `update.json` the
Czech Settings showed "Naposledy ověřeno: 1. ledna 2027 v 11:24."

**Limitations.** The reason for the failure on that install is unknown, since 0.9.21 logs
nothing. Installs get this with the next release; the Mac app has its own updater.

## 2027-01-01 22:46: The Mac download is 0.9.22 (`f45ef81`)

**What.** `MAC_DMG` in `tools/website/build.py` points to build 255; the 12 pages are built
again.

**Why.** The last part of release 0.9.22, after the image and the Home Assistant app, as
agreed. The macOS job was cancelled once because GitHub gave it no runner for 17 minutes,
and passed after a rerun.

**Verified.** The `.dmg` is the `lunetka-macos-stable` artifact of the tag's workflow:
version 0.9.22, build 255, commit `2a9c084`; its SHA-256 matches `update.json` and
`hdiutil verify` passes. `check.py` of the website: 12 pages OK. `tools/ha_branch_sync.sh`
pushed the app to the `home-assistant` branch (`52eb307`).

**Known limitations.** The Mac app was not installed or started. The website changes
when the user uploads it. The update was not tried on a real Home Assistant or TrueNAS.

## 2027-01-01 22:20: Home Assistant app 0.9.22 (`fed51a1`)

**What.** `homeassistant/lunetka/`: version 0.9.22 and its changelog; the version list in
`docs/home-assistant-app.md`. `tools/ha_branch_sync.sh` then publishes it to the
`home-assistant` branch.

**Why.** As with every release: Home Assistant offers the update as soon as the version
rises, so it follows only after the image exists. The Mac download follows as its own
commit once the macOS build passes.

**Verified.** The Release image workflow of `v0.9.22` passed (tests, image, GitHub
release). The release carries the four `update-*.json` files and
`releases/latest/download/update-docker.json` answers `{"version": "0.9.22"}`.

**Known limitations.** The update in Home Assistant was not tried yet. The website and
the Mac app are still 0.9.21 until the macOS build passes.

## 2027-01-01 22:16: Version 0.9.22 (`2a9c084`, tag `v0.9.22`)

**Why.** The user asked for the release ("vydej verzi 0.9.22"). It brings the three
contributions of the first outside contributor, merged and reviewed on 1 January.

**What 0.9.22 contains since 0.9.21**
- **Mesh networks.** A router or access point can be marked as a mesh node; its Wi-Fi or
  cable backhaul is drawn as a mesh link, and the main router and the nodes carry a MESH
  badge. Contributed by @Revise0592.
- **Virtual machines and containers.** Two new device types and a "virtual" link to the
  host they run on, so a VM is drawn under its server instead of on a cable. Contributed
  by @Revise0592.
- **Pangolin.** A read-only integration: which devices run a Pangolin site connector
  (Newt), whether their tunnel is up and what is published from them, with a Pangolin
  line on the map. Contributed by @Revise0592.
- **Settings say what is unsaved.** Opening a device no longer shows an unsaved change
  by itself, and "Unsaved changes (N)" unfolds a list of what would be saved.
- **Contributing.** A Contributor License Agreement and a guide for pull requests.
- Translations of the new texts reviewed in all 12 languages.

**Verified.** pytest, npm test, check:i18n and the build with the new version.

**Known limitations.** Pangolin was tested against a stand-in API, not a real Pangolin
server, and not against versions older than 1.29. Virtual machines and containers count
as "should run all the time" by default.

## 2027-01-01 22:03: Settings: an untouched device form is no unsaved change; the save bar lists the changes (`f7f5da0`)

**What.**
- An open device form counts as an unsaved change only when it differs from how it was
  opened. Opening a device leaves "Everything is saved"; typing a value and typing it
  back clears the change; "Done" on an untouched form only closes it; leaving Settings
  with an untouched form open does not ask about discarding.
- "Unsaved changes (N)" in the save bar is a button. It unfolds the list of what Save
  would store or Discard would drop: each device and location added, removed or changed,
  with the changed fields; short values (name, type, address, MAC, parent, location) as
  "before → after". General values, extra links, alert rules and Integrations are items
  too. The open form is included as it would be applied.
- `lib/unsaved.js`: `describeChanges` returns the list and `countChanges` is its length,
  so the count and the list cannot disagree. Comparison ignores the order of keys and
  the defaults the saved config spells out (`hub: false`, `fields: {}`, `wan: 0`, null).
- Three new words ("added", "removed", "changed") in all 12 languages.

**Why.** The user reported that every opened device showed "Unsaved changes (1)" at once,
and asked to see what is about to be saved or discarded. The count was `editing ? 1 : 0`
by design, which made the bar useless as a signal. The spelled-out defaults were found
on the scratch copy: once fields were listed, a renamed printer also showed "hub, details,
SNMP, iperf3, DHCP" as changed, and a switch its ports. `always_on`, `dynamic_ip` and
`may_leave` keep their three states: off is not the same as unset.

**Verified.** pytest 971 passed; `npm test` 316 pass, 0 fail (6 new); `npm run check:i18n`
clean for all 11 translations; `npm run build`. In the browser on a scratch copy with the
demo network: all 26 devices opened, none reports a change; each renamed, the list shows
only the name; edit + delete + network title listed as three items, saved, reopened clean.

**Limitations.**
- Extra links, alert rules and Integrations are one line each, without detail (credentials
  are left out on purpose).
- Checks, ports and behaviour are named by their field only, without values.
- A form that corrects itself on opening (a port that no longer exists) still counts as
  changed: Save would store that correction.


## 2027-01-01 17:50: The texts of mesh and Pangolin reviewed in all languages (`da5baf5`)

**What.** The 36 texts that pull requests #6 and #8 added were read in all 12 languages.
- Czech: Pangolin's "site" is "místo" ("Místo v Pangolinu", "míst online: 2 z 2",
  "Pangolin toto místo nezná", "místní, bez tunelu") instead of the untranslated word;
  "administrace" for the dashboard in both places; "páteřní linka" for the backhaul.
- Italian: the health of a published service reads "funzionante" / "non funzionante"
  instead of "integro" / "non integro".
- French: "cette connexion est sa liaison dorsale", without the repeated word.
- Chinese: the dashboard is 控制台 in both places.

**Why.** The translations came machine-made. In Czech the English word forced forms
like "místní site" and "tento site". "Místo" was chosen and not "lokalita", which is
what LuNetka calls its own locations on the map. The names of the permissions
("List Sites", "List Resources") stay in English: that is how Pangolin shows them.
"Integro" means intact, not working.

**Verified.** pytest 971 passed; `npm test` 310 pass, 0 fail; `npm run check:i18n` clean
for all 11 translations; `npm run build`.

**Limitations.**
- Polish and Hungarian keep the English word "site" in the same way Czech did; Finnish
  uses "sivusto", which usually means a website. Left for a native speaker.
- German, Spanish and Hungarian mix the formal and the informal address; the older
  texts in these languages do as well.
- Japanese, Chinese, Finnish and Hungarian were checked for the right terms, not for how
  natural they sound.


## 2027-01-01 17:45: Merged: Pangolin, the third contribution from the same fork (`717b5c7`)

**What.** Pull request #8 by Revise0592 is merged into `main`: a layer for Pangolin next
to the Tailscale one. A device type and a check `pangolin` (the API answers, how many
sites are online), `pangolin: <site>` on the device that runs a site's connector, a line
to it with the state of the tunnel, the published services in the drawer, and the
settings under Integrations. What it does and why is in its own entry below
(30 December, `3029a9b`).

The branch was made before #7 and #6 were merged, so 14 files conflicted. They were
resolved here, keeping all three features:
- `backend/schema.py`, `wizard.js`, `tests/test_always_on.py`: the lists of device types
  and of always-on types have `vm`, `container` and `pangolin`.
- `frontend/src/lib/links.js`: `legendLooks(pangolin)` now builds on `LEGEND_LOOKS`, so
  the legend keeps `mesh` and `virtual` and adds the Pangolin line when there is one.
- `DeviceForm.svelte`: a change of the type runs both `fitLink` (a virtual machine on
  its host) and `typeChanged` (the Pangolin check); `pangolin` is in the list of types.
- `Settings.svelte`: a device being edited carries both `link.mesh` and `pangolin`.
- `wiring.js`: `canPull` refuses the Tailscale and Pangolin layers and a `virtual` link.
- `app.css`, `TopologyMap.svelte`, `Legend.svelte`, `icons.js`, `flow.js`: the styles,
  icons and line speeds of all three.
- `backend/assistant.py`: one description with `link.mesh` and `pangolin`.
- `CHANGELOG.md`: the three entries of 30 December in time order.

**Why.** The contributor agreed to the CLA and CI was green on the pull request. As with
#6, the conflicts are features adding lines at the same places, so they were resolved at
the merge. A merge commit keeps the author in the history.

**Verified.**
- Before the merge, on a scratch copy of the branch against a stand-in for Pangolin's
  API written for the test (31 December): the Test button tells apart a wrong key,
  another organization, a dead address, an address without the API and success; the key
  is never returned and a stored key is not sent to another server; a tunnel switched
  off shows as down within a minute, a dead API makes tunnels unknown, not down; a
  visitor who is not logged in gets the state of the tunnel only, no names, domains,
  targets or site identifiers.
- On the merged tree: pytest 971 passed; `npm test` 310 pass, 0 fail;
  `npm run check:i18n` clean for all 11 translations; `npm run build`. The demo in a
  browser: two Pangolin lines and the line of the virtual machine are drawn, the legend
  has mesh, virtual and Pangolin, no server errors. A configuration with a mesh node, a
  virtual machine and Pangolin sites together is accepted.

**Limitations.**
- Never run against a real Pangolin server here: the contributor reports 1.29.1; servers
  older than 1.29 have only unit tests, and Pangolin says its API may change.
- The form under Integrations and the site picker of a device were not clicked through
  by hand after the merge, only their server side.
- A site going offline raises no alert; an unreachable API marks the Pangolin device as
  down, like TrueNAS.
- Older versions refuse a configuration with a Pangolin device, check or site.
- The texts other than English are machine-translated and not reviewed yet; the Czech
  ones keep the word "site" untranslated.
- Not released: no version number or tag changes with this merge.


## 2027-01-01 17:40: Merged: mesh networks, next to virtual machines and containers (`c159fa1`)

**What.** Pull request #6 by Revise0592 is merged into `main`: a router or access point
can be marked as a node of a mesh network (`link.mesh: true` on a Wi-Fi or cable link),
with a "MESH" badge, a line of its own for a Wi-Fi backhaul and a legend entry. What it
does and why is in its own entry below (30 December, `8b255bd`).

The branch was made before pull request #7 was merged, so eight files conflicted. They
were resolved here, keeping both features:
- `frontend/src/lib/links.js`: `LINK_LOOKS` keeps `virtual`, the new `LEGEND_LOOKS` has
  both `mesh` and `virtual`; `fittingKind` / `isVirtual` stay next to `canMesh` /
  `meshRoles`.
- `DeviceForm.svelte`: imports both sets of helpers; the picker uses `pickedLook`.
- `backend/review.py`: for a single point of failure, virtual machines and containers
  are left out first, then the Wi-Fi devices that roam away from a mesh node.
- `backend/assistant.py`: one description of `link.kind` with `virtual` and of
  `link.mesh`.
- `app.css`, `TopologyMap.svelte`: the colours and styles of both (`--mesh`, `--virt`).
- `README.md`, `CHANGELOG.md`: both paragraphs and both entries, in time order.

**Why.** The contributor agreed to the CLA and CI was green on the pull request, but it
was not brought up to date after #7 went in. The conflicts are two features adding lines
at the same places, not two opinions about one thing, so they were resolved at the merge
instead of waiting. A merge commit keeps the author in the history.

**Verified.** On the merged tree: pytest 931 passed; `npm test` 305 pass, 0 fail;
`npm run check:i18n` clean for all 11 translations; `npm run build`. On a scratch copy
with the demo network and the access point marked as a Wi-Fi mesh node, in a browser:
the mesh line and the line of the virtual machine are both drawn, "MESH" is on the
access point and (filled) on the router, the legend has both entries, no console or
server errors. The server refuses `mesh: true` on a virtual machine, on a Wi-Fi link as
well as on a `virtual` one.

**Limitations.**
- In a network with a mesh node no access point is guessed for a found Wi-Fi device.
- The map does not know which node a phone is on.
- Older versions refuse a configuration with `mesh: true`.
- The texts other than English are machine-translated and not reviewed yet.
- Pull request #8 (Pangolin) now conflicts with `main` in more places.
- Not released: no version number or tag changes with this merge.


## 2027-01-01 13:51: The texts of pull request #7 reviewed in all languages; Italian fixed (`2d4b882`)

**What.**
- The three texts pull request #7 added (the device types `vm` and `container`, the link
  kind `virtual`) were read in all 12 languages.
- `frontend/src/locales/it.json`: the link kind reads "in esecuzione su di esso (VM,
  container)" instead of "gira su di esso".

**Why.** The translations came machine-made. "Gira su" is colloquial Italian; "in
esecuzione su" is what Italian interfaces use. The rest uses the established terms and
stays. French "tourne dessus" is a little colloquial but common, and Finnish "toimii
siinä" is closer to "works in it" than "runs on it": both are understandable and were
left, as there is no native speaker to confirm a better wording.

**Verified.** pytest 920 passed; `npm test` 299 pass, 0 fail; `npm run check:i18n` clean
for all 11 translations; `npm run build`.

**Limitations.** Japanese, Chinese, Finnish and Hungarian were checked for the right
terms, not for how natural they sound.


## 2027-01-01 13:48: Czech: "Virtuální stroj" for the device type `vm` (`b68ffb9`)

**What.** `frontend/src/locales/cs.json`: the type `vm` reads "Virtuální stroj" instead of
"Virtuální počítač".

**Why.** The text came machine-translated with pull request #7. "Virtuální stroj" is the
established Czech term (Proxmox, VMware and Microsoft use it) and it matches the
abbreviation VM in the link's label "běží na něm (VM, kontejner)". The names in the
configuration (`vm`, `container`, `virtual`) were looked at too and stay: `vm` is the
usual abbreviation and fits the other short types (`ap`, `nas`, `pi`, `tv`).

**Verified.** pytest 920 passed; `npm test` 299 pass, 0 fail; `npm run check:i18n` clean
for all 11 translations; `npm run build`. It was the only place with the old wording.

**Limitations.** The other Czech texts of pull request #7 are not reviewed yet.


## 2027-01-01 13:36: Merged: virtual machines and containers, the first contribution from outside (`3cc8953`)

**What.** Pull request #7 by Revise0592 is merged into `main`: the device types `vm` and
`container`, the link kind `virtual` ("runs on it"), recognition of virtual machines and
containers by their MAC address in the device search, and a "Game server" on the NAS in
the demo. What it does and why is in its own entry below (30 December, `8328c26`).

**Why.** It is a complete feature with tests and all 12 languages, the contributor agreed
to the CLA (`docs/cla-signatures.md`), and it is the smallest of the three pull requests
from the same fork, so it goes first: #6 (mesh) and #8 (Pangolin) touch the same lines
and have to be brought up to date after it. It is merged with a merge commit, so the
author stays in the history.

**Verified.** Before the merge: read in full, run on a scratch copy with the demo network
in a browser (30 December), CI green on the pull request. After the merge, on the merged
tree: pytest 920 passed; `npm test` 299 pass, 0 fail; `npm run check:i18n`
clean for all 11 translations; `npm run build`.

**Limitations.**
- Virtual machines and containers count as always-on by default, so one that is started
  only now and then is reported for low availability until "should run all the time" is
  switched off for it. A matter of the default, open for a change.
- The MAC address decides before the services do: a Home Assistant or TrueNAS in a
  virtual machine is suggested as a virtual machine.
- Older versions refuse a configuration with the new types or the `virtual` link.
- The texts other than English are machine-translated; the Czech ones are not reviewed yet.
- Not released: no version number or tag changes with this merge.


## 2027-01-01 13:18: The first signature of the contributor licence agreement (`a978a2d`)

**What.** `docs/cla-signatures.md` has its first line: the GitHub account Revise0592
agreed to CLA version 1.0 on 1 January 2027, with a comment in each of the pull requests
#6 (mesh networks), #7 (virtual machines and containers) and #8 (Pangolin). The line
links to the three comments.

**Why.** The agreement says the maintainer records who agreed. The comment in the pull
request is the record itself; the list only points to it, so that nobody has to search
closed pull requests later. The request to sign was posted as a comment in the three pull
requests on 31 December, because they were opened before the agreement existed and did
not get the template.

**Verified.** The three comments were read over the GitHub API: the account and the
sentence match the agreement. pytest 901 passed; `npm test` 296 pass, 0 fail;
`npm run check:i18n` clean for all 11 translations; `npm run build`.

**Limitations.** The pull requests are not merged: their CI runs wait for the
maintainer's approval, and three points of the review are open (a virtualised Home
Assistant or TrueNAS found as "vm", virtual machines always-on by default, one mesh node
switching off the access point guess for its whole network).


## 2026-12-31 11:36: A contributor licence agreement and a guide for contributors (`27086c2`)

**What.**
- `CLA.md`: the LuNetka Contributor License Agreement, version 1.0. The contributor keeps
  the copyright and gives the maintainer a perpetual, worldwide, non-exclusive, free,
  irrevocable licence with the right to sublicense, and a patent licence. The maintainer
  promises that every published version with the contribution is also available under
  AGPL-3.0-or-later. Governing law: the Czech Republic.
- `CONTRIBUTING.md`: how to agree (one comment in the pull request), what a pull request
  needs (one feature, tests, all 12 languages, a changelog entry, no data from a real
  network, few dependencies) and a paragraph on AI tools.
- `docs/cla-signatures.md`: the list of who agreed, which version and where. Empty so far.
- `.github/pull_request_template.md`: "What and why", a checklist and the CLA sentence.
- `README.md`: the Contributing section points to the two new files.

**Why.** The first pull requests from outside arrived (#6 mesh networks, #7 virtual
machines and containers, #8 Pangolin, all from one fork). Without an agreement every
contribution is under AGPL only, and the project could never be offered under other terms
(a commercial licence, an app store that does not accept AGPL) without asking every
contributor again. Considered: nothing (the default, "inbound = outbound"), a DCO
(confirms the origin, gives no right to relicense), a copyright assignment (more than is
needed and off-putting). A CLA with a promise to keep AGPL was chosen.

Signing is by hand: the contributor writes the sentence in the pull request, and the
maintainer adds a line to `docs/cla-signatures.md`. The usual GitHub Action for this
(CLA Assistant Lite) is archived and unmaintained since March 2026, and it would run with
write permission on pull requests from forks, so it is not used.

**Verified.** pytest 901 passed; `npm test` 296 pass, 0 fail; `npm run check:i18n` clean
for all 11 translations; `npm run build`. The links between the files were read.

**Limitations.** The text was not reviewed by a lawyer. Nothing checks the signature
automatically: the maintainer has to look for the comment before merging.


## 2026-12-31 10:15: A lit badge next to the version when an update is out, with how to update (`22feec3`)

**What.**
- The legend bar: next to "LuNetka 0.9.20" a lit badge "⬆ 0.9.21" when the daily check
  saw a newer version. Only the logged-in admin gets it (`/api/admin/update`, read when
  the map opens and once an hour). A click opens `#/settings/update`: the General tab,
  scrolled to "New versions".
- That section now says how to update for this install kind (`update.how_docker`,
  `how_truenas`, `how_homeassistant`, `how_unraid`; the general sentence stays for the
  rest). For Home Assistant there is a link to its updates page: `/config/updates` out of
  the sidebar frame, or `my.home-assistant.io/redirect/updates/` from the LAN address.
- The five new texts in all 12 locales.

**Why.** The user's idea after seeing the version in the bar: an available update should
light up there and lead to where the update is made. Decisions:
- The badge leads into Settings, not out of LuNetka: only Home Assistant has an address
  that can be linked reliably. The TrueNAS and Unraid web UIs run on a host and port
  LuNetka cannot know (often moved from 80/443), and a link that opens nothing is worse
  than a sentence that says where to click. Plain Docker has no page at all.
- For the admin only, as before: the map is public, an update is the admin's business,
  and the state comes from an admin endpoint.
- No text on the badge beyond the version: it fits the bar in every language; the whole
  sentence is its title and accessible name.

**Verified.** `pytest`, `npm test`, `npm run check:i18n`, `npm run build`. In a browser on
a scratch copy run as a Home Assistant install of 0.9.20 with a prepared "0.9.21 is out"
state: the badge, the click, the section with the Home Assistant sentence and link.

**Known limitations.** The Home Assistant link itself was not followed (the scratch copy
has no Home Assistant). The TrueNAS and Unraid sentences name those systems' buttons in
English, as their UIs show them; they were not checked against a current Unraid.

## 2026-12-31 10:05: A report of running servers and visitors from the traffic tables (`9b032c2`)

**What.** `tools/traffic_report.py` reads `stats/` (written by `tools/traffic_log.py`) and
prints, for the last 14 days or `--days N`: running servers a day by install kind and by
version, the repository's visitors a day, stars / forks / watchers / issues, and how many
referrers came from private networks (the count only, never the addresses).

**Why.** `stats/downloads.csv` holds counters that only grow. To read "how many servers
run, on which version" from them one has to take the gain per day and subtract the older
releases' files from the newest one's (see the previous entries on the version check);
doing that by hand each time invites mistakes. Decisions:
- A gap between two readings is spread evenly over its days, so a missed day of the
  scheduler does not show as a spike.
- A counter that reads lower than before counts as no gain, not a negative one.
- Text on standard output, no chart and no file: it is read by the owner in a terminal
  or by an assistant; `stats/` stays the only place with the data.
- Standard library only and Python 3.9 syntax, like `traffic_log.py`.

**Verified.** `pytest` (4 new tests with made-up numbers: kinds and versions across a
release day, a gap, broken rows, the whole report from files), `npm test`,
`npm run check:i18n`, `npm run build`. Run on the real tables under the system Python
3.9. The first reading of the day after the release: 5 downloads of the 0.9.21 files
(4 docker, 1 ha), two of which were this project's own test requests.

**Known limitations.** The numbers are approximate, as the script's header says. The
first day of a release counts everything since it was published. The user's own Home
Assistant updated to 0.9.21 cleanly (Supervisor and app logs read on 2026-12-31); its
first version check had not happened yet when this was written. The user's TrueNAS runs
a Custom App on `:edge` on purpose, which never checks and is not counted.

## 2026-12-31 09:11: The Mac download is 0.9.21 (`d8f3f58`)

**What.** `MAC_DMG` in `tools/website/build.py` points to build 235; the 12 pages are built
again. With this upload the website also gets the new privacy texts of `a678a05` (the
daily version check instead of "no telemetry").

**Why.** The last part of release 0.9.21, after the image and the Home Assistant app, as
agreed. The macOS job was cancelled once because GitHub gave it no runner (the Actions
incident of that night) and passed after a rerun in the morning.

**Verified.** The `.dmg` is the `lunetka-macos-stable` artifact of the tag's workflow:
version 0.9.21, build 235, commit `c2f9a61`; its SHA-256 matches `update.json` and
`hdiutil verify` passes. `check.py` of the website: 12 pages OK. `tools/ha_branch_sync.sh`
pushed the app to the `home-assistant` branch (`085edba`).

**Known limitations.** The Mac app was not installed or started. The website changes
when the user uploads it. The update was not tried on a real Home Assistant or TrueNAS,
and no running 0.9.21 server has been watched doing its version check yet. The Unraid
template repository is not synced yet (`LUNETKA_INSTALL=unraid`).

## 2026-12-31 09:02: Home Assistant app 0.9.21 (`7ef30b2`)

**What.** `homeassistant/lunetka/`: version 0.9.21 and its changelog; the version list in
`docs/home-assistant-app.md`. `tools/ha_branch_sync.sh` then publishes it to the
`home-assistant` branch.

**Why.** As with every release: Home Assistant offers the update as soon as the version
rises, so it follows only after the image exists. The Mac download follows as its own
commit once the macOS build passes.

**Verified.** The Release image workflow of `v0.9.21` passed (tests, image). GitHub
Actions had an incident that night ("Run start delays for Actions runners"): the run
waited about 40 minutes for a runner, and its last job failed once with HTTP 500 from
the releases API; rerunning the failed job created the release. The release carries
`update-docker.json`, `update-truenas.json`, `update-ha.json` and `update-unraid.json`;
`releases/latest/download/update-docker.json` answers `{"version": "0.9.21"}`, which is
the first real answer the new version check can get.

**Known limitations.** The update in Home Assistant was not tried yet. The website and
the Mac app are still 0.9.20 until the macOS build passes.

## 2026-12-31 00:12: Version 0.9.21 (`c2f9a61`, tag `v0.9.21`)

**Why.** The user asked for the release ("vydej verzi 0.9.21"). It is the first version
whose servers check for a new version, so it is also the first one that can be counted.

**What 0.9.21 contains since 0.9.20**
- **A daily check for a new version.** Once a day the server asks GitHub whether a newer
  LuNetka is out and says so in the change log and in Settings → General. Nothing is
  installed by itself. From the download counts the project learns how many servers run
  which version and how they were installed; nothing about your network is sent, and
  the check can be turned off in Settings → General.
- **The version is visible** on the map (the legend bar) and in Settings.
- **"Measure connection" opens as a window** over the map instead of pushing the map down.
- **Unraid.** LuNetka is in Unraid's Community Applications.

**Verified.** pytest, npm test, check:i18n and the build with the new version.

**Known limitations.** The check has not run against GitHub yet: this release is the
first that carries the `update-*.json` files, and the first one a server can be told
about is the next. Installs that update to 0.9.21 start checking without being asked;
the release notes and Settings say what is sent.

## 2026-12-30 23:35: The speed test opens as a window over the map (`19b6d9c`)

**What.** "Measure connection" (`frontend/src/App.svelte`) is now a dialog centred near
the top over a dimmed map, instead of a block between the header and the legend. The
× button, Esc and a click beside the window close it; it takes the focus when it opens
(`role="dialog"`, `aria-modal`).

**Why.** The user's remark before the next release: as a block in the page flow the
panel pushed the whole map down and looked like a part of the header. It is a short,
one-off action, so a window over the map fits it. A side panel like the change log was
not used: the content is four lines and a button.

**Verified.** `pytest`, `npm test`, `npm run check:i18n`, `npm run build`; in a browser
on a scratch copy: the window over the map, closing with Esc. The measurement itself
was not run in the new window (its component is unchanged).

## 2026-12-30 23:30: The version is shown in the UI (`1331518`)

**What.**
- `/api/auth` also returns `version` (`LUNETKA_VERSION`, "dev" from source; one helper
  `version()` now serves it and `/api/healthz`).
- The legend bar on the map shows "LuNetka 0.9.20" at its right end, folded or open.
- *Settings → General*: the version next to the "New versions" heading.

**Why.** The user wanted to see the running version somewhere in the UI; until now only
`/api/healthz` told it. Decisions:
- On the map, not only in Settings: the version is what one is asked for first when
  reporting a problem, and it should not need a login. It is no new disclosure:
  `/api/healthz` is public and already carries it.
- In the legend bar rather than the header: the header is measured to fit its buttons
  on narrow screens (`lib/header.js`), the legend bar has free room at the right.
- In `/api/auth` rather than a request to `/api/healthz`: the page asks for it at the
  start anyway, and healthz answers 503 when the poll loop is stuck.
- No translated string: it is the brand name and a number.

**Verified.** `pytest` 897 passed, `npm test` 296 passed, `npm run check:i18n`,
`npm run build`. In a browser on a scratch copy with the demo network: the version in
the folded legend bar and in Settings, next to a simulated "0.9.21 is out" entry in the
change log.

## 2026-12-30 22:40: A daily check for a new version in the server, which also counts running installs (`a678a05`)

**What.**
- `backend/updates.py` (new): about an hour after the start and then once a day (both
  with a random shift) the server downloads `update-<install>.json` from the newest
  GitHub release (`releases/latest/download/…`), where `<install>` is docker, truenas,
  ha or unraid. A newer version than its own gives one `update_available` entry in the
  change log (once per version, remembered in `<DATA_DIR>/update.json`) and a notice in
  *Settings → General*. A server that is not on the newest version also downloads the
  same file from the release of its own version and throws the answer away.
- `Config.update_check` (default on) with a checkbox and an explanation of what is sent
  in *Settings → General → New versions*; `GET /api/admin/update` gives the state.
- `tools/update_files.py` writes the four files; the release workflow uploads them to
  the tag's release as its last step (not for a pre-release tag).
- `tools/traffic_log.py` also keeps the download counter of every release file in
  `stats/downloads.csv`.
- The Unraid template sets `LUNETKA_INSTALL=unraid`.
- Texts in all 12 locales; README (Updating, Security), the Home Assistant README and
  the website's privacy section (12 languages) now describe the check.

**Why.** The user wants to know whether anyone actually runs LuNetka and on which
version. GitHub traffic (the previous entry) only shows visitors of the repository.
Decisions:
- **Not an analytics script or a 1px image in the UI** (the user's first idea): they
  count opened pages, not running servers, need a third-party or own endpoint that sees
  IP addresses, and contradict "no cloud, no account". A version check is something a
  self-hosted app is expected to do and gives the user something back.
- **GitHub release files instead of a file on lunetka.com.** The website's hosting does
  not hand out access logs (the user checked), so a request there could not be counted.
  GitHub counts downloads per release file and shows the project nothing else: no
  addresses, no times. The price is coarse numbers (a counter per file, read once a day
  by `tools/traffic_log.py`).
- **How the version is learned without sending it.** The request for the newest
  release's file counts every checking server by install kind. A server on an older
  version makes a second request for the file of its own release, so that file's counter
  grows by the number of servers still on that version. A server on the newest version
  makes one request only. The second request serves only the count, and the UI, the
  README and the website say so.
- **On by default**, also for installs that update to this version: an opt-in count
  would say nothing. The switch, the exact wording of what is sent and the code are one
  click away. No install identifier exists, so a server cannot be followed over time.
- **Never in** the demo, a build that is not a release (`dev`, `edge`, run from source)
  or the Mac app (its own updater does the job). No request before the wizard has made
  a config. Every failure is silent.
- The file's content is trusted only as far as a version number matching
  `\d+.\d+.\d+`; the link to the release notes is built by the frontend, not taken
  from the file. LuNetka never installs anything itself.
- The notice went into the change log (the bell) and Settings rather than a banner on
  the map: the map is public and read-only, an update is the admin's business.
- The website no longer says "no telemetry" and "nothing phones home": with the count
  that would not be true. It now says what is asked, what the project sees and that it
  can be turned off.

**Verified.** `pytest` 897 passed (13 new in `tests/test_updates.py`, none touches the
network), `npm test` 296 passed, `npm run check:i18n`, `npm run build`,
`tools/website/check.py`. In a browser on a scratch copy with the demo network and a
prepared `update.json`: the checkbox, the explanation and the "0.9.21 is out" notice in
Settings → General. `tools/traffic_log.py --dry-run` runs.

**Known limitations / not verified.**
- No real request to GitHub was made: no release carries the files yet. The first
  release with this code is also the first whose files exist; until then the check
  gets a 404 and stays silent.
- The counters are approximate: a server that restarts often checks more than once a
  day, one behind a firewall is not counted, and on a release day both the old and the
  new "newest" file are hit.
- Unraid installs made before this template change have no `LUNETKA_INSTALL=unraid`
  and count as docker. The template repository still has to be synced
  (`tools/unraid_repo_sync.sh`).
- TrueNAS and Home Assistant may offer the new version later than GitHub has it (their
  catalogs follow the release), so the notice can come before the *Update* button.
- The releases so far have no files at all (checked with `gh`), so there is no
  download count of the Mac app's `update.json` to read yet.

## 2026-12-30 18:20: Virtual machines and containers (`8328c26`)

**What.**
- Device types `vm` and `container`, and a link kind `virtual` ("runs on it") with a line of
  its own. It takes no port of the host and cannot be pulled in the wiring mode.
- The device form picks this link by itself when a VM or container is put under a NAS, a
  server, a computer or another VM, and a cable again when it is moved elsewhere. So does
  the device search.
- The device search recognizes them by the MAC addresses that hypervisors and Docker make up
  (`oui.VIRTUAL_MACS`).
- Review: they do not count towards a single point of failure, their host does. No speed is
  estimated for the link.
- The demo has a VM on the NAS; texts in all 12 languages; README; `tests/test_virtual.py`,
  `frontend/tests/virtual.test.js`.

**Why.** A VM or a container with its own IP address could only be added as a server on a
cable, which drew a cable that does not exist and took a port of the host. The search was
wrong about them too: the addresses of KVM and Docker have the bit of a random address, so
they were found as phones on Wi-Fi. Decisions:
- A link kind and not a mark on a cable (like `medium: fiber`): nothing that holds for a
  cable (port, speed, plug) holds here.
- Both types are always on by default, like a server.
- The host is not guessed: a MAC address says "virtual", not where it runs.

**Verified.** pytest, `npm test`, `check:i18n` and the build pass. In a browser: the form picks the
link when the type or the parent changes, saving, the map, the legend and the wiring mode, no
console errors.

**Known limitations.** Docker 28 and later gives containers fully random addresses, which cannot be
told from a phone's. A guest that shares the MAC address of its host (ipvlan) is not
recognized either. Containers are not listed from the host. The texts other than English
were machine-translated. A config with these types or links is refused by older versions.
## 2026-12-30 17:56: Pangolin: sites, tunnels and published services (`3029a9b`)

**What.** A layer for [Pangolin](https://pangolin.net), next to the Tailscale one:
- A device type and a check `pangolin`: the server answers, and how many sites are online.
- `pangolin: <site identifier>` on the device that runs the site's connector (Newt): the map
  draws a line to it from the Pangolin device, with the state of the tunnel.
- The drawer lists what is published from a device: name, domain, target, health.
- Settings → Integrations: address, organization ID, API key, Test. The site of a device is
  picked from the list Pangolin returns (`GET /api/admin/pangolin/sites`).
- The demo has a Pangolin with two sites; texts in all 12 languages; README.
- `tests/test_pangolin.py` (against a fake API), `frontend/tests/pangolin.test.js`.

**Why.** Many home labs publish services with a self-hosted Pangolin instead of Tailscale,
and LuNetka showed nothing of it. Decisions:
- **The resources are only for logged-in users.** The map and `/api/status` are public, and a
  list of domains with their targets is a guide for an attacker. Only the state of a tunnel
  stays public, like Tailscale's. The assistant does not get the resources either.
- **Nothing is guessed.** A target belongs to the device with its address, or, for `localhost`
  and a bare container name, to the device that runs the connector (for a local site, the
  Pangolin server). The rest is listed on the Pangolin device as not matched.
- The API is served under the dashboard's address since 1.29, before that on a domain of its
  own; both forms of the address work, and both ways of paging.
- The Test tells the usual mistakes apart: a server without the API there (older than 1.29), an
  address that redirects, a refused key, and a key without access to the organization or the
  lists. A pasted link to a page of the dashboard works as its address.
- A failure makes the tunnels "unknown", never "down". One read of the lists takes at most
  10 s and is made at most once a minute, alongside the other checks.
- The key follows the rules of the other integrations: never returned, forgotten when the
  address moves to another server, and redirects are not followed.

**Verified.** pytest, `npm test`, `check:i18n` and the build pass. In a browser, against a fake
Pangolin server: the integration form and its Test, the site picker, the map, the drawers and
the demo, no console errors; without a login `/api/status` has no published name or target.
Against a real Pangolin 1.29.1: the check, the tunnel of a site and the published services.

**Known limitations.** Servers older than 1.29 were tested only with a fake API. Pangolin's
documentation says the API's routes may change. Private resources and VPN clients are not shown, a site going offline
raises no alert, and the wizard has no step for it. The texts other than English were
machine-translated. A config with a Pangolin device or site is refused by older versions.
## 2026-12-30 17:46: Mesh networks (`8b255bd`)

**What.** A router or access point can be marked as a node of a mesh network
(`link: {kind: wifi, mesh: true}`, or `kind: cable` for a wired backhaul):
- Settings and the wizard: the **Mesh node** tick box. The map: a "MESH" badge on the
  nodes, filled in on the main router, and a dash-dot line for a Wi-Fi backhaul (also in the
  legend). The drawer: the role.
- Device search: a mesh node is not taken for the gateway of its network (`same_subnet`, a
  switch's uplink port), and in a network with a mesh no access point is guessed for a phone.
- Review: Wi-Fi devices on a node do not make it a single point of failure.
- Line speeds: a node is not asked over UPnP for an internet line.
- The wiring mode, the change log and the assistant's proposals know the mark.
- `tests/test_mesh.py`, `frontend/tests/mesh.test.js`; texts in all 12 languages; README.

**Why.** Two routers of a mesh (the case at hand: a GL.iNet Flint 3 with a Slate 7 as its
node) could only be drawn as two routers with a cable or Wi-Fi between them, and the second
one was treated as another gateway. Decisions:
- `mesh` modifies the link, like `medium: fiber`; it is not a new link kind. The backhaul
  stays Wi-Fi or a cable, so ports, speeds and the wiring mode work without a change.
- Only the nodes are marked. The main router is the nearest router or access point above
  them, so there is no second setting that could disagree.
- A second router found by a search is not assumed to be a mesh node: it can be the
  provider's box.
- No reading of the mesh itself. GL.iNet documents no API for it, and a guess at its admin
  calls would need the router's password and break with an update.
- "Not a mesh" is left out of the config, so files without a mesh are written as before.

**Verified.** pytest, `npm test`, `check:i18n` and the build pass. In a browser: a map with a
Wi-Fi and a wired node, the drawer, the device form and the wiring mode, no console errors.
On a real network: a Flint 3 with a Slate 7 as its Wi-Fi node.

**Known limitations.** The map does not know which node a phone is on. The texts other than
English were machine-translated and not read by a native speaker. A config with `mesh: true`
is refused by older versions. The wizard's new fields were tested only by unit tests.

## 2026-12-30 11:47: A local log of GitHub traffic; LuNetka confirmed in the Unraid catalog (`3905e78`)

**What.**
- `tools/traffic_log.py`: reads the traffic of `oskar-stierand/LuNetka` and
  `oskar-stierand/unraid-templates` with the `gh` CLI (clones and views per day,
  referrers, popular paths, stars, forks, watchers, open issues) and merges it into
  four CSV tables in `stats/`. `--dry-run` reads and reports without writing.
- `.gitignore`: `/stats/`.
- Roadmap: the Unraid item now says LuNetka is in the catalog.

**Why.** GitHub drops traffic numbers after 14 days and shows them only to the owner.
The repository became public on 12 December, so the first days after the TrueNAS
catalog and the website went live would have been lost around 6 January. The user asked
for the numbers to be kept. Decisions:
- The tables stay off the public repository. The referrers include private addresses
  and an internal host name from other people's networks (someone clicked the project
  link in their own TrueNAS or Home Assistant), which is exactly the kind of data this
  repository must not hold. `stats/` is inside the project folder so that the backup
  skill takes it along.
- Rows are keyed (day and repository; reading day, repository and item), and a newer
  reading overwrites an older one, because GitHub keeps counting the current day. A
  second run therefore adds nothing.
- Plain `gh` and the standard library, so it runs under the system Python 3.9 from a
  scheduler. A GitHub Actions job was not used: it would need a personal token with
  admin rights stored as a secret, and somewhere private to keep the output.
- The schedule itself is not in the repository: a launchd agent on the user's Mac
  (`com.lunetka.traffic-log`, daily at 12:30) runs the script and logs to
  `stats/traffic_log.log`.

**Verified.** First run: 28 daily rows (14 days, two repositories), 10 referrers,
10 paths, 2 totals; second run added 0 rows. One run started through launchd exited
with 0. The Unraid catalog feed built on 30 December at 05:14 holds LuNetka (host
network, not privileged, five settings, both categories, the reworded overview).
pytest, `npm test`, `check:i18n` and the build pass.

**Known limitations.** The Mac must run at least once in 14 days, or days are lost.
Clone counts are mostly automation (CI, Home Assistant reading the app repository), so
unique visitors are the useful number. Image pulls from ghcr.io are not logged: the API
does not offer them. The Unraid install form on a real server has still not been seen.

## 2026-12-29 23:00: Unraid: submitted to Community Applications and auto-approved (`62cf106`)

**What.** Docs only: the roadmap item for Unraid is ticked and
`deploy/unraid/README.md` records the submission.

**Why.** The user submitted `github.com/oskar-stierand/unraid-templates` on
`ca.unraid.net/submit` as "oskar-stierand's Repository". The portal's GitHub App had to
be installed on that repository first (the repository had been created again, so an
earlier installation did not cover it). The portal answered "Submission received and
auto-approved", because the submission holds only a Docker app that duplicates nothing.

**Verified.** The user's screenshots of the scan (no errors or warnings) and of the
approval. pytest, `npm test`, `check:i18n` and the build pass.

**Known limitations.** LuNetka appears in the catalog only after its next build, which
has not been checked yet. Whether the portal rescanned the reworded texts before the
submission is not known; the repository had them. Not run on an Unraid server.

## 2026-12-29 22:55: Unraid: the texts speak to home labs and name the AI assistant (`efb5375`)

**What.** The `<Overview>` of `deploy/unraid/templates/lunetka.xml`, the profile in
`ca_profile.xml` and the line in `REPO_README.md` were reworded: "your network" and
"home labs and self-hosters, from a single LAN to several sites" instead of "home
network"; the overview now names link speeds, switch ports, open ports, Prometheus
metrics and the optional AI assistant; the profile names the assistant and the user's
two sites next to TrueNAS, Home Assistant and Tailscale.

**Why.** The portal's Validate and Scan passed with no error or warning (the user's
screenshot: one valid Docker app, profile read, pictures on approved hosts, image
pullable), which also settles the open question about `WebUI` with `[PORT:8467]` and
no `Port` entry. Seeing the preview, the user found the text too "home" for Unraid's
audience and asked for the AI assistant in both texts. Because the assistant sends the
topology to Anthropic, the old sentence "everything stays on your server" became
"unless you turn the AI assistant on", and the text says it is off by default, needs
your own key and can only read.

**Verified.** Both files parse, `test_unraid_template` passes; pytest, `npm test`,
`check:i18n` and the build pass. The user approved both texts as shown.

**Known limitations.** The portal has not rescanned the new texts yet; the submission
itself is the user's step. Not run on an Unraid server.

## 2026-12-29 22:48: Unraid: back to the separate template repository (`330a410`)

**What.** `tools/unraid_branch_sync.sh` is `tools/unraid_repo_sync.sh` again and fills
`github.com/oskar-stierand/unraid-templates`; it no longer hides the error of a failed
clone. The `unraid` branch was deleted from GitHub. `deploy/unraid/README.md` records
why the branch does not work and that the portal wants its GitHub App; `REPO_README.md`
and the roadmap item name the repository again.

**Why.** The user tried the branch address on `ca.unraid.net/submit/new`: the portal
cuts `.../LuNetka/tree/unraid` down to the repository, so it reads the default branch,
where `ca_profile.xml` and `templates/` are not in the root. The alternative, those
files in the root of `main`, would put unrelated files into the project's root and give
the portal's GitHub App (Contents read, Issues write) access to LuNetka's own issues;
with the dedicated repository that access stays there. The user chose to go back.

**Verified.** `unraid-templates` had been deleted in the meantime, so it was created
again (public) and filled: the four files answer from raw.githubusercontent.com and a
second run reports no difference. Only `main` and `home-assistant` remain as branches.
pytest, `npm test`, `check:i18n` and the build pass.

**Known limitations.** Not submitted yet: installing the GitHub App, Validate, Scan and
the submission are the user's steps, and the validator has not seen the template. The
profile text is still the draft.

## 2026-12-29 22:39: Unraid: the templates live in an `unraid` branch, not a separate repository (`216aaef`)

**What.** `tools/unraid_repo_sync.sh` became `tools/unraid_branch_sync.sh` and now
fills the `unraid` branch of this repository (an orphan branch with `ca_profile.xml`,
`templates/`, `README.md` from `deploy/unraid/REPO_README.md`, and the `LICENSE`),
written after `tools/ha_branch_sync.sh`. The branch was created and pushed.
`deploy/unraid/README.md`, `REPO_README.md` and the roadmap item name the branch.

**Why.** The user decided, after seeing the dedicated repository, that a second
repository makes no sense to them and wants the same arrangement as the
`home-assistant` branch: everything in one repository. Known risk, told to the user
before: the portal's help does not say whether a branch address is accepted and
recommends a repository used only for templates; Validate on the portal will show. If
it refuses, the same four files go back to a dedicated repository.

**Verified.** The four files answer from raw.githubusercontent.com on the `unraid`
branch and the template is identical to the source; a second run reports no
difference; no worktree or helper branch is left behind. pytest 883 passed, `npm test`
294, `check:i18n`, the build.

**Known limitations.** `github.com/oskar-stierand/unraid-templates` still exists: the
user asked to delete it, but the GitHub CLI token here lacks the `delete_repo` scope,
so the user deletes it. Not submitted to Community Applications; the validator has not
seen the template. The first commit on the branch says "with uncommitted changes".

## 2026-12-29 22:21: Unraid: the public template repository and its sync script (`21ac202`)

**What.** New `tools/unraid_repo_sync.sh` fills the public repository
`github.com/oskar-stierand/unraid-templates` from `deploy/unraid/`: `ca_profile.xml`
and `templates/` as they are, the new `deploy/unraid/REPO_README.md` as `README.md`,
and the `LICENSE`. `--dry-run` shows the difference and pushes nothing. The repository
was created (public) and filled. `deploy/unraid/README.md` and the roadmap item say so.

**Why.** Community Applications reads a repository with `ca_profile.xml`, `templates/`
and an OSI-approved licence in its root, which the app's own repository cannot have.
The user asked whether a separate branch would do, as for Home Assistant: the portal's
help does not say whether a URL with a branch is accepted and recommends one repository
"that you use only for templates", so the user chose the dedicated repository. As with
the Home Assistant branch, the source stays here and the public copy is generated, so
there is one place to change. The script copies from the working tree and names
uncommitted changes in its commit message, because the first fill ran before this
commit.

**Verified.** The repository is public with `main` as its branch; the four files answer
from raw.githubusercontent.com and the template there is identical to the one here; a
second run reports no difference. pytest 883 passed, `npm test` 294, `check:i18n`, the
build.

**Known limitations.** Not submitted to Community Applications: that is done by the
user on `ca.unraid.net/submit/new` (Validate, Scan, review), and the validator has not
seen the template yet. GitHub had not detected the licence of the new repository right
after the push. The profile text is still the draft. The first commit there says "with
uncommitted changes".

## 2026-12-29 22:15: A template for Unraid's Community Applications (`c04dae6`)

**What.** New `deploy/unraid/`: `templates/lunetka.xml` (a `<Container version="2">`
Docker template), `ca_profile.xml` (the maintainer's profile CA requires) and a README
with how to try and publish it. The template: host network, not privileged and no extra
capability, `/data` in `/mnt/user/appdata/lunetka`, `LUNETKA_PORT` 8467, `PUID` 99 /
`PGID` 100, an optional read-only path for tailscaled's socket, the image `:latest`,
icon and three demo screenshots from raw.githubusercontent.com, Support = GitHub issues.
`tests/test_packaging.py::test_unraid_template` checks it against the image and that the
linked pictures exist. A roadmap item under publication.

**Why.** The user asked where else LuNetka could be offered; of the catalogs, Unraid's
has the largest self-hosting audience and asks the least: a template, not a packaged
app. The rules were read from the portal that replaced the forum procedure
(`ca.unraid.net/submit/help`, named by Unraid's docs as the source of truth): a public
repository with `ca_profile.xml` in its root, templates under `templates/`, an
OSI-approved licence, then Validate, Scan and a review. Choices: no `--cap-add`, because
Docker's default set already has `NET_RAW`, `SETUID` and `SETGID` (the TrueNAS app adds
them only because it drops everything); 99:100 because that is who owns appdata on
Unraid and the entrypoint already honours `PUID`/`PGID`; a `Variable` for the port
instead of a `Port` entry, which does nothing on the host network; `:latest` so that
Unraid's own update check works. The files live here, next to the other packagings; the
repository CA reads is a separate public one the user still has to create.

**Verified.** Both XML files parse. The `docker run` command Unraid builds from the
template was run in the Colima VM with the image 0.9.20: the server runs as 99:100 with
only `NET_RAW` effective, the data files belong to 99:100, the first password and a LAN
scan work, the healthcheck is healthy, a stop ends with exit code 0. The five picture
links answer 200. pytest 883 passed, `npm test` 294, `check:i18n`, the build.

**Known limitations.** Not run on an Unraid server and not through the portal's
validator: the user has no Unraid and chose to skip that step. Unknown until then:
whether the validator accepts a `WebUI` with `[PORT:8467]` without a `Port` entry, how
the form renders, and whether an empty optional path is left out of the command. The
profile text about the maintainer is a draft for the user to reword. Nothing is
submitted or published by this commit.

## 2026-12-29 21:59: The Mac download is 0.9.20 (`48c1ec0`)

**What.** `MAC_DMG` in `tools/website/build.py` points to build 222; the 12 pages are built
again (they also lost the "experimental" badge in `987997b`, which goes online with this
upload).

**Why.** The last part of release 0.9.20, after the image and the Home Assistant app, as
agreed. The macOS build waited about five minutes for a runner and passed 13 minutes
after the tag.

**Verified.** The `.dmg` is the `lunetka-macos-stable` artifact of the tag's workflow:
version 0.9.20, build 222, commit `e4ab0db`; its SHA-256 matches `update.json` and
`hdiutil verify` passes. `check.py` of the website: 12 pages OK. The app linter on the
`home-assistant` branch passed after the sync. **On the user's Home Assistant OS** the app
updated to 0.9.20 at 21:49 (the old container still ended with exit code 1 under the old
profile); the restart at 21:51 under the new profile ended with "Finished server
process", no exit code error in the Supervisor log, no tini message, and no
`apparmor="DENIED"` line in the host log. The stop fix of `fe0487d` is confirmed there.

**Known limitations.** The Mac app was not installed or started this time. The website
changes when the user uploads it. The speed test in the Home Assistant panel was not
looked at after the update.

## 2026-12-29 21:48: Home Assistant app 0.9.20 (`f493a1b`)

**What.** `homeassistant/lunetka/`: version 0.9.20 and its changelog; the version list in
`docs/home-assistant-app.md`. `tools/ha_branch_sync.sh` then publishes it to the
`home-assistant` branch: the fixed `apparmor.txt`, no `stage: experimental`.

**Why.** As with every release: Home Assistant offers the update as soon as the version
rises, so it follows only after the image exists. The Mac download follows as its own
commit once the macOS build passes.

**Verified.** The Release image workflow of `v0.9.20` passed (tests, image, GitHub
release). The app linter result on the `home-assistant` branch is checked after the sync.

**Known limitations.** The update in Home Assistant was not tried yet. The website and
the Mac app are still 0.9.19 until the macOS build passes.

## 2026-12-29 21:44: Version 0.9.20 (`e4ab0db`, tag `v0.9.20`)

**Why.** The user asked for the release ("Vydej verzi 0.9.20"). It is a fix release for
the Home Assistant app: 0.9.19 shipped an AppArmor profile under which the app could not
be stopped cleanly, and a profile only reaches users with a new version of the app.

**What 0.9.20 contains since 0.9.19**
- **Home Assistant app: a clean stop.** Under 0.9.19 every stop or restart of the app
  ended with exit code 1, because its init process was not allowed to pass the stop
  signal on. Fixed in the AppArmor profile.
- **Home Assistant app: the speed test in the sidebar panel** measures the download and
  links to LuNetka's own address for the full test, instead of failing silently.
- **Home Assistant app: no longer marked experimental.**

**Verified.** pytest, npm test, check:i18n and the build with the new version.

**Known limitations.** The fixed profile was tried on Ubuntu with AppArmor and an init
process, not yet on Home Assistant OS. The speed test change was not seen in a real
Home Assistant panel.

## 2026-12-29 21:39: Home Assistant app: no longer marked experimental (`987997b`)

**What.** `stage: experimental` is gone from `homeassistant/lunetka/config.yaml` (the
default is stable), the sentence about it from `homeassistant/README.md`, and the
"experimental" badge from the website: both places in `tools/website/page.html`, the
`experimental` string in the 12 `tools/website/strings/*.json`, the 12 pages built again.
`docs/home-assistant-app.md` says so and gives the security rating as 6 (with the
AppArmor profile); the roadmap ticks the item.

**Why.** The label was to stay until the app had been tried on a real Home Assistant:
notifications and entities through the Supervisor, "Access from the network" off, an
update, a restore from a backup and the second architecture. The user went through the
list on 2026-12-29 and reported every test as passed; the logs were read for tests 1, 2
and 4 (which found the stop bug fixed in `fe0487d`). The user uses the app daily and asked
to remove the label. The "beta" badge of the Mac app stays.

**Verified.** `check.py` of the website: 12 pages OK; pytest 882 passed, `npm test`,
`check:i18n`, the build.

**Known limitations.** Tests 3, 5, 6 and 7 rest on the user's word, not on logs read
here. The `home-assistant` branch is not synced by this commit and the website changes
when the user uploads it, so the label is still shown in both places.

## 2026-12-29 21:37: Home Assistant app: the AppArmor profile lets the init process stop the server (`fe0487d`)

**What.** `homeassistant/lunetka/apparmor.txt` gets `capability kill`. The roadmap records
the tests the user ran in Home Assistant today (AppArmor on Home Assistant OS,
notifications, entities, "Access from the network" off, the update) and what is left
(restore from a backup, the second architecture).

**Why.** A bug in the released 0.9.19, found in the logs while the user tested "Access
from the network": every stop or restart of the app ended with "App LuNetka exited with
non-zero exit code 1" in the Supervisor log and "[FATAL tini (1)] Unexpected error when
forwarding signal: 'Operation not permitted'" in the app's. The Supervisor starts the
container with Docker's init process (`init: true` is the default), so tini is PID 1
and the server is its child. tini runs as root and the server as uid 568; a signal to a
process of another user needs CAP_KILL, which the profile of `6c38ead` did not allow. So
the server never got SIGTERM and was killed with the container. The profile had been
tried without `--init`, the way LuNetka runs under Docker and TrueNAS, where the server
is PID 1; that Home Assistant adds an init was not checked. Kept `init: true`: the guide
says to turn it off only for images with their own init, and the fix is one capability
that Docker's default set has anyway.

**Verified.** In the Colima VM (Ubuntu, AppArmor) with `docker run --init` and the image
0.9.19: under the old profile the same tini message, exit code 1 and
`apparmor="DENIED" … capname="kill"` in the audit log; under the new one "Shutting down …
Finished server process" and exit code 0. The whole exercise of the first test (password,
LAN scan, port scan, export, checks, history, healthcheck, stop) repeated with `--init`:
no denied action. pytest 882 passed.

**Known limitations.** A profile is loaded when the app is installed or updated, so
Home Assistant users keep the faulty one until the next version of the app. Not tried on
Home Assistant OS yet. An iperf3 run under the profile is still untested.

## 2026-12-29 21:26: The speed test in the Home Assistant panel measures the download and says where the full test is (`c83986b`)

**What.** Opened through Ingress, `/api/speedtest/whoami`, `POST /api/speedtest` and
`…/done` now answer `panel: true` and `direct_port` (LuNetka's own port, `null` with
"Access from the network" off); `up_max` is 0 there, `up_mbit` is `null`, no device is
looked up and nothing is stored (`panel_info()` in `backend/main.py`). The frontend skips
the upload when `up_max` is 0, and both the test's window and its result show
`speedtest.panel` with a link `speedtest.panel_open` to `http://<this host>:<port>/`
(`directUrl()` in `lib/speedtest.js`). Two new strings in 12 locales.

**Why.** The user tried the speed test in the sidebar panel after 0.9.19: it measured, but
stored no result. The app's log showed the start, the download and the small upload probe,
then nothing: the full upload and `/done` never arrived. Two causes, both in how Ingress
proxies: the Supervisor reads a POST body whole before passing it on (16 MiB at most,
`MAX_CLIENT_SIZE`; streaming only with `ingress_stream`), so the big upload fails and a
small one is timed from the Supervisor to LuNetka, not from the browser; and every request
has the Supervisor's address 172.30.32.2, so there is no device to store the result on.
The user confirmed that the test works on the direct address (port 8467) and chose this
variant over the alternative (turn on `ingress_stream` and take the browser's address
from X-Forwarded-For): a result measured through two proxies would be stored as the
link's speed although it is lower than the link.

**Verified.** pytest 881 passed (two new tests in `tests/test_hassio.py`: the panel
measures the download only and stores nothing; no direct address with `lan_access` off),
`npm test` 294 (new: `directUrl`), `check:i18n`, the build. The brand test caught a
declined "LuNetku" in the new Czech string; fixed.

**Known limitations.** Not seen in a real Home Assistant panel, which cannot be imitated
in a browser outside Home Assistant. The link uses the host name the panel is open under,
so over a remote address (Nabu Casa, a reverse proxy) it leads nowhere. The download in
the panel still goes through Home Assistant and the Supervisor and reads lower than the
link.

## 2026-12-29 21:22: The Mac download is 0.9.19 (`13423e3`)

**What.** `MAC_DMG` in `tools/website/build.py` points to build 215; the 12 pages are built
again.

**Why.** The last part of release 0.9.19, after the image and the Home Assistant app, as
agreed. The macOS build waited in GitHub's queue for a runner and passed about 14 minutes
after the tag.

**Verified.** The `.dmg` is the `lunetka-macos-stable` artifact of the tag's workflow:
version 0.9.19, build 215, commit `cce6372`; its SHA-256 matches `update.json` and
`hdiutil verify` passes. `check.py` of the website: 12 pages OK. The app linter on the
`home-assistant` branch passes since `e024848`. On the user's Home Assistant the app
updated to 0.9.19 with the AppArmor profile loaded (rating 6); the user ran the device
scan and a port scan, and the host log has no `apparmor="DENIED"` line.

**Known limitations.** The Mac app was not installed or started this time. The website
changes when the user uploads it. Found while testing in Home Assistant, not fixed: the
browser speed test in the sidebar panel measures but stores nothing, because the large
upload does not pass through Ingress and every request comes from the Supervisor's
address, so LuNetka cannot tell which device is measuring.

## 2026-12-29 21:12: Home Assistant app: the `watchdog` line removed again (`e024848`)

**What.** `homeassistant/lunetka/config.yaml` no longer has
`watchdog: http://[HOST]:[PORT:8467]/api/healthz`; a comment says why. The
app's own changelog drops its "Watchdog" line (nothing new for users). The
`home-assistant` branch is synced again, still as 0.9.19.

**Why.** The app linter (`frenck/action-app-linter`) on the `home-assistant` branch
failed right after 0.9.19 was published: "'watchdog', is obsolete. Use the native
Docker HEALTHCHECK directive instead." The image has had that HEALTHCHECK on
`/api/healthz` since long before, so the line added in `6c38ead` brought nothing; the
developer guide still describes the key, which is why it was added. The linter only
runs on that branch, after publishing, so the mistake was not seen earlier.

**Verified.** The linter run on the `home-assistant` branch after the new sync (see
the next entry if it failed).

**Known limitations.** For a few minutes the published 0.9.19 app folder had the
line; a Home Assistant that updated in that window keeps it until its store
refreshes. It is harmless: the key is still accepted by the Supervisor. That the
Watchdog switch acts on the container's health state was not tried on a real
Home Assistant.

## 2026-12-29 21:10: Home Assistant app 0.9.19 (`2efdddb`)

**What.** `homeassistant/lunetka/`: version 0.9.19 and its changelog; the version list in
`docs/home-assistant-app.md`. `tools/ha_branch_sync.sh` then publishes it to the
`home-assistant` branch, this time with `apparmor.txt` and the watchdog address.

**Why.** As with every release: Home Assistant offers the update as soon as the version
rises, so it follows only after the image exists. The Mac download follows as its own
commit once the macOS build passes.

**Verified.** The Release image workflow of `v0.9.19` passed (tests, image, GitHub
release).

**Known limitations.** The update in Home Assistant was not tried: it is the first run
of the AppArmor profile on Home Assistant OS. The website and the Mac app are still
0.9.18 until the macOS build passes.

## 2026-12-29 21:06: Version 0.9.19 (`cce6372`, tag `v0.9.19`)

**Why.** The user asked for the release ("Vydej verzi 0.9.19"): the AppArmor profile
of the Home Assistant app can only be tried on a real Home Assistant OS once the app
updates there.

**What 0.9.19 contains since 0.9.18**
- **The device list loads its charts faster**: the availability and latency charts of
  `#/devices` come in one request per screen instead of one per row.
- **Home Assistant app: watchdog.** With the app's Watchdog switch on, Home Assistant
  restarts LuNetka when it stops answering or its checks get stuck.
- **Home Assistant app: its own AppArmor profile.** LuNetka may read its image and run
  the programs in it, and write only to its data folder and `/tmp`. The security
  rating of the app rises from 5 to 6.

**Verified.** pytest, npm test, check:i18n and the build with the new version.

**Known limitations.** The AppArmor profile was tried on Ubuntu with AppArmor, not on
Home Assistant OS: this release is its first run there. If the app does not start
after the update, the host log names what was blocked (`apparmor="DENIED"`).

## 2026-12-29 21:02: Home Assistant app: a watchdog address and its own AppArmor profile (`6c38ead`)

**What:** `homeassistant/lunetka/config.yaml` gets
`watchdog: http://[HOST]:[PORT:8467]/api/healthz`, and the app folder a new
`apparmor.txt`. The profile lets LuNetka read its image and the container's
`/proc` and `/sys`, run the programs the image ships, and write only to `/data`,
`/tmp` and `/dev/shm`; capabilities are the ones the entrypoint and ping use
(`net_raw`, `setuid`, `setgid`, `chown`, `dac_override`, `dac_read_search`,
`fowner`); the network is open. Python's attempts to write `__pycache__` next to
the code are denied quietly. `DOCS.md` of the app names both; the roadmap has
them ticked and a new open item to verify the profile on a real Home Assistant OS.

**Why:** the user asked how to get LuNetka among the Home Assistant apps. The
official repository (`home-assistant/apps`) only mirrors the project's own apps
and the built-in Community Apps repository states it accepts no third-party
apps, so the way stays LuNetka's own repository, made as good as the developer
guides (`contributors.home-assistant.io/apps/`) ask. Compared with them, two
things were missing. A watchdog URL: without it the Supervisor only notices a
container that exited, not a server that hangs; `/api/healthz` already answers
503 when the poll loop is stuck. An AppArmor profile: without one the app runs
under Docker's default profile, which lets a container write and run any file it
can reach; the Supervisor's `rating_security()` gives +1 for a profile, so the
rating goes from 5 to 6 (5 base, +2 Ingress, −1 host network, −1 `NET_RAW`; the
last two cannot go, scanning and ping need them). The example profile in the
guide is written for the S6 base images, which LuNetka's image is not built on,
so the profile is written from what the image does: no `file,` blanket rule as
in the example, reads everywhere, writes in three places. Not done on purpose:
`ingress_port: 0` (the guide suggests it for host-network apps; the fixed 8467
is what "Access from the network" relies on) and image signing (the Supervisor
does not check it and it does not change the rating).

**Verified:** in a Colima VM (Ubuntu, kernel 6.8, AppArmor on) the profile
parses and loads; the released image 0.9.18 ran under it with the host network
and `NET_RAW`: start as root, hand-over of a root-owned `/data` and the drop to
uid 568, first password, LAN scan, port scan, config export, secrets write,
ping / HTTP / UniFi / Tailscale checks, history written to SQLite (WAL), the
Docker healthcheck, a clean stop with exit code 0. The audit log held no
`apparmor="DENIED"` line (before the `__pycache__` rule: only those writes).
pytest 880 passed; `npm test`, `check:i18n` and the build pass.

**Limits:** not run on Home Assistant OS itself, whose kernel and AppArmor
version may differ; the profile first loads there when the app updates. Not
exercised under the profile: an iperf3 run, `iw` on a Wi-Fi host, calls to the
Supervisor. The watchdog address for a host-network app (the gateway of the
Supervisor's network is assumed) was not traced in the Supervisor's Docker code;
such a request comes from 172.30.32.2, which LuNetka answers even with
"Access from the network" off. The app linter runs only on GitHub.


## 2026-12-29 18:51: The device list asks for its history charts in one request per screen (eb72df8)

**What:** new `GET /api/history?id=a&id=b&range=…` (and `/api/demo/history`):
the answer of `/api/history/{node_id}` for several nodes, `{range, nodes: {id: …}}`,
at most `HISTORY_BATCH_MAX` = 100 ids, unknown ids left out. In the frontend
`batcher()` in `lib/devices.js` replaces `queue()`: rows of `#/devices` that ask
within 25 ms share one request (per range, at most 40 ids); a row that scrolled
away by then asks nothing. `DeviceRow` loads 600 px ahead instead of 300.

**Why:** the user reported that the availability and latency charts load slowly
with many devices and asked to check the SQLite indexes. The indexes are right:
`samples` and `hourly` are `WITHOUT ROWID` tables keyed `(node, ts|hour)`, exactly
what every chart query filters on; another index would change nothing. Measured
on a synthetic file (200 nodes, 4 M samples, 105 MB): about 1 ms per node,
200 single requests in 0.33 s, no long task in the browser. What grows with the
number of devices is the count of round trips (one per row, four at a time), which
costs on a slow path (Tailscale relay, Home Assistant ingress, a busy server).
One request per screen removes that. A whole-page request for every node was
not chosen: rows off screen would be loaded and refreshed each minute for nothing.

**Verified:** pytest 880 passed, `npm test` 293 passed, `check:i18n` clean, build
OK. In a browser on a scratch copy with 200 fictional devices: first screen 1
request (15 rows) instead of 11; scrolling the whole list 4 requests instead of
70; no console errors.

**Limitations:** the slowness was not measured on the user's own server, so the
cause is inferred from the request count; if it stays slow there, the next thing
to measure is the server itself (the event loop during a poll cycle, the disk).
The node detail (`NodeHistory`) still asks for its one node alone.


## 2026-12-29 18:34: Idea 141: a UPnP address typed by hand for a router in another location (`183df70`)

**What.** `docs/NAPADY.md` item 141. No code.

**Why.** After 0.9.18 the user's instance on TrueNAS showed no traffic for the LTE
router of the other location ("no router answered over UPnP"), though the router
answers ping. Looked at from a Mac in the router's own network with LuNetka's code:
the router (Portable SDK for UPnP, libupnp 1.6.19) shares its counters and answers
the multicast search, but not an M-SEARCH sent to its own address, not even from its
LAN. Across Tailscale only the unicast query is possible, so it is never found. Its
description URL has a random-looking part and the usual paths return 404, so it cannot
be guessed. This is the case the 0.9.18 entry listed as not verifiable beforehand.
The user chose to write the manual address down as an idea rather than build it now.

**Verified.** Two unicast queries without an answer and a multicast one with an
answer, from the same network; `find_igds` and `Igd.read` gave traffic there. Nothing
was changed on TrueNAS or on the router.

**Known limitations.** Not known: whether the random part survives a router restart,
and whether the SOAP calls (TCP 1900) get through from the other location.

## 2026-12-29 18:17: The Mac download is 0.9.18 (`950c21d`)

**What.** `MAC_DMG` in `tools/website/build.py` points to build 209; the 12 pages are built
again.

**Why.** The last part of release 0.9.18. By the agreed order it came after the image and
the Home Assistant app instead of holding them back; this time GitHub had a macOS runner
and the build passed at the first run, about 12 minutes after the tag.

**Verified.** The `.dmg` is the `lunetka-macos-stable` artifact of the tag's workflow:
version 0.9.18, build 209, commit `29f7b5e`; its SHA-256 matches `update.json` and
`hdiutil verify` passes. `check.py` of the website: 12 pages OK.

**Known limitations.** The app was not installed or started this time. The website changes
when the user uploads it.

## 2026-12-29 18:09: Home Assistant app 0.9.18 (`87163ad`)

**What.** `homeassistant/lunetka/`: version 0.9.18 and its changelog; the version list in
`docs/home-assistant-app.md`. `tools/ha_branch_sync.sh` then publishes it to the
`home-assistant` branch.

**Why.** As with every release: Home Assistant offers the update as soon as the version
rises, so it follows only after the image exists. The Mac download is not in this
commit: by the order agreed on 2026-12-29 a release does not wait for the macOS build;
the `.dmg`, the website pages and the web ZIP follow as their own commit.

**Verified.** The Release image workflow of `v0.9.18` passed (tests, image, GitHub
release); `ghcr.io/oskar-stierand/lunetka:0.9.18` exists.

**Known limitations.** The update in Home Assistant was not tried. The website and the
Mac app are still 0.9.17 until the macOS build passes.

## 2026-12-29 18:05: Version 0.9.18 (`29f7b5e`, tag `v0.9.18`)

**Why.** The user asked for the release after trying the changes on scratch copies.

**What 0.9.18 contains since 0.9.17**
- **Traffic on the map**: a router's card and the location's name show the internet
  traffic now ("↓ 160 kbit/s · ↑ 130 kbit/s"). The counters are read over UPnP from
  every router and LTE / 5G modem that answers, also in another location.
- **The Host header is checked** against DNS rebinding: addresses and local names work
  as before, a domain of your own is learned once an admin logs in under it
  (or set `LUNETKA_ALLOWED_HOSTS`).
- **The Tailscale line on the map also works by ping** where the Tailscale status
  cannot be read, as in the Home Assistant app.
- **Settings**: tabs by intent (Devices, Alerts, Integrations, AI assistant, General,
  Access); the AI assistant has a tab of its own, Prometheus is under Integrations,
  extra links are folded under Devices.
- **Found devices as a table** for administrators: sortable columns, type or parent for
  all ticked rows at once.
- **Small "?" help** at switch, access point, SNMP and Tailscale, opened by a click.
- **Parent suggestions count unsaved devices**: a switch added a minute ago can be
  suggested as the parent.

**Verified.** pytest, npm test, check:i18n and the build with the new version.

**Known limitations.** Nothing in this release was tried inside Home Assistant, behind
a real reverse proxy or against a real router in a remote location. The very first
setup under a domain of your own is refused: use the IP address or
`LUNETKA_ALLOWED_HOSTS`. Reading a remote router's counters every cycle costs about
10–15 MB a day over that location's line (an estimate).

## 2026-12-29 18:01: UPnP counters from every router that answers, also in another location (`71a1ef5`)

The previous entry showed traffic only where LuNetka had it, and it had it for one
router: `LinkSpeed` kept a single `igd` and stopped searching once it was found. The
user wants the numbers at every location where they can be had.

- `LinkSpeed.igds` holds a router per IP. `_refresh_igd` asks every router and LTE / 5G
  modem of the config that has an IP address (unicast M-SEARCH, so also across a routed
  network such as a Tailscale subnet router) plus the multicast search, and reads the
  counters of all that answered (`find_igds`; `find_igd` stays as its first result).
  Those that did not answer are asked again every `IGD_DISCOVER_INTERVAL` (10 min).
- A router found by multicast that the config has no address for is still the first
  exit router, unless that one answered by itself.
- `exit_routers(cfg)`: one device per internet line. New: an LTE / 5G modem below an
  internet node with no router of its own below it is the exit (it is the router).
  `siteTraffic` and `cardTraffic` in `lib/linkspeed.js` follow the same rule; without
  it the demo's cabin, whose "LTE router" is a `modem5g`, showed the number on the card
  but not at the location's name.
- The note why there are no numbers (`upnp_not_found`, `upnp_no_wan_service`,
  `upnp_error`) is put at each exit router that gave none, not only at the first one;
  a router behind another router gets no note. `diag["upnp"]` gained `routers` (count).
- The demo's LTE router has simulated UPnP counters, so both demo locations show
  "Traffic now".

*Cost, told to the user before the commit (an estimate from what the code sends, not a
measurement):* three SOAP calls per router and poll cycle are about 10–15 MB a day at
the default 30 s, which for a location behind LTE is 0.3–0.5 GB a month. Reading
routers outside LuNetka's own network every 5 minutes instead was offered and
declined: the default stays one read per cycle.

**Verified:** pytest 880 (new: two routers in two locations get their own numbers, a
router that does not answer says why, a router unknown by address, the exit of an LTE
modem, the demo), `npm test` 293, `check:i18n` clean, build OK. In the in-app browser
on the demo: the line on both routers' cards and "Traffic now" at Home and Cabin.
**Not verified:** a real router in a remote location. Whether it answers a query that
arrives over Tailscale depends on the router (some answer UPnP only to their own
network) and on the subnet router translating the source address.


## 2026-12-29 17:50: Internet traffic on the router's card and at the location's name (`7494fcb`)

The traffic LuNetka already computed from a router's byte counters (UPnP IGD, or the
switch port a router hangs on over SNMP) was visible only after a click on the line
and in the speed of the flow animation. Now it is on the map itself:

- **The router's card** has a line `↓ 160 kbit/s` `↑ 130 kbit/s` under its state
  (`cardTraffic` in `lib/linkspeed.js`: a router's uplink, and any device whose value
  comes from the WAN counters). It breaks between the two halves on a narrow card.
- **The location's name** is followed by "Traffic now ↓ … · ↑ …" (`siteTraffic`): the
  sum over the location's exit routers, a router with no other router above it.
  A router behind another one (double NAT) counts only on its own card.
- Where there are no counters nothing is shown, no zero and no "unknown". With two
  exit routers of which one has no counters the location shows nothing: half a number
  would claim what is not true.
- `_refresh_igd` drops the UPnP traffic when the router stops answering. Until now the
  last value stayed in memory until the router was found again, which did not matter
  in a detail with its age but would on a line called "now".

*Why:* the user's wish, with the wording "Provoz teď ↓ 160 kbit/s · ↑ 130 kbit/s" at
the location's name. No new strings: `link.traffic` exists in all 12 locales. The
value is an average between two reads (one poll cycle), which "now" is close enough to.

**Verified:** pytest 876 (new: the dropped value), `npm test` 292 (4 new in
`linkspeed.test.js`), `check:i18n` clean, build OK. In the in-app browser on the demo
network, desktop and phone width: the line on the router's card, the value at "Home",
nothing at the locations without counters. **Not verified:** a real router; only the
demo's simulated counters. **Limitations:** UPnP is read from one router in LuNetka's
own network, so a remote location shows traffic only when its router hangs on an SNMP
switch port. The line on a device's card cannot be turned off.


## 2026-12-29 15:26: The AI assistant has its own Settings tab; the Czech tab is "Integrace" again (`a0414b7`)

The Settings tabs are now Devices, Alerts, Integrations, **AI assistant**, General,
Access. `AssistantForm` moved from the bottom of Integrations to the new tab
(`settings.tabs.assistant` in 12 locales, the same words as the form's heading).
The AI panel's "Open AI settings" leads there: the route is `#/settings/assistant`
(was `#/settings/integrations` with a scroll to the form). The texts that told where
the key goes say "Settings → AI assistant" in all 12 locales (`assistant_off`,
`setup_step_enable`), and so does the README.

The Czech tab name "Propojení" of the previous entry is taken back: `cs.json` and the
Czech website page say "Integrace" again.

*Why:* the user looked at the renamed tab and found that the AI assistant under
"Propojení" (connections) made no sense: the assistant is a feature that is turned on,
not a system in the user's network. The user's decision was both: give the assistant
its own tab and keep the looser word "Integrace". Six tabs instead of five was the
price; moving the assistant to General would have put a long form with a key, a model
and the costs next to language and appearance.

**Verified:** pytest 875, `npm test` 288, `check:i18n` clean, build OK, website check
OK. In the in-app browser on a scratch copy: the six tabs in order, Integrations
without the assistant (Home Assistant, TrueNAS, SNMP, UniFi Controller, Prometheus
metrics), the assistant's tab, and "Open AI settings" from the AI panel landing on it
(the first try did not open Settings: the route pattern in `App.svelte` still listed
the old kind; fixed). **Limitations:** at phone width the six tabs wrap to two rows of
three. The new texts were read in Czech and English only; in the other locales the
path was rewritten mechanically from the tab and heading names.


## 2026-12-29 15:12: The Czech name of the Integrations tab is "Propojení" (`ca7914b`)

In Czech the Settings tab "Integrace" is now "Propojení", as item 115 of
`docs/NAPADY.md` proposed and the user decided after seeing the tabs: a plain word for
"what LuNetka is connected to". Changed in `frontend/src/locales/cs.json`: the tab
label, the save button ("Uložit propojení") and the eight texts that point to the tab
("Nastavení → Propojení", "na kartě Propojení"). The word "integrace" for a service in
general stays. The Czech website page says "Nastavení → Propojení" too
(`tools/website/strings/cs.json`, pages regenerated). The note at item 115 is updated.

*Why Czech only:* the user asked for the Czech name; the other 11 locales keep their
word ("Integrations"), and so do the English README and the Home Assistant docs.

**Verified:** pytest 875, `npm test` 288, `check:i18n` clean, build OK; the built
bundle no longer holds the old tab references. **Not verified:** not looked at in a
browser. **Limitation:** lunetka.com shows the new wording only after the next upload.


## 2026-12-29 15:01: Host header check, the Tailscale line by ping, help popovers, a table of found devices, Settings tabs by intent (`cf91351`)

Six changes collected for 0.9.18 (no release yet). Items 82, 109, 112, 115 and 117 of
`docs/NAPADY.md` are marked done there.

**1. The Tailscale line on the map also by ping.** `tailnet.overlay_live` (called from
`Runtime.poll_once` alongside the checks) fills the overlay like `overlay`, and where
tailscaled's status cannot be read it pings a device known by its Tailscale IPv4
(`node.tailscale`, else an address in `100.64.0.0/10`) and answers `tailscale_ping` /
`tailscale_ping_down`. The code is the check's own: `pollers.tailnet_ping(ip, ctx)` now
holds the guard (`_routes_over_tailnet`), the ping and a memo per poll cycle
(`ctx.tailnet_pings`), so a device's check, its copy in the Tailscale group and its line
share one ping. A device known only by name, a host in no tailnet or one that may not
ping keep the old answer; with a readable status nothing is pinged. *Why:* the previous
entry's limitation: in Home Assistant the line stayed "unknown" while the check worked.
`review.py`, `presence.py`, `linkspeed.py` and the frontend only test for
`tailscale_relay` / `tailscale_self` / the state, so the new reasons pass through.

**2. Host header check** (`backend/hosts.py`, middleware `known_host` in `create_app`).
The suspicion of item 82 was confirmed by reading the code: a page opened under a
foreign name that is then pointed at LuNetka's LAN address (DNS rebinding) is same-origin
with it, reads `/api/config` and `/api/status`, and on an instance without a password
sets one (`X-LuNetka` is no obstacle to a same-origin script). Now answered as before:
any IP address, `localhost`, a name without a dot, `*.local`, `*.lan`, `*.home`,
`*.home.arpa`, `*.internal`, `*.intranet`, `*.private`, `*.corp`, `*.localdomain`,
`*.ts.net`, the Supervisor's Ingress peer in the Home Assistant app, names in
`LUNETKA_ALLOWED_HOSTS` (comma separated, `*.example.com`, `*` = no check) and names
under which an admin holds a valid session. Under any other name only the frontend's
files, `/api/healthz`, `/api/auth` (with `host_ok: false` and `host`) and the login /
password-reset endpoints answer; the rest is 403 `unknown_host`. The frontend shows a
page that explains it and offers the login (`host.*` strings, 12 locales).
*The risk and the decision:* a reverse proxy with the user's own domain would have been
locked out. Instead of a setting that has to be found first, a request with a valid
session cookie proves its name (cookies are per name and a stranger cannot log in), and
the name is remembered in `<DATA_DIR>/hosts.json` (30 names at most). An admin who is
logged in under the domain notices nothing after the update; one who is not logs in
once. Alternatives: a hard allowlist (breaks proxied installs), a check only while no
password is set (leaves the map readable). A request without a Host header is answered
(not a browser). A `LUNETKA_DEMO` server is not checked. The code is not
`host_not_allowed` because `tests/test_i18n.py` takes every `"host_…"` string in
`main.py` for a link-speed reason.

**3. Help popovers** (rest of item 112). `components/Help.svelte`: a "?" button that opens
two plain sentences on a click or tap (never on hover, the user's rule), closed by
another click, a click elsewhere, Escape or scrolling; `lib/help.js` places the bubble
inside the window. At "switch" and "access point" (the wizard, the device form's type),
SNMP (the device form, Integrations) and Tailscale (the wizard, the device form). The
wizard no longer shows the tip about SNMP and a UniFi Controller (`LanScan` prop `tip`).

**4. Parent suggestions against the work in progress** (item 117). Settings sends its
unsaved nodes with a search: `nodes` in `POST /api/admin/discover/lan` and in the new
`POST /api/admin/discover/clients` (the GET stays). `draft_nodes()` in `main.py` reads
each node as the schema does and keeps the plain fields of a half-filled one;
`Runtime.node_dicts(draft)` keeps followed (DHCP) addresses. A switch added a minute
ago is a parent and counts as "on the map" without saving in between; the client list
asks again after each batch. Nothing is saved by asking. The wizard sends no draft.

**5. A table for the administrator** (item 109) in `FoundReview.svelte`, Settings only:
a List / Table switch (the list stays the default, the choice is kept in localStorage).
Columns sorted by a click on the header (name, type, IP as a number, MAC, maker,
connected to, certainty), open services with their port numbers always visible, the
tick and the name stay in place when the table scrolls sideways. Type or parent can be
set for all ticked rows at once, and Shift + click ticks a range. The helpers
(`sortRows`, `nextSort`, `rangeBetween`, `bulkSet`) are at the end of `lib/discover.js`.
Sorting happens on a header click, not while typing, so a row being renamed stays put.

**6. Settings tabs by intent** (item 115): Devices, Alerts, Integrations, General,
Access. The extra links are a folded section at the bottom of Devices; Prometheus
metrics moved from General to Integrations, so everything LuNetka connects to is in one
place. The tab keeps the name "Integrations" ("Integrace"), not "Propojení" as the idea
said: texts in 12 locales, the README, the website and the Home Assistant docs name it.

**Verified:** pytest 875 passed (5 new in `test_tailnet.py`, 59 in the new
`test_hosts.py`, 1 in `test_clients.py`), `npm test` 288 (new `help.test.js`,
`found-table.test.js`), `check:i18n` clean in 12 locales, build OK. By hand: the overlay
from a Mac in the tailnet with the status forced unavailable (a live address online, an
unused one down, a name unknown); a forged Host with `curl` against a scratch copy
(403 for the map and for setting a password, the name learned after a login); both
forms of the unknown-name page in headless Chrome with
`--host-resolver-rules="MAP map.example.com 127.0.0.1"`. In the in-app browser on a
scratch copy with a device search replaced by a fixed fictional list (nothing sent to
the network): the help buttons, the second search suggesting an unsaved switch as the
parent, the table (sorting, Shift + click, bulk type), the tabs on a desktop and at
phone width.

**Limitations:** nothing was tried inside Home Assistant or behind a real reverse proxy.
The very first setup under the user's own domain is refused (no password to prove the
name with): use the IP address or `LUNETKA_ALLOWED_HOSTS`. Until an admin has logged in
under a new name, visitors there do not see the map. There is no Settings page for the
allowed names. The overlay ping is IPv4 only; a device that blocks ICMP shows as down.
The table is wider than the Settings panel and scrolls sideways; it was not tried on a
phone, and bulk "connected to" was tested only in `found-table.test.js`. The help texts
and the new strings were read in Czech and English only.


## 2026-12-29 14:08: A Tailscale check falls back to a ping where the status cannot be read (`775638c`)

**What:** when tailscaled's status is not readable (no CLI, or the CLI fails),
`poll_tailscale` in `backend/pollers.py` pings the device's Tailscale IPv4
(`100.64.0.0/10`, taken from the check's target, `node.tailscale` or the
address) and answers `tailscale_ping` (online, with latency) or
`tailscale_ping_down`. Both codes are translated in all 12 locales. The Home
Assistant `DOCS.md`, the README and the roadmap say so.

**Why:** LuNetka as a Home Assistant app showed every Tailscale check as
"Tailscale is not available to LuNetka": the Tailscale app keeps its socket in
its own container and has no option to share it (its config and start scripts
were read). Both apps use the host network, so `100.x` addresses answer a ping.
Alternatives: a "Tailscale API" source (needs an OAuth client and internet;
kept in the roadmap as the way to the device list), and asking the Tailscale
app's authors to share the socket (not ours to decide). The ping needs no setup.

**Guard against a false "down":** the ping is tried only when this machine
would send to that IP from a Tailscale address of its own
(`_routes_over_tailnet`: a connected UDP socket's source address; nothing is
sent). `/proc/net/route` was not used, because Tailscale on Linux keeps its
routes in its own table. A host in no tailnet, a device known only by name, or
a machine that cannot ping keep the old "unknown" answer. Where the status is
readable nothing changes and no ping is sent.

**Verified:** pytest 810 passed (3 new tests), `npm test` 274 passed,
`check:i18n` clean, build OK. By hand from a Mac in the tailnet with the status
forced unavailable: a live peer came out online (5.2 ms), an unused tailnet
address down, a LAN address was not taken for the tailnet.

**Limitations:** not yet tried inside Home Assistant (needs a release). No
"direct or relayed", and the wizard's Tailscale device list stays empty there.
A device that blocks ICMP shows as down. The Tailscale overlay line of a device
placed in a site (`tailnet.overlay`) still shows "unknown"; only the check
itself falls back. IPv4 only.


## 2026-12-29 00:27: Roadmap: the TrueNAS catalog takes new releases by itself (`f7424da`)

**What.** The open item of phase 9 "check that the catalog takes the next release" is
ticked in `docs/ROADMAP.md`, with what was found.

**Why.** The user asked to look at it. The public history of `truenas/apps`
(`ix-dev/community/lunetka`) shows the catalog's bots raising the version on 24 Dec (after
0.9.13) and on 28 Dec to 0.9.16, about 20 minutes after the tag. The bumps run in batches
a few times a day: 0.9.14 and 0.9.15, released hours apart, were skipped for 0.9.16.

**Verified.** Read through the GitHub API: `app_version: 0.9.16`, the image pinned by
digest, no open pull request for LuNetka. Documentation only, no tests run.

**Known limitations.** 0.9.17 was not in the catalog yet when this was written (about an
hour after its tag). Installing from the catalog on a real TrueNAS is still open.

## 2026-12-29 00:16: The Mac download is 0.9.17 (`1de277f`)

**What.** `MAC_DMG` in `tools/website/build.py` points to build 199; the 12 pages are built
again.

**Why.** The last part of release 0.9.17: it waited for the macOS build, whose first run
GitHub cancelled for lack of a runner; the second run passed.

**Verified.** The `.dmg` is the `lunetka-macos-stable` artifact of the tag's workflow:
version 0.9.17, build 199, commit `32b01dd`; its SHA-256 matches `update.json` and
`hdiutil verify` passes. `check.py` of the website: 12 pages OK.

**Known limitations.** The app was not installed or started this time. The website changes
when the user uploads it.

## 2026-12-29 00:05: Home Assistant app 0.9.17 (`e69202d`)

**What.** `homeassistant/lunetka/`: version 0.9.17 and its changelog; the version list in
`docs/home-assistant-app.md`. `tools/ha_branch_sync.sh` then publishes it to the
`home-assistant` branch.

**Why.** As with every release: Home Assistant offers the update as soon as the version
rises, so it follows only after the image exists. The Mac download is not in this commit:
the `app` job of the tag's macOS workflow was cancelled by GitHub ("the job was not
acquired by Runner of type hosted", no free macOS arm64 runner) and was started again.

**Verified.** The Release image workflow of `v0.9.17` passed; `:0.9.17` and `:latest` are
the same image. pytest, npm test, check:i18n, the build.

**Known limitations.** The update in Home Assistant was not tried. The website and the
Mac app are still 0.9.16 until the macOS build passes.

## 2026-12-28 23:47: Version 0.9.17 (`32b01dd`, tag `v0.9.17`)

**Why.** The user asked for a release after trying the new wizard on a scratch copy.

**What 0.9.17 contains since 0.9.16**
- **Settings has one save bar** at the bottom edge; it saves the configuration, an open
  device form and all tokens together.
- **A shorter device form**: the basics first, ports, behaviour and advanced folded.
- **A simpler search**: one button, a found list of checkboxes, services in words with
  their port numbers.
- **A shorter wizard**: six steps, the ticked devices are the map (no "Use on the map"),
  Back / Next always in view, an offer of alerts at the end.
- **Fixes from the second code review** in monitoring (no false "online" through
  Tailscale, no "back online" without a "down"), the API (a stored token is only sent to
  the address it was saved for, a 2 MB request limit) and cable wiring.

**Verified.** pytest, npm test, check:i18n and the build with the new version.

**Known limitations.** The wiring changes on the map and the monitoring and API fixes are
covered by tests only; they were not tried in a browser. After changing the address of
Home Assistant, TrueNAS or UniFi to another server, the key has to be entered again.

## 2026-12-28 23:45: The review's bugs fixed, and a friendlier Settings, search and wizard (`c5dba44`)

**What.** Sections E and F of `docs/NAPADY.md` (items 65–118), then four rounds of the
user's feedback on a scratch copy.

Bugs (tests only, not seen in a browser unless said):
- Monitoring (65–72): only `ping` and `unifi` may fall back to "Tailscale says online"
  (a dead HTTP service is no longer hidden); an HTTP check reads the status and stops,
  and each check has a hard time limit; no "back online" message without a sent "down";
  a followed address is taken only when the device's own check passes there; alert tasks
  get 5 s to finish at shutdown.
- API and config (74–81, 83, 84): a stored token or key is only sent to the origin it was
  saved for (`integration_credential_needed`, the form asks for it again); request bodies
  over 2 MB are refused (`request_too_large`); a v2 file marked `version: 1` is not
  flattened on import; the reset code has per-client and total guess limits; proposals
  compare links as a multiset (`proposal_link_exists`).
- Wiring (85–91): moving one cable no longer shifts its neighbours; Wi-Fi dropped on a
  device without Wi-Fi becomes a cable; Escape closes one thing at a time; the antenna is
  on every router and AP in wiring mode. The map parts were not seen in a browser.
- Discovery: a second router found in a location becomes a device (95); an `ip:` parent
  resolves to a node already on the map (93); a location filled in two batches gets one
  Internet and one Router (94); a wizard row with an address and no name is kept (100).
- The map's size observers no longer throw when the page moves on while the map mounts.

UI (seen in a browser on a scratch copy):
- Settings has **one save bar fixed to the bottom edge**: "Unsaved changes (N)", Discard,
  Save. It applies an open device form and saves config and all secrets together; the
  forms' own Save buttons are gone, and a typed token survives a tab switch. A save error
  names the device and opens it.
- The device form shows the basics; ports, behaviour and advanced are folded with a
  one-line summary. Enter = Done, Escape = Cancel. A check with no address warns.
- Search: one button "Search network X" (the range is behind "another network…"); results
  survive hiding the panel; ports are shown as words **with the numbers always visible**
  ("shares files (445)").
- The found list is a plain checkbox, name and type per row; the parent is in the group
  header, the evidence chip, MAC and name sources are behind "details"; the router's group
  comes first. "Confirmed" and "At the top of the map" are gone.
- Wizard: six steps (the "where are your devices" step is gone, one location is prefilled);
  found devices are ticked except phones and laptops; **the ticked list is the map, there
  is no "Use on the map" button** (`syncScanToSite`); the hand-written forms are folded
  under "Add or edit devices by hand"; Back / Next stick to the bottom on a long step;
  the review offers alerts and then opens Settings → Alerts.
- The password forms are real forms with an account name, so a password manager can
  offer and fill a strong password.
- `oui.py`: Earda Technologies (the Wi-Fi module of the user's robot vacuum) → appliance.

**Why.** The user could not read the found list ("Confirmed", "At the top of the map"),
nobody pressed "Use on the map" (the wizard then looked as if it had found nothing), and
the "Important devices" form asked for a NAS the search had just found. One sticky save
bar and visible port numbers were the user's explicit wishes. Alternatives: applying the
ticked devices only on Next (rejected: the map preview under the list would stay empty);
removing the hand-written forms (rejected: the only way to add a device that did not
answer, or a location LuNetka cannot reach).

**Verified.** `pytest` 807 passed; `npm test` 274; `check:i18n` clean in 12 languages;
build. In a browser on scratch copies with a real search: the save bar, the device form,
the search, the whole wizard, the saved config (no `fromScan` / `scanPicked` in it).

**Not done / limits.** Items 73, 82, 106, 109, 115, 116, 117, the filters of 108, the help
popovers of 112, most keyboard work of 91. Item 98 is only explained by a hint. Plain-word
renames are Czech only. In Settings, ticks in the found list are lost when the search is
hidden (the results stay). A token from the environment is still combined with a URL
saved in the UI. Chrome once cleared a generated password after "Use strong password" on
an origin that already had a saved password: not reproduced, cause unknown. A scratch
copy started from another app on macOS may read an empty ARP table (no vendors): the
system hides it from that Python; an install of its own is not affected, as far as seen.
Some locale keys are now unused and left in place.

## 2026-12-28 22:32: A second review of the whole code: bugs listed, ideas for a friendlier UI (`c319fb5`)

Only `docs/NAPADY.md` changes; no code.

**What.** Version 0.9.16 was reviewed again, at the user's request, through the eyes of
a network admin and of a complete beginner. Three new sections at the end of
`docs/NAPADY.md` (items 65 to 140):

- **E: 36 bugs, not fixed yet**, ranked by harm: monitoring that can stay silent (the
  Tailscale fallback hides a dead service, one HTTP check on an endless response stops
  the poll loop, wrong "responding again" for an integration), security and config
  (a stored token can be sent to a URL typed in the Test form, an import with a wrong
  `version` loses the topology), the new wiring mode (a replug the schema rejects,
  untouched cables that change port) and Settings, the wizard and the device search
  (texts that describe controls which no longer exist, scan results that get lost).
- **F: 18 proposals for Settings, the wizard and the device search**, with what was seen
  on screen (a 3,000 px wizard step, a device form with 28 fields at once, five
  different Save buttons).
- **G: 22 further ideas** for monitoring, discovery, the config model and the map.

**Why a list and no fixes.** The user asked to find bugs and add ideas; fixing starts
with the next commit. Each bug says whether it was reproduced by running code or only
read, so the fixes can start with the certain ones.

**Decisions by the user, recorded in the items.**
- One save bar, sticky to the bottom edge of the app or browser window (item 101).
- Open ports of a found device get a plain description **with the port number next to
  it, always visible**, not in a tooltip and not behind a click (item 112). The first
  proposal hid the numbers; advanced users need them.

**How it was done.** Four parallel read-only reviews (monitoring, API and security,
map and wiring, Settings and wizard), about half of the bugs confirmed with one-off
snippets or a fuzz of `lib/wiring.js` against `backend.schema.parse_config`. The ten
most serious ones were then read again in the code. The wizard, the map and Settings
were walked through on a scratch copy with empty data on a spare port; it is stopped
and its data removed.

**Verified.** `pytest` (755 passed), `npm test`, `npm run check:i18n`, `npm run build`.

**Limitations.** Items marked "čteno" or "podezření" were not reproduced. The usability
notes come from one walk-through in Czech at 1280 px, not from a phone.


## 2026-12-28 15:44: Home Assistant app 0.9.16, the Mac download is 0.9.16 (`0086243`)

**What**
- `homeassistant/lunetka/`: version 0.9.16 and its changelog; the version list in
  `docs/home-assistant-app.md`. `tools/ha_branch_sync.sh` then publishes it to the
  `home-assistant` branch.
- `MAC_DMG` in `tools/website/build.py` points to build 195; the pages are built again.

**Why.** As with every release: Home Assistant offers the update as soon as the version
rises, so it follows only after the image exists.

**Verified.** The Release workflow of `v0.9.16` passed; `:0.9.16` and `:latest` are the same
image. The Mac app was built from the tag (stable channel), passed the build's checks and its
bundled server started. `check.py` of the website, pytest, npm test, check:i18n, the build.

**Known limitations.** The website changes when the user uploads it. The update in Home
Assistant was not tried.

## 2026-12-28 15:40: Version 0.9.16 (`cd06640`, tag `v0.9.16`)

**Why.** The user asked for a release with the ports of every cabled device.

**What 0.9.16 contains since 0.9.15**
- **Every device on a cable has a port** on the map and while wiring: an RJ45 jack, or an SFP slot
  for fiber, instead of a small circle. Nothing has to be set.
- **A NAS can have a port count** (LAN and SFP) in its form.
- **An extra cable** takes a free port on the map and in the detail of a device with a port count.

**Verified.** pytest, npm test, check:i18n and the build with the new version.

**Known limitations.** 0.9.15 and older refuse a configuration in which a NAS has a port count:
remove the count before going back. Other configurations are not affected.

## 2026-12-28 12:57: Every device on a cable has a port (`3d3f77c`)

**What**
- Where a cable meets a card without a port count, the map draws a jack (RJ45, or an SFP slot for
  fiber) instead of a small circle, also in the wiring mode, where the cable used to end in the
  air. Several cables on one side get a jack each, side by side; Wi-Fi, internet and Tailscale
  keep the circle (`spreadJacks` in `frontend/src/lib/sockets.js`).
- A NAS can have a port count (`ports: {lan, sfp}`), with the fields in the device form. Its ports
  are on the top edge of the card, towards the switch it hangs on.
- An extra cable (`links`) takes a free port of a device with a port count, after all the others.
  The map and the device's detail show it there.

**Why.** The author's map: devices behind a switch had their cable plugged into nothing.
- Drawn from the cables, not stored: nobody has to fill in "1 port" at every device, and the
  configuration does not change. Only a NAS often has more ports than cables, so it can be counted.
- An extra cable takes a port because the second cable of a NAS is just that; with a count of 2 one
  port would look free and the cable would end beside it.

**Verified.** pytest, npm test, check:i18n and the build pass. In the browser on a scratch copy with
a made-up network: the map and the wiring mode, a phone-sized window, both cables of a device pulled
out by their jacks and put back, a cable from and to a port of a NAS, the ports of a NAS set in the
form, its detail.

**Known limitations**
- 0.9.15 and older refuse a configuration in which a NAS has a port count.
- Extra cables take a port only in the picture: the port choice in the device form, the usage in
  Settings and the network review do not count them. A cable plugged into that port moves them.
- The texts in ten languages were not read by a native speaker.

## 2026-12-28 12:35: Home Assistant app 0.9.15, the Mac download is 0.9.15 (`bdf1b61`)

**What**
- `homeassistant/lunetka/`: version 0.9.15 and its changelog; the version list in
  `docs/home-assistant-app.md`. `tools/ha_branch_sync.sh` then publishes it to the
  `home-assistant` branch.
- `MAC_DMG` in `tools/website/build.py` points to build 192; the pages are built again.

**Why.** As with every release: Home Assistant offers the update as soon as the version
rises, so it follows only after the image exists.

**Verified.** The Release workflow of `v0.9.15` passed; `:0.9.15` and `:latest` are the same
image. The Mac app was built from the tag (stable channel), passed the build's checks and its
bundled server started. `check.py` of the website, pytest, npm test, check:i18n, the build.

**Known limitations.** The website changes when the user uploads it. The update in Home
Assistant was not tried.

## 2026-12-28 12:31: Version 0.9.15 (`883e429`, tag `v0.9.15`)

**Why.** The user asked for a release after trying the wiring mode.

**What 0.9.15 contains since 0.9.14**
- **Wiring on the map.** Logged in, the "Wiring" button lets the cables hang loose. A device or a
  plug can be dragged (or tapped) to another port, device or location, and a cable or an extra link
  can be taken out. Every change is saved at once and can be undone.
- **A device plugged into another location, or into nothing,** is drawn at the bottom of its own
  location instead of the top.
- **The legend** starts folded on a computer too. A choice already made in a browser stays.
- **A requested stop** of the server ends with code 0, not as an error.

**Verified.** pytest, npm test, check:i18n and the build with the new version. The configuration
format did not change, so 0.9.14 can read what 0.9.15 saved.

**Known limitations.** Wiring was not tried with a finger on a real phone.

## 2026-12-28 12:15: The legend starts folded (`74fbbb5`)

- The legend is folded until it is opened, on a computer too (so far only on a phone).
  **Why:** the author asked for it; the folded line still shows all the swatches, and the map gets
  the room. A choice already made in a browser is kept, so whoever opened or folded it sees no change.
- Verified: a browser without a saved choice starts folded, the legend opens on a click and stays
  open after a reload.

## 2026-12-28 12:12: Wiring mode: plug cables elsewhere on the map (`66460d4`)

**What**
- A logged-in user has a "Wiring" button on the map. In this mode cables hang, swing and settle,
  and can be plugged elsewhere:
  - drag a device or its plug to a free port, a card, or a router's antenna (Wi-Fi). A port nearby
    pulls the plug in; near the edge of the window the map moves along;
  - drag from a free port to the device that should be in it;
  - drag a switch's own uplink port to another of its ports;
  - or tap (Enter on the keyboard) one and then the other. On a phone the map can be moved in
    between. Esc cancels, then leaves the mode.
- The change is saved at once. The bar at the bottom says what was done and has Undo. A device
  plugged into another location stays in its own; the bar offers to move it there too.
- A cable can be taken out: pull its plug and let go over empty space, or tap the cable (or the
  device) and press Unplug. The device stays in its location, connected to nothing. This also
  works for Wi-Fi and for the extra links beside the tree, which can be led to another device too.
  A device dragged by its card and dropped beside everything stays plugged in.
- While the mode is open the cards stay where they are, whatever they are plugged into; only
  "Move to …" moves one. The map is arranged anew when the mode is closed.
- Layout (`build_view`): a device plugged into another location, or into nothing, is drawn in the
  last row of its location instead of the first one next to the internet, when the location has a
  tree of its own. Edges from `links` carry `extra`, so a second link between a device and its
  parent is not taken for the tree link.
- `frontend/src/lib/rope.js` the physics, `wiring.js` the rules and the config changes,
  `CableLayer.svelte` the drawing, `WireBar.svelte` the bar, `wire` in `App.svelte` the saving.
- The change log has a new source, "wiring on the map" (`map`).

**Why.** A user asked to drag devices between locations and cable them to a free port. The author
wanted the hanging cables of the BORG XS-20 synthesizer, an earlier project (`initPatchbay`): its verlet rope (gravity,
inertia, four constraint passes), the magnet of a port, the falling cable and the drawing in three
strokes with metal plugs were taken over with their tuning. New here: free ends in the coordinates
of a zoomed map, less slack for plugged cables (they cover the cards), and rest: the animation
stops when nothing moves.
- A mode, not always on: dragging moves the map, and nobody should replug a network by accident.
  Outside the mode the map looks as before, with straight lines, labels and data flow.
- A canvas for the cables, not SVG: dozens of ropes redrawn in every frame.
- Saved at once with Undo, not a draft with Save: one cable is one change. Undo restores only the
  devices it touched, so a change made elsewhere meanwhile stays.
- **The other cables stay in their ports.** Ports without a number are filled in order, so taking
  one cable out would shift the rest. A cable that would move gets the number of the port it was
  drawn in. The change log leaves those out.
- The first version had no way to take a cable out and let the layout run after every change. The
  author tried it: a wrong extra link could not be removed, and a device plugged into another
  location seemed to vanish, because it jumped to the top row before the question about moving it
  was answered. Hence the unplugging and the cards that stay.
- Only a plug pulled out unplugs, not a dragged card: that is easily a try to move the card.

**Verified.** pytest, npm test, check:i18n and the build pass. In the browser on a scratch copy with
a made-up network: dragging with a mouse to a port, a card and another location, Undo, the move to
the other location, from a free port, the own uplink port, to the antenna, beside everything, onto a
device behind itself (refused); phone-sized window with simulated touch, a tap, a pan and a tap; the
keyboard; taking out a cable, Wi-Fi and an extra link and putting them back, an extra link led to
another device, no card moving until "Move to …"; the detail opens again after leaving the mode.

**Known limitations**
- Not tried with a finger on a real phone, nor on a big map (dozens of cables). How smoothly the
  cables move was not measured: the test browser ran in the background at one frame a second.
- Hanging cables cover parts of the cards; the mode is for plugging, not for reading.
- Wi-Fi and internet links stay lines in this mode.
- Extra links are not in the change log (they were not before either).
- From the keyboard a device goes to a card (a free port is picked), not to a chosen port.

## 2026-12-28 11:42: A requested stop ends with code 0 (`c39ae69`)

**What**
- New `backend/serve.py`: starts uvicorn for the container and ends with exit code 0 after
  SIGTERM. The Dockerfile's `CMD` runs `python -m backend.serve` instead of `uvicorn`.
- `tests/test_serve.py`: a real server gets SIGTERM and must end with 0 after a clean
  shutdown; a start on a taken port must still be an error.

**Why.** The Home Assistant Supervisor warned at every stop and update that LuNetka "did not
handle SIGTERM" (exit code 143). LuNetka did shut down cleanly, but uvicorn then puts the
previous signal handler back and sends itself the same signal again, and the default handler
kills the process. `serve.py` installs a handler that exits normally before uvicorn starts,
so the repeated signal ends in it. It also covers a stop while the app is still being
imported.

**Alternatives.** Turning 143 into 0 in the entrypoint would need a shell that stays around
as the parent and passes signals on. Calling `uvicorn.run()` with our own arguments would
drop the `UVICORN_*` variables; `serve.py` calls uvicorn's own command, so they still work.

**Verified.** The old command ends with 143, the new one with 0, also when it is stopped
during the import. The image built locally ends with 0 after `docker stop`, both with an
init process (as in Home Assistant, server as PID 7) and without (server as PID 1). Not tried
in Home Assistant itself. pytest, npm test, check:i18n and the build pass.

**Known limitations.** The warning itself disappears only with the next release, and at the
stop after it: the update to it still stops the old version. The Mac app has its own launcher
(`macos/launcher.py`) and did not change.

## 2026-12-28 11:25: Home Assistant app 0.9.14, the Mac download is 0.9.14 (`1b3ed65`)

**What**
- `homeassistant/lunetka/`: version 0.9.14 and its changelog; the version list in
  `docs/home-assistant-app.md`. `tools/ha_branch_sync.sh` then publishes it to the
  `home-assistant` branch.
- `MAC_DMG` in `tools/website/build.py` points to build 187; the pages are built again.

**Why.** As with every release: Home Assistant offers the update as soon as the version
rises, so it follows only after the image exists.

**Verified.** The Release workflow of `v0.9.14` passed; `:0.9.14` and `:latest` are the same
image. The Mac app was built from the tag (stable channel), passed the build's checks and its
bundled server started. `check.py` of the website, pytest, npm test, check:i18n, the build.

**Known limitations.** The website changes when the user uploads it. The update in Home
Assistant was not tried.

## 2026-12-28 11:21: Version 0.9.14 (`67235cd`, tag `v0.9.14`)

**Why.** The user asked for a release: three of the four things a user suggested are done, and
a search from a real DHCP server can only be tried in that user's network.

**What 0.9.14 contains since 0.9.13**
- **SFP ports and fiber.** A router, a switch or an access point can have SFP ports next to the
  RJ45 ones, drawn as slots. A cable can be fiber, with its own look on the map, and a device can
  say which of its own ports leads to its parent.
- **Lines between locations** go around the cards in their way instead of behind them.
- **DHCP server.** The device that hands out IP addresses can be marked. The map shows it, and its
  detail starts a device search of its network.

**Verified.** pytest, npm test, check:i18n, the build.

**Known limitations.**
- **Going back:** 0.9.13 and older cannot read a config in which SFP ports, fiber, the device's
  own port or the DHCP server role were set. Download the config before the update.
- The search from a DHCP server was not tried in a real network yet.

## 2026-12-28 11:06: DHCP server role (`90629aa`)

**What**
- A device can be marked as the DHCP server of its network (`dhcp: true`, a checkbox in the
  device form; the AI assistant can propose it too). Its card has a "DHCP" tag and its detail
  shows the role.
- Its detail has "Find devices in its network" for a logged-in user: Settings open at the
  device search of its location (`#/settings/scan/<id>`), with its /24 filled in, and the scan
  starts. Nothing is added without a review and Save, as before.
- The ordinary search of a location starts with its DHCP server's network when the parent has no
  address of its own (`searchNet` in `sites.js`, moved out of `Discover.svelte`).

**Why.** A user asked to mark the device that hands out addresses and to search from it.
- Marked by hand, not detected: finding a DHCP server means broadcasting a DISCOVER, which needs
  root or a port that is often taken, and gives nothing in a routed network.
- A flag, not a device type: it is a role of a router, a NAS or a Pi.
- Found devices with no suggested parent go under the DHCP server only when it is network gear (a
  router, a switch…), else under the location's router: a Pi that runs DHCP has nothing plugged in.
- The scan starts by itself only here, where the button says so, and only if LuNetka can reach
  the network.

**Verified.** pytest, npm test, check:i18n and the build pass. In the browser on a scratch copy with a
made-up network: marking a device in the form and saving, the tag on the map (wide and phone-sized
window), the button hidden without a login, and the scan starting in the right network with the
router as the parent. No device was found there; a search from a real DHCP server was not tried.

**Known limitations**
- LuNetka does not read the list of leases; names from DHCP still come only from the client lists
  (UniFi, Home Assistant, SNMP).
- The searched network is the /24 around the server's address, not the range it really serves.
- Older versions do not know `dhcp` and refuse a config that has it: untick it before going back.

## 2026-12-28 10:55: Lines between locations go around the cards (`d5d2e0f`)

**What**
- A line between two locations that would run behind a card now bends around it, with rounded
  corners (`frontend/src/lib/route.js`). It leaves a socket straight out of the card's edge; an
  end without a socket starts at the side of the card that gives the shortest way.
- Its label sits on the longest free straight piece and stays inside the map. The data flow
  follows the bends.
- Several such lines keep a growing distance from the cards, so they do not cover each other.

**Why.** On a user's map the 10 Gbit line between two switches in two rooms ran behind a Raspberry
Pi and a NAS and looked as if it ended there.
- A shortest way over the corners of the cards in the way, not right-angled wiring: the other
  lines are slanted too, and a line with nothing in its way stays exactly as it was.
- Only lines between locations. Inside a location the rows leave little room and the lines are
  short. Tailscale lines stay straight: there are many of them, from one point to everywhere.

**Verified.** pytest, npm test (a map like the user's, a line with no way around, 200 cards),
check:i18n and the build pass. In the browser on a scratch copy modeled on the user's map: wide
and phone-sized window, a tree link and an extra link between the rooms.

**Known limitations**
- Inside a location a line to a wrapped row (mostly on a phone) can still run behind a card.
- Lines avoid cards and location headings, not each other: they can cross.

## 2026-12-28 10:45: SFP ports and fiber cables (`f58af65`)

**What**
- **SFP ports.** A router, switch or access point has a number of SFP ports next to its RJ45 ones:
  `ports: {lan: 8, sfp: 2}`. They are numbered after the RJ45 ports (9 and 10 here), are drawn
  as flat slots to the right of the jacks and marked "SFP" in the port pickers, tooltips and the
  device detail. `lan: 0` is allowed for a switch that has only SFP ports; lan + sfp is 1 to 52.
- **Fiber.** The connection of a device and an extra link can be "fiber (optical)":
  `medium: fiber` on a link of kind `cable`. On the map it is a double line in its own color,
  with its own icon and an entry in the legend. "cable (RJ45)" is now called "cable (copper)".
- **Port on this device** (`link.uplink_socket`): which of its own ports a switch is connected
  through. Until now the uplink always took the lowest free port.
- Without a chosen port a fiber cable looks for a free SFP port first and a copper one for a
  free RJ45 port; when there is none, either takes what is left.
- The AI assistant can propose all three; the change log names fiber in "link changed"; the
  device search accepts SFP port numbers from switches.
- Map lines no longer animate their shape when the layout changes, only opacity and width.

**Why.** A user asked to tell RJ45 from SFP ("a switch with 8 RJ45 + 2 SFP") and fiber from
copper, preferably by color.
- `medium` on a cable instead of a new link kind `fiber`: ports, the review, link speeds and the
  suggested parent all ask "is it a cable?", and a fiber cable is one.
- Fiber in an RJ45 port and copper in an SFP port are not errors: DAC cables, copper modules and
  media converters exist.
- A double line, not only a color, so it can be told apart by people who do not see the color.
- The line's shape was animated by accident (`transition` on everything); the core of a double
  line would trail behind its outline.
- The own port is a separate field, because `link.socket` already means the parent's port.

**Compatibility.** Older configs load unchanged. Older versions refuse unknown fields, so the
new ones are written only when they are used; a config that uses them does not load in 0.9.13
or older.

**Verified.** pytest, npm test, check:i18n and the build pass. In the browser on a scratch copy
with a made-up network: the map (8 + 2, 24 + 4 and 0 + 8 ports), the legend, the device form,
saving and the written YAML, the detail in Czech, a phone-sized window. Backend and frontend
seat the cables the same way (the same cases in both test suites).

**Known limitations**
- A line between two locations still runs straight, behind the cards in its way.
- An extra link does not take a port, and WAN ports have no SFP variant.
- A change of the device's own port is not a change log entry.
- The new texts in the ten languages other than English and Czech were not read by a native speaker.

## 2026-12-24 02:12: Ideas: Tailscale in the Home Assistant app must be solved (`26ab87d`)

**What.** A new item in the priority part of `docs/NAPADY.md`, second after the test on a
real Home Assistant.

**Why.** The user wants it solved. The Tailscale app for Home Assistant keeps its socket in
its own container, so LuNetka there cannot read the tailnet: Tailscale checks are "unknown"
and the wizard's Tailscale step is empty. To look at first: the Tailscale API with a
read-only OAuth client. Alternative: ask the authors of the Tailscale app to share the socket.

**Verified.** Documentation only; pytest, npm test, check:i18n and the build pass.

**Known limitations.** What the API says about a device (online, direct or relayed) was not
checked yet.

## 2026-12-24 01:20: Ideas: more users from Home Assistant, at the top of the list (`a4e3d0d`)

**What.** `docs/NAPADY.md` starts with a new part: finish the test on a real Home Assistant,
drop "experimental", a post on the Home Assistant forum, the unofficial app list, and a look
now and then whether Community Apps accepts third-party apps again. The numbers of the other
ideas did not change.

**Why.** The default app store cannot be applied to: it has five fixed sources. The user
wants the other ways to reach Home Assistant users high on the list.

**Verified.** The update 0.9.12 → 0.9.13 on the user's Home Assistant (versions and logs):
installed, started without errors, the panel opened. The live website and its .dmg match the
repository. Documentation only; pytest, npm test, check:i18n and the build pass.

**Known limitations.** The Supervisor logs a warning at every stop of LuNetka: the server
shuts down cleanly but ends with code 143 instead of 0. Not fixed yet.

## 2026-12-24 01:05: Home Assistant app 0.9.13, the Mac download is 0.9.13 (`4294406`)

**What**
- `homeassistant/lunetka/`: version 0.9.13 and its changelog; the version list in
  `docs/home-assistant-app.md`. `tools/ha_branch_sync.sh` then publishes it to the
  `home-assistant` branch.
- `MAC_DMG` in `tools/website/build.py` points to build 180; the pages are built again.

**Why.** As with every release: Home Assistant offers the update as soon as the version
rises, so it follows only after the image exists.

**Verified.** The Release workflow of `v0.9.13` passed; `:0.9.13` and `:latest` are the same
image. The Mac app was built from the tag (stable channel), passed the build's checks and
its server started and reported 0.9.13. `check.py` of the website, pytest, npm test,
check:i18n, the build. The live site matched the repository before the change.

**Known limitations.** The website changes when the user uploads it.

## 2026-12-24 01:01: Version 0.9.13 (`151d0c1`, tag `v0.9.13`)

**Why.** The user asked for a release, so that the web, Docker, Home Assistant and the Mac
app all have the changes since 0.9.12 under one version.

**What 0.9.13 contains since 0.9.12**
- **Not in the network.** A phone or a laptop that left is grey, "not in the network", and
  not an outage: no alert, no effect on availability. After 14 days (adjustable) LuNetka
  asks whether to keep it on the map. Can be turned on or off for each device. The Mac
  app's menu counts such devices apart.
- **Changing IP addresses.** Devices are recognized by their MAC address: phones and laptops
  are followed to a new address, for the others LuNetka offers an update. Another device at
  the old address is not taken for the known one.
- **Device search.** More sources of names (mDNS, NetBIOS, SNMP and others) with the source
  shown, better types, and new devices apart from those already on the map.
- **Outages.** An outage of a whole remote site is reported; a failing integration is
  reported once and not as an outage of every device; low availability is reported only for
  devices that should run all the time.
- LuNetka is in the TrueNAS app catalog.

**Verified.** pytest, npm test, check:i18n, the build.

**Known limitations.**
- **Going back:** 0.9.12 and older cannot read a config in which the new options were set
  ("Leaves the network", "The address changes", "Should run all the time", the days of
  absence) or that has a new device type. Download the config before the update.
- **macOS 27** hides the ARP table from other apps, so the Mac app sees no MAC addresses
  there: no recognition of a changed address, and weaker types in the device search. The
  Linux versions (Docker, TrueNAS, Home Assistant) are not affected.
- "Not in the network" and following an address were not tested in a real network yet.

## 2026-12-24 00:31: Mac app: the menu knows "not in the network" (`8bfdd9e`)

**Why.** The menu-bar menu counts devices itself from `/api/status` and knew only "down".
With a phone out of the network it still said "All devices online (10)".

**What.** `StatusPoller` counts absent devices apart: "All devices online (9) · Not in the
network: 1", also next to an outage. They are not in the total. The dot stays green. New
string in both languages of the native app.

**Verified.** `macos/build.sh` (dev channel). The app was started as a
separate test copy (own bundle id and data) with one online and one absent device:
`/api/status` gave "absent", and `StatusPoller` compiled into a small test program counted
1 online, 1 away. The text in the open menu was not seen (no accessibility permission).

**Known limitations.** The published Mac download stays 0.9.12; it changes with the next
release.

## 2026-12-23 14:24: A phone that left is "not in the network", not an outage (`ade85b5`)

**Why.** Every phone that left home was reported as an outage: a red card, an alert, a
worse availability. From the network "out", "switched off" and "broken" look the same, so
LuNetka now goes by what is expected of the device.

**What** (`backend/absence.py`, new)
- Phones and laptops (`may_leave: true | false` changes it for one device, "Leaves the
  network" in Settings; a device that should run all the time does not leave): no answer
  is first "not answering" and after 5 minutes "not in the network", in grey.
- The state is "unknown" for the backend, so alerts, the change log, the repeated outages
  and the weekly summary ignore it. The history gets a gap instead of samples.
- After 14 days (`absent_days`, Settings → General) one change log entry asks: Keep or
  Remove, also in the device detail. No alert. "Keep" is valid until the device comes back.
  Remove asks for a confirmation; devices behind it move one level up.
- Something else explains the silence: a client list read at least 5 minutes after the last
  answer shows the MAC (online, "connected according to a client list"); a device above it
  is down and nothing else behind that one answers ("unknown: AP is not answering").
- Only time that LuNetka watched counts, so a server that was off does not ask.
- API: `POST /api/admin/absent/{id}`; new log kind `absent_long`.

**Decisions.** "Not in the network" instead of "Not at home": it is always true, and the map
is readable without a login. For the same reason `/api/status` tells when a device was last
seen only to the logged-in admin. An HTTP error or a new address of a device that is not
followed stay an outage: those are real findings. A router's ARP table is not a proof of
presence, it remembers for hours.

**Verified.** pytest (new `tests/test_absence.py`), npm test, check:i18n, the build. In a
browser over a made-up network with shortened times: the grey card, the question under the
bell, Remove with the confirmation in the detail, the settings on a phone width.

**Known limitations.**
- Not tested in a real network yet.
- A phone that is off at home is "not in the network" too.
- The public history chart still shows when a device answered.
- Client lists are read every 15 minutes, so a phone they show may stay online that long
  after it left.
- Version 0.9.12 and older cannot read a config with `may_leave` or `absent_days`.

## 2026-12-23 13:28: Devices whose IP address changes are recognized by their MAC (`21cc8a6`)

**Why.** A phone or a laptop gets its address from DHCP and it changes. LuNetka then
reported an outage, or worse: another device got the old address and the phone was
"online".

**What** (`backend/addresses.py`, new)
- **Is it the device that answered?** The MAC at the address (ARP) is compared with the
  known one: from the config, or learned while the device answers. Another MAC = state
  "unknown", "another device answers at this address": no alert, no down time. A MAC that
  answers for more addresses (extender, sleep proxy) proves nothing.
- **Where is it now?** After two failed checks it is looked for in the ARP cache and
  fresh client lists; in LuNetka's own network also by a sweep of the /24, at most every
  10 minutes. The configured address is always tried too. The new one must answer a ping.
- **Phones and laptops are followed**: checked at the new address, kept in
  `data/addresses.json`. The config is not rewritten. `dynamic_ip: true | false` (Settings:
  "The address changes (DHCP)") changes this for one device.
- **Other devices get an offer**, Update or Dismiss: under the bell in the change log, in
  the device detail, with a "!" on the map. Update writes the address, the check's target
  or URL and the MAC to the config. A dismissed address is not offered again, another is.
- The detail also shows another device at the address, with "It is this device" for a
  changed MAC, and the current address of a followed device beside the configured one.
- **Device search**: a known device at a new address is no longer "new"; it has its own
  row with Update (changes the draft, saved with Save). A new device at the old address of
  a known one is new. The MAC is now kept also when it is random: phones keep it for one
  Wi-Fi network, and it is what they are recognized by.
- API: `POST /api/admin/address/{id}`; new log kinds `address_followed`,
  `address_found`, `address_updated`.

**Decisions.** A server or a printer is not followed silently: its address is often used
elsewhere (bookmarks, port forwarding), so the user should know. It stays "down" until
the user answers, so alerts still go out. The badge on the map is only for the offer.

**Verified.** pytest (new `tests/test_addresses.py`, with a whole poll cycle and the API),
npm test, check:i18n, the build. In a browser over a made-up network: a phone followed,
the "!", Update in the detail, Dismiss under the bell on a phone width, another device at
the address, and the row in the search with made-up results.

**Known limitations.**
- Not tested in a real network yet.
- Another network (over a VPN) has no ARP: a new address is found only in a client list.
- A phone that changes its random MAC cannot be recognized until confirmed.
- A phone that left home is still reported as an outage (solved in the next entry).
- Version 0.9.12 and older cannot read a config with `dynamic_ip`.

## 2026-12-23 10:54: The device search shows new devices apart from those on the map (`37a44e2`)

**Why.** A search that found nothing new looked as if it wanted something: every known
device was a greyed-out form with a dead "Confirm" button, under a guessed name that
differed from the one on the map, and the router was listed under itself.

**What** (`FoundReview.svelte`, so the LAN search, the client lists and the wizard)
- The result comes first: "Nothing new: every device found is already on the map", or
  the number of new and known devices.
- Only new devices are in the review. Without any, the instructions, the SNMP tip and
  the buttons are gone.
- Known devices are folded into "Already on the map (5)": the name from the map, the
  address, the maker and what the device calls itself with the source. They are not
  hidden completely, since they show that the search works and sees the network.
- Devices just added move to that list, under a message that they were added.

**Decision.** The list only informs: it does not offer to rename a device on the map.

**Verified.** pytest, npm test, check:i18n, the build, and in a browser with made-up
results: nothing new, a mix, after adding, and a phone width.

## 2026-12-23 09:41: Better names and types for found devices, and where a name comes from (`2310233`)

**Why.** A user's feedback: the search should try more sources for a name, in a clear
order. Until now one name was picked from UPnP / UniFi / TP-Link, DNS or a client list,
the others were thrown away, and nothing said where it came from. Apple devices,
printers, ESPHome and Windows computers often ended up as an address.

**What**
- `backend/names.py` (new) asks the found addresses:
  - mDNS: a reverse lookup and well-known services (Chromecast and ESPHome friendly
    names, AirPlay, printers); LLMNR: a reverse lookup;
  - NetBIOS node status; SNMP sysName.
- Order: DNS, client lists (DHCP), UPnP, UniFi, TP-Link, SNMP, mDNS, NetBIOS, LLMNR,
  model, manufacturer, address. So DNS and DHCP names now win over UPnP.
- Made-up names (`ESP_3F2A1B`, `android-…`, `dhcp-192-168-2-146`, a printer's `NPIABDA82`) go behind every real
  one; a bare MAC address, UUID or hash is not taken as a name at all.
- A result has `names` (all of them, the best first) next to `name` and `name_from`.
  The review shows the source and the other names as buttons (12 languages).
- The type from mDNS: Apple models (Apple TV, HomePod, MacBook, iPhone…), Google Cast
  (streaming box, speaker, TV), Sonos, printers, Hue and HomeKit bridges. A stated model
  replaces the guess from ports; an unsure one (a bridge, a TV) only fills in "other".
  The gateway, UniFi and TP-Link devices keep their type.
- New device types `printer` and `speaker` (icons, 12 languages), not always on by
  default. Also from the vendor (Brother, Epson, Lexmark, Kyocera; Sonos and Bose, Sonos
  was a streaming box) and from ports 631 + 9100 without SSH. The demo printer uses it.
- The review's bottom buttons wrap on a phone instead of running out of the panel.

**Decisions**
- The user's SNMP community goes only to devices with SNMP switched on in LuNetka;
  every other address is asked with `public`, so the secret is not sent around.
- Devices on the map are never renamed: only new ones get a suggestion.
- DHCP is not read directly: that means listening to the network or supporting every
  router separately. The client lists already carry those names.
- A printer offered as "HP @ iMac" is one a computer shares: neither its name nor the
  type is used for that computer.
- No new dependency: the DNS and NetBIOS messages are small and parsed here, with
  bounds on lengths and compression pointers, since anyone on the network can send them.

**Known limitations.** mDNS and LLMNR stay in LuNetka's own network: not over a
Tailscale subnet, not from a container without host networking. Windows firewalls often
block NetBIOS. A new Mac says only "Mac14,2": it is taken for a laptop unless its name
says otherwise. LuNetka 0.9.12 and older cannot read a config with the types `printer`
and `speaker`.

**Verified.** pytest, npm test, check:i18n and the build. A real search of an office
network (/22, 1022 addresses) from the Mac: 60 devices in 46 s, 10 with a name of their
own (mDNS, LLMNR, SNMP; NetBIOS gave one more alternative), the types of two MacBooks and
an Apple TV right, an HP printer recognised. It showed that factory names (`NPIABDA82`)
need to count as made-up ones; the rule was then checked on the saved results. The ARP
table came back empty in that run (macOS did not let that Python read it), so MAC
addresses and vendors were added afterwards from the system's table. The review was
checked in a browser with made-up results, on a desktop and a phone width (before the
types were added).

## 2026-12-23 09:22: GitHub checks: the Mac app is not built on every push (`63f9934`)

**Why.** The checks of one push took 5 to 11 minutes, sometimes 20. The tests and the
Docker image are done in 2 to 3; the rest was the Mac app: 4 to 5 minutes of building
and in 3 of 8 recent runs another 5 minutes of waiting before the job started. Nobody
got the result: without the update key the workflow publishes nothing. The same tests
also ran three times per push (CI, Release image, macOS app).

**What**
- `macos.yml`: tags as before; a push to `main` only when it changes `macos/`,
  `requirements.txt` or the workflow; by hand from the Actions page.
- `ci.yml`: no longer on push to `main`, where `release.yml` runs it as its first job
  before the image. Pull requests run it as before; it can also be started by hand.
- `docs/macos-app.md`, README and `tests/test_packaging.py` follow.

**Alternatives.** A separate branch for the Mac app, like `home-assistant`: that one
exists because the Home Assistant store needs its own repository layout. The Mac app
shares the backend and the frontend, so a branch would have to be kept in step and
would build just as slowly. The `.dmg` was never in git (`.gitignore`).

**Known limitations.** A backend or frontend change that breaks the Mac build shows up
at the release or in a build by hand, not at the push. Remove `paths` when the
development update channel goes live.

**Verified.** pytest, npm test, check:i18n and the build pass; the triggers are checked
by a test. The new behaviour on GitHub shows with the pushes after this one (this one
changes `macos.yml`, so it still builds the Mac app).

## 2026-12-23 09:12: Low availability only for devices that should run all the time (`c7c0dd3`)

**Why.** A tester did not understand where "BSH Hausgeräte .157 should be on all the
time, but was reachable only 95.7 % of the last 7 days" came from. "Should be on all
the time" was an assumption: it held for every type except PCs, phones, TVs and
streaming boxes. A washing machine whose Wi-Fi sleeps had no type of its own, so it
was "Other" and got a warning about something normal.

**What**
- `Node.always_on` (`true` / `false` / left out = by the type). By default network
  gear, hubs, NAS, servers and Raspberry Pi run all the time (`ALWAYS_ON_TYPES` in
  `schema.py`, mirrored in `wizard.js`); everything else does not, **"Other"
  included**, since nothing is known about it. One rule, `review.always_on`, used by
  the review, the repeated outages and the weekly summary.
- Settings → device: the checkbox *Should run all the time*. It shows the type's
  default and stores only a difference, so a later change of the type still applies.
- New device type `appliance` with an icon; the device search picks it from the MAC
  vendor (BSH, Miele, Whirlpool, Roborock, Dyson…) when no service says more.
- The text (12 languages) says how long and how often: "no answer for about 7 hours
  in total over the last 7 days (available 95.5 %, outages: 13)" and names the switch
  to turn off. The time (`down_s` in `History.summary`) is the number of failed
  checks × the usual step between checks, so it agrees with the percentage and hours
  when LuNetka itself was off do not count.
- The assistant can propose `always_on`. The demo's two cameras have it on, so the
  demo still shows these findings.

**Alternatives.** Only rewording the text would have kept the false warnings. Guessing
from the pattern (short regular outages = sleeping) could hide a real fault.

**Changes for existing installs.** Cameras, printers, plugs and other devices of type
"Other" are no longer reported for low availability, repeated outages (also several
going down together behind one switch or access point) and do not count in the weekly
summary until the switch is ticked. Outage alerts are not affected.

**Verified.** pytest 651, npm test 204, check:i18n, build. In a browser on a scratch
copy with a made-up week of history: the finding's text, the checkbox following the
type, saving, and the finding gone afterwards.

**Known limitations.** Not tried with a real appliance. An older LuNetka does not read
a config that uses `always_on` or the type `appliance`. Devices already on the map as
"Other" keep that type. The new texts other than Czech and English were not read by
native speakers.

## 2026-12-23 08:07: LuNetka is in the TrueNAS app catalog (`1f8af6f`)

**What happened.** The catalog pull request
[truenas/apps#7051](https://github.com/truenas/apps/pull/7051) was approved and
merged on 2026-12-22 at 18:36 with no review comments, and the *App Request*
issue #7050 was closed with it. LuNetka has been in the published catalog
(`community` train) since 18:40:
<https://apps.truenas.com/catalog/lunetka/>, app version 0.9.12, catalog
version 1.0.0.

**What changed here**
- **README**: *Install on TrueNAS* starts with the catalog (port 30688, *Enable
  Tailscale Socket*); the Custom App from YAML stays as the second way, because
  it gets a release at once and can run `edge`. *Updating* tells the two apart:
  the catalog app shows *Update*, a Custom App never does. The heading keeps
  its name, since the website links to it.
- **Website** (12 languages): the TrueNAS card says LuNetka is in the catalog
  and has a button to its page there, instead of "on the way"; the YAML way
  moved below. New strings `truenas_open` and `truenas_yaml`,
  `truenas_catalog` is gone.
- **`deploy/truenas-catalog/lunetka/`** is now the merged app, file for file.
  The maintainer had changed it in the pull request: 0.9.12 instead of 0.9.9,
  `changelog_url` to the Releases page, and a switch *Enable Tailscale Socket*
  in place of the checkbox inside *Tailscale Socket Storage*. Without the copy
  our folder would describe a form nobody sees.
- ROADMAP, `POSTUP-ZALISTOVANI.md` and the folder's README: marked done, with
  what is left to try.

**Verified.** The merged files compared with the local copy (`diff -r`: no
difference), the catalog page and `catalog.json` read online, the website
checked with `check.py` and looked at in a browser; pytest, `npm test`,
`check:i18n` and the frontend build pass.

**Known limitations.** We have not installed LuNetka from the published catalog
yet; the earlier test on a NAS used the rendered YAML, before the maintainer's
changes (their CI installed the app). That the catalog takes over new releases
by itself is expected (Renovate) and will show with the next one. The new
strings other than Czech and English were not read by native speakers. The
website has to be uploaded by hand.

## 2026-12-22 12:12: A failing integration is reported once, not as an outage of every device (`e5f0c00`)

**Why.** Point 3 of `docs/NAPADY.md`. A revoked Home Assistant token (401) or a
proxy's 502 during a restart marked every device checked through Home Assistant
as down and sent an alert for each. Turning those into "unknown" alone would have
swapped false alarms for silence, and that silence already existed: when Home
Assistant did not answer at all, its devices were "unknown" and nobody was told.
The user pointed that out ("KDyž HA neodpovídá vůbec … Mě ne"). A TrueNAS that was
off was also only "unknown", with no alert.

**What**
- `pollers.py`: Home Assistant 401/403 → unknown `integration_unauthorized`; 404 →
  unknown `entity_not_found` (new code); any other error, or a reply that is not
  its API → unknown `integration_unreachable`. TrueNAS: no answer → **down** (the
  device is the service), 401/403 → unknown, other statuses down as before.
- `alerts.py`: `integration_down` / `integration_up` once per integration, after
  `alerts.failures` cycles without a single answer, with the number and names of
  the devices not watched; `unwatched` for a device whose entity is gone. Texts in
  12 languages. Webhooks get the new events, the devices in `nodes` and
  `integration: {id, reason, duration_s}`.
- `presence.py`: `services_away` applies the rules of the previous entry to an
  integration (`@home_assistant` in `reached.json`), so a laptop on the road stays
  quiet; `service_hosts` finds the device Home Assistant runs on. A TrueNAS check
  now counts as a check of the integration's address (`route`), and may fall back
  to a ping over Tailscale like a ping check.
- The change log (bell) shows the same three events.

**Decisions**
- The devices stay "unknown", not "down": nothing is known about them, and twelve
  messages for one cause are noise.
- No silent baseline for integrations, unlike devices: a token that expired while
  LuNetka was off would never be noticed. The price is one more message when
  LuNetka restarts during such an outage.
- One answer from any device ends the outage, so a few timeouts are not one.
- When the device Home Assistant runs on is itself reported down, that message is
  enough. Once it is back and Home Assistant is not, the count starts again.
- A missing entity keeps the silent baseline, else every restart would repeat it;
  its return is not announced.

**Verified:** `tests/test_integration_alerts.py` (25 tests, including the poll loop
with a webhook), which found a wrong key in the new memory before the commit; full
pytest (633), npm test (202), check:i18n (12 locales) and the frontend build OK. Not tried
against a real Home Assistant or TrueNAS; the texts other than Czech and English
were not read by native speakers.

**Known limitations**
- An alert through Home Assistant's own notify service cannot be delivered while
  Home Assistant is down (README says so); undelivered alerts are not queued yet.
- Home Assistant must have answered once since this update before its silence is
  reported when it is in another network than LuNetka, or addressed by name.
- The Home Assistant app talks to Core through the Supervisor, so the device
  Home Assistant runs on is not recognised there and both messages may come.

## 2026-12-22 11:59: An outage of a whole remote site is reported (`fd84690`)

**Why.** Point 2 of `docs/NAPADY.md`. When LuNetka was not in a site's network
and nothing there answered, every "down" became "unknown" (`away_from_site`).
Right for a laptop on the road, wrong for a server that watches a cottage over
Tailscale: an outage of the whole site raised no alert. The same applied to a
Docker container on a bridge network, which is never in the home subnet. The
user asked whether VPN and public addresses were taken into account, and trying
it showed two more faults: a public address or a Tailscale check that answered
counted as "the site's LAN is reachable" (false alerts for a laptop), and one
that failed was hidden as "unknown".

**What** (`backend/presence.py`)
- `Reached`, stored in `<DATA_DIR>/reached.json`: the networks this machine was
  in when a local address of the site last answered, plus whether Tailscale was
  running here. A site is "away" only if one of those is gone. A new network
  next to the old ones (another Docker app) is not a move. Written only on a
  change; a missing or broken file just means "never reached".
- `route(node)`: which way a check goes. Only a private address or a local name
  (`.local`, `.lan`, `.home.arpa`, `.internal`) proves that the site's LAN is
  reachable. Public and Tailscale addresses, the Tailscale state, Home Assistant
  and TrueNAS checks keep their own result.
- Faults on this side stay "unknown": Tailscale stopped here, or no network at
  all (then not even a public address says anything).
- README: the subnet router going off is now "down", not "unknown".

**Decisions**
- Networks, not the machine's address: a new DHCP address is not a move.
- "One of the old networks is gone", not "the list differs": Docker bridges
  come and go on a server. The opposite rule ("any old network is still here")
  would let a VPN or VM interface on a laptop pass for not having moved.
- Other names (`nas`, `home.example.com`) prove nothing when they answer, since
  they may lead over the VPN or the internet; when they fail they are treated
  like local addresses, as before.
- The Mac app's data import does not copy `reached.json`: it describes the old
  machine, and the new one learns it at the first answer.

**Verified:** 30 new tests (`tests/test_presence_remote.py`), including the poll
loop with a restart during the outage; pytest 608 passed, npm test,
check:i18n (12 locales) and the frontend build OK. Not tried on a real remote
site or a real laptop.

**Known limitations**
- After the update a site must answer once before its outage is reported.
- One alert per device; a single alert per site is a separate idea.
- A subnet router that fails, or the internet at LuNetka's own end, looks like
  an outage of the site.
- A laptop that reached home over the VPN from a foreign network and then loses
  the connection there reports the home devices as down.
- Removing a Docker network on the server during an outage counts as a move:
  "unknown" until the site answers again.

## 2026-12-22 08:45: Home Assistant app 0.9.12, the Mac download is 0.9.12 (`9d9d4fd`)

- `homeassistant/lunetka/config.yaml` asks for 0.9.12 and the app's own
  changelog has a 0.9.12 section (the review fixes a user would notice);
  then `tools/ha_branch_sync.sh` copies it to the `home-assistant` branch.
- lunetka.com's "Download for Mac" points to build 168
  (`download/LuNetka.dmg?b=168`, the 12 pages rebuilt): LuNetka 0.9.12 for
  macOS, stable channel, made with `CHANNEL=stable macos/build.sh` from
  `7841aee`.

**Why:** part of the 0.9.12 release. The Home Assistant app moves only after
the release workflow for `v0.9.12` finished (tests, the multi-arch image,
the GitHub release) and `:0.9.12` resolves.

**Verified:** the Mac bundle holds the fixed backend (`speedtest.py` with
the finite check) and a `frontend/dist` identical to the tested build; its
build checks passed and `codesign --verify --deep` is OK; the website's
`check.py` (12 pages); `tests/test_packaging.py`; pytest (see the commit).

**Limitations:** the website goes live only after the user uploads the
`.dmg`, the pages and `assets/site.js` (changed in `af6965b`) over FTP.


## 2026-12-22 08:41: Version 0.9.12 (`7841aee`, tag `v0.9.12`)

**What changed**
- Version 0.9.12 in `frontend/package.json` and the lock. The examples in
  `docker-compose.yml`, `deploy/truenas-custom-app.yaml`, the README and
  `docs/macos-app.md` say `0.9.12`.

**What 0.9.12 contains since 0.9.11**
- **Fixes from a review of the whole code** (`af6965b`). The ones that
  matter most:
  - the public speed test could store a result that broke the map for
    everyone, and so could two links between the same pair of devices;
  - a device with a failing HTTP check was shown online when it answered a
    ping over Tailscale; an outage without an end hid later outages behind
    that device; the port scan no longer writes to print ports;
  - a damaged `config.yaml` no longer stops the server from starting, and a
    damaged `secrets.yaml` no longer stops the monitoring;
  - "also send the weekly summary" is no longer dropped by every save; a
    reload with unsaved Settings asks first; the Test button uses the
    device's Tailscale address;
  - the assistant recovers from a failed turn, and the week's summary is
    not made twice.
- The Home Assistant app and the Mac download moved to 0.9.11 (`aba1e88`).

**Why**
- The user asked for the 0.9.12 release so that the fixes reach Docker,
  TrueNAS, Home Assistant and the Mac app. A patch bump; the configuration
  format is unchanged. As before, the Home Assistant app follows in a
  separate commit once the image is published.

**Verified**
- CI and the `edge` image build of `af6965b` passed with the changed
  workflows (read-only CI permissions, the `latest` / `edge` tag rules).
- On the release tree: pytest 578 passed, `npm test` 201 passed,
  `check:i18n` (12 locales) and the build OK. The release text
  (`release_notes.notes()` against `v0.9.11`'s CHANGELOG) gives the summary
  above, the image `:0.9.12` and the entries since 0.9.11 (1 423 characters).

**Limitations**
- No `.dmg` on the release (the macOS update key is still not generated).


## 2026-12-22 08:35: Fixes from a review of the whole code (`af6965b`)

The user asked for a review of all of LuNetka: fix the defects at once, and
put improvements and feature ideas into a separate list ranked by value. Five
read-only reviews ran in parallel (backend core; monitoring and network code;
assistant, summaries, demo and packaging; frontend; the Mac app and the
website). Every finding below was then checked in the code before it was
changed. The list is `docs/NAPADY.md` (64 items, with the seven decisions
that were deliberately not "fixed" at the top).

**Could break the map for everyone**
- A visitor could send `down_seconds: "nan"` to the public speed test; NaN was
  stored in `links.json` and every `/api/status` then failed, also after a
  restart. `download_mbit` now accepts only finite numbers (and `1e999`), and
  `links.json` is read with NaN/Infinity turned into nothing, so a file that
  already holds one heals.
- Two links between the same pair of devices ("+ Add link" defaults to
  internet → router, which the tree already draws) gave a duplicate key in
  the map's `{#each}`, which Svelte 5 throws on in production too. The keys
  carry the index now. The same in the summary panel (a device added, removed
  and added again in one week) and the Tailscale list.

**Monitoring said the wrong thing**
- The Tailscale fallback marked a device online whenever it answered a ping
  in the tailnet, whatever had failed: an HTTP 503, a Home Assistant entity
  in a down state. It now applies only when the check got no answer
  (`unreachable`, `unifi_no_reply`).
- A `down` in the change log that never got its `up` (LuNetka restarted
  meanwhile) counted as "down until now", so every later outage behind that
  device was blamed on it and dropped from "repeated outages". Only a
  device's newest episode can still be open.
- `ping`: at most 48 at once (a macOS app may open 256 files, and each ping
  is a process with two pipes), a time limit with the process killed, and
  `LC_ALL=C` (iputils translates `time=`). When `ping` cannot be started at
  all the result is "unknown", not "N devices are down".
- A reboot was missed when the failures before it were split by an answer
  without an uptime. The Mac's own addresses are read again on each host
  refresh, not once at start (a network that came up later). `localhost`
  (what phones report as their host name) no longer names a tailnet device.
- The port scan wrote an HTTP request to raw print ports (9100–9107, 515):
  many printers print it. They are listed by name only. `::ffff:8.8.8.8` and
  `2002::/16` no longer pass as private addresses.

**Damaged files and bad input**
- `config.yaml` that is not UTF-8, is unreadable or is a v1 file `migrate()`
  cannot read stopped the server from starting; it is the "error" state now.
  The same inputs through Save and Import returned 500 instead of an issue.
- A damaged `secrets.yaml` made every poll cycle fail silently; it is now
  read as empty with a warning in the log. (`auth.yaml` still fails closed on
  purpose: reading it as empty would reopen first-run setup.)
- A cookie with non-ASCII text gave 500 on every route (`compare_digest` on
  text). "Log out other browsers" without a password (Home Assistant Ingress)
  gave 500, now 409. Home Assistant entities from a URL that returns a web
  page gave 500.
- The webhook hint showed `user:password@` from the URL; it shows the host.
- `reload()` woke the poll loop from threadpool threads with a plain
  `Event.set()`; it goes through `call_soon_threadsafe`.
- `auto_vacuum` was set after WAL had written the first page, so it never
  took effect and `history.sqlite` never shrank. New files get it; existing
  ones are left alone (a `VACUUM` of a large file at start-up is in the list).

**Settings and panels**
- "Also send the weekly summary" was dropped by every save (`cleanAlerts`).
- The Test button ignored the device's Tailscale address, so a device that
  polls fine failed its test.
- Edits made while a save was in flight looked saved. A reload or a closed
  tab with unsaved changes now asks (`beforeunload`).
- A failed poll left the port scan "running" for good; a LAN scan kept
  polling after its component was gone and a double click started two; a slow
  summary could replace a newer choice; paging the change log past 2,000
  entries lost the older pages again; the "failures in a row" field fought
  the typing; an integrations error was shown in green; the assistant's
  stream was not aborted when the panel went away; two "×" buttons had no
  label.

**Assistant and weekly summary**
- A failed turn (rate limit, refusal, a language change that never got an
  answer) left messages that made every later request of the conversation
  invalid; the turn is now undone. A conversation in the middle of a turn is
  never the one evicted. Device names cannot close the `<config>` / `<facts>`
  block of the prompt (`<` and `>` are escaped). The Test button's client is
  closed.
- Twelve manual summaries pushed the week's scheduled one out of the file,
  so it was made and sent again. A summary is stored before the paid call,
  so a data folder that cannot be written no longer buys a text every five
  minutes. The week before LuNetka had any history gets no text, bell entry
  or message.
- A proposal's "unmonitored" warning counted every such device, not the ones
  it adds.

**Packaging, Mac, website**
- `latest` is not moved by a pre-release tag; a manual run on a tag does not
  move `edge`; `ci.yml` has read-only permissions; the container healthcheck
  follows `LUNETKA_HOST` as the README says.
- `tools/ha_branch_sync.sh` refuses to publish anything but the pushed main
  (`ALLOW_BRANCH=1` to override).
- Mac: a backend that hangs while starting is killed after SIGTERM, so the
  window does not say "Starting…" for good; a restart asked for during an
  alert is not lost. `build.sh` removes the old `build-info.json` first and
  reads a last line without a newline.
- lunetka.com `haOrigin`: a trailing dot, a typed `:80`, domains made of hex
  letters (`cafe.de` is not an IP), names with `_`; `name@host` is refused.

**Why not everything:** seven findings change what LuNetka says or whom it
lets in (Home Assistant users as admins, a whole remote site going quiet as
"unknown", an integration error shown as devices down, a public demo's AI
budget, two Mac copies on one data folder, import without rollback, leaving
Settings by Back). Each needs a decision, so they open `docs/NAPADY.md`.

**Verified:** pytest 578 (9 new in `tests/test_review_fixes.py`; all 9 fail
on the code before this commit), npm test 201, check:i18n (12 locales), the
frontend build, `swift build` of the Mac app, the website's build check and
`check.py`, `haOrigin` on 18 inputs in Node, `ha_branch_sync.sh --dry-run`.

**Limitations:** nothing here was run against a live server, a real printer,
a real Home Assistant or the built Mac app; the workflow changes run for the
first time on the next push and tag. No new UI strings.


## 2026-12-21 23:32: Home Assistant app 0.9.11, the Mac download is 0.9.11 (`aba1e88`)

- `homeassistant/lunetka/config.yaml` asks for 0.9.11 and the app's own
  changelog has a 0.9.11 section (the larger legend arrow); then
  `tools/ha_branch_sync.sh` copies it to the `home-assistant` branch.
- lunetka.com's "Download for Mac" points to build 165
  (`download/LuNetka.dmg?b=165` in `tools/website/build.py`, the 12 pages
  rebuilt): LuNetka 0.9.11 for macOS, stable channel, made with
  `CHANNEL=stable macos/build.sh` from `1aa998d`. Build 162 (0.9.10) was
  never uploaded.

**Why:** part of the 0.9.11 release the user asked for. The Home Assistant
app moves only after the release workflow for `v0.9.11` finished (tests, the
multi-arch image, the GitHub release) and `:0.9.11` resolves.

**Verified:** the Mac bundle's `frontend/dist` contains the new chevron, its
build checks passed (imports, arm64, macOS 13, no outside links) and
`codesign --verify --deep` is OK; the website's `check.py` (12 pages);
`tests/test_packaging.py`; pytest (see the commit).

**Limitations:** the website goes live only after the user uploads the
`.dmg` and the pages over FTP (`~/Desktop/lunetka-web-…zip`, the `.dmg`
first).


## 2026-12-21 23:27: Version 0.9.11 (`1aa998d`, tag `v0.9.11`)

**What changed**
- Version 0.9.11 in `frontend/package.json` and the lock. The examples in
  `docker-compose.yml`, `deploy/truenas-custom-app.yaml`, the README and
  `docs/macos-app.md` say `0.9.11`.

**What 0.9.11 contains since 0.9.10**
- **A larger legend arrow**: the fold arrow of the legend is a drawn
  chevron as tall as the text instead of a tiny ▸ (`bb94b72`).

**Why**
- The user found the arrow too small right after 0.9.10 and asked for
  0.9.11, so the Docker image, the Home Assistant app and the Mac download
  all get it. The Mac build 162 (0.9.10) was not uploaded; the website will
  point to the 0.9.11 build.
- As with 0.9.10, the Home Assistant app moves to 0.9.11 in a separate
  commit once the image is published.

**Verified**
- On the release tree: pytest 569 passed, `npm test` 201 passed,
  `check:i18n` (12 locales) and the build OK. The release text
  (`release_notes.notes()` against `v0.9.10`'s CHANGELOG) gives the summary
  above, the image `:0.9.11` and the entries since 0.9.10 (592 characters).

**Limitations**
- No `.dmg` on the release (the macOS update key is still not generated).


## 2026-12-21 23:27: A larger legend arrow (`bb94b72`)

- The legend's fold arrow was a ▸ glyph at 10 px, hard to see and to hit
  (the user's report). It is now a drawn chevron of 15 px, as tall as the
  text, turning down when the legend is open and taking the accent colour on
  hover and focus like the word "Legend". The other disclosure arrows were
  checked: the site cards in Settings use a 16 px ›, the `<details>` lists
  keep the browser's own marker; neither needed a change.

**Verified:** on a read-only demo copy (port 8495, stopped afterwards) on a
375 px phone, folded and open. pytest 569, npm test 201, check:i18n.

**Limitations:** 0.9.10 (the image, the Home Assistant app, the Mac build
162 made from `ae75480`) still has the small arrow; 0.9.11 brings it.


## 2026-12-21 23:24: Home Assistant app 0.9.10 (`1f7ca9f`)

- `homeassistant/lunetka/config.yaml` asks for version 0.9.10 and the app's
  own `CHANGELOG.md` (shown by Home Assistant before an update) has a 0.9.10
  section: the header that fits the panel, the ☰ menu and the folding
  legend. `docs/home-assistant-app.md` lists the version.
- Then `tools/ha_branch_sync.sh` copies `homeassistant/` to the
  `home-assistant` branch; the Supervisor offers the update when it next
  reloads the repository.

**Why:** the Publishing steps say to raise the app's version only after the
image of that tag is out, so the Supervisor never offers a version it cannot
pull. The release workflow for `v0.9.10` finished (tests, the multi-arch
image, the GitHub release) and `ghcr.io/oskar-stierand/lunetka:0.9.10`
resolves.

**Verified:** `tests/test_packaging.py` (the version has its changelog
section, the buttons match the branch); pytest (see the commit).


## 2026-12-21 23:19: Version 0.9.10 (`ae75480`, tag `v0.9.10`)

**What changed**
- Version 0.9.10 in `frontend/package.json` and the lock. The examples in
  `docker-compose.yml`, `deploy/truenas-custom-app.yaml`, the README and
  `docs/macos-app.md` say `0.9.10`.

**What 0.9.10 contains since 0.9.9**
- **The map header fits any width**: it measures what fits and shows the
  buttons with text, as icons only, or the AI assistant and the bell with a
  ☰ menu holding the rest and the language. The network name no longer runs
  over the brand (it did between about 760 and 1,350 px, beside the Home
  Assistant sidebar too) and moves to a second row only when it must
  (`398ecdc`).
- **The legend folds into one line** and opens again on a click; it starts
  folded on a phone and remembers the choice (`398ecdc`).
- **Home Assistant**: the app installs from the `home-assistant` branch of
  this repository with an "Add to Home Assistant" button, first run on a
  real Home Assistant OS (`cf188e6`, `10e0598`); lunetka.com has an install
  card for it that works with any Home Assistant address (`f223ef8`).
- **TrueNAS**: the community catalog request truenas/apps#7050 and PR
  truenas/apps#7051, waiting for review (`2ce951e` … `fde963f`).

**Why**
- The user asked for the 0.9.10 release: the new header and legend should
  reach Docker, TrueNAS and Home Assistant installs. A patch bump; the
  configuration format is unchanged.
- The Home Assistant app moves to 0.9.10 in a separate commit once the image
  `:0.9.10` is published (`docs/home-assistant-app.md`, Publishing), so the
  Supervisor never offers a version it cannot pull.
- The TrueNAS catalog app stays at 0.9.9 with its digest while PR #7051 is
  in review; it can follow in the PR later.

**Verified**
- On the release tree: pytest 569 passed, `npm test` 201 passed,
  `check:i18n` (12 locales) and the build OK. The release text
  (`release_notes.notes()` on this CHANGELOG against `v0.9.9`'s) gives the
  summary above, the image `:0.9.10` and every entry since 0.9.9 (2 081
  characters).

**Limitations**
- No `.dmg` on the release (the macOS update key is still not generated).


## 2026-12-21 22:47: Map header that fits any width, a ☰ menu, a legend that folds (`398ecdc`)

- **The problem** (measured on a demo copy with the admin buttons added, and
  the user's screenshot from a phone): the logged-in header holds the live
  time, AI, Review, Summary, Devices, Measure connection, the bell, Settings
  and the language, about 890 px in Czech and up to about 1,000 px in Polish
  or Norwegian, and none of it wrapped above the 760 px phone layout. Below
  about 1,350 px the network name was drawn over the brand, below about
  1,000 px it disappeared, between 760 and 950 px the header was wider than
  the window (the bell, Settings and the language off screen), and on a
  phone the buttons wrapped onto three rows above the name. Beside the Home
  Assistant sidebar a 1,440 px laptop leaves about 1,180 px: right in the
  overlap range.
- **The header now measures what fits** instead of fixed breakpoints
  (`Header.svelte` measures hidden copies of each variant with a
  `ResizeObserver`; `lib/header.js` `headerLayout` decides, tested in
  `tests/header.test.js`). It takes the richest variant that fits, in order:
  1. every button with its text;
  2. every button as an icon only (the text in the tooltip and `aria-label`);
  3. the **primary** buttons (the AI assistant and the bell) as icons plus a
     **☰ menu** with the rest and the language switcher.
  The network name stays on the first row while at least 160 px of it fits
  (shortened with "…" beyond that), otherwise it moves to a second row and
  the richest variant that fits beside the brand is taken; the brand's claim
  goes last. So a visitor with four buttons keeps their text where an admin
  gets icons, and every language and name length is handled without
  thresholds to tune. The menu closes on a click outside, on Esc (focus back
  to ☰) and after a choice; it opens with the focus on its first item; it
  sits above the map and under the side panels (z 48 < 50).
- **The buttons are data now**: `App.svelte` passes `headerActions` (id,
  icon, label, onclick, `primary`, `expanded`, `badge`, `aria`, `iconOnly`)
  instead of markup, so the header can render them as text, icons or menu
  items. The bell stays icon-only with its badge; "Log in" has no icon and
  always shows its text.
- **The legend folds into one line**: a "▸ Legend" button with the line
  swatches and the status dots without words; a click opens the full legend
  and "▾ Legend" folds it again. The choice is kept per browser
  (`lunetka.legend`); until one is made it starts folded on a phone
  (≤ 760 px) and open elsewhere. The map's height follows (TopologyMap
  already watches the page).
- New strings in all 12 locales: `legend.title`, `legend.show`,
  `legend.hide`, `app.menu`.

**Why:** the user asked for a classic mobile menu with the most important
icons (the AI assistant) always visible, and for a legend that folds to one
line. Measuring rather than breakpoints: a first version with fixed
container-query steps (1,600 / 980 / 760 px) worked for the worst case but
hid the text of a visitor's few buttons at 940 px for no reason, which the
user noticed on a local run. The primary set (AI, bell) is what is used most
and what signals news; everything else is one tap away in the menu.

**Verified:** pytest 569; npm test 201 (5 new for `headerLayout` and the
menu split), check:i18n (12 locales), build. In the built-in browser on a
local server with the user's config (a scratch `DATA_DIR` with a copy of
it, port 8496, a random throwaway admin password set through
`/api/setup/password` and never shown; stopped and deleted afterwards):
940 px → ● ✦ 🔔 ☰ with the name beside the brand; the menu lists Review,
Summary, Devices, Measure connection, Settings and the language, takes the
focus, closes on Esc, and "Devices" from it opens `#/devices` and closes it;
600 px and a 375 px phone → the same row, the name below on the phone, the
legend folded to one line and opened by a click (saved as `open`); 1,180 px →
all icons; 1,400 px and 1,500 px → all with text, also after switching to
Polish.

**Limitations:** not yet seen inside the real Home Assistant panel (the next
app release brings it there). The measuring copies are hidden (`inert`,
`aria-hidden`), but some tools that read the DOM rather than the
accessibility tree can list them.


## 2026-12-21 22:16: Website: install on Home Assistant, for any Home Assistant address (`f223ef8`)

- A **Home Assistant** card in the install section of lunetka.com (all 12
  languages), marked "experimental", and a "Home Assistant app" button in the
  hero. Three ways in, so it works wherever the visitor's Home Assistant runs:
  1. **Add to Home Assistant**: a link to My Home Assistant
     (`supervisor_app`, the app id `83230b16_lunetka` and the branch URL). My
     Home Assistant asks once for the address of the visitor's Home Assistant
     and remembers it. Our own button, not the official badge image: the site
     makes no external requests.
  2. **The address field**: the visitor types the address they open Home
     Assistant at; `website/assets/site.js` (`haOrigin`) makes an origin of it
     and opens `<origin>/_my_redirect/supervisor_app?app=…&repository_url=…`
     in a new tab, the same redirect without My Home Assistant (it worked on
     the user's Home Assistant earlier today). Rules: an IP, `*.local` or a
     single name → `http://…:8123`; a domain name without a scheme →
     `https://` (Nabu Casa, a reverse proxy); a full URL keeps its scheme and
     port; a path is dropped; spaces or odd characters are refused with a
     message. A line under the field shows where it will open. The address is
     kept in `localStorage` only, never sent to lunetka.com. Hidden without
     JavaScript.
  3. **By hand**: the menu path and the repository URL with a copy button.
  Plus a line for Home Assistant Container / Core (no apps): Docker and the
  Home Assistant integration in LuNetka.
- `tests/test_packaging.py` checks the website's link and the field's
  `data-app` / `data-repo` against the branch too. `website/README.md`
  explains the card.

**Why:** the user wants the button to work "always", whatever the address of
someone's Home Assistant. My Home Assistant already handles any address but
depends on its own site and asks first; the field reaches the visitor's Home
Assistant directly; the manual URL works when neither does (a Home Assistant
reachable only from another device, a blocked pop-up).

**Verified:** `build.py` and `check.py` (12 pages OK, the brand name never
declined: the Czech line was rephrased); pytest 569. In the built-in browser
on a local preview (port 8473, stopped afterwards): the card in Czech on
desktop and Japanese on a 375 px phone, the hero button in German; the field
turns `100.124.1.59:8123` into the right `_my_redirect` link (window.open
stubbed, nothing opened), remembers it after a reload, refuses
`nesmysl tady`; `haOrigin` run in Node on 21 inputs (IPv4, IPv6, `.local`,
Nabu Casa, pasted URLs with paths, other schemes). The German strings use
"du" like the rest of that page.

**Limitations:** the site is uploaded by hand (FTP), so lunetka.com changes
only after the upload. The translations of Home Assistant's own menu path
(Settings → Apps → …) follow Home Assistant's wording as far as known; a
Home Assistant in another language may name a step slightly differently.


## 2026-12-21 22:07: Home Assistant app: the first run on a real Home Assistant OS (`10e0598`)

- Roadmap and `docs/home-assistant-app.md`: the first test on the user's
  Home Assistant OS (Chmelnice). The My Home Assistant link opened on that
  instance (`/_my_redirect/supervisor_app?app=83230b16_lunetka&repository_url=…`)
  added the repository and showed LuNetka in the store, so the computed app
  id is right. The Supervisor's log: clone of the repository, image
  `ghcr.io/oskar-stierand/lunetka:0.9.9` pulled, `83230b16_lunetka`
  installed, Ingress panel, started. The store showed the icon, the logo,
  "Experimental" and the security rating 5 as computed. The user: the panel
  opened logged in with the Home Assistant account, the wizard ran, a
  backup of the home network was loaded, "everything works".
- Still to try (kept as open items): Home Assistant entities and
  notifications through the Supervisor, `lan_access` off, an update, a
  backup restore, the other architecture; then `stage: experimental` goes.
- **Tailscale in Home Assistant**, written up as an open item: the Tailscale
  app (`hassio-addons/app-tailscale`) maps no socket for other apps, so
  Tailscale checks show `tailscale_unavailable`; ping on `100.x` works because
  `userspace_networking` defaults to off (a `tailscale0` on the host). To
  reach the home LAN from the cottage the host needs subnet routes: the
  tailnet has only `homeassistant` offering `192.168.254.0/24`, so TrueNAS
  would advertise `192.168.0.0/24` (approved in the admin console) and the
  Tailscale app would turn on `accept_routes` (default off). LuNetka needs no
  change for that: `backend/presence.py` stops calling the site away as soon
  as a device answers on its home address. Not set up yet (the user's
  decision). A "Tailscale API" source (read-only OAuth client) stays an idea
  for tailnet device state without the socket.
- The empty repository `oskar-stierand/lunetka-home-assistant` was deleted
  by the user.

**Verified:** the Supervisor's log and app list read through the Home
Assistant connector (read-only); the Tailscale app's `config.yaml` and
`DOCS.md` (options, defaults, `map`); the tailnet's routes from the Mac's
`tailscale status` (read-only); `gh repo view` of the deleted repository.
pytest (see the commit).


## 2026-12-21 21:38: Home Assistant app in the `home-assistant` branch, "Add to Home Assistant" button (`cf188e6`, branch `b80b8b9`)

- **The app repository is a branch of this repository**:
  `https://github.com/oskar-stierand/LuNetka#home-assistant`. The Supervisor
  accepts `URL#branch` (`RE_REPOSITORY` in its `validate.py`), clones only
  that branch and reads `repository.yaml` from its root. The branch holds
  exactly the folder `homeassistant/`; `tools/ha_branch_sync.sh` copies the
  committed folder there (an orphan branch, one commit per sync naming the
  main commit; `--dry-run` shows the change). Change the app on `main`, never
  in the branch.
- **"Add to Home Assistant" button** (My Home Assistant `supervisor_app`)
  in the README's Home Assistant section and on the branch's front page:
  it adds the repository and opens LuNetka in the app store in one click.
  `83230b16_lunetka` is the Supervisor's id of the app (SHA-1 of the
  lowercased repository URL with `#home-assistant`, first 8 characters,
  checked against the Tailscale app's `a0d7b954`); `tests/test_packaging.py`
  recomputes it, so renaming the branch without the buttons fails.
- `homeassistant/` is now the branch's content: a user-facing `README.md`
  with the button, `LICENSE` (copy of the AGPL text) and
  `.github/workflows/lint.yaml` (the app linter `frenck/action-app-linter`
  `v2.21.3`; its README says `v3.0.0`, which is not tagged). The former
  `homeassistant/README.md` (developer notes) moved to
  `docs/home-assistant-app.md`, updated: why not in the default store, the
  branch, publishing steps (raise `version` after each image release, then
  sync).
- `DOCS.md`, the main README and the roadmap use the branch URL; the roadmap
  has the website button and the optional unofficial catalog and forum post
  as open items.

**Why:** the user wants LuNetka in the Home Assistant app store without
pasting a URL. That is not possible for a third-party app: the store shows
five fixed repositories (Official apps, Home Assistant Community Apps,
ESPHome, Music Assistant, local apps), Community Apps does not accept
third-party apps, and the new Marketplace (2026.11) does not install apps.
The My Home Assistant button is the closest: one click and a confirmation.
A separate repository `oskar-stierand/lunetka-home-assistant` was created
first (empty); the user then chose a branch, to keep one repository. A git
submodule would not work: the Supervisor reads the root of what it clones.

**Verified:** pytest 569 passed (the new button test included). The sync
script against a local bare origin: the first run made an orphan branch with
the 12 files, a second run changed nothing, a changed and a deleted file were
carried over, no helper branch or worktree was left. The badge and the
redirect URL answer 200.

**Limitations:** the empty repository `oskar-stierand/lunetka-home-assistant`
still exists: the user asked to delete it, but `gh` lacks the `delete_repo`
scope, so the user deletes it (web: *Settings → Danger Zone*). Not yet tried in a real
Home Assistant; the website has no button yet.


## 2026-12-21 21:23: TrueNAS catalog: PR #7051 ready for review (`fde963f`)

- PR [#7051](https://github.com/truenas/apps/pull/7051) moved from draft to
  ready for review at the user's request; `POSTUP-ZALISTOVANI.md` step 5 says
  so.

**Why:** its three workflows (lint, Apps Test Suite, dev_catalog_validation)
stood at `action_required`: a first-time contributor's fork needs a
maintainer to approve the runs, and maintainers may only look at PRs that are
not drafts. The checks passed locally (`e729389`).

**Left:** "All automated CI checks pass" stays unticked until their CI is
green; the issue #7050 has no response yet.


## 2026-12-21 21:18: TrueNAS catalog: App Request #7050 and draft PR #7051 (`1c123a3`)

- Opened in `truenas/apps` from the user's account, at the user's request:
  the issue [#7050](https://github.com/truenas/apps/issues/7050)
  "[App Request]: LuNetka" (the form's fields as headings, the text of
  `APP-REQUEST.md` part 1, linking the `add-lunetka` branch) and the draft PR
  [#7051](https://github.com/truenas/apps/pull/7051) "Add LuNetka to the
  community train" from `oskar-stierand/apps:add-lunetka` (part 2, issue
  number filled in; "Only modified files under /ix-dev/" unticked because
  of `cspell.config.yaml`). Maintainers can modify the branch.
- `APP-REQUEST.md` has the issue number; `POSTUP-ZALISTOVANI.md` marks step
  4 done and step 5 as a draft waiting for CI; the roadmap links both.

**Limitations:** the issue has no labels: `gh` cannot set them (`triage`
does not exist, and only maintainers label issues; the web form adds
`app-request` itself). The PR shows no checks yet; workflows from a first-time
contributor's fork wait for a maintainer's approval. Next: when CI is green,
tick "All automated CI checks pass" and mark the PR ready for review.


## 2026-12-21 21:11: TrueNAS catalog: the checks pass in the fork, `add-lunetka` pushed (`e729389`, fork `2bcf6cf`)

- `deploy/truenas-catalog/lunetka/app.yaml`: `lib_version_hash` of library
  2.3.24 as `truenas/apps` has it now (`e7d267a3…`) and the catalog app's
  `version` 1.0.3 → 1.0.4, both written by their `ci.py`.
- The fork `oskar-stierand/apps` (made by the user) has the branch
  `add-lunetka` (`2bcf6cf`): `ix-dev/community/lunetka/` and the words
  `lunetka`, `netka`, `oskar`, `stierand` in `cspell.config.yaml`. It is
  based on `truenas/apps` `master` at `2a91d65`. No issue or PR is open yet.

**Why:** step 3 of `POSTUP-ZALISTOVANI.md`, with the user's consent to run
the catalog's own scripts.

**Verified:** in a copy of the fork: `port_validation.py` (no duplicate,
30688 is LuNetka's), `ci.py` with `basic-values.yaml` and
`host-network-values.yaml` (the app with image `0.9.9@sha256:4589b443…`
started and was healthy; the basic run failed once with "no attribute
'render'", as on 2026-12-19, and passed when run again), `check_metadata.py`
(up to date). The fork's files are the same as the tested copy.

**How it ran on Apple silicon (not in the repositories):** Colima only mounts
one folder, so the checks ran in a temporary copy of the fork inside it,
removed afterwards; Colima's settings were not changed. The catalog's
renderer image is amd64 only and neither QEMU nor Rosetta has `openat2`
(errno 38), so a local image `lunetka-local/apps_validation:slim` adds a
`.pth` hook in `/usr/lib/python3/dist-packages` that falls back to `os.open`
on `ENOSYS`; in the temporary copy `common.py` pointed at it and `ci.py`
skipped the pull. Neither change is in the fork. The wrapper image stays in
Colima for the next run.


## 2026-12-21 21:01: TrueNAS catalog PR from the personal fork `oskar-stierand/apps` (`72c018a`)

- The catalog PR is to come from a fork under the author's own account,
  `oskar-stierand/apps`, not the organization's `LuNetka/apps`. Changed in
  `POSTUP-ZALISTOVANI.md` (with how to tell the right fork: "Contribute back
  to truenas/apps", not the LuNetka repository), `APP-REQUEST.md` (the PR
  says maintainers may push small fixes), the catalog README and the roadmap.
- The previous entry's time is corrected to 20:55, the time of its commit
  (it said 21:05, written without checking the clock).

**Why:** the user's decision. The repository and the image already stay
under `oskar-stierand`, so a personal fork is consistent; and only a
personal fork can offer *Allow edits by maintainers*, so TrueNAS reviewers
can fix small things themselves instead of waiting for a round trip. The
organization's name on the PR was the only gain of the organization fork.
While forking, the user had the LuNetka repository itself on the fork page;
the procedure now says how to recognise that.

**Verified:** no `LuNetka/apps` left in `deploy/` or `docs/`; pytest (see
the commit).


## 2026-12-21 20:55: TrueNAS catalog: port 30688, the listing procedure (`129e65d`)

- **Port 30684 → 30688.** `truenas/apps` merged a change to `cleanuparr`
  (#7021, 2026-12-21) whose HTTPS port defaults to 30684, so the catalog's
  `port_validation.py` would now fail the LuNetka PR as a duplicate. 30688 is
  the lowest free port in 30000–40000 (30685–30687 went to `hydra-torrent`,
  `lithium` and `thingport` the same day). Changed in `questions.yaml`,
  `host-network-values.yaml`, the rendered test app, the test guide, the
  drafts, the catalog README and the roadmap. Docker and the Custom App stay
  on 8467.
- **`POSTUP-ZALISTOVANI.md`**: the procedure from the fork (`LuNetka/apps`)
  through the checks, the App Request issue and the draft PR to the review
  and the switch of the author's NAS from the Custom App to the catalog app
  (Host Path to the existing data, the new port). Czech, like
  `TEST-NA-TRUENASU.md`, because it is the author's checklist. The catalog
  README links it.

**Why:** the user asked how ready the catalog listing is and for the
procedure. Checking the live `truenas/apps` found the port clash and that the
library 2.3.24 now has another hash (`e7d267a3…`, the app still says
`db4ec788…`); `ci.py` in the fork rewrites it, so it is a step of the
procedure, not a change here.

**Verified:** a shallow clone of `truenas/apps` at its 2026-12-21 18:27 UTC
commit, read as data: the default ports of every `questions.yaml` (30684 only
in `cleanuparr`, 30688 free), the library hashes, the newest community apps'
`app.yaml` keys (same as ours), the issue and PR templates (unchanged since
our drafts), no "lunetka" issue or app yet. pytest (see the commit).

**Not run:** `port_validation.py`, `ci.py` and `check_metadata.py` from the
clone: auto mode blocks running downloaded scripts without the user's
consent; the procedure has them as step 3.


## 2026-12-21 20:48: TrueNAS catalog app pinned to 0.9.9, Home Assistant app status (`2ce951e`)

- `deploy/truenas-catalog/lunetka/`: `app_version: 0.9.9` and the image
  `tag: "0.9.9@sha256:4589b443…"` (the multi-arch index digest of
  `ghcr.io/oskar-stierand/lunetka:0.9.9`, same as `:latest`). The catalog
  wants the tag pinned by digest; it waited for a release since 0.9.8. The
  catalog's own `version: 1.0.3` stays (the app is not in the catalog yet).
- `APP-REQUEST.md`: the version and image with the digest filled in; only the
  issue number is left to fill before posting.
- Roadmap: the 0.9.9 release item of the Home Assistant app is done (the
  Supervisor can pull `image:0.9.9` now); the separate repository and the
  test on a real Home Assistant OS stay open as their own items. The catalog
  digest item is done.

**Why:** the user asked to bring the state of the TrueNAS and Home Assistant
apps up to date after the 0.9.9 release.

**Verified:** the digest read from GHCR's registry API for `0.9.9` and
`latest` (both `sha256:4589b443…`); the `Release image` workflow of `v0.9.9`
succeeded and the GitHub release `LuNetka 0.9.9` exists. pytest (see the
commit). The catalog's `ci.py` was not re-run for the new tag (it renders
the same templates; only the image tag changed).

**Not changed:** the user's own TrueNAS Custom App (`luneta`) runs `:edge`
with `pull_policy: always`; it reported `version: edge` and TrueNAS shows an
update. It was left alone (the TrueNAS access here is read-only).


## 2026-12-21 20:41: Version 0.9.9 (`f36aa87`, tag `v0.9.9`)

**What changed**
- Version 0.9.9 in `frontend/package.json` and the lock. The examples in
  `docker-compose.yml`, `deploy/truenas-custom-app.yaml` and the README say
  `:0.9.9`. The Home Assistant app (`homeassistant/lunetka/config.yaml`)
  already asked for 0.9.9, so this tag is what makes it installable.

**What 0.9.9 contains since 0.9.8**
- **LuNetka as a Home Assistant app** (experimental): a sidebar panel
  (Ingress) that signs you in with your Home Assistant login, Home Assistant
  entities and notifications through the Supervisor without a token, and the
  option "Access from the network" (`2fa64f7`).
- **Devices page** (`#/devices`): every device with its availability chart,
  linked from the map and the macOS menu (`59c4f07`, `7a75a22`, `ddddb48`).
- **Access**: "Forgot password?" with a one-time code in the server log and
  the data folder, a better login page (show password, Caps Lock, lockout
  countdown, "Remember me") and Settings → Access (`842c57e`, PR #2).
- **LuNetka for macOS** (unsigned, Apple silicon, macOS 13+): the map in its
  own window, the menu-bar icon with the network state, offline devices and
  the password reset code; signed self-updates are built but not switched on
  yet (`c5b9f3f` … `ddddb48`).
- Tailscale switched off on the LuNetka host is shown as such (`58f0327`);
  new devices from the client lists appear on the bell (`52c605c`).
- The project website lunetka.com in 12 languages (`ea5cf45`, `e09ebba`,
  `72a8832`), GitHub Releases made from this file (`93e24d3`), the TrueNAS
  catalog drafts and the trademark check (`93e24d3`), the promo video
  tooling (`4c9bb30`).

**Why**
- The user asked for the 0.9.9 release: the Home Assistant app installs
  `image:version`, so it needs a published 0.9.9 image, and the Devices page
  and the password reset should reach Docker and TrueNAS installs. A patch
  bump keeps the 0.9.x line; the configuration format is unchanged.
- The TrueNAS catalog app (`deploy/truenas-catalog/lunetka/`) stays at
  `0.9.8` for now: its tag is pinned with a digest when the catalog PR is
  prepared.
- This is the first tag with the `github-release` job, so 0.9.9 is the first
  release on the GitHub Releases page.

**Verified**
- On the release tree: pytest 568 passed, `npm test` 196 passed,
  `check:i18n` (12 locales) and the build OK. The release text
  (`release_notes.notes()` on this CHANGELOG against `v0.9.8`'s) gives the
  summary above, the image `:0.9.9` and every entry since 0.9.8 (3 344
  characters).

**Limitations**
- No `.dmg` is attached to the release: the macOS workflow publishes only with
  the update key, which is not generated yet. The Mac download stays on
  lunetka.com.
- The Home Assistant app is not yet tried on a real Home Assistant OS.


## 2026-12-21 20:37: Merge phase 9 (GitHub Releases, catalog drafts) into main (`fc444f2`)

- Merges `claude/faze9-zverejneni-eb6b35` (`93e24d3`) into main, which had
  the Home Assistant app (`2fa64f7`) since the branch started.
- The only conflict was the top of this file: both branches added an entry
  and both filled in `4c9bb30`. Kept both entries (newest first) and gave
  each its hash.

**Verified:** after the merge pytest 568 passed, `npm test` 196 passed,
`npm run check:i18n` OK, `npm run build` OK.

## 2026-12-21 20:36: Phase 9: GitHub Releases, the repo stays under the author, catalog drafts, trademark check (`93e24d3`)

- **GitHub Releases from the CHANGELOG.** `tools/release_notes.py <tag>`
  writes the release text: the "What X contains since Y" section of the tag's
  "Version X" entry, how to get it (image name from the owner, macOS from
  lunetka.com) and the titles of every entry added since the previous
  `v*.*.*` tag. "Added" means the entry's date and time is not in the previous
  tag's CHANGELOG (not the whole heading: the hash is filled in a commit
  later). `release.yml` has a new job `github-release` (tags only, after the
  image is pushed) that creates the release or updates its notes; `macos.yml`
  uses the same notes and, if its create loses the race with that job,
  uploads to the existing release. Why: there were no GitHub releases at all
  (the macOS workflow only publishes with an update key, which is not set
  yet); release notes written by hand would drift from the CHANGELOG, which
  already has a curated summary in every version entry since 0.9.7.
  `tests/test_release_notes.py`.
- **The repository stays at `oskar-stierand/LuNetka`** (the user's decision
  after weighing the move to the `LuNetka` organization). A transfer moves
  stars, issues and watchers, but not the GHCR image: the old package keeps
  its download count under the personal account, a new
  `ghcr.io/lunetka/lunetka` would start at zero, the repository's Actions
  lose access to the old package, and every install would have to switch
  image names. The TrueNAS catalog does not need an organization, so the
  catalog PR no longer waits for anything but the pinned digest. The
  organization stays empty, only reserved. `docs/move-to-organization.md`
  keeps what a later move would need: what GitHub redirects and what not, a
  checklist, every file that hard-codes `oskar-stierand`, and a `skopeo` step
  that would copy each tag to the old image name (not added to
  `release.yml`, since no move is planned).
- **TrueNAS catalog drafts** in `deploy/truenas-catalog/APP-REQUEST.md`:
  the *App Request* issue (the fields of `truenas/apps`'s form) and the PR
  description (its `app_addition.md` template), with placeholders for the
  issue number, version and digest. Nothing posted. The catalog README's
  pre-PR list no longer has the move step; `cspell` gets `oskar` and
  `stierand` for the image path. The PR is to come from a fork owned by the
  organization (`LuNetka/apps`), so it shows LuNetka rather than a personal
  account; the drafts note that an organization's fork cannot allow edits
  by maintainers. A separate repository for the TrueNAS app (as for the Home
  Assistant add-on) was considered and rejected: TrueNAS 24.10+ cannot add
  third-party catalogs, so nobody could install from it; the app lives in
  `truenas/apps` once merged.
- **Trademark check** (TMview, WIPO Global Brand Database; ÚPV direct not
  reliably searchable by a tool) written into the roadmap with links: no
  "LUNETKA" mark found; similar marks are expired or in other classes. Not
  legal advice. `lunetka.cz` is a FORPSI parking page.
- **Roadmap**: the Devices page (done 2026-12-20) added to phase 13; phase 9
  items marked done / prepared / blocked with what unblocks them (support
  links wait for the author's real accounts; the org move item is replaced by
  the decision to stay). README: the Roadmap summary is current again (it
  still called AI change proposals "next") and *Updating* points to the
  Releases page.
- CHANGELOG: the entry below gets its hash `4c9bb30`.

**Verified:** `release_notes.py` on the real tags v0.9.7, v0.9.8 and v0.8.1
gives the expected text; the workflows parse as YAML. pytest 557 passed
(none skipped), `npm test` 195 passed, `check:i18n` (12 locales) and the build OK.

**Limitations:** the workflow changes are not run yet (they run on the next
tag); `actionlint` was not available. The move facts come from GitHub's docs
of 2026-12-21; they do not say whether package download counts could ever be
carried over.
No release exists for the old tags; the roadmap has the two commands to add
them by hand.

## 2026-12-21 20:24: LuNetka as a Home Assistant app (`2fa64f7`)

- **`homeassistant/`**: LuNetka as a Home Assistant **app** (called "add-on"
  until 2025), the whole content of a future separate repository
  `LuNetka/home-assistant`: `repository.yaml`, `lunetka/config.yaml`,
  `DOCS.md`, `README.md`, `CHANGELOG.md`, a 128 px icon and a 250×100 logo
  (from `deploy/truenas-catalog/assets/icon.svg`), option translations en + cs.
  - **The published multi-arch image** (`image: ghcr.io/oskar-stierand/lunetka`,
    `version` = its tag), not an HA base image: amd64 + arm64 already exist,
    the entrypoint already drops to uid 568 keeping `NET_RAW`, and a second
    build would only add upkeep. `stage: experimental` until a real HA OS test.
  - **Host network + `NET_RAW`** (the LAN scan, UPnP, UniFi/TP-Link discovery,
    the NIC speed, ping), **Ingress** on the same port 8467
    (`ingress_port: 8467`, `panel_icon: mdi:lan`), `homeassistant_api: true`.
    Security rating 5 (5 + 2 Ingress − 1 host network − 1 `NET_RAW`).
  - **A separate repository** (the user's choice) instead of `repository.yaml`
    in this repository: the Supervisor clones the whole repository and treats
    every `config.yaml` as an app, so `backend/demo/config.yaml` would log a
    warning in every Home Assistant, and the clone would be ~19 MB.
- **`backend/hassio.py`**, on with `LUNETKA_INSTALL=homeassistant` (set by the
  app) or, without `LUNETKA_INSTALL`, a `SUPERVISOR_TOKEN`:
  - **Ingress login** (the user's choice: trust Home Assistant): a request
    whose TCP peer is the Supervisor (`172.30.32.2`) and that carries
    `X-Remote-User-Id` is LuNetka's admin with no password; `/api/auth` says
    `ingress: true` (no `session_expires`). The panel is admin-only
    (`panel_admin` default). The app sets `FORWARDED_ALLOW_IPS=""`, so uvicorn
    never rewrites the peer from `X-Forwarded-For` and a local process cannot
    pose as the Supervisor. Alternative rejected: the LuNetka password in the
    panel too (a second login for someone HA already authenticated).
  - **The first password only from the panel**: `/api/setup/password` from
    the LAN is 403 `set_password_in_home_assistant`, so whoever reaches port
    8467 first cannot claim the admin of an install that never needed a
    password. In the panel `/api/admin/password` needs no current password
    (it may not exist yet, or be the forgotten one).
  - **Home Assistant API without a token**: `Store.load_secrets()` uses
    `http://supervisor/core` + `SUPERVISOR_TOKEN` when there is no HA token
    and the URL is empty or that same address (so saving the Integrations
    form, which sends the URL it shows, keeps working). An own URL + token win.
  - **`lan_access` option** (the user's choice: an option, on by default):
    off → only the Supervisor and loopback (the image's `HEALTHCHECK`) are
    answered, everything else 403 `lan_access_disabled`. Read once from
    `/data/options.json`; HA restarts the app when options change.
  - `install_kind()` knows `homeassistant`.
- **Frontend**: the wizard skips the password step in the panel; Settings →
  Access in the panel hides the current password and the session/logout part
  and explains what the password is for; on the LAN, before a password exists,
  the wizard and the "create password" page are replaced by a pointer to the
  HA panel (`needsHaPanel` in `lib/access.js`). New keys in all 12 locales:
  `login.reset.where_homeassistant`, `login.ha_panel_title`, `login.ha_panel`,
  `settings.ingress_hint`, `settings.ingress_no_password` (Czech, Polish and
  Hungarian rephrased so "LuNetka" is never declined).
- **Docs**: README "Install on Home Assistant (preview)" and the reset-code
  table, a website draft in `homeassistant/README.md`, the Tailscale notes
  (the community Tailscale app keeps its socket; Tailscale checks are
  "unknown", ping on `100.x` works with its default kernel networking, remote
  sites need *Accept routes*), ROADMAP section.
- **Verified**: `tests/test_hassio.py` (9) and HA checks in
  `tests/test_packaging.py`; pytest, `npm test`, `npm run check:i18n`,
  `npm run build`. The config against the linter's JSON schema
  (`frenck/action-app-linter`, formerly `action-addon-linter`: 0 errors) and
  its rules read from the source; the linter itself was not run (running
  code straight from GitHub was not allowed here). A local run of the image
  built from this tree on a Docker network like `hassio` with an nginx fake
  Supervisor at `172.30.32.2`: healthy, data owned by 568 with ambient
  `NET_RAW`; Ingress `/api/auth` → admin, the same headers from the LAN (also
  with a forged `X-Forwarded-For`) → not; the UI in an iframe under
  `/api/hassio_ingress/<token>/` (relative assets, no X-Frame-Options); ping
  of the Supervisor online; a `home_assistant` check and the entity list
  through `http://supervisor/core` with the Supervisor token; LAN first
  password 403, panel password → LAN login works; `lan_access: false` → LAN
  403, Ingress 200, still healthy.
- **Not verified / limits**: no real Home Assistant OS (AppArmor profile,
  host-network Ingress, Supervisor capabilities, aarch64 hardware); the port
  is fixed at 8467; the logged-in map header overlaps the title in a narrow
  panel (pre-existing, more visible beside the HA sidebar); `version: 0.9.9`
  must be released before the app installs.
- `.gitignore`: `homeassistant/lunetka/config.yaml` is kept (every other
  `config.yaml` is personal and ignored).
- CHANGELOG: the entry below gets its hash `4c9bb30`.

## 2026-12-20 23:50: tools/video: the promo video tooling (`4c9bb30`)

- **`tools/video/`**, the scripts behind the 15-second promo video (English;
  web, YouTube and social; 16:9 and 9:16). The people shots come from an AI
  video tool (anex.sh), the app shots are recorded here:
  - `record_server.py`: the demo network (`LUNETKA_DEMO=1`) with an outage on
    demand (`touch DATA/nas-down`, backdated so the bell and the change log
    already show it) and a scripted AI assistant (a fake client that calls the
    real `get_status` tool and streams a plain-text answer; no API key, no
    network call). Flaky demo devices are removed so only the NAS goes red.
  - `record.mjs`: drives Chrome over CDP and records frames with
    `captureScreenshot` at device scale (wide 1280×720 / 960×540, tall
    432×768), drags the map away from the left edge (it opens the AI peek)
    and hides the demo bar, the caret and the selection.
  - `overlays.mjs`: transparent caption PNGs, slates and the end card,
    rendered in headless Chrome.
  - `edit.py`: the ffmpeg timeline (people 3×1.5 s, map, outage and AI 2.5 s
    each, end card 3 s), with `--people-wide/--people-tall/--music`.
- Why in git: the scripts were the only work of the day that existed only on
  this Mac; the recordings and videos in `build/video/` can be made again from
  them and stay ignored.
- CHANGELOG: the entry below gets its hash `72a8832`.

**Verified:** the Python scripts compile and the `.mjs` files pass
`node --check`; they produced the draft videos earlier today. pytest is
unaffected (no tests import them).

**Limitations:** the people clips are not made yet; two caption overlaps in
the tall format and the dropped clip audio are still open in the video work.

## 2026-12-20 23:44: Website: the Mac download link carries the build number (`72a8832`)

- The "Download for Mac" button now links to `download/LuNetka.dmg?b=145`
  (`MAC_DMG` in `tools/website/build.py`, used by `page.html`). The file name
  stays fixed (`LuNetka.dmg`), but the query changes with every new `.dmg`, so
  a browser that cached the old file fetches the new one. Why: the host sends
  no `Cache-Control`, only `Last-Modified`/`ETag`, so heuristic caching could
  keep serving an older build after an upload. Alternative considered: a
  versioned file name per build; rejected because the README promises a link
  that never changes and old files would pile up on the hosting.
- New build for the web: 0.9.8-dev.145+`ddddb48` (the Devices page and the
  password reset code in the Mac app). The upload zip (`build/`, not in git)
  holds `download/LuNetka.dmg` and the 12 pages.
- `website/README.md`: raise `MAC_DMG` with each new `.dmg`, upload the `.dmg`
  first, then the pages.
- CHANGELOG: the entry below gets its hash `ddddb48`.

**Verified:** `build.py` and `check.py` (12 pages OK), `tests/test_website.py`,
pytest 554 passed; the zip tests clean.

**Limitations:** the number is raised by hand; the live site changes only once
the user uploads the zip over FTP.

## 2026-12-20 23:35: Mac app: the Devices page and the password reset code (`ddddb48`)

- **Devices in the app.** "Devices" (⌘D) in the menu-bar menu and Window →
  Devices (⌘2) open the device list (`#/devices`). The offline devices are
  listed under the status line (at most 5, then "N more…" to the list); a
  click opens the map with that device's detail (`#/?node=<id>`). For that,
  `StatusPoller` keeps each offline device's id with its name, and
  `MapWindowController.go(hash)` changes `location.hash` in a loaded page (the
  web app follows `popstate`) or loads the page with the hash.
- **Password reset code** (new `PasswordReset.swift`): "Password Reset Code…"
  in the menu-bar menu shows the one-time code in an alert with Copy Code /
  Open Sign-in Page / Close. It reuses a still-valid code from
  `password-reset-code.txt` in the data folder, otherwise asks the backend for
  a new one (`POST /api/password-reset`, the call the login page makes) and
  reads it from the file. Why: the Mac app runs the backend and the data
  folder is the user's own, so showing the code there is no weaker than the
  file. Opening the file by hand ("Show Data in Finder") was the only way
  before. Failures (backend not running, 429, 409 with no password, 403 in a
  demo) get their own message.
- **Login page**: the macOS instructions (`login.reset.where_macos`, all 12
  locales) now point to the menu item; the file is still mentioned.
- App texts in English and Czech (the app has only these two so far).
- Docs: `docs/macos-app.md` (menu, pages, reset code); the ROADMAP item for the
  Mac menu entry is done.
- CHANGELOG: the merge entry below gets its hash `7a75a22`.

**Verified:** a separate test copy (`BUNDLE_ID=com.lunetka.LuNetka.test`,
`DATA_FOLDER="LuNetka Test"`) with the user's own network config and a
throwaway password: Window → Devices opened the list (15 of 19 online), a
`#/?node=` link opened the map with the detail, a reset code was created and
the app's parser read it (an expired one is rejected). pytest 554 passed, npm
test 195/195, check:i18n clean, build ok.

**Limitations:** the menu-bar menu items and the code alert were not clicked
in the test (they need full-screen control); app texts in the other 10
languages are still to do.

## 2026-12-20 23:14: Merge the Devices page into main (`7a75a22`)

- Merges `59c4f07` (branch `claude/devices-page-5fed9a`) after PR #2 (the
  access work) landed. The only conflict was this file: both branches added an
  entry and the overview's `frontend/src/lib/*` line; both are kept. The two
  branches also both touched `App.svelte` and the locale files; git merged
  those on its own.
- Filled in the hashes: the access entry (`842c57e`) and the Devices page
  (`59c4f07`).
- Verified after the merge: pytest, `npm test`, `npm run check:i18n`,
  `npm run build`.

## 2026-12-20 23:05: Devices page: every device with its availability chart (`59c4f07`)

**What changed**
- A new page `#/devices` ("Zařízení" / "Devices", a ▦ button in the map's
  header): every monitored device, one under another, grouped by location
  (config order; a group "Other" for devices without a known location), in
  the map's tree order. A row shows the live state dot, the type icon, name
  and address, the history chart (latency line + state strip, hover for one
  bucket), the availability over the chosen range and the latency now (red
  "down" when it is down). A search box filters by name / address / MAC
  (`matchNode`, the same as Settings).
- One range switch (24 h / 7 d / 30 d) for the whole page, remembered in
  this browser (`localStorage` `lunetka.devicesRange`).
- Network elements without a check (internet nodes, unmanaged switches) have
  no history: they are named in one line under their location
  ("Bez sledování: Internet, Switch") instead of empty rows.
- A device's name links to `#/?node=<id>`: the map with that device's detail
  open. The same hash works as a deep link from anywhere. App opens the
  drawer and replaces the address with `#/` (so Back returns to the list, and
  a reload does not reopen the drawer). Entering the list closes a drawer left
  open on the map.
- The drawer's chart is now a shared component, `HistoryChart.svelte`
  (`NodeHistory.svelte` keeps the range switch and availability, and uses it);
  the chart's height is a prop (the list uses a lower one).
- `lib/devices.js`: `deviceGroups`, `nodeLink` / `linkedNode`, `readRange` /
  `writeRange` and `queue` (at most N tasks at once), with
  `frontend/tests/devices.test.js`.
- 12 new strings (`devices.*`) in all 12 languages.

**Why / decisions**
- Loading: one request per row through the existing `GET /api/history/{id}`
  (and `/api/demo/history/{id}` in demo mode), only for rows on screen or
  within 300 px of it (IntersectionObserver), at most 4 at a time, refreshed
  every 60 s while visible. Measured before choosing: on a generated
  120-device `history.sqlite` (7 days of per-minute samples + 30 days hourly,
  30 MB) `History.query` takes 0.6–0.7 ms per device for any range, and 120
  sequential HTTP requests take 0.85 s in total (~7 ms each, ~8.6 kB per
  reply). A screen shows about ten rows, so a batch endpoint would only move
  ~1 MB of JSON for rows nobody looks at; no backend change was needed.
- Public like the map: the page shows whatever the map shows (the history
  endpoint is already public), also in the demo. It is not behind the admin
  login like the change-log page.
- One range for the page rather than per row: comparing devices only makes
  sense over the same period, and it is one control instead of a hundred.
- `App.svelte` changes are kept small (route, header button, page branch,
  the deep-link effect) because the login/password work edits the same file
  in parallel.

**Verified**
- `npm test` (new `devices.test.js`: grouping, "other", search, link
  round-trip incl. odd ids, remembered range incl. broken storage, queue
  limit/order/errors), `npm run check:i18n`, `npm run build`, `.venv/bin/pytest`.
- In the browser on a `LUNETKA_DEMO=1` scratch server and on a normal
  scratch server with the generated 120-device config + history, at 1280 px
  and 375 px: rows, 24 h / 7 d switch and its memory across a reload, search,
  lazy loading (27 of 123 rows loaded after scrolling to the end), name →
  map with the drawer open, Back → the list, `#/?node=nas` on a fresh load.

**Known limitations**
- The availability column is the chosen range only; the drawer still shows all
  three.
- Rows are not sortable (e.g. worst availability first): that would need every
  history loaded, which the lazy loading avoids.
- `tools/website/demo_server.py` fails on `backend/demo/config.yaml` itself
  (`KeyError` in the demo's UniFi table for `router`); the demo was run with
  `LUNETKA_DEMO=1` instead. Not changed here.

## 2026-12-20 22:49: Access: forgotten password, a better login page, Settings → Access (`842c57e`, PR #2 `7fa9374`)

**What changed**
- **Forgotten password without e-mail or cloud.** The login page has a
  "Forgot password?" link. "Create reset code" (`POST /api/password-reset`)
  makes a one-time code (8 characters, `XXXX-XXXX`, no 0/O/1/I/L), valid
  15 minutes, used once, and writes it **only** to the server's stderr (the
  TrueNAS app log, `docker logs`, the Mac app's log, the terminal) and to
  `DATA_DIR/password-reset-code.txt` (mode 600), never to the browser.
  `POST /api/password-reset/confirm {code, password}` sets the new password
  (which rotates the session key: every other browser is out) and logs this
  browser in. The page tells the user where the code is for their install,
  from the new `install` field of `/api/auth`: `LUNETKA_INSTALL` set by the
  Dockerfile (`docker`), the TrueNAS catalog template and the custom-app YAML
  (`truenas`) and `macos/launcher.py` (`macos`); unset → `docker` inside a
  container (`/.dockerenv`), else `manual`.
- **Login page:** the logo, a show/hide password button and a Caps Lock warning
  (new `PasswordInput.svelte`, also used by the wizard, the create-password
  screen and Settings), a live countdown while logins are locked, and
  "Stay logged in on this device" (on: a 30-day cookie as before; off: a
  browser-session cookie whose token lasts 12 hours at most).
- **Settings → Access** (the "Password" tab, renamed): the password change,
  "This browser stays logged in until …" (`session_expires` in `/api/auth`),
  "Log out all other browsers" (`POST /api/admin/logout-others`: a new session
  key, same password; this browser gets a new token with the **same** expiry),
  Log out, and a hint how to reset a forgotten password.
- **"Keep the password somewhere safe"** notice (new `SavePasswordNotice.svelte`)
  wherever a password is set: the wizard, the create-password screen, the
  reset form and the password change. The user asked for this explicitly.
- A password change now re-issues this browser's cookie with its old expiry
  instead of a fresh 30 days.
- New issue code `reset_code_invalid`; all UI texts in the 12 locales.
- README: a "Forgot the admin password?" section with a table per install,
  Settings → Access, a Security bullet. ROADMAP: the item and what was left out.

**Why**
- Until now a forgotten password meant deleting `data/auth.yaml` by hand,
  which is hard on TrueNAS (a dataset owned by uid 568), in Docker (a volume)
  and in the Mac app (`~/Library/Application Support`), was mentioned only in
  the README, and left a window in which whoever opened LuNetka first set the
  new password. The user wanted access to look and feel more professional.
- Proof of access = being able to read the server's own output. That fits a
  self-hosted homelab tool with one admin and no e-mail. The code is printed
  to stderr directly because the `lunetka` logger has no handler (only
  WARNING+ would reach stderr via logging's last resort).
- Against abuse: a stranger can ask for codes but never sees one; a request
  within 60 s of the last keeps the pending code (so clicking the button
  again and again cannot keep replacing the admin's code); five wrong codes
  void it; confirm attempts are throttled per client like logins; a restart
  voids the code and removes its file (memory only, hashed with SHA-256).
  One error code for wrong / expired / used, so nothing leaks which.
- "Log out other browsers" keeps this one logged in: logging out everywhere
  including here is what the Log out button plus a password change already do.
- Options proposed and **not** chosen by the user (kept in the ROADMAP): a
  `lunetka-reset-password` command for `docker exec`, a Mac app menu item,
  last login + failed attempts + alerts, TOTP (proposed as overkill).

**Verified**
- pytest (554 passed): new `test_auth.py` cases (rotate, expiry, re-issue,
  code normalisation, one use, expiry, wrong guesses void the code, the
  60-second gap, restart) and `test_admin_api.py` cases (the whole reset flow
  through the API incl. the code in stderr and never in the response, wrong
  codes + throttle, 409 without a password, off in demo mode, remember on/off
  cookies, `session_expires`, `install`, log out other browsers).
- `npm test` (new `tests/access.test.js`), `npm run check:i18n`, `npm run build`.
- In the browser on a scratch copy (demo config, port 8591,
  `LUNETKA_INSTALL=truenas`, throwaway passwords): the login page in Czech,
  "Forgot password?" → create code → code in the server log and the file →
  typed in lower case without the dash (formatted to `XXXX-XXXX`) → new
  password → logged in; the file was removed, the old password and the old
  browser's cookie got 401; Settings → Access with the session expiry.

**Limitations**
- The TrueNAS menu path ("Apps → LuNetka → Workloads → View Logs") is written
  from TrueNAS 24.10/25.x; not checked on the user's NAS in this change.
- The Mac app has no menu item for it; its users open the file through
  "Show Data in Finder" (the backend log is in `~/Library/Logs/LuNetka`).
- The Mac app's menu is only in English and Czech, so the other locales name
  the English "Show Data in Finder".
- `LUNETKA_INSTALL` reaches an existing TrueNAS install only after the catalog
  app is updated; until then the guess is `docker` (the page then shows the
  Docker steps, which also mention the data file).

## 2026-12-20 20:57: Docs: the README links the website, stale hash placeholders (`d76b13b`)

- README: a link to https://lunetka.com under the badges; the macOS section and
  the roadmap summary now say the unsigned preview `.dmg` is downloadable from
  the website (they still said "no download").
- ROADMAP: the website item no longer says "English and Czech" and Mac "soon".
- CHANGELOG: filled in the hashes left as `(this commit)` in the entries for
  `2f1f669` and for versions 0.9.7 (`6e32739`), 0.9.4 (`8769701`) and 0.9.3
  (`a9ac5d4`).
- Why: an end-of-day check that everything is pushed and the docs match the
  state. Everything was already pushed; the live website matches `website/`.
- Verified: pytest. Docs only, no code changed.

## 2026-12-20 17:53: Roadmap: what is left of the macOS updates (`2f1f669`)

**What changed**
- `docs/ROADMAP.md`, Phase 7: the leftovers of the update work.
  - Ticked: the first run of `macos.yml` on GitHub built the app (no key,
    so nothing was published).
  - New item, "Pokračovat tady", with the next steps: the user runs
    `keygen --github`, then the public key is committed, the first
    `macos-dev` release is published, that build is installed once and the
    next push gives the first real update.
- Still open:
  - menu lines and dialogs on screen;
  - the `.dmg` download from the menu;
  - the Local Network permission and the login item after an update;
  - confirm dialogs in the window;
  - that a start at login does not open the window.

**Why**
- The user closes this session for now; the next one should start from the
  roadmap.

**Verified**
- Documentation only.

## 2026-12-20 17:29: Website: the AI assistant up front (`e09ebba`)

**What changed**
- The hero says it: the slogan is "A live map of your network, with an AI
  assistant. Self-hosted." and under the intro a highlighted line says the
  assistant keeps an eye on the network with you, finds and explains problems,
  suggests improvements and helps with the setup, with a link to the new
  section.
- A new section `#ai` right after the hero (and "AI assistant" first in the
  header): four cards (finds and explains problems, helps you set it up,
  suggests improvements, sums up your week), example questions and a "you stay
  in control" note (reads only, changes are a diff you save, off until your
  own key, you pay Anthropic, names are data, not instructions).
- Three of the example questions are the app's own suggestion chips
  (`assistant.ask_offline`, `ask_unmonitored`, `ask_tailscale` from
  `frontend/src/locales`): `build.py` takes `{{app:key}}` from the app's
  catalogs, so the site asks in the app's words.
- `<title>`, meta description and Open Graph texts mention the assistant; the
  AI feature card is reworded.
- All 12 languages (10 translated by AI agents from en and cs with the app's
  terms).
- The header links hide below 1000 px instead of 760 px: with one more link,
  longer languages would not fit just above the old limit.

**Why**
- The user sees the AI assistant as one of LuNetka's biggest assets, and the
  site barely mentioned it (one feature card).
- The wording sticks to what the assistant really does (backend/assistant.py):
  it reads the config, live states, Tailscale, the review, repeated outages and
  the device search, can ping a device, and *proposes* changes that a human
  saves. So the site says "finds and explains", "suggests", "prepares the
  change", never that it changes or fixes the network by itself.

**Verified**
- `check.py`: 12 pages OK. In the browser: cs at 1280 px, fi and de at 900 px,
  ja at 375 px; no language overflows at 375, 1000, 1001 or 1100 px.
- `.venv/bin/pytest` passed.

**Known limitations**
- There is no screenshot of the assistant itself: a real conversation needs a
  Claude API key, and a made-up one would not be honest.

## 2026-12-20 17:08: Website in 12 languages, screenshots of a real network, lightbox (`ea5cf45`)

**What changed**
- `lunetka.com` is in all 12 languages of the app (cs de en es fi fr hu it
  ja nb pl zh): English at the root, the others in `/<lang>/`. Each page has
  `<html lang>`, a canonical link, `hreflang` alternates (`zh-Hans`, plus
  `x-default`) and `og:locale`.
- The pages are generated: `tools/website/page.html` (the template) and
  `tools/website/strings/<lang>.json` → `tools/website/build.py` writes
  `website/index.html` and `website/<lang>/index.html`. The site itself stays
  static, with no build step on the server.
- `tools/website/check.py` (also `tests/test_website.py`): pages up to date,
  the same element ids, links and images in every language, every image
  present and not too big, alt texts, hreflang, canonical, no leftover
  placeholder, "LuNetka" never declined (the regex of `tests/test_i18n.py`).
- The language switcher: a `<details>` menu in the header (works without
  JavaScript; `site.js` only closes it on an outside click or Esc), and a list
  of all languages in the footer. It replaces the English/Czech link.
- Screenshots and the flow animation are retaken in every language from the
  user's own network (its YAML, with simulated live data), in
  `website/img/<lang>/`, with translated alt texts. The old
  `img/*-en.webp` / `*-cs.webp` from the demo network are gone.
  - `tools/website/demo_server.py`: runs `backend/demo` (`LUNETKA_DEMO=1`) on
    any config. It points `backend.demo.CONFIG_PATH` at the file and replaces
    the demo's per-device tables (`PROFILES`, `UNIFI`, `TAILNET`,
    `DEMO_EDITS`, `link_view`, `SUMMARY_TEXTS`) with ones derived by device
    type, so no backend code changed. `--wizard` runs a normal server on an
    empty folder for the wizard shot. Summary texts per language in
    `tools/website/summary/<lang>.md`.
  - `tools/website/shots.mjs`: headless Chrome over the DevTools protocol with
    Node's built-in WebSocket, ImageMagick for WebP; no new dependency.
    1440×900 at 2×; panels saved at 1100×813, the wizard at its card, the
    animation cropped to the first site (40 frames × 80 ms, animations paused
    and stepped with `currentTime`, so frames are exact). The demo banner and
    the summary's "example text" notes are hidden in the shots.
- A click on a screenshot opens it enlarged: a link to the image (works
  without JavaScript) that `site.js` turns into a modal `<dialog>`; it closes
  on a click, the × button or Esc, and gives focus back. Reduced motion gets
  the still flow image.
- Text fixes: the Czech page no longer declines the brand ("LuNetku" →
  rephrased); "no update checks" was wrong since the Mac app checks for its own
  signed updates, now said so in every language; the caption says the images
  show the author's network with simulated data; the review bullets match the
  new screenshots. Copy-button labels come from the page (`data-copy-done`),
  not from a two-language table in `site.js`.
- `website/README.md` explains the sources, the check and how to retake the
  screenshots; the roadmap is updated.

**Why**
- The app speaks 12 languages; the site spoke two. One template with string
  files keeps 12 pages identical in structure; 12 hand-edited copies would
  drift (a check script alone would only report the drift).
- The user found the demo-network screenshots not pretty and wants their own
  network in them, names and IPs visible. That network had no simulated data,
  so the demo simulator was reused on it instead of polling the real network
  (lively, reproducible, nothing touches the real `data/`). Generic rules by
  device type were chosen over a profile per device id so no device ids of the
  user's network go into git (only the images show them; the config stays out).
- Translations reuse the app's terms (`frontend/src/locales/*.json`) so the
  site and the app say the same thing.
- `<details>` and `<dialog>` are native, accessible and need no library.

**Verified**
- `check.py`: 12 pages OK. Images 10.3 MB in total (about 0.9 MB per language,
  0.49 MB of it the animation).
- In the browser (local `http.server`): ja and zh fonts, de and fi long words
  on a 375 px phone, the switcher (ja → fi), the lightbox (click, Esc, ×,
  focus back) on desktop and phone; no language overflows at 375 px.
- `.venv/bin/pytest`: 540 passed. `frontend/` was not changed.

**Known limitations**
- Translations of 10 languages were written by AI agents from the English and
  the app's locale files, not by native speakers. The macOS "Open Anyway"
  wording in each language is from memory of Apple's strings, not checked on
  a localized Mac.
- The screenshots show the user's real network (names, LAN and Tailscale IPs)
  in a public repository, on purpose.
- Site names on the map stay as in the config ("Home", "Cottage") in every
  language.
- The images are only as fresh as the last `shots.mjs` run; the date in the
  summary shot is the day they were taken.

## 2026-12-20 16:39: Website: download button for the Mac app (`ea5cf45`)

**What changed**
- The Mac card on `lunetka.com` (English and Czech):
  - a "Download for Mac (.dmg)" button linking to `download/LuNetka.dmg`
    on the same host;
  - the requirements (Apple silicon, macOS 13 Ventura or newer);
  - a short note on opening an unsigned app (System Settings → Privacy &
    Security → **Open Anyway**);
  - "beta" badges instead of "coming soon", also on the hero button.
- `.gitignore` ignores `website/download/`.
- `website/README.md` describes how to upload a new `.dmg`.

**Why**
- The user wants people to download the Mac app from the website. They
  host the `.dmg` themselves on the webhosting for now, and it is not
  signed with a Developer ID yet.
- A fixed file name (`LuNetka.dmg`) keeps the link stable across versions.
  The alternatives were a versioned name, which needs an HTML change for
  every build, and GitHub releases, which the user does not want to use for
  this yet.
- The page does not mention right-click → Open, because macOS 15 and newer
  no longer allow that bypass; Open Anyway works everywhere.

**Verified**
- A local preview of a scratch copy of `website/` with a dummy `.dmg`:
  - the button resolves to the file in both languages (`download/…` and
    `../download/…`);
  - the card layout was checked in the browser.
- `pytest` passed.

**Known limitations**
- The button gives a 404 until the user uploads `download/LuNetka.dmg`.
- The site does not show the version or size of the `.dmg`, so that it
  never goes stale.

## 2026-12-20 16:36: Roadmap: the website is live on lunetka.com (`b91e34a`)

**What changed**
- `docs/ROADMAP.md`: the website item is ticked. Adding the support links
  (Sponsors, Ko-fi, Bitcoin, Lightning) is now its own open item.
- The GitHub repository's website field now points to
  `https://lunetka.com`. This is set through `gh repo edit`, not a file.

**Why**
- The site now runs on Endora. The user set up DNS with IPv4 and IPv6,
  including an AAAA record for `www`, a Let's Encrypt wildcard certificate
  and a forced HTTP to HTTPS redirect.

**Verified**
- Checked from this Mac:
  - all three Endora nameservers return the A and AAAA records for
    `lunetka.com` and `www`;
  - the certificate covers `lunetka.com` and `*.lunetka.com` (Let's
    Encrypt, valid until 2027-03-20) and verifies on IPv4 and IPv6 for both
    names;
  - `http://` answers with a 301 to `https://` and keeps the path and the
    query.
- `pytest` passed.
## 2026-12-20 09:45: macOS app: automatic updates (`c03babb`)

**What changed**
- **Layer A, LuNetka's own code (`macos/Sources/LuNetka/Updater.swift`,
  `Backend.swift`):**
  - The app reads `update.json` and `update.json.sig` from the channel's URL
    and checks the Ed25519 signature (CryptoKit) against `LNUpdateKey` in
    Info.plist. It downloads the package and checks its SHA-256 and size.
  - It lists the package before unpacking: only plain files under
    `package.json`, `backend/` and `frontend/`. It unpacks into
    `Application Support/<bundle id>/updates/.staging-<build>`, precompiles
    the `.pyc`, moves the folder into place and restarts only the backend.
  - The backend starts from the newest package that fits the app
    (`UpdateStore.best()`); the code inside the app stays as the fallback.
  - A new version is on trial. If it does not answer in 60 s or exits within
    2 minutes, it is marked bad (only a tombstone stays) and the previous
    version starts at once. After 2 minutes it is marked ok.
  - `LUNETKA_VERSION` is the running package's version.
- **Layer B, the whole app:** a version for another runtime is not
  installed. The menu offers the `.dmg`, which is downloaded to Downloads,
  checked and opened.
- **Menu (en + cs):**
  - "Check for Updates…" (a dialog with the result);
  - a news line (downloading, starting, updated, rolled back, install
    version X, new app needed, check failed);
  - Updates ▸ version and channel, Stable / Development, Install Updates
    Automatically, Show Update Log.

  "About LuNetka" shows the running version. Steps are logged in
  `~/Library/Logs/LuNetka/updates.log`.
- **When it checks:** 10 s after start, 20 s after wake, then every
  30 minutes (Development) or 6 hours (Stable). Automatic checks that fail
  show in the menu only from the third in a row.
- **`macos/build.sh`:**
  - `CHANNEL` (dev: `<version>-dev.<commits>+<sha>`);
  - the update key from `macos/update-public-key` (none = updates off);
  - `LN*` keys in Info.plist;
  - `BUNDLE_ID` and `DATA_FOLDER` for a separate test copy
    (`Paths.dataFolder`, `Paths.updatesDir`);
  - URL overrides for local tests; a retry around `hdiutil`;
  - `build/build-info.json`.
- **`macos/requirements.lock` (new):** the exact dependency versions;
  `build.sh --relock` writes it. The runtime fingerprint (`LNRuntime`) is
  the Python version, the lock and the launcher.
- **New tools:**
  - `macos/package.sh`: the package, the manifest, the signature, checked
    against the key inside the built app;
  - `macos/updatesign.swift`: keygen (`--github` stores the secret through
    `gh secret set`), sign, verify, public.
- **`.github/workflows/macos.yml` (new):**
  - tests, then a build on `macos-15`;
  - `main` publishes to the rolling pre-release `macos-dev`; tags `v*.*.*`
    publish a release (the tag must match `frontend/package.json`);
  - without the secret it only builds and keeps the files as an artifact.
- Docs: `docs/macos-app.md` "Updates" now describes the code and the
  verification. Also ROADMAP and README.

**Why**
- The user approved the plan (`ec70b9e`): the app should follow several
  iterations a day.
- **Differences from the plan:**
  - One failed start is enough to roll back, instead of three crashes.
  - The menu has an Updates submenu, so the main menu stays short.
  - Development files carry the build number: a new build never overwrites
    a file an older manifest points to.
- **The lock was added** because `requirements.txt` has only lower bounds.
  Without it, every CI build could change the fingerprint and force a whole
  new app.

**Verified**
- On a separate test copy (test bundle id, data folder and key, a local web
  server); the user's app and data were not touched:
  - update 134 → 135 within a second of the check; `/api/healthz` reported
    135 and it was marked ok after 2 minutes;
  - a tampered manifest was refused;
  - a package with a syntax error was refused at install;
  - a package that fails at start was rolled back within a second and not
    downloaded again;
  - a package for another runtime asked for the app;
  - two builds with the same lock gave the same fingerprint.
- `swift build` passes and `macos/build.sh` passes (check, signature).
  `.venv/bin/pytest`, `npm test`, `npm run check:i18n` and `npm run build`
  pass.

**Known limits**
- Not yet:
  - a key: the user runs `keygen --github`;
  - the workflow on GitHub;
  - a real update from `macos-dev`;
  - the menu seen on screen;
  - the `.dmg` download from the menu.
- The current `build/LuNetka.app` has no key, so it does not update itself.
  The first app with updates must be installed by hand once.

## 2026-12-20 09:26: macOS app: plan for automatic updates (`ec70b9e`)

**What changed**
- `docs/macos-app.md`: new section "Updates: plan", a draft waiting for
  approval.
- `docs/ROADMAP.md`: Phase 7 lists the update items. Sparkle moved under
  them as a later option.

**What the plan proposes**
- **Two layers.**
  - **Layer A:** a signed package with `backend/` and `frontend/dist`
    (about 3 MB) is installed next to the data, in
    `Application Support/com.lunetka.LuNetka/updates`. Only the backend
    restarts. If the new version does not come up, the app goes back to the
    previous one.
  - **Layer B:** the whole app, rarely. For now the menu offers the new
    `.dmg`; later either a self-replacing app with a stable self-signed
    certificate, or Sparkle with a Developer ID.
- **Runtime fingerprint:** a SHA-256 of the Python version, `pip freeze` and
  the launcher contract, in Info.plist and in every package. A package for
  another runtime is never started.
- **Channels:** stable (tags `v*.*.*`, the GitHub release of the tag) and
  development (every push to `main`, one rolling pre-release `macos-dev`),
  matching the Docker release and `edge` image.
- **Signature:** an Ed25519 signature over `update.json`, which carries the
  package's SHA-256 and size. CryptoKit verifies it in the app. Old manifests
  are ignored, and unpacking is safe (no absolute paths, `..` or symlinks).
- **CI:** a `macos.yml` workflow on `macos-15`: tests, build, package, sign,
  upload. The private key lives only in a GitHub secret and the author's
  password manager.

**Why**
- The user wants the app to update itself, because development runs several
  iterations a day.
- Replacing an app with an ad-hoc signature makes macOS ask for the Local
  Network permission again and may drop the login item. Sparkle needs a
  stable signature.
- Most changes touch only Python and the web app, so updating just that
  layer avoids the problem without an Apple Developer account.

**Verified**
- Documentation only.

## 2026-12-20 09:23: macOS app: installation from the .dmg and launch at login are verified (`dcddf94`)

**What changed**
- `docs/ROADMAP.md`, `docs/macos-app.md`: ticked as verified:
  - the installation from the `.dmg` into Applications;
  - Launch at Login.

**Why**
- The user deleted the first `.dmg`, so a new one was built from `a5b40aa`
  (the build check passed and the signature is valid).
- The user then installed the app from it into Applications, switched
  Launch at Login on for the installed copy and confirmed that it starts
  after a login.
- Still open: confirm dialogs in the window, and that a start at login does
  not open the window.

**Verified**
- Documentation only.

## 2026-12-20 09:11: macOS app: the backup upload, external links and closing the window are verified (`a5b40aa`)

**What changed**
- `docs/ROADMAP.md`, `docs/macos-app.md`: ticked as verified:
  - the backup upload in the map window;
  - external links opening in the default browser;
  - closing the window: the Dock icon goes away and LuNetka stays in the
    menu bar, like Tailscale.

**Why**
- The user loaded a backup in the macOS app's window and confirmed that it
  works. This checks `WKUIDelegate.runOpenPanel`: the web page's
  `<input type="file">` opens the native open panel.
- The user also checked two more things:
  - External links open in the browser, which checks the navigation policy:
    another origin goes to `NSWorkspace`.
  - Closing the window behaves as planned, which checks the switch between
    the `.regular` and `.accessory` activation policies.
- Still open: confirm dialogs in the window, and that a start at login does
  not open the window.

**Verified**
- Documentation only.

## 2026-12-20 09:10: macOS app: "Open Map" leads the menu-bar menu (`a6439e8`)

**What changed**
- `macos/Sources/LuNetka/StatusItem.swift`: "Open Map" is now the first item
  of the menu-bar menu:
  - bold;
  - with the SF Symbol `map`;
  - with ⌘O.

  The network status line follows it (it still opens the map on a click).
  Before, the status line came first and "Open Map" looked like any other
  item.

**Why**
- The user tested the menu and asked for a more visible "Open Map": it is
  the menu's main action.
- A bold first item with an icon follows how macOS menu-bar apps mark their
  main action. A custom view (a real button) was not used: it loses the
  menu's own highlight, keyboard navigation and accessibility.

**Verified**
- Rebuilt with `macos/build.sh`; the build check and the signature pass. The
  app restarted on the user's data and `/api/healthz` answers.
- Not seen on screen yet.

## 2026-12-20 09:07: macOS app: the backup download in the window is verified (`46b8488`)

**What changed**
- `docs/ROADMAP.md`, `docs/macos-app.md`: the backup download in the map
  window is ticked as verified.

**Why**
- The user downloaded a backup in the macOS app's window and confirmed that
  the file is fine. This checks the `WKDownload` path: an `<a download>`
  link becomes a download and goes through the native save panel.
- Still open: the backup upload, confirm dialogs and external links in the
  window, and the Dock icon after the window closes.

**Verified**
- Documentation only.

## 2026-12-20 09:05: macOS app: the import through the menu is verified (`ac8f311`)

**What changed**
- `docs/ROADMAP.md`, `docs/macos-app.md`: "Import Data…" through the menu is
  ticked as verified.

**Why**
- The user tried the import in the macOS app and confirmed that it works:
  the open panel, the dialogs and the restart with the imported data.
- Its logic had been tested earlier, overnight, with a harness. The menu
  path needed someone at the screen.

**Verified**
- Documentation only.

## 2026-12-20 08:52: Tailscale switched off on the LuNetka host is shown (`58f0327`)

**What changed**
- `backend/pollers.py`: `TailscaleCache` reads tailscaled's `BackendState`
  (from both the CLI and the LocalAPI status). When it is not `Running`
  (`Stopped`, `NeedsLogin`, `NeedsMachineAuth`, `Starting`):
  - the host's own Tailscale is `down` with the new reason
    `tailscale_stopped` (param `backend`);
  - every peer is `unknown` with the same reason;
  - every device in the device list counts as offline;
  - the devices are still known, so the map keeps its pairings.
- `frontend/src/locales/*.json`: `reason.tailscale_stopped` in all 12
  languages ("Tailscale is not connected where LuNetka runs" / „Tailscale
  není připojený tam, kde běží LuNetka“).
- `tests/test_pollers.py`: Stopped → own host down, peers unknown, devices
  offline; Running again → `tailscale_self`.
- `docs/macos-app.md`, `docs/ROADMAP.md`: what the user checked in the
  morning.

**Why**
- The user tested the macOS app. The devices at the cottage (behind a
  Tailscale subnet router) were unreachable, yet the map showed the Mac's own
  Tailscale as "this device (LuNetka runs here)", i.e. online.
- The cause was Tailscale switched off on the Mac (`BackendState: Stopped`),
  so the subnet route to 192.168.254.0/24 was gone.
- The status JSON still lists the last known peers and their Online flags,
  and LuNetka trusted them. On a NAS Tailscale is always on; on a laptop
  switching it off is common, so the map has to say so.

**Verified**
- `pytest` (539), `npm test`, `npm run check:i18n` and `npm run build` pass.
- On the user's Mac: `tailscale debug prefs` and `status --json` showed
  `BackendState: Stopped` with the subnet route approved and `RouteAll: true`.
  After the user connected Tailscale, the devices at the cottage came back.

**Not verified**
- The rebuilt app has not run yet; the user's app runs from `build/`, so it
  was not rebuilt underneath it.

## 2026-12-20 01:05: LuNetka for macOS, the first unsigned build (`c5b9f3f`)

**What changed**
- `macos/`: a native app (Phase 7), planned in `docs/macos-app.md`:
  - **Swift/AppKit shell** built with SwiftPM, no Xcode needed:
    - the map in its own `WKWebView` window. Downloads (backup export), the
      open panel (backup import) and JS `alert` / `confirm` / `prompt` are
      native. Links outside the backend's origin open in the default browser.
      A native "Starting LuNetka…" view and an error view replace browser
      error pages;
    - a menu-bar extra with the network state at a glance: a red dot on the
      template icon when a monitored device is down; the summary comes from
      `/api/status` every 15 s. The menu has Open Map, Allow from Local Network
      (shows the address for others), Launch at Login (`SMAppService`),
      Import Data…, Show Data in Finder, Show Log, About and Quit;
    - an app menu (LuNetka, Edit, View with reload and zoom, Window, Help);
    - like Tailscale: closing the window keeps LuNetka running in the menu bar
      and removes the Dock icon; a start at login does not open the window.
  - **Backend supervision** (`Backend.swift`, `launcher.py`):
    - the bundled Python runs uvicorn with `DATA_DIR` in
      `~/Library/Application Support/LuNetka` and a fixed `PATH` (the app's
      own `bin/` plus the system folders);
    - port 8467, or the next free one when it is taken;
    - crash restart with back-off; a parent watchdog in `launcher.py`, so a
      force-quit app leaves no backend behind;
    - SIGTERM to the app quits like ⌘Q.
  - **Data import** (`DataImport.swift`): copies an existing `data/` folder.
    The old data moves to `backup-<date>/`, secrets get mode 600, and
    `history.sqlite` is copied with SQLite's backup API.
  - **`build.sh`** produces `build/LuNetka.app` (119 MB) and `LuNetka-0.9.8.dmg`
    (33 MB):
    - python-build-standalone CPython 3.12 and iperf3 3.22.2, both pinned with
      SHA-256 in `deps.lock`;
    - wheels chosen for `macosx_13_0_arm64`;
    - the runtime trimmed (tk, idle, tests, pip, the unused `libpython` dylib)
      and `.pyc` precompiled as unchecked-hash;
    - iperf3 built statically without OpenSSL;
    - a smoke test of the imports in a clean environment;
    - a check that every Mach-O is arm64, needs macOS 13.0 or older and links
      only system libraries;
    - an ad-hoc signature (`SIGN_IDENTITY` for a Developer ID later) and an
      `hdiutil` `.dmg`.
  - **Icons:** `icons/appicon.svg` (the mark on a dark macOS plate) and
    `icons/menubar.svg` (a one-color template with thicker lines), rendered by
    `icons.sh`; the outputs are committed, so a build does not need librsvg.
  - **Native strings** in English and Czech (`Resources/*.lproj`), including
    the Local Network prompt text.
- `backend/pollers.py`: the Tailscale CLI runs with `SHLVL` set
  (`cli_env()`) and stdin from `/dev/null`.
- `tests/test_pollers.py`: a test that the CLI gets `SHLVL=1` and that a
  shell's own value is kept.
- `docs/macos-app.md` (plan, decisions, verification), `docs/ROADMAP.md`
  (Phase 7), `README.md` ("macOS app (preview)"), `.gitignore` (`/build/`,
  SwiftPM folders), `.dockerignore` (`build`, `macos`: the Docker build
  context must not carry the 150 MB app build).

**Why**
- The user wants a third way to install LuNetka, for people without a NAS or
  Docker.
- The decisions were made with the user on 2026-12-20:
  - **a native app, not a launcher for a web page.** The map lives in the
    window, and only links go to the browser; there is deliberately no "open
    in browser" item;
  - **Swift over py2app/PyInstaller + rumps:** real window and menus,
    `SMAppService`, and the Local Network prompt names a proper app; it is
    also easier to sign later;
  - **independent of the build machine:** arm64, macOS 13+, nothing from
    Homebrew at runtime (hence a bundled iperf3 rather than "use it if
    Homebrew has it"), and the build check enforces it;
  - **Python 3.12** matches the Docker image. python-build-standalone is
    relocatable; Homebrew's Python is not. arm64 only, because universal
    would double the size.
- The **Tailscale `SHLVL` fix** came from testing. The binary in
  Tailscale.app is both the GUI and the CLI, and with no `SHLVL` (no shell
  around it, as under LuNetka.app or launchd) it starts as the app and never
  answers ("no answer in 10 s"). Bisecting the environment found `SHLVL` as
  the one variable that matters.
- **Quitting stops the backend synchronously.** The first version used
  `.terminateLater` with an async callback that is not delivered while AppKit
  terminates, so the app hung after the backend had already stopped.

**Verified** (on this Mac, macOS 27.2, with the preferred port set to 18467;
the test data was moved away afterwards, so the next start is a clean first
run)
- `build.sh`: the check passes (every Mach-O arm64, `minos` 13.0 or lower,
  no Homebrew links) and the `.dmg` mounts with a valid app signature.
- The app starts: `/api/healthz` answers on 127.0.0.1 only, data and logs go
  to the Library folders, and the window loads the page.
- The wizard and the demo are served from the bundle (screenshots from the
  demo only).
- From the app's backend, without root:
  - ping to 127.0.0.1 and to the gateway;
  - the Tailscale lookup (7 devices, after the fix);
  - the bundled iperf3 against `iperf3 -s` on 127.0.0.1.
- LAN switch: on → `*:port`, off → `127.0.0.1`.
- Import, through a small Swift harness with a scratch copy of
  `backend/demo/config.yaml`:
  - its own folder and a folder without `config.yaml` are refused;
  - the old data goes to the backup folder and `secrets.yaml` becomes 600;
  - a WAL database copies with every row;
  - the app then starts with the 24 imported nodes.
- Quitting:
  - `kill -9` of the app: the backend stops within 1 s;
  - `killall LuNetka`: app and backend are gone within 0.5 s.
- `pytest` (538), `npm test` (185), `npm run check:i18n` and `npm run build`
  pass.

**Known limitations / not verified yet**
- **The Local Network permission was not granted overnight.** A scan from the
  app found 2 devices, the same scan from the terminal found 8. The macOS
  prompt is most likely waiting for the user.
- **Not checked on screen yet:**
  - the window and the menu-bar extra;
  - Launch at Login;
  - the menu-driven import dialogs;
  - macOS 13–26.
- **No hint yet** when the Local Network permission is denied.
- **Native strings only in en/cs;** de, es, fi, fr, hu, it, ja, nb, pl and zh
  fall back to English.
- **Unsigned (ad-hoc).** Developer ID signing, notarization, Sparkle and a
  Homebrew cask stay open in the roadmap.
- **The macOS build is not part of CI.**

## 2026-12-20 00:20: Roadmap brought up to date (`c67b0ba`)

**What changed**
- `docs/ROADMAP.md`:
  - the change log with the bell is ticked as done; it was implemented on
    19. 12. 2026 and only its "Later" points remain;
  - the GitHub Support request about old commits is noted as sent and
    waiting for an answer;
  - the catalog PR item no longer waits on the NAS test, which is done; it
    now waits only on the move of the repo to the `LuNetka` organization.

**Why**
- The user asked for a check that everything is merged and pushed and that
  the roadmap, changelog and descriptions on GitHub are current.
- The check found:
  - every branch is merged and `main` equals `origin/main`;
  - CI and the release image passed for `52c605c`;
  - the changelog has no open placeholder apart from the newest entry;
  - these three roadmap items were stale.

**Verified**
- Documentation only; `pytest` passed.
## 2026-12-19 23:53: New devices from the client lists on the bell (`52c605c`)

**What changed**
- `backend/netlog.py`: new kinds `client_new` and `clients_new_many` and
  `client_entries`. A device the client lists (SNMP, UniFi, Home Assistant)
  show with a MAC address LuNetka has never seen, and that is not on the
  map, becomes an entry with its name (when it has one), IP, MAC, vendor,
  "private address" flag, the suggested parent and the sources that saw it.
  More than `CLIENTS_MAX` (10) at once is one `clients_new_many` entry.
- `backend/history.py`: tables `known_clients` (MAC, first, last seen) and
  `client_sources` (sources that had their first successful read) in
  history.sqlite; `known_clients()`, `remember_clients()`. Pruning forgets a
  MAC not seen for 180 days (`CLIENTS_FORGET_DAYS`).
- `backend/main.py`: `Runtime.note_clients()` after every client list read
  (the 15-minute background refresh, a device search, the clients tab's
  refresh); `Runtime.client_devices()` now shared with
  `/api/admin/discover/clients`.
- Frontend: a "New devices" filter group, the entry text, a click opens
  Settings → device search on the "From client lists" tab
  (`#/settings/clients`, Discover's new `start` prop). All 12 locales.
- The demo's log has one made-up new device.

**Why**
- The roadmap item from phase 14 ("ohlásit nová zařízení ze seznamů klientů
  na zvonečku"); the user picked it as the next small task.
- Keyed by MAC, not IP: DHCP moves IPs around, and a MAC is what the lists
  share. Remembered in history.sqlite, not in memory, so a restart is not
  news. The first successful read of each source is a silent baseline, so
  turning on an integration (or upgrading to this version) does not flood
  the bell; the cap of 10 covers a moved NAS or a router reset.
- "Last seen" is written once a day for every MAC (new ones at once), so a
  2000-client network does not write every 15 minutes.
- Not sent to alert channels: the log never sends anything (agreed for the
  change log); a "notify me about new devices" alert can come later.
- Random ("private") Wi-Fi addresses are logged too, marked as such: a phone
  keeps one per network, so they rarely repeat.

**Verified**
- Tests: the pure rules (baseline, known, on the map, failed source, the
  cap, params), History storing and forgetting, and end to end through
  `/api/admin/discover/clients?refresh=true` with recorded SNMP walks: the
  first read logs nothing, a new ARP row logs one entry with the parent,
  a second read and a restart log nothing more.
- pytest 537 passed, `npm test` 185 passed, `check:i18n` (12 locales), build.
- In the browser on scratch servers: the demo log shows the entry and the
  filter; on a scratch install with an injected entry, a click opens the
  device search on the client lists tab.

**Known limitations**
- Without a client list integration (SNMP, UniFi, Home Assistant) there is
  nothing to compare, so nothing is logged; the LAN scan does not feed it.


## 2026-12-19 23:35: Version 0.9.8 (`e0cb101`, tag `v0.9.8`)

**What changed**
- Version 0.9.8 in `frontend/package.json` and the lock. The examples in
  `docker-compose.yml`, `deploy/truenas-custom-app.yaml` and the README say
  `:0.9.8`.

**What 0.9.8 contains since 0.9.7**
- The first release under **AGPL-3.0-or-later** (`7fb8792`); 0.9.7 and
  earlier stay MIT.
- The server no longer runs as root: the image drops to uid/gid 568 and
  keeps only `NET_RAW`, existing installs are handed over on the first
  start; ping checks report `icmp_not_permitted` when the host forbids ICMP
  (`894a1fd`, `b2d2019`).
- The TrueNAS catalog app in `deploy/truenas-catalog/` (`894a1fd`,
  `b2d2019`), tried on the user's TrueNAS 25.10.9 as a Custom App.
- Weekly summary and repeated outages, completing phase 6 (`bf3079b`,
  merged as `edac492`); the demo's bell starts with a few unread entries
  (`ec8eb95`).
- Test data without the author's real network (`1b2f2c3`), the project
  website in `website/` (`c892839`, `d867583`), roadmap notes.

**Why**
- The user asked for the 0.9.8 release: the catalog app needs a published
  image that runs without root. A patch bump keeps the 0.9.x line; the
  config stays compatible and the data directory is migrated by the image
  itself.
- `ix_values.yaml` of the catalog app keeps `tag: "0.9.8"` without a digest
  for now: the image path changes with the move to the `LuNetka`
  organization, so the digest is pinned when the PR is prepared.

**Verified**
- On the release tree: pytest 532 passed, `npm test` 184 passed,
  `check:i18n` (12 locales), build OK. The image of `b2d2019`
  (same code) runs on the user's NAS both as the Custom App (`:edge`) and
  as the catalog-style test app.


## 2026-12-19 23:27: Catalog app starts as root and drops to 568 (`b2d2019`)

**What changed**
- `deploy/truenas-catalog/lunetka`: the container starts as root with only
  `NET_RAW`, `SETUID` and `SETGID` (`cap_drop: ALL` and `no-new-privileges`
  stay) and passes the form's *User ID* / *Group ID* as `LUNETKA_UID` /
  `LUNETKA_GID`; the image's entrypoint switches to them at once and keeps
  `NET_RAW` as an ambient capability. Regenerated metadata (`run_as_context`
  is now root, capabilities list the three) and `truenas-test-app.yaml`.
- `deploy/docker-entrypoint.sh`: `LUNETKA_UID/GID` win over `PUID/PGID`
  (the catalog library sets `PUID/PGID` to the container's own user, root),
  a uid/gid of 0 falls back to 568, and the one-time `chown` of the data
  directory only runs when the container has `CHOWN` (the catalog app has
  not: its permissions container or the dataset ACL owns that job).
- README, catalog README, the test guide and the roadmap say so.

**Why**
- On the user's NAS `net.ipv4.ping_group_range` is `1 0` (TrueNAS 25.10.9),
  so a process started directly as 568 under `no-new-privileges` cannot ping
  on the host network: `NET_RAW` in `cap_add` does not reach a non-root user.
  The user's Custom App was unaffected, since it starts as root and keeps
  `NET_RAW` through the entrypoint. Starting the catalog app the same way
  is the only option that works on TrueNAS as shipped; alternatives
  rejected: asking every user to add a sysctl tunable (a step the catalog
  cannot do or check), TCP probes instead of ICMP (wrong for devices without
  open ports), running the whole server as root (uptime-kuma does, but it is
  not needed).
- The user's existing install went through the root → 568 switch after the
  last push (log: "changing the owner of /data to 568:568"; the data
  directory and the new `history.sqlite-wal` belong to `apps`).

**Verified**
- Scratch container on Colima with `ping_group_range` set to `1 0`, run like
  the catalog app (root, only the three capabilities, `no-new-privileges`,
  host network, `PUID=0`, `LUNETKA_UID=568`): the server runs as 568, ping
  works, `/data` is writable.
- `ci.py` of `truenas/apps`: `basic-values.yaml` and
  `host-network-values.yaml` healthy (the known one-off render error under
  emulation once), `check_metadata.py` up to date.
- `pytest`, `npm test`, `npm run check:i18n`, `npm run build`.

**Known limitations**
- `run_as_context` in the catalog now says root; the PR description has to
  explain the switch to 568 (the catalog README lists it).
- Not yet tried as the catalog app on the NAS (`TEST-NA-TRUENASU.md`).


## 2026-12-19 22:59: Image without root, TrueNAS catalog app (`894a1fd`)

**What changed**
- The image runs the server as uid/gid **568** (TrueNAS's `apps`) instead of
  root. New `deploy/docker-entrypoint.sh`: started as root (the default, so
  docker-compose and the Custom App YAML need no change), it gives `DATA_DIR`
  to `PUID:PGID` (default 568) once if anything there belongs to someone
  else, then drops with `setpriv` to that user, keeping only `NET_RAW` as an
  ambient capability (for `ping`). Started as a non-root user it just runs.
  Root without SETUID/SETGID (e.g. `cap_drop: ALL`) logs a warning and stays
  root; `LUNETKA_RUN_AS_ROOT=1` keeps the old behavior as an escape hatch.
  The Dockerfile adds the user and an `ENTRYPOINT`, `/data` belongs to 568.
- Ping checks tell "ICMP is not allowed here" from "no reply": when `ping`
  exits 2 complaining about `cap_net_raw` / "Operation not permitted", the
  check is `unknown` with the new reason `icmp_not_permitted` ("ping is not
  allowed on this host", all 12 locales) instead of marking every device
  down. `pollers._icmp_ping_detail`; `_icmp_ping` keeps its old shape for
  the LAN scan.
- New `deploy/truenas-catalog/`: the app for the official TrueNAS catalog
  (`lunetka/` in the layout of `truenas/apps` `ix-dev/community/`), the icon
  (`assets/icon.svg` + 512 px PNG: the mark on the app's dark background) and
  three demo-network screenshots (map, device details, network review), a
  rendered `truenas-test-app.yaml` for a trial on one's own NAS, a README
  (layout, local checks, what still has to happen before the PR) and a Czech
  test guide `TEST-NA-TRUENASU.md`.
- README: new section "Running without root", a Security bullet; comments
  in `docker-compose.yml` (PUID/PGID) and `deploy/truenas-custom-app.yaml`.
  `.dockerignore` leaves out `deploy/truenas-catalog`.

**Why**
- Phase 9: the catalog PR. Research of `truenas/apps` (18. 12. 2026): new
  apps go to the `community` train after an "App Request" issue; the library
  renders every container with `cap_drop: ALL` + `no-new-privileges` and
  `user: 568:568` by default, a permissions container makes ixVolumes
  writable; default ports must be unique (`port_validation.py` → 30684);
  images are pinned by tag + digest; icon and screenshots are linked in the
  PR and moved to the TrueNAS CDN by the reviewer. The reviewer (stavros-k)
  rejects extras: no custom notes, no form fields for what fits into
  "Additional Environment Variables".
- Decisions (the user's): host network **on** by default (device discovery,
  UPnP and NIC speed need it; the README shows the *Host Networking* risk),
  port 30684 from the script (Docker / Custom App stay on 8467), an optional
  Tailscale socket mount (read-only, like the `docktail` app), ixVolume by
  default with a host path option.
- Non-root and ping: under `no-new-privileges` file capabilities (`setcap`)
  do not apply, and Docker gives a non-root user no ambient capabilities, so
  `cap_add: NET_RAW` alone does not let user 568 open a raw socket. iputils
  `ping` falls back to unprivileged ICMP sockets, which Docker allows in its
  bridge network (`ping_group_range` is open in the container's namespace);
  on the host network the host's sysctl decides. Hence the entrypoint keeps
  `NET_RAW` as an ambient capability for the root-started image, the catalog
  app relies on ICMP sockets, and the new reason makes a closed host visible.
  Alternative rejected: `USER 568` in the Dockerfile, which would break every
  existing install with root-owned data.
- On the user's NAS (TrueNAS 25.10.9, read-only check) the app datasets have
  NFSv4 ACLs that already give `apps` (568) MODIFY, and the Tailscale socket
  is mode 0666 in a directory `apps` may traverse, so both work as 568.

**Verified**
- Image (arm64 and amd64) in scratch containers on Colima, spare ports:
  - root-started (compose default) with root-owned data in the volume: the
    owner changes to 568, the server runs as 568 with only `NET_RAW`
    (effective + ambient);
  - catalog-like (`user: 568:568`, `cap_drop: ALL`, `cap_add: NET_RAW`,
    `no-new-privileges`), bridge and host network.
  - In both: setup, ping (LAN and internet), TCP and HTTP checks, iperf3
    both directions, port scan with HTTP details, LAN scan (ping sweep,
    ARP, reverse DNS), SNMP GET against a scratch `snmpd`, writes to
    `config.yaml`, `auth.yaml`, `history.sqlite`, `links.json`,
    `ports.json`. `iw` runs (no Wi-Fi in the VM: "nl80211 not found").
  - With `ping_group_range` closed on the host: user 568 under
    `no-new-privileges` cannot ping (with or without `NET_RAW`) and the
    check reports `icmp_not_permitted`; the root-started image still pings
    through the ambient `NET_RAW`.
  - Entrypoint edge cases: `cap_drop: ALL` as root (warns, stays root),
    `LUNETKA_RUN_AS_ROOT=1`, `PUID/PGID=1000`.
- Catalog: `ci.py` of `truenas/apps` (library 2.3.24) rendered and started
  the app healthy with `basic-values.yaml` (bridge, ixVolume, port 8080) and
  `host-network-values.yaml` (host network, uid 1000, Tailscale mount);
  `check_metadata.py` and `port_validation.py` pass; cspell only reports
  the names (to add to its word list in the PR).
- `pytest` (532), `npm test` (184), `npm run check:i18n`, `npm run build`.

**Known limitations**
- Not tested on TrueNAS itself: the user runs `TEST-NA-TRUENASU.md`
  (including `sysctl net.ipv4.ping_group_range` on the NAS) after this is
  on `main`, since the test YAML uses `:edge`.
- The user's current install pulls `:edge` on every start; after the merge
  its next restart hands the data to 568 and drops root (described in the
  test guide).
- The catalog app points at image `0.9.8`, which needs a release (and a
  digest) before the PR; the image path changes with the move to the
  `LuNetka` organization. `lunetka.com` is not live yet, so `home` is the
  GitHub repo.
- The catalog renderer image is amd64 only; on Apple silicon its emulation
  lacks `openat2`, so the local run used a wrapper image with a fallback
  (outside the repo). It sometimes failed once with "no attribute 'render'"
  and passed on the next run.
- Tailscale access as 568 relies on tailscaled granting read-only LocalAPI
  access to any local user (status is all LuNetka reads); not tested here.


## 2026-12-19 22:10: Website: the bell and the change log (`d867583`)

**What changed**
- `website/`: a feature card "Change log and the bell" and two tour rows, with
  screenshots from the demo network: the change-log panel opened from the
  bell next to the map, and the change log as its own page with filters.
  English and Czech.
- The "Tailscale-aware" card is folded into the live map card, so the
  features stay a 3 × 3 grid; alerts now use 📣 so the bell belongs to the
  change log.

**Why**
- The user asked for the bell and the change-log page in the overview, with
  demo screenshots like the other sections.
- The text was checked against the code: entries are kept 90 days and at most
  10 000 (`backend/history.py`), and the listed sources (Settings, the
  wizard, an AI proposal, a backup import) match the app's translations.

**Verified**
- Both pages viewed at 1280×860; images keep their aspect ratio.

**Known limitations**
- None new (see the previous entry: not deployed yet, support links empty).


## 2026-12-19 21:54: Project website for lunetka.com (`c892839`)

**What changed**
- New `website/`: a static one-page site in English (`index.html`) and Czech
  (`cs/index.html`), with `assets/style.css` (the app's palette),
  `assets/site.js` (copy buttons) and screenshots in `img/`.
- Sections: what LuNetka is, who it is for, features (wizard, device
  discovery and the AI assistant first), a tour with screenshots, install
  (Docker, TrueNAS, from source on macOS / Linux, the Mac app marked "coming
  soon", the demo in one command), privacy and support.
- The hero is an animated WebP of the map with the traffic dots moving; with
  `prefers-reduced-motion` a still frame is shown instead.
- Support cards for GitHub Sponsors, Ko-fi, Bitcoin and Lightning stay hidden
  until their link or address is filled in; "star on GitHub" and "open an
  issue" are always shown.
- `README.md`: the main screenshot is described as the demo network (it said
  "a real home network", left over from before the history cleanup).
- `docs/ROADMAP.md`, phase 9: the domain is registered, the trademark check
  is its own item, and the website is a new item. `.dockerignore` leaves out
  `website/`.

**Why**
- The user asked for a site as short and clear as brew.sh, ready for the
  Endora hosting of `lunetka.com`. Plain static files need no build step and
  can be uploaded over FTP.
- The site loads nothing from other servers (no web fonts, CDN or analytics),
  so it practises the privacy it promises.
- The privacy section says plainly that the AI assistant and alert channels
  send data out when turned on, so "nothing leaves your network" is not
  overstated.
- All screenshots come from the demo network (`LUNETKA_DEMO=1`, run on a
  spare port with an empty data directory), so no real network shows up.
  The wizard screens come from a throwaway empty instance.
- The Mac app does not exist yet (phase 7), so it is shown as "coming soon"
  with a link to the releases, not as a download.

**Verified**
- Both pages viewed at 1280×860 and 375×812 (no horizontal overflow); images
  keep their aspect ratio; hidden support cards stay hidden.
- The raw `docker-compose.yml` URL used in the install command answers 200.
- Backend URLs checked for outbound calls: only ntfy and Telegram (alert
  channels, opt-in), the AI assistant (opt-in) and the OUI update script
  (`backend/update_oui.py`, a developer tool, not in the image).

**Known limitations**
- Not deployed yet: the Endora hosting is still assigned to `lunetka.cz`.
- The support links are empty until the author sets them up.
- Links point at `github.com/oskar-stierand/LuNetka`; they change when the
  repository moves to the `LuNetka` organization.
- Install guides linked from the Czech page are in English (the README).


## 2026-12-19 20:42: Roadmap: GitHub organization LuNetka reserved (`44da741`)

**What changed**
- `docs/ROADMAP.md`, phase 9: the GitHub organization `LuNetka` exists
  (created empty on 2026-12-19). Moving the repository into it is a new open
  item; the domain and trademark check stay open as their own item.
- The goal section no longer says the project will be published "later".

**Why**
- The organization only reserves the name. The repository stays under
  `oskar-stierand` for now: the GitHub Support request about the old history
  refers to that path, so the move waits until it is resolved.
- The move should happen before the TrueNAS catalog pull request, because the
  catalog will pin the image address. GitHub redirects git and web URLs after
  a transfer but not container images: `release.yml` publishes to
  `ghcr.io/<owner>/lunetka`, so installs pointing at the old address would
  silently stop getting updates. The item notes publishing to both addresses
  for a while.

**Verified**
- `gh api users/lunetka` reports an Organization with the user as admin.
- Documentation only, no code changed.

**Known limitations**
- None.


## 2026-12-19 20:11: Roadmap: git history cleanup done, repo is public (`7bafd27`)

**What changed**
- `docs/ROADMAP.md`: the phase 9 item "clean personal data from the git
  history" is checked off with the commits that did it (`1b2f2c3`,
  `344df04`). A new open item asks GitHub Support to remove the old commits.
- "Switch the repo back to public" is checked off. The intro and phase 3 no
  longer say the repo is private.

**Why**
- The roadmap still described the state before the cleanup and before the
  repository went public, so it misled readers about what is left to do.
- The GitHub Support request is a separate item because old commits stay
  reachable by their old SHA until GitHub removes them.

**Verified**
- `gh repo view` reports the repository as public.
- Documentation only, no code changed.

**Known limitations**
- None.


## 2026-12-19 16:23: Git history rewritten without the author's personal data (`344df04`)

**What changed**
- The whole history (116 commits, `main` and the tags `v0.3.0`–`v0.9.7`)
  was rewritten with `git filter-repo`, using the same replacement list as
  `1b2f2c3`, in file contents and in commit messages.
- Five old README screenshots that showed the real network were replaced in
  every commit by today's demo screenshot.
- The author e-mail in all commits and tags is the GitHub noreply address.
- Every commit hash changed. The hashes quoted in this changelog are updated
  to the new history.

**Why**
- The repository is public. Cleaning only the current tree would leave the
  real addresses, names and places readable in old commits and tags.
- Tags were moved to the rewritten commits, so every release still has its
  tag. The released container images on GHCR are unchanged.

**Verified**
- No inventoried name, address or MAC in `git log -p --all`.
- The tip tree is identical to `1b2f2c3` before the rewrite (tests passed
  there).

**Known limitations**
- Old commits can stay reachable on GitHub by their old SHA (and through the
  closed pull request #1) until GitHub Support removes them.
- Every clone and worktree made before the rewrite must be reset or
  re-created on the new history.

## 2026-12-19 16:22: Test data without the author's real network (`1b2f2c3`)

**What changed**
- Test fixtures, tests, README, roadmap and older changelog entries no longer
  contain the author's real network. Replaced, everywhere with one rule list:
  - real Tailscale addresses → the demo's `100.70.x` addresses;
  - device and host names of family members' computers, the laptop, the
    phone and the robot vacuum → demo-style names (Study PC, Gaming PC,
    Office PC, Travel laptop, Phone-Sam, Vacuum);
  - the home city, the cottage village, map titles → neutral names
    (Domov, Chalupa Zelená, Domeček, Pohádkov);
  - the cottage LAN → the demo cabin's `192.168.50.0/24` (host numbers kept);
    two home LAN hosts → other free hosts in the same `/24`;
  - five real MAC addresses → the same vendor prefix with a made-up device
    part (the vendor lookups in the tests still work);
  - the internet providers' plan names → "Example Fiber" / "Example Mobile".
- The two captured discovery replies (`tests/fixtures/*.hex`) are edited at
  byte level: the UniFi AP's MAC, IP and host name (same length), and the
  Tapo reply's IP and MAC, with the TDP payload size in its header fixed.
- `tests/test_demo.py` guarded the demo against a list of the real words,
  which leaked them. It now checks only generic test markers; the check that
  every demo address is private or Tailscale stays.

**Why**
- The repository is public and LuNetka is meant to be widely used. Real
  addresses, names and places of the author's home do not belong in it.
- This commit cleans the current tree. The same rule list then rewrites the
  whole git history (roadmap phase 9), so old commits match.
- Generic values stay: `192.168.0.1`, common hardware models, the provider
  name used as a placeholder, the `tail.ts.net` names that were always
  made up. No tokens or passwords were found in the history.

**Verified**
- `pytest` (530 passed), `npm test` (184 passed), `check:i18n`, build.
- A search of the tree for every inventoried name, address and MAC finds
  nothing (`100.101.102.103` in `test_portscan.py` is a made-up example).

**Known limitations**
- Commit hashes quoted in this changelog point to the old history until the
  rewrite; after it they need the new hashes.

## 2026-12-19 16:19: Roadmap: a trial AI assistant without the user's own key (`0727808`)

**What changed**
- `docs/ROADMAP.md`, under "Nice to have": an idea for a small daily AI
  allowance (e.g. 25 questions) for users without their own Anthropic key,
  served through a proxy run by the author. Users who need more paste their
  own key as today.

**Why**
- The user asked whether the basic version could use the author's Claude API
  with a limit.
- The item records the reasoning given to the user:
  - the key can never ship inside LuNetka: the image and code are public, and
    a limit enforced on the user's side can be switched off;
  - it needs per-install and per-IP limits plus a global daily cost cap;
  - a rough cost: about 0.005 USD per question with Haiku 5.5;
  - GDPR, because queries would pass through the author's server;
  - an estimate of 2–3 sessions.
- The user wants it after LuNetka is public.

**Verified**
- Documentation only; `pytest` passed.

**Known limitations**
- An idea only.
## 2026-12-19 16:17: Merge phase 6 (weekly summary, repeated outages) into main (`edac492`)

**What changed**
- Merges `bf3079b` from `claude/serene-chaum-38e693`.

**Conflicts resolved**
- `CHANGELOG.md`: both sides' entries kept.
- `frontend/src/App.svelte`: the first log load keeps both changes:
  - phase 6's `logRepeats = res.repeats` (the "repeats N×" tag);
  - main's demo start with `DEMO_UNREAD` unread entries.

**Why now**
- The git history cleanup (Phase 9) will rewrite history. Merging phase 6
  first means its branch does not have to be replayed onto the rewritten
  history.

**Verified**
- `pytest`, `npm test`, `check:i18n` and the build pass on the merge.
## 2026-12-19 16:07: License: MIT → AGPL-3.0-or-later (`7fb8792`)

**What changed**
- `LICENSE` now holds the verbatim GNU AGPL v3 text. It was fetched from
  GitHub's license API (`gh api /licenses/agpl-3.0`): 662 lines, sha256
  `8d56b405…e9ed`.
- **README:** the badge, the "Contributing" line (contributions are accepted
  under AGPL-3.0-or-later) and the "License" section. That section now has
  - the standard notice;
  - a two-sentence plain summary;
  - a note that versions up to and including 0.9.7 were published under MIT.
- `frontend/package.json` and its lock file get
  `"license": "AGPL-3.0-or-later"`.
- The release workflow adds the OCI label
  `org.opencontainers.image.licenses=AGPL-3.0-or-later` to the image.
- **Roadmap:** the TP-Link router item is no longer blocked by its GPLv3
  library. AGPLv3 § 13 explicitly allows combining with GPLv3.

**Why**
- The user wants LuNetka to be widely used but feared that someone could take
  the code and close it. The repository is already public, and under MIT
  anyone may ship a closed, paid copy.
- AGPL keeps LuNetka genuine open source, which matters for trust and for
  catalogs such as TrueNAS. Anyone who distributes a modified LuNetka, or
  runs it for others over a network, must publish their source under the
  same license.
- **"-or-later"** is the FSF's recommended form.
- The author keeps the right to license their own code differently (dual
  licensing). Outside contributions would need a contributor agreement.
- **Considered:**
  - a source-available license such as PolyForm Noncommercial or FSL. Not
    chosen: it is not open source, and communities and catalogs are wary of
    it.
  - staying on MIT. Not chosen: no protection against closed forks.

**Verified**
- `npm ci` accepts the lock file.
- `pytest`, `npm test`, `check:i18n` and the build pass.
- No other license mentions remain outside the changelog, the vendored
  third-party metadata in `package-lock.json` and the locales.

**Known limitations**
- Code already published under MIT (0.9.7 and earlier) stays MIT for anyone
  who has it.
- AGPL § 13 asks network-facing modified versions to offer their source. The
  UI has no "Source" link yet. It would make compliance easy for people who
  modify LuNetka.
- Not legal advice.
## 2026-12-19 15:50: The demo's bell starts with a few unread entries (`ec8eb95`)

**What changed**
- `startSeen(seen, entries, fresh)` in `frontend/src/lib/netlog.js` takes the
  number of newest entries to leave unread when a browser has no stored mark
  yet.
- The demo (`can.on`) passes `DEMO_UNREAD = 5`, so the bell shows **5** the
  first time the demo's map opens, and the log highlights those entries.
- A real network still starts with nothing unread: its whole history is not
  news to a new browser.

**Why**
- The user reported that the bell "shows nothing" on the demo network.
- The demo's log was fine. `/api/demo/changes` returns about 20 made-up
  entries, both in the in-app demo and on a `LUNETKA_DEMO` server, and the
  user's NAS serves the same build. But a new browser started with 0 unread,
  so the bell never showed a number and looked inert.
- The demo already keeps its own "last seen" mark
  (`lunetka.log.seen.demo`), so the mark cannot clash with the user's real
  log. A first guess that it did was wrong.

**Verified**
- `frontend/tests/netlog.test.js`: a new test covers the demo's unread start
  (fewer entries than asked, a stored mark wins, no entries).
- `npm test` 178 passed; `check:i18n` clean; build OK; `pytest` passed.
- In the browser on a scratch `LUNETKA_DEMO=1` server (port 8603):
  - the bell shows 5;
  - the panel says "nové: 5" and highlights them.

  The server is stopped.

**Known limitations**
- If the user saw an empty panel rather than a bell without a number, that
  was not reproduced here and is not covered by this change.
## 2026-12-19 15:39: Version 0.9.7 (`6e32739`, tag `v0.9.7`)
## 2026-12-19 16:13: Weekly summary and repeated outages; phase 6 complete (`bf3079b`)

The last item of phase 6: "tracking over time: a weekly summary and an
explanation of repeated outages. Rules find the problems; AI only explains them."
The design was agreed with the user before coding: the full set of facts, the
count and pattern rules, all four places, Monday 7:00 plus on demand, alert
channels as an opt-in, AI automatically when the assistant is on, and a demo
version with no API call.

**Rules (`backend/outages.py`, new; pure, tested)**
- Outage episodes (down → up) and reboots come from the change log (the
  `changes` table). Down/up entries already carry the alerts' debounce, so one
  failed ping is never an outage.
- An outage is *own* unless an ancestor on the map was down at the same time
  or rebooted within 5 minutes before it. A dead switch is one problem, not
  six.
- Four finding codes, in the review's shape `{code, severity, nodes, params}`:
  - `repeated_outages`: ≥3 own outages in 7 days.
  - `outage_time_pattern`: ≥3 different days within ±30 minutes of the same
    clock time. The minute of day is treated as a circle, so 23:50 and 00:10
    belong together. The cluster must also hold at least half of the device's
    outages, or a camera that drops all day would match any hour.
  - `outages_common_parent`: devices that went down within 2 minutes of each
    other at least twice, and whose closest common parent stayed up. If the
    parent went down too, its own outage already explains them.
  - `repeated_reboots`: ≥2 reboots without an outage.
- Devices the user switches off (phones, laptops…) and devices without a check
  are left out, as in the review.
- The review takes the findings and skips `repeated_outages` where
  `frequent_outages` or flapping already says the same.
- The drawer gets an "Opakované výpadky (7 dní)" block with the latest
  outages and "Explain with AI".
- The change log gets a "opakuje se N× za 7 dní" badge on down/flap rows.
- The assistant gets a `get_outages` tool. Its description lists the code
  meanings, so the model explains what the rules found and finds nothing new.

**Summary (`backend/weekly.py`, new)**
- `compute_facts` works only from the history and the change log:
  - availability (own vs. the week before), outages, downtime and the longest
    outage;
  - per site and per device;
  - the devices with the most outages, the repeated-outage findings and
    reboots;
  - config changes by kind and source;
  - added and removed devices, opened and closed ports;
  - latency that rose by ≥1.5× and ≥5 ms.
  Link speeds are left out: their history is not stored (agreed with the user).
- Scheduling:
  - `weekly` covers the last calendar week in the server's time zone and runs
    on Mondays at 7:00, with a check every 5 minutes, so a server that was off
    catches up.
  - `manual` covers the last 7 days.
  - Local midnights are resolved again, so a week with a DST change is one
    hour shorter or longer and still starts at Monday 00:00.
- The AI text:
  - One `messages.create` call: Claude Haiku 5.5, effort low, no tools, the
    facts as JSON inside `<facts>`, with device names marked as data
    (prompt injection).
  - The config is not sent, so no cached prefix is needed. The cached prefix
    the phase decided on is for the chat.
  - Refusal, truncation and empty answers become `assistant_*` codes.
  - Without a key, or when the API fails, the facts-only summary is kept with
    `ai_error {reason}`, and "Write with AI" retries later.
  - The cost is shown under the text.
- Storage: `<DATA_DIR>/summaries.json`, the last 12. Each summary is logged as
  a `weekly_summary` entry in the change log (new "Shrnutí" filter); clicking
  it opens the summary.
- Alert channels: `alerts.weekly_summary`, off by default.
  - The message is the AI text (cut to 3,500 characters), or one line of facts
    from `alerts.TEXTS` in the alerts language.
  - Webhooks get the facts as JSON in `summary` (new `Message.extra`).
  - `alerts.deliver()` sends one message to every enabled channel.
- Demo: the facts come from the simulation. The demo LTE router now drops
  nightly around 03:02, so the time pattern shows. The text is pre-written in
  en and cs, and no API is called.

**Frontend**
- A `#/summary` page with a left panel and a "▤ Shrnutí" button in the header
  for the admin:
  - a picker for the last 12 summaries and "Make one now";
  - the AI text, with who wrote it and the cost, or why there is none plus a
    button;
  - tiles compared with the week before and a section per fact;
  - a privacy note on what is sent.
- `summary.js` holds the pure helpers.
- New strings in all 12 locales. LuNetka is never declined.

**Verified**
- `pytest`: 530 passed. New tests:
  - `test_outages.py` (16): episodes, the window, the pattern including across
    midnight, a parent that explains its children, a common parent that was
    up or down, reboots, the report from a real History, review dedupe, the
    demo.
  - `test_weekly.py` (19): week bounds incl. Europe/Prague DST, facts, empty
    history, `write_text` with a fake client (model, effort, `<facts>`, no
    tools, cost), refusal and truncation, make with text / without a key /
    with an auth error then a rewrite, alert sending, the schedule, the store
    limit, the API and the demo API, the `get_outages` tool.
  - `test_i18n`: the new codes.
- `npm test` 183 (new `summary.test.js`, plus netlog/review/demo cases),
  `check:i18n` and `build` pass.
- The browser was checked on scratch servers (demo with `LUNETKA_DEMO=1`, and
  an admin server with no key). Covered: the summary panel, the drawer block,
  the badge in the bell, the review, the settings checkbox and the
  facts-only summary. Two bugs found there were fixed: a missing space before
  "·", and an empty time zone when no summary existed yet (now in `ai.tz`).
- The real Anthropic API was never called.

**Limitations**
- A summary is written in the alerts language, or the UI language of whoever
  clicks the button. Other languages see the facts translated, but the AI text
  stays in that one language.
- The common-parent rule needs the map's parents to be right.


## 2026-12-19 15:39: Version 0.9.7 (`6e32739`, tag `v0.9.7`)

**What changed**
- Version 0.9.7 in `frontend/package.json` and the lock. The examples in
  `docker-compose.yml`, `deploy/truenas-custom-app.yaml` and the README say
  `:0.9.7`.

**What 0.9.7 contains since 0.9.6**
- Device search from client lists (SNMP switch / router tables, UniFi
  Controller, Home Assistant), grouped under the suggested parent with
  confirm / correct per device (`6204374`, PR #1 merged as `bf7fd32`).
- Network change log with a notification bell (`a9aea0c`).
- The AI button and panel show even when the assistant is off, with a setup
  guide (`aafd7ea`); AI config change proposals the user saves (`aa760e1`);
  the AI chat peeks out from the left edge (`c0e8ea0`).
- Zoomable and pannable map (`288c4ec`).
- `iw` in the Docker image for the Wi-Fi rate of a host on Wi-Fi (`d20f7a2`).
- Tidier repository and roadmap notes (`61b3aea`, `8d04ed7`).

**Why**
- The user asked to merge PR #1 into main and bump the version. A patch
  bump keeps the 0.9.x line, as for 0.9.3–0.9.6. The config stays
  compatible: the new UniFi fields are optional secrets.

**Verified**
- On the release tree: pytest 494 passed, `npm test` 177 passed,
  `check:i18n` (12 locales), build OK. PR #1 CI (backend, frontend,
  docker) passed.

## 2026-12-19 15:37: Merge main (network change log) into the device search branch (`9ec2941`)

**What changed**
- Merged `main` (the network change log with the bell, `a9aea0c`) into the
  device search branch so PR #1 can merge.
- Conflicts resolved by keeping both sides: `backend/main.py` imports both
  `clients` / `parents` and `netlog`; in this changelog both entries stay, and
  both map rows (`discover/*` client lists, `netlog.js`) are kept.

**Verified**
- `.venv/bin/pytest`; in `frontend/`: `npm test`, `npm run check:i18n`,
  `npm run build`.

## 2026-12-19 15:32: Device search from client lists, grouped under the suggested parent (`6204374`)

**What changed**
- New `backend/clients.py`: client lists from network gear, read only.
  - **SNMP** (devices on the map with `snmp: true`, the community from
    Integrations): a managed switch's forwarding table (Q-BRIDGE-MIB
    `dot1qTpFdbPort`, else BRIDGE-MIB `dot1dTpFdbPort`, mapped to `ifName`
    through `dot1dBasePortIfIndex`), its LLDP neighbours (`lldpRemTable`) and,
    on a router, the ARP table (`ipNetToMediaPhysAddress`). `snmp.walk` /
    `request` got `raw=True`, so OCTET STRINGs (MACs) stay bytes.
  - **UniFi Controller** (new section in Settings → Integrations, secrets in
    `secrets.yaml`): with a local read-only account the classic API
    (`stat/sta`, `stat/device`: AP, switch and switch port; UniFi OS login at
    `/api/auth/login` with the CSRF token, classic controller `/api/login`,
    always logs out); with an API key the official Network API
    (`integration/v1`: clients and their uplink device, no port). Test button.
  - **Home Assistant**: `device_tracker` entities with `source_type: router`
    that are at home (MAC, IP, host name).
  - `ClientLists` caches the latest sightings in memory, refreshed in the
    background every 15 minutes (`Runtime.run_clients`) and fresh on every
    search. Statuses are codes (`clients_ok`, `clients_partial`,
    `clients_snmp_failed`, `integration_unauthorized`, …).
- New `backend/parents.py`: ranks the evidence into a suggested parent with a
  confidence and a reason code: **strong** (`switch_port`: the MAC alone on a
  switch port, with the socket when the parent has a port count and the
  socket is free; `unifi_switch_port`, `unifi_wifi`, `unifi_wired`,
  `lldp_neighbor`), **medium** (`behind_device`: on a port together with a
  known AP or switch; `switch_port_shared`: several unknown MACs on one port,
  i.e. an unmanaged switch or AP; `router_client`: a router's ARP table),
  **weak** (`same_subnet` as a router on the map, `gateway`: the scanned
  network's gateway or the one new router found), **guess** (`wifi_guess`: a
  random-MAC / phone / laptop and the only AP on the network). Uplink ports
  (the switch's parent's or a router's MAC on it, or an LLDP neighbour that
  is the parent) are ignored. Client lists also fill in what a scan of a
  routed network lacks (MAC, DHCP / controller name, `name_from`) and add
  devices only they know (`seen_only`).
- The LAN scan has a `clients` phase; each result carries `suggestion`,
  `alternatives`, `seen_by`; the job carries `sources`. New endpoint
  `GET /api/admin/discover/clients[?refresh=true]`: the client-list devices
  with suggestions and `new` (not on the map). The AI tool
  `get_search_results` returns the suggestions too.
- Frontend: `FoundReview.svelte` groups found devices under their parent
  (map parents first, then found routers / switches / APs, "Top (no
  parent)"). Each row: Confirm, name, type, parent (map hubs + found hubs),
  confidence badge, reason, port / socket, sources. "Confirm all (n)" per
  group, "Confirm all new", "Add confirmed (n)". Used by `LanScan` (Settings
  and the wizard) and by the new tab **"From client lists"** in Find devices
  (with a "n new" badge). Pure helpers in `lib/discover.js`: `reviewRows`,
  `groupByParent`, `parentChoices`, `activeSuggestion`, `confirmedNodes`
  (found parents become new nodes; an unconfirmed found parent passes its
  children up its own chain; port and socket kept only under the suggested
  parent, never on a taken socket), `wizardVia`; `scanSiteNodes` and
  `applyScanToSite` honour the reviewed parents. `knownAddresses` also knows
  MACs.
- Translations in all 12 locales (`discover.why.*`, `discover.confidence.*`,
  `reason.clients_*`, `integration.unifi/snmp`, `integrations.unifi_*`).
  `discover.preselect_hint` removed.

**Why**
- The user wanted real client data (who is behind whom, on which port)
  instead of guesses from names and vendors, results grouped under the
  suggested router / switch / AP, and still nothing added without review.
- Scope agreed with the user: SNMP, UniFi Controller (API key and account)
  and Home Assistant; background refresh as well as on search; the grouped
  review in Settings and the wizard; nothing pre-confirmed; both `link.port`
  and `link.socket` from a switch port.
- Checked on the user's own network (read only): the Archer AX10, the cottage
  routers and the UAP-nanoHD do not answer SNMP `public`, the HP 1410-16G is
  unmanaged, no UniFi controller runs and Home Assistant has only GPS
  trackers. So on today's gear the switch port cannot be learned from any
  source; the code is ready for when managed gear appears, and the weak /
  guess suggestions plus the found-router grouping help meanwhile.
- **TP-Link router (DHCP list) left out:** the maintained library
  `tplinkrouterc6u` is GPLv3+ (not MIT as first assumed), which would put the
  distributed Docker image under GPL; a home-made RSA/AES login could not be
  verified without the router. Noted in the roadmap.
- Nothing is pre-confirmed (the user's choice), unlike the old flat list that
  pre-ticked always-on devices in the wizard.

**Verified**
- pytest (475): parsing recorded `snmpwalk -On` fixtures (Q-BRIDGE with two
  VLANs, port 0, ifName mapping, LLDP, router ARP), raw octets through the
  fake SNMP agent, UniFi classic (UniFi OS login + CSRF + logout, classic
  fallback, wrong password) and official API (paging, API key header) on
  `httpx.MockTransport`, HA trackers, the cache and partial SNMP failures,
  the ranking (access port, AP owning its port, clients behind it, shared
  port, uplink ignored, router ARP, subnet, Wi-Fi guess, taken socket,
  client-only devices, enrichment), secrets masking and the new endpoint.
- `npm test` (167, grouping, choices, confirm → nodes, sockets, wizard
  slots), `npm run check:i18n`, `npm run build`.
- In the browser on a scratch copy of the demo network (port 8531, fake
  client lists injected): the client-lists tab grouped under Router, Switch
  and Access point with certain / likely / weak badges; "Confirm all" + "Add
  confirmed" added three devices as unsaved changes (the saved config
  unchanged). A real read-only scan of the home network grouped everything
  under the found Archer AX10 as weak "behind the gateway".

**Known limitations**
- Not tested against a real managed switch or UniFi controller (none on the
  user's network); the parsers follow the MIBs and the controller APIs and
  are tested on recorded replies.
- SNMP walks use GETNEXT (one row per request, up to 4096 rows per table);
  no GETBULK, no SNMP v3.
- HA trackers do not say which router; they add MAC / name, not a parent.
- The bell for new devices from client lists is left to the network change
  log work.

## 2026-12-19 15:06: Network change log with a notification bell (`a9aea0c`)

**What changed**
- **Backend.**
  - New `backend/netlog.py` turns three sources into log entries. Entries hold only
    codes and values: `{kind, node, site, source, params}`.
  - **State** (`down`, `up`, `reboot`): a second `alerts.Tracker` in a new
    `log_all` mode. It uses the same debounce as the alerts (`alerts.failures`,
    unknown ignored, a silent baseline at first sight). It also covers devices in
    `alerts.exclude` and ignores the `recovery` / `reboot` toggles. `Runtime.poll_once`
    logs what it returns.
  - **Config:** `Runtime.reload(source)` compares the config before and after a
    save. Logged: sites and devices added, removed or renamed, and changes of
    parent, device type, link kind, socket or monitor type. A first save is one
    `config_created`. `PUT /api/admin/config?source=` takes settings, assistant,
    wizard or rename; the import endpoint logs `import`. The site width and
    cosmetic fields (address, fields, notes, title) are not logged.
  - **Ports:** a finished manual scan logs `ports_opened` / `ports_closed` against
    the previous scan. The first scan is the baseline and logs nothing.
  - **Storage:** a `changes` table in `history.sqlite` (`History.log` on the
    writer thread, `History.changes(after, before, limit)`). Pruning removes rows
    older than 90 days and keeps at most 10 000 rows.
  - **API:** `GET /api/admin/changes` (admin only) and `GET /api/demo/changes`
    (public, fictional). The demo log comes from the same `Model` as the demo
    history: outages of the last 3 days plus a few made-up edits and port
    changes (`DEMO_EDITS`). It is deterministic and cached per hour.
- **Frontend.**
  - A 🔔 bell in the header with an unread badge, for the admin and in the demo.
  - `ChangeLog.svelte` serves both views:
    - the right side panel, which shares the right side with the device drawer:
      a device opens its drawer with a new "← Change log" back button
      (`Drawer` `onback` / `backLabel`);
    - the `#/log` page, with the live status in the header.
  - Panel features:
    - kind filters (on/off, configuration, ports) and a location filter;
    - Today / Yesterday / date headings and relative times;
    - a device with 3 or more outages in a day folds into one expandable row;
    - "Mark all as read" and "Show older";
    - full screen on a phone.
  - The bell updates on every status refresh (`?after=` the newest id).
  - Read state is per browser: `localStorage` `lunetka.log.seen`, with a separate
    `.demo` key. A browser that never opened the log starts with nothing unread.
    Closing the panel marks everything read.
  - The pure logic is in `lib/netlog.js`. `demoPath` and `demoFeatures` (`log`)
    are extended, and `api.saveConfig(config, source)` passes the source.
  - New `log.*` strings in all 12 locales. Device-name sentences use
    "{name}: …" or arrows, so no language has to inflect names or counts.
- `docs/ROADMAP.md`: the item (with the agreed design) under "Nice to have".

**Why / decisions** (agreed with the user before coding)
- One source of truth per kind of change, so nothing is stored or counted twice.
  On/off reuses the alerts' state machine instead of re-deriving from history
  samples. That keeps the debounce and the unknown/away handling identical. Raw
  samples last only 7 days, and config or port changes are not in them at all.
- SQLite next to the history instead of a JSONL file: paging, retention and the
  live `after=` query are trivial there.
- Admin only, because config edits and open ports are not for the public map. The
  demo shows its fictional log to everyone.
- Read per browser instead of per server user: there is one admin, and nothing
  needs to be written to the server.
- The log sends nothing to the alert channels; the alerts already do that.
- Ports: only manual scans for now. A periodic "watch ports" scan is the next
  step (roadmap).

**Verified**
- `pytest`: 463 passed. 19 new tests in `tests/test_netlog.py` cover:
  - tracker modes;
  - every config diff kind, the sources, and cosmetic saves;
  - port entries;
  - storage paging, pruning and the row cap;
  - the API (save sources, import, site width not logged, 401, public demo);
  - the poll cycle;
  - the demo log's determinism;
  - translations.
- `npm test`: 166 passed. New `tests/netlog.test.js` covers read/unread, the
  badge, merging, filters, day groups, flap folding, relative times and entry
  texts. `npm run check:i18n` and `npm run build` pass.
- In the browser, a scratch `DATA_DIR` with the demo network was served on port
  8591 (monitors removed, so nothing was pinged) and seeded with the demo log.
  Checked:
  - the bell badge;
  - the panel in English and Czech;
  - log → drawer → back;
  - a rename in the drawer that appeared in the log at once with "via rename";
  - "Mark all as read";
  - the `#/log` page;
  - the kind and site filters;
  - on a `LUNETKA_DEMO=1` server (port 8592), the phone full-screen panel and the
    expanded flap row.

**Known limitations**
- Manual edits of `config.yaml` on disk are not logged (no save goes through
  `reload(source)`).
- Old entries keep the name a device had at the time.
- The read mark is per browser, so a phone and a desktop count separately.
- No periodic port scan yet.

## 2026-12-19 15:06: The AI button and panel show even when the assistant is off, with how to turn it on (`aafd7ea`)

**What changed**
- The header's **✦ AI** button and the left panel, including the
  peek-from-the-left-edge strip, now show whether the assistant is ready or
  not. `aiPanel(can, auth)` in `frontend/src/lib/demo.js` decides what the
  panel shows:
  - `chat`: the assistant is ready and the admin is logged in, as before.
  - `setup`: the assistant is off or has no key. The panel shows a short guide
    instead of the chat:
    - create an API key and add credit in the Claude Console;
    - paste it in Settings → Integrations → AI assistant and turn the
      assistant on;
    - a note that API credit is paid separately from a Claude (Pro, Max)
      subscription.

    "Open AI settings" opens the new route `#/settings/integrations`. It
    switches Settings to the Integrations tab and scrolls to the AI section
    (`#ai-settings`). A visitor who is not logged in gets the login or
    create-password step first, and the route survives it.
  - `login`: the assistant is on, but the visitor is not logged in. The panel
    says it is for the admin only and offers "Log in".
  - `null`: the in-app demo without the assistant. The button stays hidden:
    the demo has no Settings to point to.
- New strings `assistant.setup_*` in all 12 locales. They name the Settings
  tab and the section exactly as each locale already does.
- `docs/ROADMAP.md` gets the "Nice to have" idea of a network change log with
  a notification bell (log in the right panel, like device details).

**Why**
- The user wanted the AI entry point visible even before the integration is
  set up. That way people find the feature, and the panel itself tells them
  how to turn it on.
- Earlier today the user bought claude.ai usage credits instead of API
  credits, so the guide says plainly that the two are separate.
- "Ask AI" in the device drawer and "Explain with AI" in the review still show
  only when the assistant works. They would start a chat that cannot run.

**Verified**
- `frontend/tests/demo.test.js`: `aiPanel` covers ready, off, off and logged
  out, on but logged out, and both demo kinds.
- On top of the zoom merge (`b545180`): `npm test`, `check:i18n`, build and
  `pytest` all pass.
- In the browser (before the zoom merge), on a scratch server with the demo
  network config, no AI key, port 8599:
  - the button shows and the panel shows the guide;
  - "Open AI settings" went through creating a throwaway test admin password,
    then landed on Integrations at the AI section;
  - the edge peek opens.

  The server is stopped.

**Known limitations**
- The guide does not tell "turned off" apart from "no key". `/api/auth`
  reports only whether the assistant is ready.
## 2026-12-19 14:43: Zoomable and pannable map (`288c4ec`)

**What changed**
- **One zoomed layer.** `TopologyMap.svelte` now draws the whole map (site
  boxes, cards, the `.edges` / `.labels` / `.anchors` layers) inside `.map`,
  moved with `transform: translate(x, y) scale(k)` and `transform-origin: 0 0`.
  `.wrap` is a fixed-height viewport (`overflow: clip`) instead of a scroll
  box. The layout inside stays the automatic one.
- **Measuring undoes the zoom.** `measure()` and `placeLabels()` read
  `getBoundingClientRect()` (screen pixels), subtract the layer's corner and
  divide by the zoom the layer is drawn at right now (`mapScale()`: its
  rendered width / `offsetWidth`, so even a running transition is measured
  right). `edgeAnchors`, socket ends and label placement get map pixels as
  before. The site width grip divides the pointer movement by the zoom.
- **Pure maths in `frontend/src/lib/zoom.js`:** zoom around a point, clamp
  0.25×–3×, fit, start view, pan bounds, pinch, drag threshold, wheel intent
  and factor, saving the view and the re-fit rule.
- **Controls.**
  - Mouse wheel: zooms at the cursor. Trackpad: two-finger scroll pans, pinch
    (ctrl + wheel; gesture events in Safari) zooms. Shift + wheel pans sideways.
  - Drag on empty space or on a card pans (threshold 5 px, 10 px for a finger).
    Pointer capture starts only once it is a drag, so a click still lands on
    the card; the click after a drag or pinch is swallowed, so a drag never
    opens the device drawer. The width grip and the +, 🔍, ✎ buttons in site
    headers keep their own handling.
  - Touch: one finger pans, two pinch (`touch-action: none` on the viewport).
  - Keyboard when the map has focus: + / − / 0 (fit), by `key` and, as a
    fallback, by physical key (`code`), because a Czech keyboard types é on
    the 0 key.
  - Overlay bottom right: −, the zoom in % (click = 100 %), +, fit.
  - Tab onto a card outside the viewport pans it into view.
- **Viewport height.** The viewport fills the window below the header and
  legend, but is at least 60 % of the window high (`sizeWrap`, re-run when
  something above changes size). On a short window part of the page then
  stays visible to scroll by.
- **Phones.** The old vertical page scroll of the map is replaced by pan and
  pinch. A finger that pans the map past its top or bottom scrolls the page
  on (scroll chaining), so the content above stays reachable.
- **Peek.** `App.svelte` no longer closes a peeked chat on `pointerdown`
  anywhere in the map. `TopologyMap` calls a new `onmapclick` prop only for a
  real click (not a drag, not the zoom buttons), and `App` closes the peek
  there. The `.mapzone` wrapper is gone.
- New strings `map.region`, `region_role`, `zoom`, `zoom_in`, `zoom_out`,
  `zoom_actual`, `zoom_fit` in all 12 locales.

**Why / decisions**
- The user wanted to zoom and pan the map. The agreed scope was zoom and pan of
  the existing automatic layout. Free placement of cards and an infinite canvas
  with level-of-detail were explicitly left out.
- **CSS transform of the real DOM, not an SVG/canvas redraw:** cards, sockets
  and lines scale together, hover, focus and clicks keep working, and the
  browser re-rasterises text at the final zoom. `will-change: transform` is
  set only while moving (160 ms after the last event), so text is sharp at
  rest and not a scaled bitmap.
- **Plain mouse wheel zooms** (like an online map) rather than scrolling the
  page: the viewport fills the window, so there is little page to scroll,
  and outside the map the page scrolls normally. A trackpad scroll still
  pans: Chrome and Safari report `wheelDeltaY === -3 × deltaY` for a
  trackpad and notches of 120 for a mouse. Firefox has no `wheelDeltaY`, so
  there a two-finger vertical scroll zooms. Sideways scrolling always pans.
- **Pan bounds like a scrolled page:** a dimension larger than the viewport
  cannot be pulled past its edges; a smaller one stays inside. The map can
  never be lost off-screen.
- **Start view:** fit when the map is larger than the viewport, otherwise
  100 %. Fit never enlarges above 100 %. On a phone the layout is already
  as wide as the screen and only long, so it starts at 100 % at the top;
  fitting the height would give an unreadable strip. The Fit button fits
  the whole map anyway.
- **Remembered view and re-fit rule.** The view is saved in `localStorage`
  (`lunetka.mapView.wide` / `.narrow`, one per layout) as the zoom and the
  map point in the middle of the viewport, so it survives a different window
  size. Until the user zooms or pans (or after Fit) the map follows the start
  view, so it stays fitted while cards grow with arriving statuses. A saved
  view is dropped and the map re-fitted when a location was added or
  removed, or the device count changed by more than a quarter (at least 3).
  Raw size is not used: dragging a site's width must not throw the view away.
- **A drag does not close a peeked chat.** The user may be panning to the
  device the chat talks about. A plain click in the map still closes it as
  before. Wheel and zoom buttons do not close it either.

**Verified**
- `frontend/tests/zoom.test.js` (11 tests): point under the cursor stays put,
  clamping, fit, start view, pan bounds, pinch, drag threshold, wheel intent
  and factor, saved view across window sizes, re-fit rule, storage validation.
- `npm test` 156 passed; `check:i18n` clean; build OK; `pytest` 444 passed.
- In the browser on scratch servers (ports 8631–8633, temp `DATA_DIR`):
  - Demo network with `LUNETKA_DEMO=1`: starts fitted at 50 %. A real mouse
    wheel zooms around the cursor. Drag on empty space and on a card pans.
    A drag from a card does not open the drawer; a click does.
  - Buttons (+, −, 100 %, fit) work; `+` is disabled at 300 %.
  - Keys: 0 via the browser tool; + and − via dispatched key events (the tool
    sends an empty key for them), including the `code` fallback.
  - Line ends checked numerically at 0.5×, 0.9×, 1× and 2.44×: every line end
    lies on its card edge or socket (0 px off; 0.9 px for the hovered card's
    1 px lift).
  - View restored after a reload; re-fitted when the saved view belongs to
    another set of locations.
  - Phone (375 × 812): 100 % at the top, viewport fills the screen below the
    legend. Pinch via synthetic touch pointer events gives 3× around the
    midpoint, text sharp. One-finger pan works. Neither opens the drawer; a
    tap does.
  - Scroll chaining at 375 × 520: the map reaches its top and the page
    scrolls back.
  - Admin (scratch config with a test admin, monitors removed): dragging the
    Cabin grip resizes the box (to the 220 px minimum at 50 %), the map does
    not pan, and the lines follow.
  - Review panel open beside the zoomed map.
  - Peek with a dummy AI key (no message sent): a pinned chat stays open
    through a map drag and closes on a plain map click.

**Known limitations**
- Real multi-finger touch and a real trackpad pinch were not tested on a
  device; both were tested only with synthetic events and the wheel/ctrl path.
- Firefox: a two-finger trackpad scroll zooms instead of panning (no
  `wheelDeltaY` to tell it from a mouse).
- Text in the browser's "find in page" is not panned into view.
- The view is per browser, not per user or per config.

## 2026-12-19 14:38: Roadmap: a "Nice to have" section with a Raspberry Pi image idea (`8d04ed7`)

**What changed**
- `docs/ROADMAP.md` has a new last section, "Nice to have (nápady bez
  termínu)", for ideas with no phase or date.
- Its first item is a ready-made Raspberry Pi SD-card image with LuNetka
  preinstalled.

**Why**
- The user asked whether LuNetka can run on its own, like an operating system
  on a Raspberry Pi. It cannot: the image's Debian layer is only the
  container's userspace and needs a host OS with Docker.
- For people without a NAS or server, a flashable image would still be a
  friendly path. The user wanted it kept as an idea.
- The item records:
  - that the arm64 image has never run on real Pi hardware;
  - the open questions: OS updates and security, first-time Wi-Fi and
    password setup, SD-card wear from history writes;
  - that until then a README note (Raspberry Pi OS + Docker) is enough.

**Verified**
- Documentation only.
- `pytest` passed.

**Known limitations**
- An idea only; nothing is built.

## 2026-12-19 14:23: The AI chat peeks out from the left edge; the map hint moves into the legend (`c0e8ea0`)

**What changed**
- **Peek from the left edge.** When the AI assistant is available:
  - Resting the mouse at the left edge of the window for 250 ms slides the
    chat out. An 8 px strip sits there and shows a faint accent glow on hover.
  - If the chat is not used, it hides again 500 ms after the pointer moves
    past its right edge.
  - A click or a key press inside the chat pins it. A pinned chat stays open
    until it is closed (×, Escape) or the user clicks into the map.
  - The decisions are a small pure function, `frontend/src/lib/peek.js`
    (`peekNext`). `App.svelte` owns the timers and the events.
- **Map hint in the legend bar.** "States refresh every N s. Hover a device…"
  moved from under the map into the legend bar (`Legend.svelte`, new
  `refresh` prop). It sits at the right end and wraps under the legend on
  narrow screens.

**Why**
- The user asked for both changes. The chat should be one mouse move away
  while looking at the map, without a click on the header button.
- The hint under the map was easy to miss below a tall map. It describes how
  to read the map, so it belongs next to the legend.
- **Which chats a map click closes.** Only a chat that peeked out closes on a
  map click. A chat opened with the header button keeps its old behaviour
  (open until closed), because the user opened it deliberately.
- **No peek on touch screens.** Peeking needs a pointer that can hover
  (`(hover: hover) and (pointer: fine)`). A touch screen has no hovering
  pointer.
- **No peek while the review is open.** It shares the left slot.
- **Closing on pointer position.** Leaving is detected from `pointermove` on
  the window: the pointer must be past the panel's right edge. The panel's
  own `pointerleave` did not fire reliably, because the panel slides in under
  a pointer that has not moved yet. Testing showed this.

**Verified**
- `frontend/tests/peek.test.js` (7 tests): open only into a free slot, an
  unused peek closes, use pins it, a map click closes, a header-opened chat
  is unaffected, and the hover detection.
- `npm test` 145 passed; `check:i18n` clean (no new strings); build OK;
  `pytest` passed.
- In the browser on a scratch demo server (`LUNETKA_DEMO=1`, dummy AI key,
  port 8598; no message was sent to the API):
  - peek opens and closes when unused;
  - a click in the input pins it;
  - a map click closes it;
  - a header-opened chat survives the pointer leaving and a map click.
- The legend hint was checked in the browser on a desktop width.

**Known limitations**
- The delays are constants (250 / 500 ms), not settings.
- The peek starts a chat with no device in context, like the header button.
## 2026-12-19 13:58: AI config change proposals (`aa760e1`)

Phase 6 roadmap item "Návrhy změn konfigurace": the user asks the assistant for a
change ("add a printer at 192.168.0.50 behind the switch on port 7, ping check",
"move Apple TV to cable on LAN 3"), the assistant prepares it, the user sees
exactly what changes and saves it. **The AI never saves anything.**

**Backend (`backend/proposals.py`, new; `backend/assistant.py`; `backend/main.py`)**
- New tool `propose_changes {operations, based_on?}`. Operations are structured,
  never YAML: `add_node`, `update_node {id, set}`, `move_node {id, parent?, site?,
  link?}` (link keys merge; a new parent or a non-cable kind drops the old socket),
  `remove_node {id, children: move_up|remove}` (extra links to removed devices go
  too), `add_site`, `update_site`, `add_link`, `remove_link`. Ids are generated
  from names when omitted (`slug_id`, ASCII-folded, unique). At most 50 per call.
- They are applied to a deep copy of the saved config and validated with the real
  schema (`parse_config`). Failures come back to the model as codes (`proposal_*`
  plus the schema's own: `socket_out_of_range`, `socket_taken`, `parent_cycle`,
  `invalid_field`, …) with `is_error`, so it can fix them and retry.
- A proposal stores base config, proposed config, operations, a **diff computed
  from the two configs** (`{kind, node, fields: [{field, from, to}]}`: what Save
  would really change, not the model's own account) and warnings: findings of the
  config-only review rules (`wifi_stationary`, `port_overflow`,
  `single_points_of_failure`, `unmonitored` for added devices) that the change
  introduces. Stored in memory per conversation, TTL 2 h, max 40.
- State against the saved config: `open` (saved config = base), `saved` (= the
  proposal), `outdated` (saved elsewhere meanwhile), `discarded`, `superseded`
  (`based_on` builds a follow-up on an unsaved proposal so the newest one holds
  both changes).
- `GET /api/admin/assistant/proposals/{id}?conversation=` (state, diff, names,
  proposed config) and `DELETE` (discard: only marks it). Same access as the chat.
  Wrong conversation → 404, so a proposal is scoped to its chat.
- New read-only tool `get_search_results`: the newest finished device search job
  (the existing `ScanJob` data, nothing new is scanned), with `in_config` = the
  device of the config with that address or MAC, so the model can suggest types
  and parents for the new ones.
- `get_config` now carries `state` and `issues` (codes with path and params); the
  system prompt tells the model to explain such codes in plain words, to call
  `propose_changes` for any requested change, to summarise briefly and never to
  claim a change is saved.

**Security reasoning.** No assistant code path writes `config.yaml` (tests hash
the whole `DATA_DIR` before and after proposing and discarding). A proposal is
inert until the human opens it, reviews the computed diff and presses the normal
Save, which goes through `PUT /api/admin/config`, the schema and the conflict
check. Operations only accept whitelisted topology fields, and ids must exist (or
be added by the same proposal). **Alerts, integrations, title, language and
refresh are out of scope on purpose**: alert settings point at channels whose
credentials live in `secrets.yaml`, integrations *are* credentials, and none of it
helps the topology requests this is for. Device names, SSDP data and host names
stay untrusted data; a name written like an instruction can at most end up in a
proposal the user sees and rejects. One thing worth knowing: an `http` check URL
is a topology field, so a proposal can set one; the human sees it in the diff.

**Frontend**
- `frontend/src/lib/proposals.js` (pure, `tests/proposals.test.js`): diff →
  lines ("+ přidat Label printer (192.168.1.55) pod Switch, port 6, Ping",
  "~ Study PC: Připojeno k: Router → Switch, Wi-Fi → kabel (RJ45), port 8",
  "− odebrat …"), changed devices, the locations to open, `draftFromProposal`,
  card state, the tab-local "saved here" marks.
- `ProposalCard.svelte` in the chat: the lines, warnings (the review's own
  texts), state badge, **Zahodit** and **Otevřít v Nastavení**. Its state is asked
  from the server whenever it is shown. In the server demo there is no Settings,
  so the card says the demo cannot save.
- "Otevřít v Nastavení" goes to `#/settings/proposal/<id>`: Settings fetches the
  proposal and the saved config; an open proposal becomes the draft as unsaved
  changes, with a box listing the changes, ✦ marks on changed devices, their
  location cards opened, and a Discard that reloads the saved config. The
  conflict base (`loadedJson`) is the saved config, so Save still warns when it
  was changed elsewhere. A proposal that is no longer open is not loaded; a note
  says why.
- **Merge vs. ask:** neither is needed. The Settings draft exists only while
  Settings is open, and the assistant panel lives on the map, so opening a
  proposal always starts from the saved config; there is never a second draft.
  Leaving Settings with unsaved changes already asks to discard them.
- Mobile: the panel is full screen; the button closes it and opens Settings.
- 12 locales: `proposal.*`, `issue.proposal_*`, two tool labels and the updated
  assistant description in Settings ("it can prepare a change, which you review
  and save in Settings: it never saves anything itself").

**Verified:** pytest 444 passed (new `tests/test_proposals.py`: every operation on
a fixture, codes for unknown id / socket out of range / taken / duplicate id /
parent cycle / disallowed fields, diff, warnings, TTL and conversation scoping,
`based_on`, DATA_DIR untouched, endpoints admin-only, fake Anthropic client only);
`npm test` 138, `npm run check:i18n`, `npm run build`. Browser check on a scratch
copy of `backend/demo/config.yaml` with a scripted fake client on a spare port:
the card appeared, "Otevřít v Nastavení" showed the unsaved changes, Save wrote
them to the scratch config (no conflict prompt) and the card turned "uloženo";
on a 375 px phone viewport a second proposal was discarded (config byte-identical)
and a third opened in Settings and was discarded there. The real Anthropic API was
not called, so how well a real model fills the operations is not verified yet.

**Limitations:** proposals are lost on restart (the card then says "vypršelo");
deleting a location, alerts and general settings cannot be proposed; a proposal
saved with further edits made in Settings shows "uloženo" only in the tab that
saved it (elsewhere it reads "zastaralé"); the device search the assistant sees is
the newest one since LuNetka started (jobs live in memory).

## 2026-12-19 13:22: `iw` in the Docker image (`d20f7a2`)

**What changed**
- The `Dockerfile` installs `iw` next to `iputils-ping`, `curl` and `iperf3`.

**Why**
- The user asked whether the image works with no programs outside Docker. A
  review of every external command the backend runs found one gap.
- On Linux, `linkspeed.host_link` reads the negotiated Wi-Fi rate with
  `iw dev <iface> link` when the machine running LuNetka is itself on Wi-Fi.
  `iw` was not in the image, so that case always ended as
  `host_link_unknown`.
- Everything else either ships in the image or is read straight from
  `/proc` and `/sys`: ARP, routes, NIC speed, ping, iperf3, and the
  UniFi/TP-Link/UPnP probes, which are pure Python.
- Tailscale is reached through the host's tailscaled socket, by design.

**Verified**
- `iw` is a Debian package in bookworm (5.19) and trixie (6.9), about 100 kB.
- The Docker daemon was not running on this Mac, so no local build. The CI
  image build on push is the check.

**Known limitations**
- Wired hosts, including the user's TrueNAS, are unaffected.
- Other limits of the image, as before:
  - LAN discovery, UPnP and NIC speed need `network_mode: host`;
  - ping needs `NET_RAW`, which Docker grants by default;
  - Docker Desktop on macOS and Windows cannot see the real LAN;
  - arm64 images are built but not yet tried on real arm64 hardware.

## 2026-12-19 13:16: Tidier repository: fewer loose files at the top level (`61b3aea`)

**What changed**
- `scripts/update_oui.py` → `backend/update_oui.py`, next to `oui.py` and the
  `oui.tsv.gz` it rebuilds (its output path and usage lines follow). The
  `scripts/` folder held only this file and is gone. `.dockerignore` keeps
  the script out of the image.
- `ROADMAP.md` → `docs/ROADMAP.md` (links in README, CLAUDE.md and the
  overview above updated).
- `config.example.yaml` deleted: it was byte-for-byte the same file as
  `backend/demo/config.yaml`, and `tests/test_demo.py` only kept the two
  equal. The README (quick start, Demo, Configuration), the
  `docker-compose.yml` comment, `backend/demo/*` comments and
  `tests/test_config.py` now point to `backend/demo/config.yaml`; the quick
  start downloads it with `curl` straight into `data/config.yaml`. The
  `Dockerfile` no longer copies it into `/app` (nothing there read it).
- `.env.example` deleted: its few lines (HA_URL/HA_TOKEN,
  TRUENAS_URL/TRUENAS_KEY, TAILSCALE_BIN) are now an example block in the
  README where `.env` is explained. `docker-compose.yml` still loads an
  optional `.env`.

**Why**
- The user found the repository cluttered on GitHub: many loose files at the
  top level and folders holding a single file. The top level now has only
  what GitHub, Docker and the Python tooling expect there.
- The user decided each step (AskUserQuestion): the OUI script next to its
  data rather than a new `tools/` or `dev/` folder (which would again hold one
  file); the duplicate example config deleted rather than kept for
  discoverability; `.env.example` merged into the README; ROADMAP into
  `docs/`.
- Kept on purpose: `docker-compose.yml` and `deploy/truenas-custom-app.yaml`
  (users fetch them from raw GitHub URLs, moving them would break
  instructions and bookmarks), `docs/brand/*.png` (not linked from anywhere,
  but uploaded by hand as the GitHub social preview and avatar; all already
  show "LuNetka"), every test fixture (each one is read by a test), the
  frontend layout (Vite/npm conventions), the workflows (unchanged).

**Verified**
- `pytest`, `npm test`, `npm run check:i18n`, `npm run build` pass.
- `git grep` finds the old paths only in older CHANGELOG entries, which stay
  as written.
- The Docker daemon was not running, so no local `docker build`; checked by
  reading: the `Dockerfile` copies only `frontend/`, `requirements.txt` and
  `backend`, none of which moved, and the workflows reference no moved path.

**Known limitations**
- An old bookmark of the raw `config.example.yaml` URL now gives 404 (the
  user accepted this).

## 2026-12-19 13:12: Version 0.9.6 (`9669c90`, tag `v0.9.6`)

**What changed**
- Version 0.9.6 in `frontend/package.json` and the lock. The examples in
  `docker-compose.yml`, `deploy/truenas-custom-app.yaml` and the README say
  `:0.9.6`.

**What 0.9.6 contains since 0.9.5**
- Map lines without a socket end on the facing card edge with a small ring,
  instead of running under the card; cards in a row keep their own height
  (`29fe7f2`).

**Why**
- The user asked to push and release the map fix. A patch bump, as for
  0.9.5; no config change.

**Verified**
- On the release tree: pytest 420 passed, `npm test` 130 passed,
  `check:i18n` (12 locales), build OK.

## 2026-12-19 13:10: Map lines end on the card edge; cards keep their own height (`29fe7f2`)

**What changed** (`TopologyMap.svelte`, `lib/flow.js edgeAnchors`)
- A line that does not end in a socket or antenna used to run to the middle
  of the card and hide under it, so it looked as if it went under the box and
  out the other side. It now ends in the middle of the card edge that faces
  the other end: bottom edge → top edge when one card is below the other,
  side to side when they sit next to each other (the arc lifts outer
  children beside their parent). Several lines leaving one card share that
  one point, like a hub.
- A small ring is drawn on the card border where lines meet it, in the
  line's colour; it dims and lights up with the hover path, like the line.
  It sits in its own SVG layer above the cards (`.anchors`, no pointer
  events).
- Devices with ports (sockets, WAN, antenna) are unchanged: a line that has
  a socket still ends in it.
- Cards in one row no longer stretch to the tallest one
  (`.level { align-items: flex-start }`), so a short card (Tapo, TV) has
  no empty space at the bottom.

**Why**
- The user found the lines under the boxes confusing and the stretched
  cards wasteful (screenshots of Home and Cottage). Ending at a fixed point
  on the edge was the user's own suggestion; choosing the facing edge keeps
  that for cards placed beside their parent too.

**Verified**
- `npm test` 130 passed (new `edgeAnchors` test), build OK.
- In the browser on the scratch copy and in the demo, desktop and 375 px:
  lines end on the edges with a ring, Tailscale lines leave a device's bottom
  edge and enter the Tailscale node's top edge, socket lines unchanged,
  cards only as tall as their content.

**Known limitations**
- A long line between trees (Tailscale) can still cross the cards of a
  lower row on its way; there is no routing around cards. Lines from a
  switch's sockets to its children can pass behind a lowered sibling card
  (the arc), as before.

## 2026-12-19 12:55: Version 0.9.5 (`b457da2`, tag `v0.9.5`)

**What changed**
- Version 0.9.5 in `frontend/package.json` and the lock. The examples in
  `docker-compose.yml`, `deploy/truenas-custom-app.yaml` and the README say
  `:0.9.5`.

**What 0.9.5 contains since 0.9.4**
- Demo mode: a fictional example network in the app ("Prohlédnout ukázku")
  and as `LUNETKA_DEMO=1`; the README screenshot comes from it (`82477c8`,
  `2fcd8be`, merged in `2db201a`; the missing demo file in `9a114d5`).
- Settings → Devices as location cards with summaries, "Find devices here"
  and search; the Locations tab moved into the cards. MAC address with the
  vendor in the device detail (new optional `mac` in the config). Rename a
  device right in the detail. The network review is a left side panel
  (`c51b49d`).

**Why**
- The user asked to push and release after the location cards were merged.
  A patch bump keeps the 0.9.x line, as for 0.9.3 and 0.9.4. The config only
  gained an optional field, so older configs load unchanged.

**Verified**
- On the release tree: pytest 420 passed, `npm test` 129 passed, `check:i18n`
  (12 locales), build OK.

## 2026-12-19 12:45: Location cards, MAC in the drawer, rename in place, review on the left (`c51b49d`)

Four UI changes the user asked for (in Czech) after looking at the flat
device list of a network with 3 locations and ~20 devices.

**a) The network review is a left side panel**
- "◎ Rozbor" used to open as a box laid over the top of the map. It is now
  the same side panel as the AI assistant, in the same place on the left,
  with the same slide-in, shadow and Escape rules (the drawer on the right
  closes first unless focus is in the panel). Desktop: it can be open next to
  the device drawer. Phone (≤ 760 px): full screen, one panel at a time;
  tapping a device in the review closes it and opens the drawer.
- **Decision: one left slot, two panels that replace each other**
  (`App.svelte`, `left = null | 'assistant' | 'review'`). Two stacked left
  panels would cover most of a laptop screen, and tabs inside one panel
  would mix a chat with a report. "Explain with AI" switches the slot to the
  assistant with the prepared prompt; the assistant then shows "← Rozbor
  sítě" (the existing `onback`, now with a `backLabel`), so the user gets
  back without reloading anything. The review reloads each time it opens.

**b) MAC address in the device detail**
- A row "MAC adresa" after the addresses: `AA:BB:CC:DD:EE:FF` and the vendor
  from the offline OUI table, or "random (private) address". No row when the
  MAC is unknown, which is normal for a device behind another router.
- **Sources, decided:**
  1. An optional `Node.mac` in the config (`schema.py`; any common spelling
     is accepted and stored as `aa:bb:cc:dd:ee:ff`). The device search fills
     it when it adds a device (`lanNodes`, `scanSiteNodes`): ARP, UniFi
     discovery or TP-Link discovery already return it. It is also a field in
     the device form. This is the only source that works for a remote site
     (the cottage behind NE200): its MACs never reach the server's ARP cache,
     but UniFi / TP-Link discovery over the subnet route does return them.
     A random (private) Wi-Fi MAC is **not** stored: it changes per network
     and over time.
  2. A runtime fallback: once per poll cycle, after the pings, the ARP cache
     is read (`backend/macs.py`, `MacCache`); a local device's MAC is kept in
     memory, so it stays known while the server is away from the site. A
     sighting is dropped when the device's address changes. Not written
     anywhere: like `links.json` it is runtime data, but unlike link speeds
     there is nothing worth keeping across a restart, because the next poll
     learns it again.
  - Rejected: a persisted `macs.json`. More state to explain and clean up for
    no gain; the config field already covers the case that needs memory.
- The backend attaches `status[id].mac = {mac, vendor, private, source}`; the
  vendor lookup stays on the server (the OUI table is there). `/api/status`
  and `/api/config` are public like the IP addresses already are; the MAC is
  no more sensitive than those.
- The demo network (`backend/demo/config.yaml` = `config.example.yaml`) has
  fictional MACs on the router, NAS and Home Assistant with real vendor
  prefixes, so the demo shows the row.

**c) Rename a device right in the drawer**
- For a logged-in admin the drawer title is a button: a quiet pencil appears
  on hover (always visible on touch, `@media (hover: none)`), a click turns
  it into a text field. Enter or leaving the field saves, Esc cancels,
  an empty name (or over 80 characters) is refused with a message, the
  same name saves nothing. "Ukládám… / ✓ Uloženo / error" sits next to the
  title. Labelled field, focus ring, screen-reader text for the pencil.
  Not logged in or in the demo: a plain title, nothing to click.
- Saved through the existing admin API: `GET /api/admin/config`, change the
  one name (`lib/rename.js renamed`), `PUT` the whole config with the CSRF
  header, then reload the map. No new endpoint.
- **Unsaved Settings drafts:** Settings is a separate screen, so in one tab
  there is never a draft open next to the drawer. Another tab can have one.
  Settings now remembers the config it loaded and, before saving, checks
  whether the saved config changed since; if it did, it asks before
  overwriting ("changed elsewhere, e.g. a rename on the map"). This also
  covers two Settings tabs. Still last-writer-wins after the confirmation.

**d) Settings → Devices built around locations**
- The tab opens with one **card per location** (`SiteCard.svelte`, numbers
  from `lib/sites.js siteSummary`): device count and online / down / unknown /
  not monitored; Internet (provider from the internet node's name and
  subtitle unless it is just "Internet", plus measured ↓/↑ or the link's
  capacity; not repeated when the provider line already says the plan);
  the /24 networks of its devices; how LuNetka reaches it ("je tady",
  "přes trasu (VPN / Tailscale)", "nevidí", "je teď mimo", Tailscale), from
  the existing `/api/admin/discover/reach` per subnet and the
  `away_from_site` status; ports used on its routers and switches; last check.
  Settings now reads `/api/status` (every 30 s) for these.
- Card actions: **Find devices here** opens the existing discovery inside the
  card, with the parent set to the location's router / switch (as before)
  and the location's subnet filled in (`LanScan` `prefer`: the parent's /24
  if it is the location's, else the location's first). Before, a location
  whose top device is not of type router (NE200) got the home subnet. The
  unreachable-subnet warning is unchanged. **Add device**, and **⚙** for the
  location settings.
- An opened card lists its devices as a tree (indent by depth, config order),
  with a status dot and the existing rows and device form (checks, port
  pins, the unsaved-changes draft and Save all unchanged).
- A **search field** above the cards filters by name, IP, Tailscale address,
  MAC or subtitle across all locations; matching cards open, the rest hide.
- The Tailscale group is its own card with a purple edge.
- **The Locations tab is gone**: name, map position and delete (with the
  typed confirmation) are in the card's ⚙ section; "+ Přidat lokalitu" is
  under the cards. A location is mostly its devices, and two tabs for one
  thing was the confusing part. The map's links (`#/settings/site/<id>`,
  `newsite`) open the card's settings instead.
- Mobile: actions wrap under the title, facts wrap, the tree indents less and
  hides the check tag.

**New codes / strings**: `drawer.mac*`, `settings.mac*`,
`settings.changed_elsewhere`, `rename.*`, `sites.*` in all 12 locales; the
brand stays "LuNetka".

**Verified**
- `pytest` 420 passed (new `tests/test_macs.py`: MAC normalisation, schema,
  ARP fallback and address change, a poll cycle with a fake ARP table, the
  demo); `npm test` 129 passed (new `mac`, `rename`, `sites` tests);
  `check:i18n` clean; `npm run build` with no new warnings.
- In the browser on a scratch copy of the user's config and history
  (`DATA_DIR` in the session scratchpad, port 8611, new admin password),
  desktop and 375 px: review on the left with the drawer open, review → device
  on a phone, rename (empty refused, saved, map and review updated), a MAC
  typed in the form shown with "TP-Link Technologies", the location cards,
  Find devices here for the cottage (192.168.50.0/24 filled in), search,
  location settings; the built-in demo shows the router's MAC with "Ubiquiti".
  Screenshots are in the session notes folder (`site-cards/`).

**Known limitations**
- On the development Mac, `arp -an` run from Python returns nothing (the
  same command in a shell lists 16 entries): most likely macOS "Local
  Network" privacy for the Python binary. Then the ARP fallback (and the
  device search's ARP step) finds no MACs; config MACs still show. In Docker
  on TrueNAS `/proc/net/arp` is read directly.
- "Explain with AI" switching to the assistant and back was not clicked
  through: the scratch copy has no API key and the demo has no assistant.
- No scan was actually run from the card (it would probe the user's real
  networks); adding found devices uses the unchanged `lanNodes` path.
- Devices added by the first-run wizard get no `mac` yet (roadmap).

## 2026-12-19 12:16: The demo network file was missing from git (`9a114d5`)

**What changed**
- `backend/demo/config.yaml` (the fictional demo network) is now committed.
  `.gitignore` ignores every `config.yaml` so a personal config is never
  committed, and that rule swallowed the demo file too.
  - The demo branch (`82477c8`, `2fcd8be`) passed its tests only because the
    file was present, untracked, in the session's worktree. Right after the
    merge, `pytest` in the main checkout failed with 14 errors
    (`FileNotFoundError`).
  - A release built from it would have had no demo.
- `.gitignore` gets a `!backend/demo/config.yaml` exception, on its own line;
  gitignore has no trailing comments.
- `.dockerignore` gets the same exception, explicitly. Its root `config.yaml`
  rule should not reach `backend/demo/`, but the line costs nothing.

**Verified**
- `git check-ignore` no longer matches the file.
- pytest went from 14 errors to 406 passed.
- The file contains none of the user's real names or addresses, checked by
  grep for the known names and the 192.168.0/254 and real Tailscale
  addresses.

## 2026-12-19 11:54: README screenshot from the demo network (`2fcd8be`)

**What changed**
- `docs/map-ports.webp` is now a screenshot of the demo network
  (`LUNETKA_DEMO=1`, English UI, 2000 × 1117 like the old one). It shows the
  home tree with link labels, router and switch ports, greyed-out devices
  that are switched off, the Tailscale group, and the garden camera's side
  panel with the ping estimate, availability and a 24 h history with short
  drops.
- The README alt text was updated to match.
- `ROADMAP.md`: the open Phase 9 item no longer lists the screenshot.

**Why**
- The old screenshot showed the author's real network: device and family
  names, and real Tailscale and LAN addresses. The user approved replacing
  it with the demo candidate.

**How**
- A scratch `DATA_DIR` was used, and it stayed empty.
- Headless Chrome was driven over the DevTools protocol (a throw-away script
  in the session's scratchpad, not in the repo): language set to English,
  the demo banner removed from the DOM for the picture, a click on "Garden
  camera", a PNG capture at device scale 1.
- The PNG was converted with `cwebp -q 82 -m 6` (72 KB, the old file was
  89 KB).
- The demo's clock is real time: it was Saturday late morning, so the office
  PC, gaming PC and TV show as off.
- The cabin site is cut off at the right edge behind the side panel, as the
  old screenshot cut off the cottage.

**Verified**
- pytest, `npm test`, `check:i18n` and the build, see the commit.
- The old file's personal data stays in git history (still open in Phase 9).

## 2026-12-19 11:05: Demo mode: a fictional example network, in the app and as `LUNETKA_DEMO=1` (`82477c8`)

**Why**
- There was no way to see LuNetka without setting it up, and
  `config.example.yaml` was the author's real network (personal names, real
  Tailscale IPs). The user asked for an in-app "show an example network"
  button. The same demo serves new users, a future public demo on
  lunetka.com, and the Phase 9 clean-up.

**What changed**
- `backend/demo/config.yaml`: a made-up network. Everything in it is invented.
  - Home: fiber → UniFi router (4 LAN + WAN), an 8-port SNMP switch with
    pinned sockets (printer, office PC, Home Assistant, gaming PC, TV), a NAS
    that "runs LuNetka", an AP with Wi-Fi laptop, phone and a garden camera,
    and a Wi-Fi desktop.
  - Cabin: LTE router, a Tailscale subnet router, an AP, a porch camera and a
    Home Assistant thermostat.
  - Tailscale group: travel laptop, phone, cloud VPS.
  - Addresses are RFC 1918 and 100.70.x (Tailscale range). Checks used: ping,
    http, tailscale, unifi, home_assistant. The garden camera is in
    `alerts.exclude`.
  - Names are plain English ("Router", "Cabin", "Phone (Alex)"); they are config
    data, so they stay as they are in every locale.
- `config.example.yaml` is now the same file, with its format comments
  updated (`ports`, `link.socket`, `alerts`). `tests/test_demo.py` keeps the two
  equal and checks that no real name or address comes back.
- `backend/demo/__init__.py`, `DemoRuntime`: the same read-only surface as
  `main.Runtime` (`loaded`, `status`, `last_poll`, `history`, `review()`,
  `tailscale`, `public_config()`), so the API, the review rules and the
  assistant tools run on it unchanged.
  - **No poll loop.** A device's state is a pure function of (device, time),
    made from a hash of (device, purpose, time slot) instead of `random`. It is
    computed on request and cached for one refresh interval. The result is
    deterministic, so tests pin the clock.
  - What it shows:
    - jittered latency, slower at the cabin;
    - desktops, TV and laptops on only at some hours (office PC on weekdays);
    - the garden camera dropping off Wi-Fi in short bursts, about 2 % of the
      time ("frequent outages" in the review);
    - the porch camera losing a minute about once a day ("flapping");
    - the thermostat "unknown" (`integration_not_configured`);
    - the AP rebooting every 6 days (`last_reboot` in the drawer; a `reboot`
      mark in the cycle it comes back);
    - UniFi model, firmware and uptime;
    - link values from SNMP, UPnP WAN, the host NIC, a browser test and ping
      estimates, with traffic that follows the time of day;
    - the TV's port at 100 Mbit under a "1 Gbit" label ("slow link").
  - **Tailscale:** `DemoTailscale` is a `TailscaleCache` loaded with a made-up
    `tailscale status --json` (NAS = self, one peer without `CurAddr` →
    relay "ams"). Its `refresh()` does nothing. The real `lookup` and
    `tailnet.overlay` code then decides direct, relay and offline.
  - **History:** `DemoHistory` samples the same function once a minute back in
    time. Whole hours are cached (lru), the running hour is computed up to
    now. It returns `History.query` / `History.summary` shapes, so sparklines,
    24 h / 7 d / 30 d availability and the review agree with the live map. No
    SQLite, no file.
- `backend/main.py`:
  - **In the app:** new public read-only endpoints
    `/api/demo/{config,status,history/{id},review}` over an always-present
    `DemoRuntime`. The demo review is public because the data is fictional.
  - **`LUNETKA_DEMO=1`** (`demo_env()`, or `create_app(demo_only=True)`):
    `runtime` *is* the demo, so every public path serves it.
    - `/api/auth` says `demo: true, logged_in: false`.
    - Every `/api/admin/*` route answers 403 `demo_read_only`, and so do setup,
      login and the speed test.
    - `/metrics` gives 404. `/api/healthz` is never stale (there is no loop to
      get stuck).
    - The lifespan loads, polls and closes nothing.
    - The AI assistant is built on the demo runtime with `ping=demo.ping` (the
      simulated state, no packet). Its key comes from `secrets.yaml` if
      enabled there, else from `LUNETKA_DEMO_AI_KEY`. The chat then needs only
      the CSRF header, no login.
  - `/api/config` carries `demo: bool`, `/api/auth` carries `demo: bool`.
  - `Runtime.public_config` moved to `layout.public_config`, shared by both
    runtimes.
- Frontend:
  - `lib/demo.js` (tested): `demoPath` maps `/api/config|status|history` and
    the review to `/api/demo/*`. `readDemo` / `writeDemo` keep the in-app
    demo and where it was opened (`wizard` | `settings`) in sessionStorage, so
    it is per tab and survives a reload. `leaveRoute` says where to go back.
    `demoFeatures` says what the map offers.
  - `api.js` has a `setDemo()` switch, so `NodeHistory` and `ReviewPanel` work
    unchanged.
  - `App.svelte`, in demo mode:
    - shows the map with an amber banner ("Leave demo" only for the in-app
      demo);
    - offers the review;
    - hides Settings / login, edit actions, port scans, iperf3, the speed
      test, the Tailscale hint and "Ask AI" (in the in-app demo the AI would
      run on the real server, so it stays off);
    - keeps the user's language (the demo config's `language: en` is ignored).
  - "View demo" was added on the wizard's welcome step and in Settings →
    General (with the unsaved-changes prompt).
  - 7 new `demo.*` strings in all 12 locales.
- README (Features, a "Demo" section), `docker-compose.yml` comments,
  ROADMAP Phase 9 item (added and ticked).
- Still open in Phase 9: personal data in git history, the README screenshot
  and two test fixtures. History was **not** rewritten.

**Decisions**
- **A separate in-memory runtime under `/api/demo/*`** instead of a request
  flag or swapping the server's runtime. The real runtime keeps polling,
  alerting and recording untouched while one browser tab looks at the demo.
  No code path of the demo holds a `Store`, `Alerts`, `LinkSpeed` or `History`
  (a test asserts this), so it cannot write to `data/`, send an alert or show
  up in `/metrics`.
- **Computed instead of simulated over time:** no background task, nothing
  to start or stop, the same answer for the same clock, and a 30-day history
  from the first request.
- **`LUNETKA_DEMO=1` turns admin login off** instead of offering read-only
  Settings. Settings can run checks, LAN scans, port scans, iperf3 and
  integration tests against arbitrary addresses. On a public server each of
  those would need its own guard, and one missed guard is an open scanner.
  One 403 on every admin route is easy to verify.
- The in-app demo is public on purpose (the wizard runs before any login).
  It reveals nothing about the real network.

**Verified**
- pytest 406 passed, including `tests/test_demo.py`:
  - the schema accepts the config, and the example equals it;
  - fictional-data checks;
  - poller states;
  - determinism;
  - history shapes and review findings;
  - assistant tools on demo data;
  - real network calls trapped and asserted unused (ping, TCP, UDP/UniFi,
    tailscaled, subprocess, `httpx.AsyncClient.send`, `socket.connect`,
    `LinkSpeed.refresh`);
  - an empty `DATA_DIR` stays empty;
  - an existing config + secrets stay byte- and mtime-identical while the demo
    is used, and `/metrics` has no demo device;
  - `LUNETKA_DEMO=1` rejects saving, login, setup, discovery, checks and the
    speed test, writes nothing, and turns the assistant on only with a key.
- `npm test` (111, incl. `tests/demo.test.js`), `check:i18n` (12 locales),
  build.
- Browser, scratch data dirs, ports 8571–8573, Czech UI:
  - (a) empty data dir → wizard → "Prohlédnout ukázku" → demo map, review,
    drawer with 24 h / 7 d / 30 d history, a reload stays in the demo,
    "Opustit ukázku" → wizard; the data dir was still empty;
  - (b) scratch config + admin → Settings → Obecné → demo → back to
    Settings; `config.yaml` was byte-identical (shasum);
  - (c) `LUNETKA_DEMO=1` → read-only banner, no Settings / login / speed
    test; `PUT /api/admin/config` 403, `/metrics` 404; the data dir stayed
    empty.
  - Desktop and mobile (375 px) widths. Servers stopped afterwards.

**Known limitations**
- The demo clock is real time, so what is down depends on the hour (at night
  the desktops and TV are off). "Local time" is a fixed UTC+1.
- The README screenshot (`docs/map-ports.webp`) still shows the real
  network. A candidate from the demo was made but not swapped in without the
  user's OK.
- On a `LUNETKA_DEMO` server with `LUNETKA_DEMO_AI_KEY`, every visitor
  spends the key (documented in the README).

## 2026-12-18 23:20: Roadmap phases marked done; housekeeping after 0.9.4 (`78191ca`)

**What changed** (`ROADMAP.md`)
- Phases 3, 4, 5, 8, 10, 11 and 12 get the ✅ in their heading. Every item
  in them is done. What is left in 4, 11 and 12 are "Později" (later) ideas,
  which do not keep a phase open: UniFi discovery v2 and the controller API,
  periodic port scans and UDP services, SNMP port occupancy and SFP/PoE.
- Still open: 6 (assistant proposing config changes, weekly summaries),
  7 (macOS app) and 9 (publishing).

**Housekeeping** (no file changes)
- Removed the merged side branches and their worktrees:
  - `claude/adoring-darwin-9208dd` (UniFi and Tapo discovery);
  - `claude/blissful-jennings-42ba49` (port pinning);
  - `claude/recursing-yalow-83548a` (network review);
  - `claude/friendly-fermat-7e7172` (UniFi check, 0.9.4).
- Each was checked to be an ancestor of `origin/main` with a clean worktree
  before removal.
- No `(this commit)` placeholders were left in older entries.

**Verified**
- pytest and the frontend checks, see the commit.
- The release build of `v0.9.4` was still running when this was written.

## 2026-12-18 23:17: Version 0.9.4 (`8769701`, tag `v0.9.4`)

**What changed**
- Version 0.9.4 in `frontend/package.json` and the lock. The examples in
  `docker-compose.yml`, `deploy/truenas-custom-app.yaml` and the README say
  `:0.9.4`.

**What 0.9.4 contains since 0.9.3**
- Network review on demand: rules find problems in the map and the history,
  and the AI explains them (`1013dc3`).
- The device search asks Ubiquiti gear who it is, over UniFi discovery on
  UDP 10001 (`5730417`, merged in `08b4e78`).
- The device search asks Tapo / Kasa devices who they are, over TP-Link
  discovery on UDP 20002 (`695d75b`, merged in `7be8880`).
- New check `unifi` that needs no password. It shows model, firmware, uptime
  and the last reboot, and sends a "restarted" alert that can be turned off
  (`7e85f7f`, merged in `bb52918`).

**Why**
- The user asked for a new release after the UniFi check was merged. A patch
  bump keeps the 0.9.x line, as for 0.9.3.

**Verified**
- On the release tree: pytest 393 passed, `npm test` 106 passed, `check:i18n`
  (12 locales), build OK.

## 2026-12-18 23:13: UniFi check without a password: firmware, uptime, reboots (`7e85f7f`, merged in `bb52918`)

**What changed**
- New check type `unifi` (`backend/schema.py` `UnifiMonitor`: optional `target`,
  default the node's address, `timeout` 2 s). `pollers.poll_unifi` sends the
  same discovery v1 request as the device search, through
  `discovery.unifi_request`. That builds on `udp_exchange`, which is the shared
  UDP send/resend of the UniFi and TP-Link probes (`udp_query`), extended to
  also return the round trip, timed from the send that was answered. A reply means online,
  with latency = round trip and reason `unifi_up`. The params hold model, short
  model, hostname, firmware and uptime (`discovery.unifi_summary`) as data. No
  reply, or a reply that does not parse, means down with `unifi_no_reply`. It
  needs a target or address (`monitor_needs_target`, now driven by
  `TARGET_MONITORS`).
- Reboot detection, `backend/reboots.py` `RebootWatch` (pure, like the alert
  Tracker), runs once per poll cycle in `Runtime.poll_once`. Per node it keeps
  the last uptime and the monotonic time of that reply.
  - It is a reboot when `uptime + 30 s + 1 % of the elapsed time < previous
    uptime + elapsed`. The watch then sets `status[id]["reboot"] = {at: boot
    time, previous_uptime}` for that cycle.
  - When the device had `alerts.failures` or more "down" results in a row
    before the low uptime, it is **not** a reboot. The Tracker already
    announced the outage and sends "back online", so reporting a reboot as
    well would report the same outage twice.
  - `unknown` results neither count nor reset. A changed monitor or address
    starts a new baseline.
- Alerts (`backend/alerts.py`):
  - New event kind `reboot`, switched by `alerts.reboot` (default on; a
    checkbox under "When to alert", `lib/alerts.js` keeps it in `cleanAlerts`).
  - Texts `reboot` / `reboot_many` / `was_up` in all 12 languages; the body
    says how long the device had been running.
  - ntfy gets the tag `arrows_counterclockwise` and priority 3. The webhook
    gets `event: "reboot"`, and each of its nodes carries `rebooted_at` and
    `previous_uptime_s`.
  - Reboots go out as their own message, so a cycle sends at most three
    messages per channel.
- History: a new `events` table `(node, ts, kind, value)`. A reboot is stored
  with ts = boot time and value = previous uptime, kept as long as the hourly
  rows (90 d). `/api/history/{id}` returns `last_reboot`. A file from an older
  version without the table answers `null` until the writer creates the table.
- UI:
  - The drawer has a new `UnifiInfo.svelte` that shows model (+ short model),
    firmware (the x.y.z out of the build string, the whole string on hover),
    "Running for" ("33 days", from Intl unit names) and "Last reboot" (the boot
    time from the uptime, plus "had been running for …" when the history
    recorded that boot).
  - The search results show firmware and uptime for devices that answered
    UniFi discovery (the scan result has a new `unifi` field).
  - `checkFor` proposes the `unifi` check for them in Settings, in the
    wizard's AP/switch slots and in its device rows.
  - The device form lists `unifi` with a short hint, a target and a timeout.
  - Helpers live in `lib/unifi.js`.
- README, `config.example.yaml`, ROADMAP (phase 4: item ticked; protocol v2
  and the UniFi controller API noted for later).

**Why**
- The cottage's UAP-nanoHD is reachable only over a Tailscale subnet router
  and offers only SSH. Ping says it is there. The discovery reply also says
  what it runs and since when, without a password or a controller, and the
  device search already speaks the protocol. Reusing `unifi_request` keeps
  one implementation for both.
- Reboots are found outside the poller because a poller is stateless by
  design. A separate pure watch keeps the state machine testable and lets the
  alerts and the history read one marker. The alternative was to fold it
  into the alert Tracker, but then the history would miss reboots of
  excluded devices or with alerts off.
- The "outage, not reboot" rule uses the same threshold as the Tracker
  (`alerts.failures`), so every outage is reported exactly once. A short gap
  is never announced as down, so it reports the reboot. A long gap reports
  down + back.
- A monotonic clock for the elapsed time means a wall-clock jump (NTP, DST)
  cannot fake a reboot. The slack covers replies that arrive up to the
  timeout late and a slow device clock.
- "Last reboot" in the drawer comes from the uptime itself. The boot time is
  always known, even for a reboot LuNetka did not see. The history adds the
  previous run length when it recorded that boot.

**Verified**
- pytest (new `tests/test_unifi.py`):
  - schema;
  - the poller against a local UDP responder that sends the real nanoHD
    reply (fixture), a silent one (two packets, then down) and garbage;
  - reboot detection: drop, no drop, baseline, clock jitter and the 1 %
    drift, a short gap (reboot), down for `failures` checks (recovery only,
    and a reboot again with `failures` = 5), unknowns, a wall-clock jump, a
    changed target, other monitors;
  - Tracker + watch together (reboot alert, switch off, outage = down + up
    only, excluded devices);
  - message texts (en, cs) and all four channel payloads;
  - `observe` sending `reboot` as its own message;
  - history `last_reboot`, its retention and an old file without the table.
- `npm test` (new `tests/unifi.test.js`: firmware version, human uptime,
  model text, last reboot, `checkFor`, the wizard, the device form),
  `npm run check:i18n`, `npm run build`.
- Real run: a LuNetka from this branch with a scratch `DATA_DIR` on port 8597.
  - "Cabin AP nanoHD" (`unifi` on 192.168.50.11, over Tailscale) showed
    online, about 58–235 ms, `UAP-nanoHD (U7NHD)`, firmware 6.7.57,
    "33 dnů", last reboot 15 Nov 2026 11:38. The device form's Test button
    gave "dostupné · UniFi".
  - The device search of 192.168.50.0/24 showed "firmware 6.7.57 · běží 33
    dnů".
  - A fake responder on 127.0.0.1:10001 that reset its uptime gave one
    webhook `reboot` ("Fake AP – restart · Doba běhu před restartem: 11 d
    23 h"), and the drawer showed "předtím běželo 11 dnů".
  - The real device was not rebooted.

**Limitations**
- The watch lives in memory. A reboot while LuNetka itself was down is not
  alerted (the drawer still shows the new boot time).
- Only discovery v1, unicast. v2 and the controller API are on the roadmap.
- The latency is the UDP round trip of the discovery reply. On a slow,
  Tailscale-routed link it reads higher than ping.

## 2026-12-18 23:09: Device search asks Tapo / Kasa devices who they are (UDP 20002) (`695d75b`, merged in `7be8880`)

**What changed**
- `backend/discovery.py`: a seventh source for the LAN scan, built like the
  UniFi probe (`5730417`). Every live host gets TP-Link's discovery query on
  UDP 20002, unicast: a bare 16-byte TDP header
  (`02 00 00 01 00 00 00 00 00 00 00 00 46 3c b5 d3`, the query python-kasa
  sent before it added an RSA key). The reply is a 16-byte header (version 2,
  body length at bytes 4–5) and JSON with `device_type` (`SMART.TAPOPLUG`),
  `device_model` (`P110(FR)`), `mac` (`78-8C-B5-…`) and `ip`.
- The UDP send / resend / wait part of `unifi_probe` became `udp_query`, used
  by both probes; `tplink_probe` + `parse_tplink_reply` are the TP-Link half.
  Same bounds: 1.2 s per host with one resend, 64 hosts at a time, in the
  details phase next to the port probe, nothing sent to hosts that did not
  answer. When tests swap out `details` and give no `tplink`, nothing is probed.
- In the scan result: name "Tapo P110 .4" (brand from the device type, model
  without its region, last octet, as a home often has several identical plugs;
  a UPnP friendlyName still wins), MAC, manufacturer "TP-Link", model
  `P110(FR)`, type `other`, or `hub` for a `…HUB` device type ("Hub chytré
  domácnosti"). Without this, the TP-Link MAC vendor would turn a plug into a
  router / AP. A UniFi reply wins if a host somehow answers both.
- No new codes or UI text (same result fields), so no locale changes.

**Why**
- On the cottage LAN (`192.168.50.0/24`, over a Tailscale subnet router) `.4`,
  `.7` and `.13` were bare IPs with port 80. The user suspected Tapo plugs; the
  probe confirmed three plugs: P110, P110M and P110 (all `SMART.TAPOPLUG`, `encrypt_type` TPAP).
  The legacy Kasa protocol (XOR JSON on UDP 9999) was tried too and refused
  by all three, so it is not implemented.
- The device's own name (its nickname in the Tapo app) needs a login (KLAP /
  TPAP), so the name is built from the model; the user renames on import.
- No new "smart plug" device type: that touches the schema, icons and 12
  locales, and is a separate decision.

**Verified**
- `tests/test_discovery.py`: the parser on a real 495-byte reply of the P110 at
  `.4` (`tests/fixtures/tapo_p110.hex`; `device_id` and `owner`, an account
  hash, zeroed with the same length so the header length stays right; the CRC
  is stale and not checked), garbage, echoed query, cut JSON, non-object JSON,
  `error_code` ≠ 0, wrong version, bad UTF-8, hub / Kasa / unknown brands, bad
  MAC and IP; `tplink_probe` against a local UDP responder; `run_lan_scan`
  filling in the identity, type `other`, asking only live hosts.
- Real run: a LuNetka from this branch, scratch `DATA_DIR`, port 8593, scan of
  `192.168.50.0/24` with gateway `.1`: done in 9.3 s; `.4` "Tapo P110 .4"
  `78:8c:b5:00:00:04`, `.7` "Tapo P110M .7" `ec:75:0c:00:00:06`, `.13` "Tapo
  P110 .13" `78:8c:b5:00:00:05`, all TP-Link, type `other`; the nanoHD at `.11`
  unchanged.
- pytest, `npm test`, `npm run check:i18n`, `npm run build`.

**Limitations**
- Older Kasa devices that answer only UDP 9999 are not asked (none on hand to
  verify). Firmware that ignores the bare query and wants python-kasa's newer
  RSA-key query would stay silent; these P110 / P110M answer the bare one.
- No nickname, firmware or power data: those need the device login.


## 2026-12-18 22:48: Device search asks Ubiquiti gear who it is (UDP 10001) (`5730417`)

**What changed**
- `backend/discovery.py`: a sixth source for the LAN scan. Every live host
  (answered ping, or is in the ARP cache / UPnP) gets the UniFi discovery v1
  request `01 00 00 00` on UDP 10001, **unicast**, in the details phase next to
  the port probe and reverse DNS. `unifi_probe` uses a connected datagram
  endpoint: 1.2 s in all, the packet resent once halfway (UDP loss), an ICMP
  "port unreachable" ends it at once, at most 64 hosts at a time.
- `parse_unifi_reply`: header (version 1, command 0, 2-byte length) and TLVs
  (1-byte type, 2-byte big-endian length, value): 0x01 hwaddr, 0x02 MAC+IP
  (repeated per interface), 0x03 firmware, 0x0a uptime (u32 seconds), 0x0b
  hostname, 0x0c short model (`U7NHD`), 0x14 / 0x15 model (`UAP-nanoHD`; first
  one wins), 0x16 version, 0x0d ESSID. Unknown types are skipped; a TLV that
  runs past the end stops the parse and keeps what was read; a header with
  nothing useful, another version or wrong-sized values give `None` / are
  ignored.
- In the scan result the reply fills in what ARP and UPnP did not give: name
  (the UniFi hostname, after a UPnP friendlyName), MAC (the one paired with the
  scanned IP, else hwaddr), vendor and manufacturer "Ubiquiti", model, and the
  type from the model prefix (`unifi_type`: UAP / U6 / U7 / UAL… → ap, USW /
  US-… → switch, UDM / UXG / USG / UDR / UCG… → router). The configured gateway
  still stays a router. Models without a known prefix (airMAX, e.g.
  NanoStation) keep the old guess (Ubiquiti vendor → ap).
- No new codes or UI text: the result has the same fields, the UI already shows
  name, manufacturer and model.

**Why**
- On the cottage LAN `192.168.50.0/24`, reached over a Tailscale subnet router
  (Home Assistant), ARP gives nothing and SSDP multicast does not cross the
  router, so the nanoHD at `.11` showed up as a bare IP with dropbear SSH
  (→ "server"). It does answer the UniFi discovery protocol with its full
  identity. Unicast to hosts already known alive costs one small packet each,
  needs no broadcast (which would not cross the router either) and sends
  nothing to addresses that did not answer.
- Run inside the details phase rather than as its own phase: no extra wait, and
  the probe is bounded by its own timeout like the port probe.
- When tests swap out `details` and give no `unifi`, nothing is probed, so the
  existing scan tests send no packets to made-up addresses.

**Verified**
- `tests/test_discovery.py`: the parser on a real 307-byte reply of the nanoHD
  captured from this Mac over Tailscale (`tests/fixtures/unifi_uap_nanohd.hex`:
  model, short model, hostname, MAC, IP, firmware, uptime), garbage / echoed
  request / other header, truncated TLVs, wrong-sized values, bad UTF-8,
  several interfaces; the type table; `unifi_probe` against a local UDP
  responder and a silent one (two packets, then gives up within the timeout);
  `run_lan_scan` filling in the identity and asking only live hosts.
- Real run: a LuNetka from this branch with a scratch `DATA_DIR` on port 8593,
  `POST /api/admin/discover/lan` for `192.168.50.0/24`: done in 9.3 s,
  `.11` → "Cabin AP nanoHD", `d0:21:f9:00:00:03`, Ubiquiti, `UAP-nanoHD`, type
  `ap`. The other six hosts were unchanged (they do not answer on 10001).
- pytest, `npm test`, `npm run check:i18n`, `npm run build`.

**Limitations**
- Only discovery v1. Devices that answer only v2 (`02 08 00 00`, some newer
  firmware) are not asked; the ones seen so far answer v1.
- The firmware and uptime are parsed but not shown or stored anywhere yet.
- A device that answers neither ping nor ARP / UPnP is never asked (by design).


## 2026-12-18 22:09: Network review on demand (`1013dc3`)

**What changed**
- `backend/review.py` (new): deterministic rules, each a pure function over the
  config, the last poll (`Runtime.status`, incl. the Tailscale layer and link
  speeds) and a history summary. Findings are
  `{code, severity: problem|warning|info, nodes: [ids], params}`: codes, ids
  and numbers only, never names or text. Rules and codes:
  - `single_point_of_failure` (info): a router / switch / AP / modem with 3+
    devices behind it and no extra cable / Wi-Fi link bypassing it. The site's
    gateway (the device right under the internet node) is skipped.
  - `wifi_stationary` (info; warning when devices hang behind it): NAS, server,
    desktop, TV, streamer or Pi on Wi-Fi.
  - `tailscale_relayed` (info): the device's own Tailscale check or its VPN
    layer says `tailscale_relay`.
  - `unmonitored` (info): one finding listing devices with no check (internet
    and Tailscale group nodes excluded).
  - `frequent_outages` (< 99 % warning, < 90 % problem) and `flapping` (≥ 6
    down episodes, availability fine) over 7 days, at least 60 samples, only for
    devices meant to be always on (not desktop, laptop, phone, TV, streamer).
  - `slow_link_label` (warning): a cable negotiated ≤ half of the speed in its
    label; `slow_link_parent` (warning): network gear without a label that
    negotiated ≤ half of its parent's uplink. Measured / estimated throughput
    is not used.
  - `port_overflow` (warning): more cable children than LAN ports (the "+N"),
    using `layout.assign_sockets`.
  - `site_away` (warning): devices that are `away_from_site`.
- `History.summary(days)`: online / down counts and down episodes per node from
  the raw samples (a `lag()` window; unknown samples skipped).
- `Runtime.review()` and the admin-only `GET /api/admin/review`
  (`{checked_at, days, findings}`).
- AI assistant: read-only tool `get_review`. It returns the findings plus
  `names` / `sites` maps as data; the tool description carries an English
  meaning of every code (model-facing, `review.CODE_MEANINGS`) and tells the
  model to explain only what the rules reported.
- UI: "◎ Review" header button for the logged-in admin opens a panel above the
  map: findings grouped by severity, translated, each with its devices as
  buttons that open the device drawer; refresh; a friendly "Nothing found"
  state. "Explain with AI" (only when the assistant is on) opens the assistant
  with a new chat and a prepared question in the UI language
  (`AssistantPanel` got a `prompt` prop). `frontend/src/lib/review.js` turns
  findings into keys and params (names by id, speeds, locale numbers).
- New strings in all 12 locales (`review.*`, `assistant.tool_get_review`).
- ROADMAP item ticked; README Features and Roadmap mention the review.

**Why / decisions**
- Rules find, AI explains (the roadmap's stance): the result is the same with
  or without a key, testable, and a device named like an instruction cannot
  add or hide a finding. Names stay out of params for the same reason.
- Conservative thresholds, since a review that flags every router or a desktop
  switched off at night gets ignored: the gateway is never a SPOF finding,
  user-powered device types never get outage findings.
- Slow links compare only the *negotiated* rate with the label the user typed
  (the label wins, as on the map); a measured throughput is a path bottleneck
  and would give false alarms. Without a label only network gear is compared
  with its parent, because a 100 Mbit TV under a gigabit router is normal.
- A header button instead of a Settings section: the findings link to devices
  on the map, and the drawer is the map's.
- `frequent_outages` text leaves out the episode count ("0 outages" read oddly
  for a device that was down the whole time); it stays in params for the AI.

**Verified**
- `.venv/bin/pytest` 345 passed (15 new in `tests/test_review.py`: each rule
  on a small fixture, `History.summary`, the endpoint's admin check, the AI
  tool and the translations); `npm test` 99 passed (4 new);
  `npm run check:i18n`; `npm run build`.
- Browser check on a scratch copy of the user's config, history and
  links.json (spare port 8611, no secrets read, a fake Anthropic client): 11
  findings (2 problems, 2 warnings, 7 tips), device buttons open the drawer,
  "Explain with AI" sends the Czech prompt, the fake model calls `get_review`
  and gets all 11 findings. Desktop 1280 px and mobile 375 px (no horizontal
  overflow); empty state on a second scratch config.

**Limitations**
- No redundancy beyond `links` is known (no STP / mesh), so a SPOF is judged
  only on the config.
- Outages use 7 days of raw history: a device fixed today (e.g. after adding a
  subnet router) keeps its finding until the bad days age out.
- The review is computed on request, not stored or alerted on; a weekly
  summary is the later "Sledování v čase" item.

## 2026-12-18 21:54: Version 0.9.3 (`a9ac5d4`, tag `v0.9.3`)

**What changed**
- Version 0.9.3 in `frontend/package.json` and the lock. The examples in
  `docker-compose.yml`, `deploy/truenas-custom-app.yaml` and the README say
  `:0.9.3`.

**What 0.9.3 contains since 0.9.2**
- A cable device can be pinned to a port number on its router, switch or AP
  (`link.socket`, "Port on …" in Settings, port shown in the drawer)
  (`3b07eed`, merged in `29bdf55`).
- README: Updating section and remote sites over a Tailscale subnet router
  (`32fa980`).
- Example config: Tapo H200 link is 100 Mbit (`56d8c04`); README screenshot
  with port sockets (`eb79530`).

**Why**
- The user asked for a version bump together with merging the port pinning.
  A patch bump keeps the 0.9.x line the user has used so far for features.

**Verified**
- On the merged tree: pytest 330 passed, `npm test` 95 passed, `check:i18n`
  (12 locales), build OK.

## 2026-12-18 21:48: Pin a cable device to a port number (d9998ce)

**What changed**
- Config: `link.socket` (int, 1..52), the LAN port of the parent this cable is
  plugged into, e.g. `link: {kind: cable, label: 1 Gbit, socket: 5}`.
  Omitted = automatic, as before.
- `backend/schema.py`: new `Issue` codes `socket_not_cable`,
  `socket_without_ports` (parent has no port count or is not a router / switch
  / AP), `socket_out_of_range` (beyond `parent.ports.lan`) and `socket_taken`
  (two children pinned to the same port; the later one in config order is
  reported). Their params carry device **names**, not ids, since the message is
  read next to the device form.
- `backend/layout.py`: `assign_sockets(cfg)` computes every cable child's
  socket with the same rules as the frontend; the children of a device are now
  drawn in socket order (then overflow, then Wi-Fi), so lines into the sockets
  do not cross.
- `frontend/src/lib/sockets.js`: `portPlan` takes pins first (`lan[].pinned`),
  then the uplink, then fills the rest in config order; overflow ("+N") is
  unchanged. New `pinOf`, `socketOf`, `socketChoices` (form select) and
  `cleanSocket` (form → config).
- Settings device form: "Port on <parent>" select (cable link into a parent with
  a port count only). Lists "Automatic", every port not pinned by another
  device, and who sits in a port now ("Port 1 (now NE200)"). A pin that no longer
  fits (other parent, Wi-Fi, port taken) resets to automatic.
- Drawer: a device shows "port N on <parent>"; a device with a port count lists
  which device is in which LAN port (uplink marked).
- The `settings.ports_hint` text now mentions picking a port. All new strings in
  all 12 locales.

**Why / decisions**
- `link.port` already exists: the SNMP interface name (`Gi1/0/5`, ifDescr or
  ifIndex) used to read speed and traffic. Reusing it for a socket number would
  mix two meanings (an ifIndex is often not the front-panel number), so the new
  field is `socket`, the word the card code already uses (`data-sock`,
  `sockets.js`). It sits on the child's link, next to `kind` and `label`,
  because the cable is the child's; the parent keeps only its count
  (`ports: {lan, wan}`).
- Port 1 on a switch / AP: a child **may** pin it. The uplink then takes the
  lowest port left after all pins (port 1 when nobody pinned it, so existing
  maps look the same). Alternatives were forbidding port 1 (wrong for real
  switches, whose uplink is often the last port) or a separate `uplink_socket`
  setting on the switch (more config for a rare case). A router's uplink stays
  in the WAN socket, so all its LAN ports are free for pins; a router without a
  WAN port behaves like a switch.
- The frontend treats an invalid pin as no pin instead of failing, so a map
  never breaks on a half-edited config; the backend refuses to save it.

**Verified**
- `.venv/bin/pytest` (330 passed; 10 new tests for the schema codes,
  `assign_sockets` and the draw order); `npm test` (95 passed, new tests for
  pins, port 1 + uplink move, invalid pins, overflow, `socketChoices`,
  `cleanSocket`, `cleanNode`); `npm run check:i18n`; `npm run build`.
- Browser check on a scratch copy of the user's config (spare port, scratch
  `DATA_DIR`) with port counts added (Archer AX10 4 + WAN, HP 1410 16G 16):
  Home Assistant pinned to 5 and Tapo H200 to 12 in YAML, Apple TV to LAN 4
  through the new Settings select (saved as `socket: 4`). At 1200 px and at
  375 px (mobile) the line ends measured 0 px from the centres of Archer LAN 4,
  HP 5, HP 12 and HP 1 (uplink); free sockets carry no line. Hover titles read
  "Port 12: Tapo H200", "Port 7: volný". The drawer shows "port 12 na HP 1410
  16G" and the HP's list (1 NE200 · uplink, 5, 12).

**Limitations**
- Lowering a parent's port count below a pinned port is refused on save
  (`socket_out_of_range`); the form does not clear the pin for you.
- No SNMP: the pins are what the user says, not read from the switch (still a
  later Phase 12 item). `link.port` (SNMP) and `link.socket` are independent;
  setting one does not fill the other.
- The HP 1410 card still draws ports 1-8 in the bottom row and 9-16 on top, not
  the odd / even layout of the real front panel.

---

## 2026-12-18 21:43: README: Updating, and remote sites over a Tailscale subnet router (999d453)

**What changed** (`README.md`, `ROADMAP.md`)
- New **Updating** section. It covers:
  - data and config migration are safe, plus a backup hint;
  - a table of image tags (`latest`, `X.Y.Z`, `edge`);
  - Docker Compose;
  - TrueNAS: restart with `pull_policy: always`, and what to do on an install
    without it;
  - reading the running version from `/api/healthz` (`edge`, `dev`).
- The Quick start and TrueNAS install sections now point to it instead of
  each having its own update paragraph.
- New **Remote sites over Tailscale (subnet router)** section, with the
  user's real setup as the example:
  - Home Assistant at the cottage runs the Tailscale add-on and advertises
    `192.168.50.0/24`;
  - the route is approved in the admin console;
  - TrueNAS Tailscale app → *Accept Routes*, with *Userspace* off;
  - how to check it.
  - **Good to know:** the LANs must not overlap; ping, HTTP and TCP checks,
    the device search and the port scan work across the route, MAC and vendor
    do not; the site goes back to "unknown" when the router is off; and SNAT.
- ROADMAP Phase 3: both README items ticked.

**Why**
- Two open Phase 3 items.
- Updating a Custom App on TrueNAS was the most frequent question ("does
  restart update it?", "which version runs?").
- The cottage devices show "unknown" or come through HA entities only. A
  subnet router is the way to monitor them directly.

**Verified against the code and the live setup**
- `/api/healthz` returns `LUNETKA_VERSION`, default `dev`.
- The search does reverse DNS (`discovery.reverse_dns`) and warns about an
  unreachable subnet (`subnet_reach`, which also counts Tailscale's
  policy-routing table as routed).
- `presence` marks a site "away" only when no device there answers, so routed
  devices count as present.
- The backup button is *Settings → General → Download configuration*.
- The TrueNAS Tailscale app config, read only, has `accept_routes` and
  `userspace` options; `accept_routes` is false now.
- The HA Tailscale add-on is installed and running.
- Nothing was changed on the NAS or in HA.
- Docs only, so no test run beyond pytest.

**Known limitations**
- The HA add-on option names (`advertise_routes`, default `local_subnets`) and
  the admin-console menu path are written from the add-on's and Tailscale's
  documentation as of now. The user has not yet done the steps, so the guide
  is not proven end to end on this network.

## 2026-12-17 11:15: Tapo H200 link speed is 100 Mbit, not 1 Gbit (3305634)

**What changed**
- `config.example.yaml`: the `tapo-h200` node's `link` label changed from
  `1 Gbit` to `100 Mbit`.

**Why**
- The Tapo H200 smart hub has a 10/100 Fast Ethernet port, not gigabit,
  confirmed by TP-Link (community forum: "Tapo H200 has a 100M ethernet port").
  The example map claimed 1 Gbit on the switch -> H200 link. Harmless in
  practice (the hub carries only sensor state, a few kB/s), but the map should
  state the real link speed.

**Verified**
- `config.example.yaml` still parses as YAML.
- Example-config label only; no backend code, translations or frontend build
  touched, so the full test suite was not run.

**Limitations**
- Only the shipped example; a user's own `config.yaml` or a scanned map is
  unaffected.
---

## 2026-12-16 23:35: README screenshot with port sockets (8e4543c)

**What changed**
- `docs/screenshot-map.webp` replaced by `docs/map-ports.webp`, the user's
  new screenshot (2000×1117). Archer AX10 shows its 4 LAN jacks, WAN socket
  and Wi-Fi antenna ("3/4 ports"), and the TrueNAS device is open in the
  side panel. The alt text and the paragraph below now describe the sockets,
  and the quoted speeds match the picture ("≈ 133 Mbit",
  "5 GHz · ≈ 46.1 Mbit").

**Why**
- The user finds it more representative now that port sockets exist (0.9.2).
- A new file name, because GitHub and browsers cache images by URL.

## 2026-12-16 23:21: Version 0.9.2 (eab826e, tag `v0.9.2`)

**What changed**
- Version 0.9.2 in `frontend/package.json` and the lock. The examples in
  `docker-compose.yml`, `deploy/truenas-custom-app.yaml` and the README say
  `:0.9.2`.

**What 0.9.2 contains since 0.9.1**
- Port counts on routers, switches and APs (`ports: {lan, wan}`). They are
  drawn as sockets on the card, and lines end in their socket or at the
  Wi-Fi antenna (`bb3bd9a`).
- Sockets drawn as RJ45 jacks, one size on every device, 8 per row (`87145c5`).
- Children grouped by link kind (cable, then Wi-Fi). On a switch or AP the
  uplink is LAN port 1 in the bottom row (`5d2bd7e`).

**Why**
- The user asked for 0.9.2 so that the NAS can move back from `:edge` to
  `:latest` with these changes. A minor bump (0.10.0) would also fit a new
  feature; 0.9.2 is the user's choice.

**Verified**
- pytest 320, `npm test` 89, `check:i18n` (12 locales), build OK.

## 2026-12-16 23:13: Children grouped by link (cable, then Wi-Fi); switch uplink in the bottom row (879232d)

**What changed**
- `backend/layout.py`: the children of one device are ordered by link kind in
  the tree rows. Cable (and internet) children come first, then Wi-Fi, then the
  rest (Tailscale). Within each group the config order stays. This applies to
  every device, with or without a port count.
- `TopologyMap.svelte`: on a switch or AP, the uplink is now LAN port 1 in the
  bottom row, drawn in the accent colour, and no longer a separate socket on
  the top edge. Only a router's WAN port stays on the top edge. The parent's
  line aims at port 1; it runs behind the card and visibly ends at the card's
  top edge.

**Why**
- The user saw a tangle of lines under the Archer AX10. The children were drawn
  in config order: TV, NAS, STUDY-PC (Wi-Fi), GAMING-PC (Wi-Fi), Apple TV (cable).
  So the Apple TV cable line crossed both Wi-Fi lines on its way from socket 3.
  Grouped, the cable children sit under the sockets on the left and the Wi-Fi
  children sit towards the antenna on the right. The sockets fill in config
  order among cable children, the same order the row now shows, so cable lines
  do not cross each other either.
  - Applied to all devices rather than only those with ports: the same tangle
    happens below any router with mixed children. It does change the order of
    some existing rows.
- The HP 1410 16G has no separate uplink port. The uplink uses one of its 16
  ports. Drawing it apart on top left an odd 15 below (8 + 7). Now the switch
  shows 16 sockets in two rows of 8. A router's WAN is a real separate port,
  so it stays on top.

**Verified**
- pytest 320, including a new test for the cable → Wi-Fi → Tailscale order in
  a row. `npm test` 89 and the build pass.
- Browser, on the scratch copy (port 8611, stopped afterwards):
  - The Doma row is now TV, True NAS, Apple TV, STUDY-PC, GAMING-PC. The Wi-Fi
    devices Vacuum and MacBook wrap to the next row.
  - The Archer's cable lines run straight down-left and the Wi-Fi lines go
    right from the antenna.
  - The HP shows 8 + 8 with port 1 (NE200 uplink, accent) and ports 2–3 (Home
    Assistant, Tapo H200) on the bottom edge.

**Known limitations**
- In a location with a fixed width, Wi-Fi children that wrap to a second row
  still have lines running between the cards of the first row.

## 2026-12-16 23:01: Port sockets drawn as RJ45 jacks, one size on every device (fe29773)

**What changed** (`TopologyMap.svelte`, `lib/sockets.js`)
- Each socket is a small RJ45 jack drawn as an inline SVG: the body, the
  opening with the latch notch and the contacts. A used port shows a "plug"
  (the opening is filled in the link colour). A port whose device is down is
  dimmed. A free port is an empty dark opening. The uplink (accent) and WAN
  (orange) use the same shape.
- **One size everywhere:** 13 × 11 px. Before, the width depended on the
  count (12 px up to 8 ports, 8 px above), so a switch had smaller sockets
  than a router.
- To fit a fixed size, `socketRows` now wraps after 8 sockets (it was 16), so
  the 16-port switch has two rows. The rows are reversed: the first row, with
  the lowest port numbers, sits on the bottom edge. Those ports fill first and
  are where the lines come in, so no line has to run behind a second row.

**Why**
- The user asked for sockets shaped like RJ45 jacks (from a reference
  picture). They also asked that a socket be the same size on every device:
  a switch's sockets may not be smaller than the AX10's.
- 8 per row is the most that fits the narrowest card (mobile, about 160 px)
  next to the antenna and a "+N" badge.

**Verified**
- `npm test` passes, with `socketRows` cases updated for 8 per row.
- Build passes. pytest and `check:i18n` are unaffected (no new strings).
- Browser, on the scratch copy (port 8611, stopped afterwards):
  - Every socket on the map measures 13 × 11 px.
  - Archer AX10 shows 3 of 4 used plus the orange WAN.
  - HP 1410 16G shows two rows (2–9 on the edge, 10–16 above), with Home
    Assistant and Tapo H200 in 2 and 3.
  - At 375 px both socket rows fit inside the card.

**Known limitations**
- The jack faces the same way on the top (uplink) edge as on the bottom; it
  is not mirrored.

## 2026-12-16 22:53: Port counts on routers and switches, drawn as sockets on the card (9d251fb)

**What changed**
- **Config** (`backend/schema.py`): `Node.ports: {lan, wan}` (`Ports` model).
  `lan` is 1–52 and required once `ports` is given. `wan` is 0–2, default 0.
  Two new issue codes, translated in all 12 locales:
  - `ports_wrong_type`: ports on a type other than router, switch or ap.
  - `ports_wan_router_only`: a WAN count on a non-router.
  Without `ports` nothing changes, and the public config passes `ports` through.
- **Counting** (`frontend/src/lib/sockets.js`, new; `ports.js` is the open-port
  scan, hence the name). `portPlan(node, nodes)` returns the LAN and WAN
  sockets with their occupant, plus used, free, overflow and the Wi-Fi
  children. `socketEnds()` says which socket a tree line ends in.
  `cleanPorts()` turns form values into the config value. `cleanNode` uses it
  and drops `ports` when the type changes away from router, switch or ap.
- **Map card** (`TopologyMap.svelte`):
  - The LAN sockets form a row straddling the bottom border, with used and
    free sockets drawn differently. A used socket whose device is down is
    dimmed.
  - The uplink sits on the top edge, towards the parent: the WAN socket
    (orange, wider) on a router, port 1 (accent) on a switch or AP.
  - A round antenna at the end of the row takes the Wi-Fi lines, and a red
    "+N" badge takes the cable children that do not fit.
  - A small "3/16 ports" line appears under the status, red with
    "+N without a port" on overflow.
  - Rows of more than 16 sockets split evenly (`socketRows`). Sockets are
    wider when there are 8 or fewer.
  - Each socket has a tooltip (port n: device / free), and the sockets of the
    hovered path light up.
- **Lines** end in their socket. `measure()` looks up `[data-sock]` inside the
  card and uses its centre instead of the card's centre, for tree links only
  (`nodes[b].parent === a`). Tailscale overlay lines and extra links still
  run centre to centre. The label keeps its height and moves sideways onto
  the line as drawn.
- **Settings** (`DeviceForm.svelte`): "LAN ports" for a router, switch or AP,
  plus "WAN ports" for a router, with a hint.
- **Drawer**: rows for LAN (used, free, total), each WAN port (the device in
  it or "free"), and in red the devices without a port.
- `config.example.yaml`: the Archer has `ports: {lan: 4, wan: 1}`.
  `ROADMAP.md`: new phase 12, ticked, with the follow-ups.

**Why, and the decisions**
- **Shape:** `ports: {lan, wan}` on the node, not a flat `ports: 4`. That
  leaves room for later kinds (SFP, PoE) without a migration. `lan` counts
  every LAN port on the box, as printed on it, so a 16-port switch is
  `lan: 16`.
- **Uplink:** a cable or internet link to the parent always takes a port.
  - On a router with `wan` it is WAN 1.
  - On a switch or AP, or a router without WAN, it is LAN port 1. So the
    HP 1410 16G is 3/16: the NE200 uplink, Home Assistant and Tapo H200.
  - A Wi-Fi uplink (mesh AP) takes no port, and Tailscale children take none.
- **Where the sockets are:** the uplink socket is on the top edge, even on a
  switch where it is "port 1". Every line then ends at the edge facing it.
  Putting it into the bottom row would make the parent's line cross the card.
- **Socket assignment:** in config order, which is also the order in which
  the children are drawn, so lines mostly do not cross. Pinning a child to a
  port number is a later roadmap item.
- **Access points** also get ports. Many have 1–4 LAN ports, and the
  uplink-on-port-1 rule fits them. WAN stays router-only.
- **Antenna:** only on cards with a port count. Cards without `ports` look and
  behave exactly as before, as asked.
- **Counting in the frontend:** the map and drawer need the plan and the
  backend has no use for it yet. The backend validates the shape only. If the
  assistant or alerts ever need it, it is a small port of `portPlan`.

**Verified**
- pytest 319, including 12 new schema tests (shape, defaults, type and WAN
  rules, pass-through). `npm test` 89, including the new `sockets.test.js`
  built on the user's network and a `cleanNode` test. `check:i18n` is clean
  for all 12 locales, and the build passes.
- Browser, on a scratch copy of `data/config.yaml` with LuNetka on port 8611
  (the user's `data/` was untouched and `secrets.yaml` was not read):
  - Archer AX10 (4 + WAN) shows 3/4: TV, True NAS and Apple TV in LAN 1–3,
    LAN 4 free, Internet in WAN. STUDY-PC, GAMING-PC, Vacuum and MacBook end at
    the antenna.
  - HP 1410 16G shows 3/16: NE200 on the top socket, Home Assistant and Tapo
    H200 in sockets 2–3.
  - Line endpoints were checked against the socket coordinates in the DOM.
  - Hovering Apple TV lights its socket and the WAN path.
  - With the Archer at `lan: 2`, the card shows "2/2 ports · +1 without a port"
    and the Apple TV line ends at the red "+1". The drawer lists Apple TV
    under "No free port".
  - At mobile width (375 px), the 16-socket row fits the two-column card.
  - The Settings field saved `ports: {lan: 4, wan: 1}` back to the scratch
    config.

**Known limitations**
- Sockets fill in order; a child cannot be pinned to a port number yet.
- Extra links (`links:`) of kind cable do not take a port. They are usually
  Tailscale, and it is unclear which end would own the port.
- A child drawn above its parent (cross-site) still uses the bottom socket.
  The line then runs behind the card.
- The count is not read over SNMP, even for a managed switch.

## 2026-12-16 22:37: README checked against the code and brought up to date (3f1999d)

**What changed** (`README.md`, plus one comment in `config.example.yaml`)
- **Tagline:** setup happens in the browser and is stored as one YAML file,
  instead of "describe your network in one YAML file".
- **Features:**
  - the wizard as it is now: language and name → password → three ways in
    (find devices / backup / by hand) → Tailscale pairing → integrations;
  - the offline MAC vendor table;
  - the warning before scanning a network LuNetka cannot reach;
  - a new **Alerts** bullet (N failed checks, recovery, ntfy / Telegram /
    Home Assistant / webhook, *Settings → Alerts*). Alerts were missing from
    the README entirely.
- **Quick start:**
  - how to update with Docker (`docker compose pull && docker compose up -d`);
  - the example-config step says to download `config.example.yaml` first. The
    compose-only install has no copy of it.
- **TrueNAS step 4:** the wizard order is now right (language and name, then
  password).
- **Configuration:**
  - `language` lists all 12 codes, not just `en | cs`. The same fix is in
    `config.example.yaml`.
  - The checks table gives the default `down_states`.
- **Architecture:** adds `/metrics`, the AI assistant and the alerts path.
- **Roadmap section:** it still said "next up: setup UI, then TrueNAS app,
  alerting and history", all of which are done. It now says what is done and
  what is next (assistant proposals and network review, macOS app,
  publishing).

**Checked and correct as it was**
- Environment variables `LUNETKA_PORT`, `LUNETKA_HOST`, `LUNETKA_API`,
  `FORWARDED_ALLOW_IPS`, `TAILSCALE_SOCKET` and `TAILSCALE_BIN`.
- Default port 8467, and the `docker-compose.yml` and
  `deploy/truenas-custom-app.yaml` contents and paths.
- The files the README refers to exist: `.env.example`,
  `requirements-dev.txt`, `LICENSE` and `config.example.yaml`.
- History retention (7 days raw, 90 days hourly).
- Monitor fields against `schema.py`.
- The assistant's default model, Haiku 5.5.
- The metric names in the Prometheus table.
- The proxy snippets.
- Compose with both `image:` and `build:` pulls the image first, so the
  download-only quick start works.

**Verified**
- pytest 307. Docs only otherwise.

## 2026-12-16 22:34: README screenshot: the user's own, under a new file name (`2831b67`)

**What changed**
- `docs/map-preview.webp` deleted. The README now shows
  `docs/screenshot-map.webp`, the user's own screenshot (2000×1116). It shows
  the LuNetka map with the TrueNAS device open in the side panel: status,
  link rate, history and open ports. The image's alt text describes it.

**Why**
- The user still saw the old picture after `c0e2b74` replaced the file under
  the same name. GitHub and browsers cache images by URL, so a new file name
  shows the new image at once.
- The user prefers their own screenshot to the one I took headless.

## 2026-12-16 22:31: README screenshot shows LuNetka; GitHub avatar PNG (`c0e2b74`)

**What changed**
- `docs/map-preview.webp` re-taken from the live map on the user's TrueNAS
  (0.9.1, read-only view, English). The header now says "LuNetka" instead of
  the old name. 2000×1040, the whole map with the Doma, Chalupa and Tailscale
  groups.
- README text under it quotes the speeds that are in the new picture
  ("≈ 150 Mbit", "5 GHz · ≈ 59.1 Mbit").
- `docs/brand/avatar-512.png`: the logo on the app's dark background with a
  margin, for a GitHub profile or organisation picture. GitHub crops these
  to a circle, and the transparent `logo-512.png` loses its light nodes on
  white.

**How the screenshot was taken**
- Headless Chrome driven over the DevTools protocol with a throwaway
  profile in the scratchpad:
  - viewport 1920×1080 at device scale 1.0417, which gives 2000 px wide;
  - `lunetka.lang` set to `en` in that profile's localStorage;
  - wait 9 s for a status refresh, then crop the empty bottom.
- The map is the public read-only view, so no login was involved.

**Why**
- The user noticed the README picture still showed the old name.

## 2026-12-16 22:00: Version 0.9.1 (`45ab104`, tag `v0.9.1`)

**What changed**
- Version 0.9.1 in `frontend/package.json` and the lock. The examples in
  `docker-compose.yml`, `deploy/truenas-custom-app.yaml` and the README say
  `:0.9.1`.

**What 0.9.1 contains since 0.9.0**
- The name LuNetka is never declined in any language, and a test keeps it
  so (`88cddb9`).

**Why**
- The NAS is being moved to the renamed app and runs `:latest`, which only
  moves with a version tag. Patch version: text changes only.

**Verified**
- pytest 307, npm test 81, check:i18n (12 locales), build OK.

## 2026-12-16 21:46: The name LuNetka is never declined (`88cddb9`)

**What changed**
- Every UI text, alert text and ROADMAP line that declined the name now
  keeps it as "LuNetka". The sentences are rephrased around it:
  - cs: *„Vítejte v aplikaci LuNetka"*, *„server LuNetka"*, *„aplikaci
    LuNetka restartujte"*;
  - pl: *„serwer LuNetka"*;
  - fi: hyphen compounds that keep the name whole, *„LuNetka-palvelin"*,
    *„LuNetka-sovellus"*;
  - hu: *„a LuNetka szerver"*, *„a LuNetka alkalmazás"*.
- The alert test titles are now "LuNetka – test" (cs, pl) and
  "LuNetka-testi" (fi).
- New test `test_brand_name_is_never_declined` (`tests/test_i18n.py`). It
  fails on "LuNetk" followed by anything other than "a" plus a non-letter,
  in all locales and in `backend/alerts.py`. Compounds like
  "LuNetka-Server" and Japanese or Chinese particles right after the name
  ("LuNetkaが") are allowed.

**Why**
- The user: a brand name is not translated or declined, it is always just
  "LuNetka". The 0.9.0 rename had carried over the declined forms of the
  previous names.

**Verified**
- pytest 307 (1 new), npm test 81, check:i18n (12 locales), build OK.
- The new test's pattern matched LuNetky, LuNetkou, LuNetkan, LuNetkát,
  LuNetce and LuNetką, and did not match LuNetka, LuNetka-Server,
  "LuNetka." or "LuNetka テスト".

## 2026-12-16 21:41: Renamed to LuNetka, original logo back, version 0.9.0 (`483596b`, tag `v0.9.0`)

**What changed**
- The name is now **LuNetka** everywhere the previous step said "Hlaska":
  - UI texts in all 12 locales, with their declined forms: cs *LuNetky,
    LuNetku, LuNetkou, LuNetce*; pl *LuNetki, LuNetką*; fi *LuNetkan,
    LuNetkaa…*; hu *LuNetkát…*;
  - README, ROADMAP, CLAUDE.md, the project overview here, and code comments
    and identifiers.
- **Changed for an existing install:**
  - image `ghcr.io/oskar-stierand/lunetka`;
  - environment variables `LUNETKA_PORT`, `LUNETKA_HOST`, `LUNETKA_VERSION`;
  - CSRF header `X-LuNetka`;
  - session cookie `lunetka_session`;
  - browser storage keys `lunetka.*`;
  - Prometheus metrics `lunetka_*`.
  The data directory format is still unchanged.
- **Logo and design back to the original:** the crescent moon with three
  linked nodes (`Logo.svelte`, `public/favicon.svg` restored from `ce5f284`).
  The header wordmark is again split, with "Lu" plain and "Netka" in the
  blue → violet gradient. The watchtower logo is gone.
- `docs/brand/social-preview.png` and `logo-512.png` re-rendered with the
  crescent and "LuNetka".
- GitHub repository renamed from `hlaska` to `lunetka`. GitHub keeps
  redirecting the older URLs.
- The Hlaska-era entries below (0.8.0, 0.8.1) are left as they were written:
  they record what happened. The older history was rewritten to the current
  name, as in the previous rename.

**Why**
- The user did not like Hlaska in the end. They chose the diminutive of the
  original name: it keeps the logo, the colours and the "Lu + Net" idea, and
  `lunetka.com`, `.net`, `.io` and `.dev` were free on 2026-12-16.
- The original logo comes back because the name now fits it again. Luna, the
  moon, is in the name.

**Verified**
- pytest 306, npm test 81, check:i18n (12 locales), build OK.
- Scratch server on port 8094 with an empty data dir: the header shows the
  crescent and "Lu**Netka**", and the wizard says "Vítejte v LuNetce".

**Known limitations**
- The GHCR package `hlaska` (image 0.8.1) and the old package from before
  0.8.0 are still on GitHub; deleting them is the owner's call.
- The local checkout folder and the Claude memory folder still have the
  original name until they are moved.

## 2026-12-16 21:38: Version 0.8.1 (`a4f5b35`, tag `v0.8.1`)

**What changed**
- Version 0.8.1 in `frontend/package.json` and the lock. The examples in
  `docker-compose.yml`, `deploy/truenas-custom-app.yaml` and the README say
  `:0.8.1`.

**What 0.8.1 contains**
- Everything from 0.8.0: the rename to Hlaska and the new logo (`d5ff36e`).
- The README logo and the brand PNGs (`9e8fa46`).
- The image builds again (`17104bd`).

**Why**
- The release workflow for tag `v0.8.0` ran with the old workflow file and
  failed on Docker Hub, so no 0.8.0 image exists. Moving the tag would mean
  force-pushing it. A new patch version does the same job without rewriting a
  published tag. **There is no 0.8.0 image; 0.8.1 is the first Hlaska image.**

**Verified**
- CI on `17104bd` passed, including the Docker build. The `v0.8.1` release
  built `ghcr.io/oskar-stierand/hlaska:0.8.1`, and an anonymous pull of its
  manifest worked (HTTP 200).

## 2026-12-16 21:36: CI and release take BuildKit and base images from mirror.gcr.io (`17104bd`)

**What changed**
- `ci.yml` and `release.yml`:
  - `docker/setup-buildx-action` boots BuildKit from
    `mirror.gcr.io/moby/buildkit` and uses `mirror.gcr.io` as the mirror for
    `docker.io` (base images `python`, `node`);
  - `setup-qemu-action` takes `tonistiigi/binfmt` from the same mirror.

**Why**
- From 20:32 UTC every image build failed while booting BuildKit. The
  runners' Docker daemon got "authentication required - incorrect username
  or password" from Docker Hub, three times in a row, for both the CI and the
  release workflows. It worked for 0.7.0 an hour earlier, and the rename does
  not touch this step.
- `mirror.gcr.io` is Google's public pull-through cache of Docker Hub and
  needs no login. It is the usual way around Docker Hub's anonymous pull
  limits.

**Verified**
- Both workflow files parse as YAML. With the fix, CI including the Docker
  build passed on main (run 49898894977).

## 2026-12-16 21:34: Logo on GitHub: README header, social preview, PNG icon (`9e8fa46`)

**What changed**
- The README starts with the logo (`frontend/public/favicon.svg`) and a
  centred title.
- `docs/brand/social-preview.png` (1280×640): the logo, "Hlaska" in the
  gradient and the line "Live network map with monitoring" on the app's dark
  background. It is for the repository's Settings → Social preview, which
  GitHub only lets you set in the web UI (there is no API for it).
- `docs/brand/logo-512.png`: the logo as a 512×512 PNG with a transparent
  background, e.g. for a GitHub organisation avatar or the TrueNAS catalog
  icon later.

**Why**
- The user wants the new logo on GitHub. A repository has no avatar of its
  own: GitHub shows the owner's avatar plus the social preview image when a
  link is shared.

**Verified**
- Both PNGs were rendered from the same SVG with headless Chrome, and I
  checked them by eye.

## 2026-12-16 21:31: Renamed to Hlaska, new logo, version 0.8.0 (`d5ff36e`, tag `v0.8.0`)

**What changed**
- The project is now **Hlaska** everywhere: UI texts in all 12 locales (with
  the declined forms: cs *Hlasky, Hlasku, Hlaskou, Hlasce*; pl *Hlaski,
  Hlaską*; fi *Hlaskan, Hlaskaa…*; hu *Hlaskát…*), README, ROADMAP,
  CLAUDE.md, this changelog, code comments and identifiers.
- **Breaking for an existing install:**
  - image `ghcr.io/oskar-stierand/hlaska` (a new GHCR package);
  - environment variables `HLASKA_PORT`, `HLASKA_HOST`, `HLASKA_VERSION`;
  - CSRF header `X-Hlaska`;
  - session cookie `hlaska_session`, so everyone logs in again;
  - browser storage keys `hlaska.*`, so language and assistant history reset;
  - Prometheus metrics `hlaska_*`.
  The data directory format is unchanged: `config.yaml`, `secrets.yaml`,
  `auth.yaml`, `history.sqlite` and `ports.json` carry over as they are.
- GitHub repository renamed to `oskar-stierand/hlaska`. GitHub redirects the
  old URLs.
- New logo (`Logo.svelte`, `public/favicon.svg`): a watchtower (*hláska*)
  with battlements, a network node as its window and signal waves to both
  sides. Same blue → violet colours. The header wordmark is the whole word
  in the gradient.
- Version 0.8.0 in `frontend/package.json` and the lock. The examples in
  `docker-compose.yml`, `deploy/truenas-custom-app.yaml` and the README say
  `:0.8.0`.

**Why**
- The old name is widely used and nearly all its domains are taken.
- *Hláska* is the watchtower on a castle wall that raised the alarm. That is
  what the app does for a network, and it stays close to the old
  fortification theme.
- Written without the diacritic ("Hlaska") so it works as a domain, package
  and image name.
- Domains checked: hlaska.net, .dev, .io, .ai and .sh were free on
  2026-12-16; nothing has been registered yet.
- No compatibility shims for the old variable names or cookie: the only
  install is the author's own NAS, which is reinstalled with the new YAML.
  Keeping the old names would also have kept the old word in the code.

**Verified**
- pytest 306, npm test 81, check:i18n (12 locales), build OK.
- Scratch server on port 8094 with an empty data dir: the wizard shows the
  new logo and "Vítejte v Hlasce"; `/favicon.svg` and `/api/healthz` answer.

**Known limitations**
- Git history and the tags before `v0.8.0` keep the old name.
- The new GHCR package must be public before TrueNAS can pull it without a
  login.
- The local checkout folder and the Claude memory folder still have the old
  name until they are moved.

## 2026-12-16 19:43: Version 0.7.0 (`ce5f284`, tag `v0.7.0`)

**What changed**
- Version 0.7.0 in `frontend/package.json` and the lock; the fixed-tag
  examples in `docker-compose.yml`, `deploy/truenas-custom-app.yaml` and the
  README say `:0.7.0`.
- `ROADMAP.md`: two new phase 3 items, a README "Updating" section
  (restart with `pull_policy: always`, check `/api/healthz`) and a guide for
  a Tailscale subnet router to remote locations (e.g. the Home Assistant
  add-on at the cottage plus `--accept-routes` on TrueNAS).

**What 0.7.0 contains since 0.6.1**
- Prometheus `/metrics`, off by default, optional bearer token (`679b207`).
- Phase 10 done: Tailscale pairing of scanned devices in the first-run
  wizard, and a `subnet_unreachable` warning when scanning a network the
  LuNetka host cannot reach (`132eacc`).

**Why**
- Minor version: two new features and a new setting, no change to the
  config format. The NAS runs `:latest`, which only moves with a version tag.
- The roadmap items came from this week's use on the NAS: the update path
  was unclear, and the cottage devices are only visible through HA entities.

**Verified**
- pytest 306, npm test 81, check:i18n (12 locales), build OK.
- Not verified yet: the image on the NAS, `/metrics` with a real Prometheus.

## 2026-12-16 19:37: Phase 10 done: Tailscale pairing in the wizard, warning for a network LuNetka cannot see (`132eacc`)

**What changed**

- *Pairing in the wizard.* The "Do you use Tailscale?" step now starts with
  "Found devices that are also in Tailscale": every scanned device (router,
  switch, AP, devices) that matches a tailnet device, with a checkbox and
  "Connect selected". Connecting sets the wizard row's `tailscale` (the Tailscale
  layer then shows its VPN state and a Tailscale line, the device stays in its
  site) and drops a tailnet-only row for the same device. Below it, "Other
  devices in your tailnet" is the existing list; paired devices show there as
  already on the map, the rest can be added as before. Nothing is saved before
  the last step; the review shows a "Tailscale 100.x" tag on paired devices.
  - `backend/tailnet.py`: the matching of Settings' `matches()` is now `pair()`,
    shared by `matches()` and the new `wizard_pairs()`. Kinds, surest first:
    explicit, address, **lan** (new), **hostname** (new), name.
  - `backend/pollers.py`: `lan_endpoints()`; each tailnet device carries `lan`,
    the private IPv4 addresses it connects from (`Addrs`, `CurAddr` in
    `tailscale status --json`).
  - `POST /api/admin/tailscale/pair` `{devices: [{key, address, name, hostname}]}`
    → `{available, pairs: [{key, match, peer}]}`.
  - Frontend: `lib/tailnet.js` (`wizardItems`, `pairCandidates`, `applyPairs`,
    `unpair`, `SURE_MATCH`, `matchText`), `StepTailscale.svelte` (gets
    `bind:sites`), `wizard.js` `buildConfig` writes `tailscale` on router /
    switch / AP / devices (only while Tailscale is on), `discover.js` keeps the
    scan's `hostname` on wizard rows, `TailscaleList.svelte` reacts to `known`
    changing while it is open.
  - Settings: a `lan` / `hostname` match is offered like a name match
    (`needsAction` is now `!linked`), with its own wording ("connects to
    Tailscale from this address", "has the same host name").
- *Warning for a network LuNetka cannot see.* `discovery.subnet_reach()` tells
  local / routed / unreachable / unknown. `GET /api/admin/discover/reach?subnet=`
  returns it with an `issues` list (`subnet_unreachable`, params `subnet`,
  `host`), and a scan job carries the same issue as `warning`. `LanScan.svelte`
  (wizard scan, Settings → "Najít zařízení" and "+ Přidat umístění") checks the
  range as it is typed and shows the warning before scanning; an empty result of
  such a scan explains why instead of the generic "no devices answered"; the
  wizard's automatic first scan does not start into such a network.
- Translations in all 12 locales: `issue.subnet_unreachable`,
  `discover.found_none_unreachable`, `tsmatch.same_lan|same_hostname|same_linked`,
  `wizard.tailscale.pair*|paired*|unpair|only_title`.
- `ROADMAP.md`: both open items of Phase 10 ticked (the scan-warning item was
  only in the main checkout's uncommitted edit; added here ticked).

**Why**

- First run on the NAS: the scan found the devices, then the Tailscale step
  offered the same devices again as tailnet-only cards, and pairing happened
  only later in Settings. Pairing right after the scan gives the map each device
  once, where it is, with its VPN state.
- Tailscale's status has **no MAC addresses**, so MAC matching is impossible.
  What it does have are the peers' UDP endpoints; a private endpoint is the
  device's LAN address, which is a sure match with a scan result (better than
  names like "Phone .131"). Reverse-DNS host names are the second sure signal;
  a look-alike name is only suggested (not ticked).
- The user scanned the office network 172.16.200.0/22 from a laptop while
  LuNetka runs on the NAS at home, and got an empty result with no hint. The
  scan runs on the host, so the host's routes decide.
- How reach is decided: the kernel's choice of source address for an address in
  the range (a UDP `connect`, no packet; includes policy routing, so Tailscale
  subnet routes in their own table count) compared with the one for the default
  route; plus non-default routes in `/proc/net/route`. Only the default route
  leads there → unreachable. It is a **warning, not a refusal**: a router with
  its own route (site-to-site VPN) is invisible from the host, and the scan
  still runs if the user wants. In a Docker bridge network the result is
  "unknown" (the existing container warning already covers it).
- The backend sends the code and params; the text lives in the locales.

**Verified**

- pytest 297 (new: reach table, `/proc/net/route` parser, reach API + scan
  warning, `lan_endpoints`, `wizard_pairs`, pair API; the NAS fixture now pairs
  by `lan`), npm test 78 (new `tests/tailnet.test.js`), check:i18n (12 locales),
  build.
- Browser, on a throwaway copy (port 8095, empty data dir in the scratchpad, a
  fake `tailscale` CLI via `TAILSCALE_BIN` printing a 4-device tailnet; the
  Mac was on a phone hotspot, 172.20.10.0/28): the wizard scanned
  172.20.10.0/24 on its own (no warning), typing 172.16.200.0/22 showed the
  warning up front; a scan of 10.99.0.0/24 ended with "No devices answered."
  plus the reason. The Tailscale step offered 3 pairs (2 by LAN address ticked,
  1 by name unticked); after connecting, the tailnet list marked them as on
  the map and the 4th could be added; the saved `config.yaml` has `tailscale:`
  on the 3 devices and the map shows their VPN state. Settings → "Najít
  zařízení" shows the same warning.
- Not verified: on the NAS itself (real routes, Tailscale app in its own
  container), and the "+ Přidat umístění" path separately (same component).

**Known limitations**

- No MAC matching (Tailscale does not report MACs).
- A peer behind a relay that never had a direct path may report no LAN
  endpoint; then only host name / name matching works.
- Reach on macOS only uses the source-address test (no route table); a static
  route through the same interface as the default route is not seen there.

## 2026-12-16 19:34: Prometheus `/metrics` (phase 5 done) (`679b207`)

**What changed**
- New `backend/metrics.py`: `GET /metrics` in the Prometheus text exposition
  format 0.0.4, written by hand (no `prometheus_client`). Series:
  `lunetka_node_up` (1/0, no sample while unknown), `lunetka_node_state{state}`
  (online/down/unknown state set), `lunetka_node_latency_seconds`,
  `lunetka_link_speed_bits_per_second{source}` (negotiated: SNMP port, UPnP
  WAN, NIC, TrueNAS), `lunetka_link_traffic_bits_per_second{direction,source}`
  (SNMP / UPnP counters), `lunetka_link_measured_bits_per_second{direction,source}`
  + `_timestamp_seconds` (browser / iperf3 test), `lunetka_polls_total`,
  `lunetka_poll_errors_total`, `lunetka_poll_duration_seconds`,
  `lunetka_last_poll_timestamp_seconds`, `lunetka_last_poll_age_seconds`,
  `lunetka_build_info{version}`, `lunetka_config_ready`, `lunetka_nodes`,
  `lunetka_start_time_seconds`. Per-device labels: `node` (id), `name`, `site`
  (location name, inherited from the parent), `type`, `monitor` (check type or
  `none`).
- `backend/main.py`: the route; `Runtime` counts finished and failed poll
  cycles and the last cycle's duration; `/api/admin/secrets` gets
  `metrics: {enabled, token}` (view: `{enabled, token_set}`).
- `backend/store.py`: `Secrets.metrics_enabled` / `metrics_token`, stored in
  `secrets.yaml` under `metrics:`.
- Frontend: `settings/MetricsForm.svelte` in Settings → General (on/off, the
  scrape address computed from the page address, token field with
  "Generate", a sample `prometheus.yml`), `lib/metrics.js` (+ tests).
  Translations in all 12 locales (`metrics.*`).
- README "Prometheus metrics" section with a sample scrape config and the
  subpath variant; Security list; ROADMAP phase 5 ticked (the SNMP half of
  that line was already done in phase 8).

**Why / decisions**
- **Off by default**, enabled in Settings → General: the user asked for an
  opt-in, and a disabled endpoint answers 404 so a scan learns nothing. The
  switch lives in `secrets.yaml` next to the token (like the assistant's
  on/off), not in `config.yaml`: one save path, and exporting / importing a
  config never switches an endpoint on.
- **Authentication:** an optional bearer token, compared in constant time,
  never returned to the browser (`token_set` only; a generated token is shown
  once after saving). Without a token `/metrics` is as public as the map,
  which already shows the same states; with one, 401 + `WWW-Authenticate:
  Bearer`. The admin session cookie does not count (Prometheus has none, and
  a cookie-based exception would make the endpoint CSRF-relevant). Basic auth
  was rejected: Prometheus supports bearer natively and a second password
  would be one more secret to manage. No environment-variable fallback, so
  only an explicit choice in the UI exposes it.
- **Subpath:** nothing to configure. The proxy strips the prefix as for the
  UI, so Prometheus scrapes `/lunetka/metrics` and LuNetka sees `/metrics`. The
  route sits at the root (`/metrics`, Prometheus' default `metrics_path`), not
  under `/api`, and is registered before the frontend mount. The Settings box
  shows the address from the page URL, so it includes the subpath.
- **Cardinality:** a handful of series per device, labels from the config
  only (no IPs, reasons or error strings as labels). No per-device "last
  check age": all devices are checked in one cycle, so it would equal
  `lunetka_last_poll_age_seconds` for every device. `unknown` gives no
  `lunetka_node_up` sample, so an `== 0` alert does not fire on a missing
  Home Assistant token; the state set shows it.
- Units follow Prometheus conventions (seconds, bits per second), so the
  backend's ms / Mbit values are converted.
- A scrape only reads memory (statuses, link view, counters); it never runs a
  check or touches SQLite, so scraping often costs nothing.

**Verified**
- `promtool` is not installed here, so `tests/test_metrics.py` has a strict
  parser of the 0.0.4 format (HELP/TYPE once and before samples, metric and
  label name grammar, escaping, values, no duplicate series, counters end in
  `_total`); it also parsed the real scrape below. Tests: off by default,
  public without a token, 401 with a wrong / missing / Basic token, the token
  never in API responses, clearing, disabling, setup state, label escaping
  (quote, backslash, newline), inherited site, static devices, poll loop
  counters.
- pytest 294 passed (9 new); npm test 77 (3 new);
  check:i18n clean in 12 locales; build OK.
- Scratch copy on :8197 (throwaway data dir in the session scratchpad, a
  test config with loopback ping / self HTTP / unreachable ping) behind a
  throwaway prefix-stripping proxy on :8198/:8199: 404 while disabled; 401
  without the token and 200 with it, directly and via `/lunetka/metrics`; real
  values incl. `host_wifi` link speed. In the browser via `/lunetka/`:
  Settings → General shows `http://127.0.0.1:8199/lunetka/metrics` and the
  matching sample; Generate + Save showed the token once and it worked for a
  scrape; the secrets API never contained it; "Remove token" made `/metrics`
  public again.

**Known limitations**
- Not checked with a real Prometheus server or `promtool`.
- Renaming a device or location changes its labels, so Prometheus starts new
  series (the `node` id label stays stable for joins).
- Link values are the winning source only (the same one the map shows);
  per-source values are not exported.
- Counters reset when LuNetka restarts (normal for Prometheus counters).


## 2026-12-15 09:54: Version 0.6.1 (`124e88c`, tag `v0.6.1`)

**What changed**
- Version 0.6.1 in `frontend/package.json` and the lock; the fixed-tag
  examples in `docker-compose.yml`, `deploy/truenas-custom-app.yaml` and the
  README say `:0.6.1`.

**What 0.6.1 contains since 0.6.0**
- Port scan: Tailscale's whois page is recognised as Tailscale instead of
  TrueNAS (it echoes the scanning device's name); names for go2rtc (18555)
  and LLMNR (5355) (`66ada46`).
- Device form: "States that mean down" for Home Assistant checks, so a siren
  that is simply off is not an outage (`51b5b7e`).

**Why**
- The user's NAS runs `:latest`, which only moves with a version tag; both
  fixes came from using LuNetka on the NAS. Patch version: fixes and a small
  form field, no change to the config format.

**Verified**
- pytest 285, npm test 74, check:i18n (12 locales), build OK.
- Not verified yet: the image on the NAS (restart the app to pull it).

## 2026-12-15 09:37: Device form: "States that mean down" for Home Assistant checks (`51b5b7e`)

**What changed**

- `frontend/src/components/settings/MonitorFields.svelte`: a Home Assistant
  check has a new field, "States that mean down", a comma-separated list
  prefilled with the backend default (`unavailable, unknown, off, none`).
  When the picked entity's current state is in the list, the hint turns red:
  "“off” is in the list, so the device would show as down now".
- `frontend/src/lib/editing.js`: `HA_DOWN_STATES` (the backend default) and
  `isDownState()`; a new Home Assistant check starts with the default list,
  so the user sees what counts as down.
- Translations in all 12 locales (`settings.down_states`, `_hint`, `_match`).
- `frontend/tests/editing.test.js`: the default and the matching.

**Why**

- The user checks the Tapo H200 hub through Home Assistant, and its natural
  entity is a siren whose normal state is `off`. The backend has supported
  `down_states` since phase 1, but the form had no field for it, so the
  default list (with `off`) applied and a quiet siren meant "down". The only
  workaround was picking an entity that is never `off`. Showing the list also
  tells the user what LuNetka treats as an outage.
- Prefilled rather than empty: an empty field falls back to the default
  anyway, and a visible default is easier to edit than a hidden one.

**Verified**

- npm test (74), check:i18n (12 locales), build, pytest (285).
- In the browser on a test server (copy of the config, port 8093): Tapo H200
  switched to Home Assistant shows the field with the default; changed to
  "unavailable, unknown" and saved, config.yaml got
  `down_states: [unavailable, unknown]`. The red hint needs the entity list
  from Home Assistant, which the test copy has no token for, so it was
  checked by the unit test only.

**Known limitations**

- Clearing the field means the default list (with `off`) again, as before.

## 2026-12-14 23:27: Port scan: Tailscale's whois page is not TrueNAS; names for go2rtc and LLMNR (`66ada46`)

**What changed**

- `backend/portscan.py`: a new first app rule recognises Tailscale's whois
  page ("This is my Tailscale device") as `tailscale`. Port 18555 is named
  `webrtc` and recognised as `go2rtc` by its port; port 5355 is named
  `llmnr`. Both ports are now in the common scan list.
- `frontend/src/lib/ports.js`: product names for `tailscale` and `go2rtc`.
- `tests/test_portscan.py`: a test for the whois page and the two ports.

**Why**

- The first real scan of Home Assistant (over its Tailscale address) showed
  port 36931 as "TrueNAS". That port serves a Tailscale whois page, which
  greets the device asking: "Your device is truenas". LuNetka runs on the NAS
  named `truenas`, so it found its own hostname in the page and took the page
  for a TrueNAS UI. The Tailscale rule comes first because this page contains
  whatever name the scanning device has.
- 18555 (go2rtc WebRTC, built into Home Assistant) and 5355 (LLMNR, from the
  Samba add-on) showed as "?", so the user could not tell whether they were
  fine.

**Verified**

- pytest 285 passed. The local `.venv` was missing `anthropic` (added to
  requirements.txt by phase 6), so `pip install -r requirements.txt` was run.
- npm test, check:i18n (12 locales) and build passed. No new UI strings:
  product names are not translated.

**Known limitations**

- Port 36171 (an aiohttp server on a random port inside Home Assistant) is
  still unnamed: which integration opens it is not visible from outside.

## 2026-12-14 23:10: Version 0.6.0 (`cfc3baf`, tag `v0.6.0`)

**What changed**
- Version 0.6.0 (`frontend/package.json` and lock; the image gets it from the
  tag through `LUNETKA_VERSION`). Examples of a fixed tag in
  `docker-compose.yml`, `deploy/truenas-custom-app.yaml` and the README now
  say `:0.6.0`.
- Before it, `main` (open-port scan, 0.5.0, 0.5.1) was merged into the
  assistant branch (`5d467e1`). Conflicts were only "both added something":
  routes and imports in `main.py`, the drawer (port scan and the "Zeptej se
  AI" button both stay), `App.svelte`, README, CHANGELOG and the locales
  (taken from main, then the assistant strings added again).

**What 0.6.0 contains since 0.5.1**
- The read-only AI assistant (`057607b`): left chat panel, "Zeptej se AI" in
  the device detail, model picker with Claude Haiku 5.5 as the default, own
  Claude API key in Integrations.

**Why**
- The user asked to merge the assistant into main with a version bump.
  Minor version: a new feature; the config format is unchanged (the
  assistant settings live in `secrets.yaml`). The Docker image gets one new
  dependency, `anthropic`.

**Verified**
- After the merge: pytest 284 passed, npm test 73 passed, check:i18n clean,
  build OK.
- Not verified: a real Anthropic API call, and the image on the NAS.

## 2026-12-14 23:00: AI assistant, read-only (phase 6, step 1) (`057607b`)

**What changed**
- `backend/assistant.py`: a chat about the user's own network. LuNetka runs
  the tool loop itself on the Anthropic Messages API (streaming, Python SDK
  `anthropic>=2.21`, new in `requirements.txt`). Four fixed read-only tools:
  `get_config`, `get_status(node?)`, `get_tailscale_peers` (direct or DERP
  relay), `ping(node)` (only ids from the config, never an arbitrary host).
  At most 8 tool rounds per question, 16k output tokens, effort `medium`.
- `POST /api/admin/assistant/chat` (admin + CSRF): one turn streamed as NDJSON
  (`conversation`, `text`, `tool`, `done` with tokens and an estimated price,
  `error` with an `assistant_*` code). Conversations live in memory (20 at
  most, 2 h), keyed by an id the browser keeps.
- Settings → Integrations, new box "AI asistent": on/off, model, API key,
  Test (calls the free models endpoint, so testing costs nothing). Stored in
  `secrets.yaml` under `assistant:` (never in `config.yaml`, never sent back:
  only `api_key_set`). `/api/auth` has `assistant: true|false`.
- Map: "✦ AI" in the header (logged-in admin, assistant on) and "✦ Zeptej
  se AI" in the device drawer (the only change to `Drawer.svelte`: an
  `onask` prop and one button). `AssistantPanel.svelte` is the mirror image
  of the drawer on the left: same colours, shadow and slide-in. Suggested
  first questions, a removable "O zařízení: NAS" chip, tool steps shown as
  "pinguji NAS…", a small Markdown subset rendered safely
  (`lib/assistant.js`), the price of each answer, a Stop button and New chat.
  The chat is kept in `sessionStorage`; after a server restart the question
  is re-sent once in a new conversation with a note.
- Phone header: the buttons wrap onto a second line (`Header.svelte`); the
  extra button had made the page wider than the screen (it already
  overflowed by ~6 px before).
- Strings in all 12 languages (`assistant.*`, `reason.assistant_*`,
  `integration.assistant`). README: features and security notes.

**Why / decisions**
- Agreed with the user: step 1 is read-only; config-change proposals come
  next. The user chose a model picker with **Claude Haiku 5.5 as the
  default** (cheapest, enough for everyday questions; about $0.0005–0.002 a
  question); Sonnet 5.5 and Opus 5.5 can be picked. The model is fixed per
  conversation, a change applies to the next chat.
- Own tool loop rather than a hosted agent: the next step needs to stop and
  wait for a human before a change, and the tools must stay fixed.
- Prompt caching: the system prompt and a config snapshot (sorted JSON) are
  one cached prefix, frozen for the whole conversation; live data comes
  through tools. The history is strictly append-only (a language change is a
  mid-conversation `system` message, an assistant turn with tool calls is
  stored together with its results), which keeps the cache warm and passes
  the API's preserved-thinking check.
- Prompt injection: names, SSDP descriptions and host names can be set by
  anyone on the network. They reach the model only as JSON inside tags the
  system prompt marks as data; the device context is a separate JSON block;
  tool inputs are validated (eager input streaming is on); the panel escapes
  every answer (no links, images or raw HTML).
- Sonnet/Opus send the server-side refusal fallback (`fallbacks: "default"`,
  beta `server-side-fallback-2026-07-01`); Haiku has none.
- Only a logged-in admin can use it: the map is public and every question
  costs the key owner money. No `ANTHROPIC_API_KEY` env fallback for the
  same reason (explicit opt-in only).
- Phone layout: the panel is a full-screen sheet and only one panel is open
  at a time; "Zeptej se AI" closes the drawer and the chat shows
  "← NAS" to go back. Two panels side by side do not fit a phone.
- AI answers are free text: the deliberate exception to "the backend sends
  codes" from the roadmap. Errors are still codes.
- `tests/test_admin_api.py::test_password_change`: `anthropic` pulls in
  `httpx2`, which Starlette's TestClient then prefers; with it
  `cookies.set()` adds a second cookie instead of replacing one, so the test
  now clears the jar first.

**Verified**
- pytest (251, incl. `tests/test_assistant.py`: loop, append-only history,
  tools, ping only for config devices, errors → codes, fallback for
  Opus/Sonnet, secrets round trip without the key, NDJSON endpoint; the
  Anthropic client is a fake, no real API call), `npm test`,
  `npm run check:i18n`, `npm run build`.
- In the browser on a test server (:8095, a copy of the config, a scripted
  fake Anthropic client): Integrations box (enable, Test, Save), the header
  button, desktop 1280×800 with both panels open, streaming text, tool step,
  price, Escape closes only the panel with focus, phone 375×812 (full-screen
  sheet, back to the device, the header no longer overflows), new chat, and
  the server-restart path.
- Not verified: a real Anthropic API call (no key in the test instance).

**Limitations**
- Conversations are lost on restart (the browser keeps the text, the model
  starts over). One question at a time per conversation.
- The price is an estimate (cache reads 5 %, writes 125 % of input).
## 2026-12-14 23:00: README mentions the port scan and the 12 languages (`86cc3be`)

**What changed**
- The README intro now says the device detail shows open ports.
- A new feature bullet, "Open ports", describes:
  - the two scan modes;
  - what is found for each port;
  - known apps, links and Watch;
  - `data/ports.json` with new and closed ports;
  - the safety limits.
- The architecture sketch mentions the port scan and `data/ports.json`.
- The "English and Czech UI" bullet now lists the 12 languages the UI has.
- The 0.5.1 entry got its commit hash.

**Why**
- The user asked to check that the changelog on GitHub is complete and
  that the feature list and the app description mention port scanning. The
  changelog was complete; the README did not mention the scan at all, and
  its language bullet was out of date.

**Verified**
- README text only; no code changed.

## 2026-12-14 22:55: Port scan fixes after the first real scans; version 0.5.1 (`60e1ec5`, tag `v0.5.1`)

**What changed**
- The scanner now recognises TP-Link. The certificate `tplinkwifi.net` and
  the `Server: TP-LINK/…` header both match.
- Port 1900 keeps the service name `upnp`. Before, it was renamed to `http`
  because it answers HTTP.
- No "Open ↗" link for a 404 answer (the UPnP description port).
- `share_apps`: the plain and the TLS port of one web UI (80/443 and
  8080/8443) share the recognised app. Single-page UIs such as TrueNAS and
  TP-Link have no title in their HTML, so often only the certificate on the
  TLS port names them.
- Version 0.5.1 (package.json and lock, examples in the compose files and
  README).

**Why**
- These come from the user's first scans of 0.5.0 on TrueNAS. On the NAS,
  port 80 showed no app while 443 was TrueNAS. On the Archer AX10 router,
  nothing was recognised, and 1900 was shown as "http" with an Open link
  leading to a 404.
- Alternative for port 80: match ports whose redirects point to the same
  path. Rejected because the 80/443 pair is simpler and also covers the
  router, which does not redirect.

**Verified**
- pytest 267 passed, npm test 69 passed, check:i18n clean, build OK.
- Light real check (only ports 80, 443 and 1900):
  - router: 80 http, 443 https and 1900 upnp are all recognised as TP-Link;
  - NAS: 80 and 443 are both recognised as TrueNAS.

## 2026-12-14 22:46: Version 0.5.0 (`ccd8fd7`, tag `v0.5.0`)

**What changed**
- Version 0.5.0 (`frontend/package.json` and lock; the image gets it from the
  tag through `LUNETKA_VERSION`). Examples of a fixed tag in
  `docker-compose.yml`, `deploy/truenas-custom-app.yaml` and the README now
  say `:0.5.0`.

**What 0.5.0 contains since 0.4.0**
- Open-port scan in the device drawer, with service details, the last scan
  remembered and a prefilled check (`66a172f`).
- The TrueNAS YAML pulls the image on every app start (`9f2470a`).

**Why**
- The user wants to try the port scan on their TrueNAS. Minor version: a new
  feature, the config format is unchanged (`ports.json` is new runtime data).

**Verified**
- pytest 264 passed, npm test 69 passed, check:i18n clean, build OK.

## 2026-12-14 22:44: Open-port scan in the device drawer (`66a172f`)

**What changed**
- New `backend/portscan.py`: an open-port scan of one device.
  - Two modes: `common` (~100 well-known ports) and `full` (1–65535, the
    common ports first).
  - Pure asyncio TCP connect with a worker pool. Concurrency is capped at
    256 and at half the open-file limit (macOS shells allow only 256 files).
    The connect timeout is 0.8 s for common, 0.5 s for full.
  - For each open port it records:
    - the service name;
    - the greeting a service sends by itself (SSH version, FTP or SMTP banner);
    - for web servers the status, `Server` header, page title, redirect and
      login realm. One redirect on the same origin is followed, so TrueNAS
      `/` → `/ui/` works. Stock titles such as "302 Found" are dropped;
    - the TLS certificate: subject, issuer, expiry, days left, self-signed.
      It is decoded with the standard library (`ssl._ssl._test_decode_cert`),
      so there is no `cryptography` dependency.
  - Known apps are recognised and sent as codes (Home Assistant, TrueNAS,
    Proxmox, Synology, Plex, Jellyfin, Pi-hole, AdGuard, Portainer, UniFi,
    MikroTik, OpenWrt, FRITZ!Box …). The title, headers and certificate are
    checked before the page body, and the port alone is the last hint.
- API (admin):
  - `POST /api/admin/ports/{node}` with `{mode}` starts a scan;
  - `GET` returns the running scan or the last stored one;
  - `DELETE` stops the scan.
- The target is the node's `address`, or its `tailscale` address. Every IP a
  name resolves to must be private, loopback, link-local or in the tailnet
  (100.64/10). Only one scan runs at a time.
- New issue codes: `port_scan_no_address`, `port_scan_unresolved`,
  `port_scan_not_private`, `port_scan_running`, `port_scan_mode`,
  `port_scan_failed`.
- The last finished scan per device is stored in `<DATA_DIR>/ports.json`
  (written atomically, devices no longer on the map are pruned). A new scan
  of the same address lists new ports and ports closed since then. A
  `common` scan only reports a port as closed if that port was in its list.
- Frontend:
  - `PortScan.svelte` in the drawer (logged-in admin, device with an
    address): two buttons, a progress bar, Stop, the list of ports with app
    name, title, server, banner and certificate line, an "Open ↗" link for
    web UIs, a "new" tag and the closed ports;
  - "Hlídat" opens the device editor with a prefilled check (the new
    `prefill` prop of Settings): HTTP for web UIs, a TCP port check
    otherwise. A 401/403 login page counts as up, and TLS verification is off
    for self-signed or expired certificates. Nothing is saved until the user
    saves;
  - helpers in `lib/ports.js` (app names, URL, check suggestion, lines,
    certificate warning, progress);
  - translations in all 12 locales.
- ROADMAP: new phase 11 (open ports).

**Why**
- The user asked for an open-port scanner in the device drawer, plus
  anything useful about each port. They chose scope A+B+C from the proposal:
  the scan with service details, memory with changes, and the one-click
  check. Scheduled scans with an alert on a newly opened port (D) are in the
  roadmap for later, because they need background work and new settings.
- Why no nmap: it is not in the image, and it would add a large dependency
  and need root for SYN scans. A TCP connect scan is enough for a home
  network and needs no privileges.
- Why plain HTTP is tried first on unknown ports: a TLS handshake to a
  plain server waits for its timeout. TLS is tried afterwards when plain
  HTTP fails or the server answers "400 … HTTPS". Ports that are expected to
  use TLS get TLS first.
- Why the "Hlídat" check is only prefilled: a device has one check, so
  saving it right away would replace the current one without warning.

**Verified**
- pytest: 264 passed. The new tests cover:
  - target rules;
  - probes against local test servers (SSH-like banner, HTTP title, login
    realm, same-origin redirect);
  - scan with diff, errors and cancel;
  - storage and pruning;
  - the API: login, 404, bad mode, public and missing address, one scan at a
    time, stop, persistence across a restart;
  - decoding a real root CA certificate from certifi.
- npm test: 69 passed. check:i18n is clean and the build is OK.
- Browser on a test server (port 8094, a copy of the config):
  - The common scan of the TrueNAS took about 9 s and found 80, 139, 443, 445
    and 5357. Port 443 was recognised as TrueNAS from the iXsystems
    certificate (self-signed, valid until 2028-01-07).
  - "Hlídat" on 443 opened the editor with an HTTP check of
    `https://192.168.0.210/` and certificate verification off.
  - A full scan of a test node at 127.0.0.1 took 6.9 s and found 12 ports.
  - Stop worked and kept the previous result.

**Known limitations**
- TCP only; UDP services (DNS, mDNS, SNMP) are not found.
- Single-page apps that set their title from JavaScript (the TrueNAS UI on
  port 80) cannot be named from the HTML. Port 80 there only shows the
  redirect to `/ui/`.
- Hosts that drop packets instead of refusing them make a full scan slower,
  up to about 2 minutes.
- The scan is visible to the target; the UI says so.

## 2026-12-14 22:27: TrueNAS YAML pulls a new image on every start (`9f2470a`)

**What changed**
- `deploy/truenas-custom-app.yaml`: `pull_policy: always` under `image:`.
- README "Updates": update by restarting the app (or Edit → Save, or a NAS
  reboot); TrueNAS offers no *Update* for a Custom App.
- `test_packaging.py` checks the line.

**Why**
- After 0.4.0 was published the user switched their app from `:edge` back to
  `:latest` and removed `pull_policy: always`; healthz still said 0.3.1.
  TrueNAS had kept the `latest` image from the 0.3.1 install and does not
  pull it again by itself, so the README promise "TrueNAS offers an update"
  was wrong for a Custom App.
- Alternative: pin a version (`:0.4.0`) and edit it for each upgrade. Kept as
  the documented option; `latest` + `pull_policy: always` is simpler for most.
- Cost: one registry check per app start; if GHCR is unreachable the start
  fails until it is back (Compose cannot pull "if possible").

**Verified**
- pytest passes.
- Not yet verified on the NAS.

## 2026-12-14 21:57: Version 0.4.0 (`8b2a1c6`, tag `v0.4.0`)

**What changed**
- Version 0.4.0 (`frontend/package.json` and lock; the image gets it from the
  tag through `LUNETKA_VERSION`). Examples of a fixed tag in
  `docker-compose.yml`, `deploy/truenas-custom-app.yaml` and the README now
  say `:0.4.0`.
- ROADMAP phase 10: "verify the scan on a real network" ticked.

**What 0.4.0 contains since 0.3.1**
- Smart first start: wizard with three ways (scan the network / import a
  backup / add by hand), a proposed map from the scan, offline MAC vendors
  (`e0d65c7`).
- Fixes after the first real scan: a network already on the map, only
  always-on devices preselected, fitting checks, readable names, Apple types
  (`ab9eef1`).
- Delete a location with its devices after typing its name (`09bc9ba`).
- The host link retries until the host node is known (`5b94962`).

**Why**
- The user tested `:edge` on their TrueNAS (deleting a location with devices
  and the fixed scan) and asked for a new release.
- Minor version (0.4.0, not 0.3.2): new features, config format unchanged.

**Verified**
- pytest 234 passed, npm test 65 passed, check:i18n clean, build OK.

**Known limitations**
- Phase 10 still lacks pairing tailnet devices with found devices inside the
  wizard. Phase 9 (TrueNAS catalog, app icon) is still open.

## 2026-12-14 21:44: Delete a location with its devices (typed confirmation) (`09bc9ba`)

**What changed**
- Settings → Locations: a location with devices now has "Delete with devices
  (N)". It opens a confirmation box that says how many devices and extra
  links go away. The delete button unlocks only after the user types the
  location's name (Enter works too). Empty locations keep the plain "Remove".
- `removeSite(config, siteId)` in `lib/editing.js` removes the location, every
  node in it (also those below through `parent`) and the extra links that
  touch them. A node of another location whose parent goes away keeps its own
  location and loses only the parent. The input is not changed.
- Texts `settings.site_delete*` in 12 locales; the unused
  `settings.site_not_empty` was removed.

**Why**
- The user asked for it after the first real scan left a test location full
  of devices: until now only empty locations could be removed, so every
  device had to be deleted one by one first.
- They asked for a typed word ("yes" / "delete"). Typing the location's name
  was chosen instead: it works the same in every language and shows which
  location goes away. As before, nothing is saved until "Save", and the
  backend keeps `config.yaml.bak`.

**Verified**
- npm test 65 passed (new `removeSite` test); check:i18n clean; build OK;
  pytest 234 passed.
- Browser, scratch instance: "TEST" with 4 devices and a Tailscale link to
  "Doma": the box said 4 devices and 1 link; the button stayed disabled for
  "tes" and unlocked for "TEST"; after Save the config held only Doma with
  its 2 nodes and no links.

**Known limitations**
- The build warns that the JS bundle is just over 500 kB (12 locales are
  bundled). It is only a warning; loading languages on demand would fix it.

## 2026-12-14 21:39: ROADMAP: app icon in TrueNAS (`7803fd8`)

**What changed**
- ROADMAP phase 9: new item for a proper LuNetka icon in TrueNAS Apps (the
  web UI logo, `frontend/public/favicon.svg`) in the catalog app's metadata.

**Why**
- The user's TrueNAS Applications list shows a generic placeholder for the
  Custom App (requested via the project setup session).
- Short check: the Custom App YAML has no icon field; its metadata is the
  fixed "custom-app" template (`1.0.0_custom` in `app.query`), and TrueNAS
  does not read image OCI labels (`org.opencontainers.image.logo` is not a
  standard label anyway). So the icon comes with the catalog app. Not
  researched further.

## 2026-12-14 21:36: Scan proposal fixes after the first real scan (`ab9eef1`)

**What changed**
- **A network already on the map** (its gateway is a router on the map): the
  scan of an empty location says so ("This network is already on the map:
  router … in …") and adds the ticked devices under that router instead of
  creating a second, empty "Router" (`mappedRouter`, `LanScan.onscanned`).
- **Preselected are only devices that are always on**: phones, laptops,
  random-MAC devices and devices that do not answer ping are found and listed
  but not ticked (`isTransient`); the list says why.
- **Checks that fit:** a device that did not answer ping during the scan is
  checked by a TCP connect to one of its open services, or not at all; before
  it got a ping check and was red forever (`checkFor`, also for wizard rows
  via `port` / `noCheck` in `buildConfig`).
- **Names instead of bare IPs:** "Phone .131" (first part of the translated
  type) when nothing else names the device (`nameForFound`).
- **Type guess** checked against the user's real map: Apple lockdown port
  62078 with AirPlay (5000/7000) is an Apple TV, without it a phone; AirPlay
  without 62078 on an Apple or random MAC is a Mac (laptop); an Apple device
  with nothing open is a phone. Port 7000 is probed. No Intel rule: the
  user's Intel device is a desktop.
- Texts: `wizard.scan.lead` rewritten, `discover.preselect_hint`,
  `discover.network_mapped`, in all 12 locales.

**Why**
- The user's first real scan (new empty location "TEST" on the TrueNAS, at
  home) produced: an empty "Router" (the Archer was already on the map, so
  unticked and missing from the proposal), two phones with random MACs,
  "Apple .139" (an iPhone) and "Intel Corporate .206" red because they sleep
  or do not answer ping, and names that were bare IPs. Their map confirmed
  .110 (5000 + 62078) = Apple TV, .155 (random MAC, 5000) = MacBook,
  .148 (Intel, no ping) = desktop.

**Verified**
- pytest 234 passed (real-scan cases in `test_oui.py`); npm test 64 passed;
  check:i18n clean; build OK.
- Browser, scratch instance with a simulated LAN and a config with "Doma"
  (Archer 192.168.0.1) and an empty "TEST": the scan in TEST warned that the
  network is on the map as Doma, ticked only Pi, AP and TV, listed phones
  and non-pingers unticked with reasons, and "Add selected (3)" put them
  under the Archer in Doma.

**Known limitations**
- Not yet re-run on the real network (needs the new `:edge`).

## 2026-12-14 21:22: Smart first start: scan → proposed map, backup import, MAC vendors (`e0d65c7`)

**What changed**
- ROADMAP: new **phase 10 "Smart first start"**, required before the
  TrueNAS catalog release (phase 9's catalog PR now waits for it).
- Wizard: after language and password a new step **"How do you want to
  start?"** with three paths:
  1. *Find devices on my network* (default, recommended): each location step
     starts with the LAN search, which runs by itself for the first location
     and ticks every device found; "Use on the map" turns it into a proposal
     (router from the gateway / IGD / `.1`, the first switch and AP into the
     site's switch / AP places, everything else connected to the router,
     Wi-Fi for phones, laptops and random MACs), shown right away as a tree
     ("Proposed map"). The form below stays editable.
  2. *Load a backup*: the YAML from Settings → General, checked with the
     existing import API (summary, older format note), then applied; the
     wizard ends there. Secrets are not in a backup, the step says so.
  3. *Add devices by hand*: the previous flow.
- **MAC vendors offline:** `backend/oui.tsv.gz` (IEEE MA-L registry, 40 688
  prefixes, 339 KiB, names shortened) and `backend/oui.py`;
  `scripts/update_oui.py` rebuilds it. The scan result has `vendor` and
  `private_mac`; `guess_type` uses the vendor for one-product vendors
  (Synology/QNAP/… → NAS, Raspberry Pi → Pi, Ubiquiti → AP) and as a fallback
  (Sonos/Roku → streamer), and a random MAC as "phone"; names fall back to
  "Vendor .23" instead of a bare IP. The list shows "random Wi-Fi address".
- **New location the same way:** an empty location (Settings → Locations
  "🔍 Find devices", or the map's 🔍 on it, e.g. right after "+ Add
  location") gets "Create the map": internet → router → devices from the
  scan (`scanSiteNodes`). Non-empty locations keep "Connect to".
- `LanScan` got `autostart`, `preselect` and `addLabel`; `StepReview` a
  `compact` mode; `discover.js` `linkForFound`, `pickRouter`,
  `scanSiteNodes`, `applyScanToSite`; new texts in all 12 locales (links
  to Settings paths and the "Connected to" label are filled in from the
  existing translations, so they always match the UI).

**Why**
- From the user's first install on TrueNAS: adding devices one by one is
  slow; with a backup the wizard should not be needed at all; and a scan
  already knows enough to propose the tree (the router is the gateway, so
  everything else is behind it). The user then only renames and rearranges.
- Vendor data offline: nothing leaves the network (a principle since phase
  2). The IEEE file is the source of truth; the user approved downloading it.
  IEEE answers 418 to browser-like requests, plain clients work.
- Autostart only for the first location: LuNetka can only search the network
  it sits in (or one reachable over VPN); scanning automatically for the
  second location would propose the first location's devices again.
- Switch/AP into the site's places: otherwise a found AP was just another
  device and nothing could be moved under it in the wizard (seen in testing).

**Verified**
- pytest 233 passed (new `tests/test_oui.py`: table, lookup, random MACs,
  vendor types, guess and names); npm test 58 passed (proposal helpers);
  check:i18n clean; build OK.
- In the built-in browser on a scratch instance (port 8471, fresh data dir)
  with a simulated home LAN (real IEEE prefixes, real type guessing; the
  office network was deliberately not scanned): start choice → find devices
  → 9 found and ticked (TP-Link router, Raspberry Pi, Ubiquiti, random MACs as
  phones, Sonos, Samsung TV) → proposal tree with the Ubiquiti AP in the AP
  place → review → saved map drawn. Settings: a new empty location offered
  "Create the map" with the empty-location hint.

**Known limitations**
- Not yet tried on a real network (needs the `:edge` image on the NAS) and
  the backup path was not clicked through in the browser (same API as
  Settings → General, which is tested).
- Switches are usually unmanaged and invisible to a scan; the proposal puts
  everything under the router until the user moves it.
- The wizard does not yet pair tailnet devices with found ones (Settings
  offers it afterwards).

## 2026-12-14 21:04: New README screenshot from the TrueNAS install (`9a78e5c`)

**What changed**
- `docs/map-preview.webp` replaced by the user's screenshot of LuNetka running
  on their TrueNAS (two sites, Tailscale group, measured link speeds,
  `this device`, `away_from_site`); README text under it describes what it
  shows instead of `config.example.yaml`.

**Why**
- The user asked for it: the old image was drawn from the example config and
  showed none of the phase 8 speeds or the presence states.

**Known limitations**
- The screenshot shows real device names and Tailscale (100.x) addresses of
  the user's network; the user chose to publish it.

## 2026-12-14 21:00: LuNetka verified on the user's TrueNAS; phase 3 done (`5b94962`)

**What changed**
- ROADMAP phase 3: every item ticked (GHCR image, verified Custom App YAML,
  Tailscale over the shared socket, healthz, install parameters).
- `linkspeed`: when the host node is not known yet, the host link is tried
  again in the next poll cycle instead of after `HOST_INTERVAL` (5 min); the
  node is now looked up before the (on macOS slow) NIC read.
- README "Updates" no longer promises how TrueNAS offers updates of a custom
  app (not verified yet) and points to `/api/healthz` for the running version.

**Why**
- On the NAS the first host-link read ran before Tailscale had marked the NAS
  as "this device", so for 5 minutes the NIC speed said `host_node_not_found`.

**Verified (on the NAS, TrueNAS 25.10.8, installed by the user via
Install via YAML from `deploy/truenas-custom-app.yaml`)**
- App `lunetka` RUNNING from `ghcr.io/oskar-stierand/lunetka:latest`, host
  network, `/mnt/ssd-data/apps/lunetka:/data`,
  `/mnt/ssd-data/apps/tailscale-socket:/var/run/tailscale`. The package is
  public; TrueNAS pulled it without credentials.
- The Tailscale app's socket storage is a host path; `tailscaled.sock`
  (root, 0666) is in the dataset. Datasets with preset "Apps" need no ACL
  changes (both containers run as root).
- `/api/healthz`: 200, version 0.3.1, 17 nodes polled, `last_poll_age_s`
  15 s. `/api/status`: the NAS is `tailscale_self` (LocalAPI over the socket
  works), tailnet peers direct/relay, LAN devices reachable, the Chalupa
  Tapo `away_from_site` as expected; UPnP found the Archer router
  (192.168.0.1, multicast works on the host network); host NIC `enp2s0`
  1000 Mbit once the host node was known.
- pytest 227 passed (new `test_host_refresh_retries_until_the_host_node_is_known`);
  npm test 53 passed; check:i18n clean; build OK.

**Known limitations**
- Not verified: how TrueNAS offers an update when a new `latest` image is
  published (custom apps report `upgrade_available: false`).
- The app shows no version in TrueNAS ("1.0.0_custom"); use `/api/healthz`.

## 2026-12-14 09:40: Version 0.3.1, the first published image (`7947535`)

**What changed**
- App version 0.3.1; examples in the TrueNAS YAML, compose file and README
  pin `:0.3.1`. Tagged `v0.3.1` → image `0.3.1`, `0.3`, `latest`.

**Why**
- Tag `v0.3.0` (on `04dfcdf`) never produced an image: its tests failed in CI
  (fixed in `18f91f3`). The user chose a new tag over moving a published one,
  so `v0.3.0` stays as a tag without an image.

**Verified**
- The release workflow on main (`18f91f3`) passed the tests and pushed
  `ghcr.io/oskar-stierand/lunetka:edge` for amd64 and arm64.

## 2026-12-14 09:31: Loopback counts as a local network on Linux (`18f91f3`)

**What changed**
- `presence.local_networks()` on Linux adds `127.0.0.0/8` to the networks
  read from `/proc/net/route`.

**Why**
- CI (ubuntu) failed since `489302b`: `test_status_after_poll` and
  `test_api_history_after_poll` poll a device at 127.0.0.1 and expect
  "down", but got "unknown" (`away_from_site`). The loopback route lives in
  the kernel's `local` table, not in `/proc/net/route`, so on Linux LuNetka
  thought it was outside the "network" of 127.0.0.1. macOS `ifconfig` lists
  `lo0`, which is why it passed locally. The failing tests also blocked the
  first image release (the release workflow runs them first).

**Verified**
- Reproduced on the Mac by faking Linux (`sys.platform` + a route table
  without loopback): 2 failed before the fix, passed after. New test
  `test_linux_networks_include_loopback`. pytest 226 passed.

## 2026-12-14 09:24: TrueNAS app: GHCR image, Custom App YAML, Tailscale over the socket (`04dfcdf`)

**What changed**
- `.github/workflows/release.yml`: builds and pushes
  `ghcr.io/oskar-stierand/lunetka` for linux/amd64 + linux/arm64 after the CI
  tests pass (`ci.yml` is now also `workflow_call`). Tag `vX.Y.Z` →
  `X.Y.Z`, `X.Y`, `latest`; push to main (or a manual run) → `edge`. The
  frontend stage builds on the runner's own platform (`$BUILDPLATFORM`), so
  only the Python stage is emulated for arm64. `LUNETKA_VERSION` build arg →
  `/api/healthz` `version`. App version 0.3.0.
- `deploy/truenas-custom-app.yaml` for TrueNAS → Install via YAML: published
  image, host network, `LUNETKA_PORT`, `TZ`, a dataset for `/data`, and the
  Tailscale app's socket directory at `/var/run/tailscale`. README: "Install
  on TrueNAS", a step-by-step guide in the TrueNAS UI; Quick start now uses
  the published image (`docker-compose.yml` has `image:` plus `build: .`).
- Tailscale status is read from tailscaled's **LocalAPI over its unix
  socket** (`GET /localapi/v0/status`, host `local-tailscaled.sock`) before
  any CLI: `TAILSCALE_SOCKET`, then `/var/run/tailscale/tailscaled.sock`,
  `/run/tailscale/tailscaled.sock`. The CLI path is unchanged as a fallback.
  Both have a 10 s timeout (the CLI call had none, so a hung daemon could
  stall the whole poll loop).
- `/api/healthz` returns **503** when a config is loaded but no poll cycle
  finished for 4 × `refresh_seconds` (at least 120 s), counted from start-up
  before the first cycle; it also reports `stale_after_s` and `version`. The
  Docker HEALTHCHECK (`curl -f`) then marks the container unhealthy, which
  TrueNAS shows on the app.

**Why**
- The NAS (TrueNAS 25.10.8, Intel i7-6700) is amd64; arm64 is for
  Raspberry Pi users. Docker does not run on the Mac, and an image copied
  from it would be a shortcut nobody else has, so the image comes from CI.
- The repo is private: the user chose to keep it so and make only the GHCR
  package public, so TrueNAS (and anyone) pulls without credentials. The
  alternative was a registry credential in TrueNAS (Apps → Configuration →
  Container Image Registries) with a `read:packages` token: an extra step no
  other user would have.
- TrueNAS runs Tailscale as a separate app (host network, socket on a tmpfs
  by default). Host networking alone does not help: on Linux the LocalAPI is
  only a unix socket. The official app has a "Tailscale Socket Storage"
  option meant exactly for sharing the node with other apps (host path;
  `TS_SOCKET=/var/run/tailscale/tailscaled.sock`), so the guide uses it.
  Reading the LocalAPI directly instead of shipping the CLI in the image keeps
  the image small and avoids CLI/daemon version skew; the JSON is the same as
  `tailscale status --json`, so `TailscaleCache` did not change.
- Host network is the default in the YAML: LAN search, UPnP multicast, the
  NAS's real NIC speed and `presence` (which reads `/proc/net/route`) all
  need the host's view. In bridge mode `presence` still gives correct states:
  the container's route table shows only the Docker network, but a site is
  "away" only when also nothing there answered, and from the NAS the LAN
  answers through NAT.
- `last_poll_age_s` alone did not make the healthcheck fail; now it does.

**Verified**
- pytest 224 passed (new: LocalAPI against a unix-socket stand-in incl. the
  Host header, missing socket, HTTP error, CLI timeout; healthz stale/fresh/
  setup; the TrueNAS YAML and the release workflow invariants); npm test 53
  passed; check:i18n clean; build OK.
- Not yet verified here: the workflow run on GitHub and the install on the
  NAS (next entry).

**Known limitations**
- Anything that can open the shared socket can control the NAS's Tailscale
  node (TrueNAS says so on the option); LuNetka only reads status.
- TrueNAS needs an existing host path for the socket, so the guide has the
  user create a small dataset for it.

## 2026-12-14 09:02: Correct states when LuNetka runs away from home (`489302b`)

**What changed**
- New `backend/presence.py`, applied in `poll_once` after the Tailscale overlay:
  1. **This machine** (Tailscale "this device", or its address is one of the
     machine's current addresses) is online (`this_host`), even when its
     configured home address is not its address now.
  2. **Tailscale fallback:** a device whose own check failed but that is
     online in the tailnet is pinged on its Tailscale IP; if it answers it is
     online (`via_tailscale`, with that latency).
  3. **Away from a site:** when this machine has no address in any subnet of a
     site's private addresses and no device of the site answered on its home
     address, failed checks there become `unknown` (`away_from_site`). Unknown
     neither raises alerts nor counts as downtime in the history.
- Local networks come from `ifconfig` (macOS) or `/proc/net/route` (Linux);
  when they cannot be read, no site is ever treated as away.
- Three new reason codes in all 12 locales; the map hides the duplicate
  Tailscale line on the card of this machine.

**Why**
- Seen from work: the MacBook running LuNetka showed every home device, the
  router and itself as unreachable, and the TrueNAS as unreachable although
  it answered over Tailscale. With alerts on, leaving home would have sent a
  "down" message for every device. The Tailscale state was only shown as a
  side line and never fed into the device's state.
- The fallback pings the Tailscale IP instead of trusting Tailscale's "online",
  which only means the node talks to the coordination server.
- "Away" needs both conditions: being outside the subnet alone would hide real
  outages of a site reached over a subnet router; nothing answering alone would
  hide a real outage at home.

**Verified**
- pytest 218 passed (8 new in `tests/test_presence.py`, i18n test extended);
  npm test 53 passed; check:i18n clean; build OK.
- On a copy of the user's config from the office network (172.16.202.0/22):
  TrueNAS "reachable via Tailscale · 30.6 ms", MacBook "this device", home
  devices and the Chalupa Tapo "unknown · LuNetka is not in the … network now",
  tailnet devices unchanged.

**Known limitations**
- A site LuNetka never has an address in and whose devices it cannot reach
  (the Tapo at Chalupa) is always "unknown", also from home.
- The Tailscale fallback is a ping only: for a device watched by an HTTP or
  API check it proves the machine is up, not the service.
- On Linux the host node is found only through Tailscale "this device" (the
  route table holds networks, not own addresses); a server does not move, so
  this rarely matters.

## 2026-12-14 08:50: Merge phase 8 optional part (SNMP, TrueNAS, iperf3, traffic flow) into main (`b66a731`)

**What changed**
- Merged `ee1e40f` from branch `claude/phase-8-link-speed-63d799`. Only
  conflict: the top of this changelog (both sides kept).

**Verified**
- After the merge: pytest 210 passed; npm test 53 passed; check:i18n clean;
  build OK.

**Known limitations**
- None of the new sources ran on real hardware: the HP 1410-16G switch has no
  SNMP, LuNetka has no TrueNAS API key and iperf3 is not installed on the
  MacBook. SNMP was tested against a fake agent only.

## 2026-12-13 22:12: Link speed, optional part: SNMP, TrueNAS, iperf3, traffic flow (`ee1e40f`)

**What changed**
- **Switch ports over SNMP** (new `backend/snmp.py`): a minimal SNMP v2c
  client on the standard library (GetRequest / GetNextRequest only, BER
  encode/decode for INTEGER, OCTET STRING, OID, Counter32/64, Gauge32,
  TimeTicks and the v2 exceptions). Config: a node gets `snmp: true` (managed
  switch / router, needs an address) and a link gets `port` (ifName like
  `Gi1/0/5`, ifDescr, or ifIndex). The port is read on the parent if it has
  SNMP, else on the device itself (its uplink port). Every poll cycle:
  ifHighSpeed / ifSpeed → `negotiated` (source `snmp`, params switch + port),
  ifHC In/Out octets (32-bit fallback with wraparound) → `traffic`; port names
  are walked every 10 min. Notes: `snmp_timeout` (also a wrong community:
  agents stay silent), `snmp_error`, `snmp_bad_response`,
  `snmp_port_not_found`, `snmp_port_down`. The community lives in
  `secrets.yaml` (`snmp.community`, env `SNMP_COMMUNITY`, default `public`),
  edited in Settings → Integrations, shown only as "is set".
- **TrueNAS NIC:** for nodes with a TrueNAS monitor, when URL + API key are
  configured, `GET /api/v2.0/interface` every 5 min: the interface carrying the
  node's address (else the first physical one that is up), speed from
  `state.active_media_subtype` ("1000Mb/s Twisted Pair"); bridges and VLANs
  take their member's / parent's speed, a LAGG the sum of its up ports.
  Source `truenas`; `truenas_no_speed` otherwise. TLS verification follows the
  monitor's `verify_tls`.
- **iperf3:** a node gets `iperf3: true` (runs `iperf3 -s`). Logged-in users
  get "Změřit přes iperf3" in the device detail → `POST /api/admin/iperf3/{id}`
  runs `iperf3 -c <address> -J -t 3` both ways (LuNetka → device = its
  download, `-R` = its upload), one run at a time, and stores `measured` with
  source `iperf3`. Reasons `iperf3_missing`, `iperf3_failed`, `iperf3_busy`,
  `iperf3_not_enabled`. The Docker image installs `iperf3`.
- **Several sources per link:** `links.json` is now version 2 and keeps
  `negotiated` and `measured` per source (version 1 files are converted on
  load). The view sends the winner plus `negotiated_all` / `measured_all`:
  capacity by priority snmp > host NIC = TrueNAS > UPnP WAN, measured = the
  newest; traffic snmp > upnp. Notes and traffic are replaced per source. The
  drawer lists every source (others dimmed), with switch · port details.
- **Flow animation by real traffic:** where a link has traffic counters (router
  UPnP, switch port), `flowSeconds` follows the traffic (1000 Mbit/s → 0.35 s,
  1 Mbit/s → 2.45 s, idle → 3.2 s) instead of the capacity. The map reads it
  from the live edges, so it changes without re-placing labels.
- Settings: "Port switche" field under the link (only when the parent or the
  device has SNMP), checkboxes for SNMP and iperf3 (need an address), a hint
  that the link label may leave the speed out; new issue code
  `feature_needs_address`. All strings in 12 locales.

**Why / decisions**
- Own SNMP client instead of `pysnmp` / `easysnmp`: the project avoids
  dependencies where the standard library suffices; IF-MIB needs only GET and
  GETNEXT of a handful of OIDs. GETNEXT (not GETBULK) so v1-style agents work.
- Manual port entry instead of finding ports from MAC tables (BRIDGE-MIB +
  ARP): simpler and predictable; automatic mapping can come later.
- SNMP ranks above the host NIC for capacity: the switch port is the link
  itself, the host NIC may be behind another hop. The manual label still wins
  on the map; the drawer shows both (e.g. "Zadáno 1 Gbit" next to SNMP
  "100 Mbit", which reveals a badly negotiated port).
- iperf3 only on demand and only for admins: it saturates the link for a few
  seconds, which must not happen on every poll or from the public map.

**Verified**
- `.venv/bin/pytest`: 205 passed (15 new in `tests/test_linkspeed_more.py`:
  BER round trip, port lookup, a fake SNMP agent (`tests/snmp_agent.py`) on
  localhost for speed, port down / not found, traffic from counters and a
  wrong community; TrueNAS parsing incl. bridge and LAGG and the refresh with
  a mock API; iperf3 JSON parsing, both directions, endpoint auth and
  `iperf3_not_enabled`; source precedence and v1 migration; SNMP community
  secret).
- The SNMP encoding was checked against net-snmp: `snmpget` / `snmpwalk`
  decode the fake agent's answers (Counter64, Gauge32, STRING) and the agent
  decodes net-snmp's requests.
- Frontend: `npm test` 53 passed (traffic-driven flow, `cleanNode` port /
  SNMP / iperf3); `check:i18n` clean; build OK.
- In the browser on a scratch server (port 8094) with a fake SNMP switch
  standing in for the HP 1410: Tapo's detail shows "Zadáno 1 Gbit", SNMP
  "100 Mbit · HP 1410 16G · Gi5" and its traffic; Home Assistant got
  ↓ 240 / ↑ 20 Mbit/s as simulated; the iperf3 button reports that iperf3 is
  not installed; the port field and SNMP community appear in Settings.

**Known limitations**
- Not run against real hardware: the user's HP 1410-16G is unmanaged (no
  SNMP), no TrueNAS API key is configured in LuNetka, and iperf3 is not
  installed on the MacBook (the iperf3 JSON shape comes from its documented
  output). The TrueNAS field names follow the v2.0 REST API.
- SNMP v2c only (no v3); the agent port is fixed at 161.
- TrueNAS gives no traffic here (its reporting API is not used).
- iperf3 runs from wherever LuNetka runs, so it measures that path, not the
  device's own uplink alone.

## 2026-12-13 22:04: Merge phase 8 (link speed) into main (`0287204`)

**What changed**
- Merged branch `claude/phase-8-link-speed-63d799` (`a10dab0`), built in a
  parallel session. Only conflict: the top of this changelog (both sides
  kept). `README.md` and `ROADMAP.md` merged on their own; the roadmap now
  has phase 8 "Rychlost spojů" and publishing as phase 9.

**Verified**
- After the merge: pytest 195 passed; npm test 51 passed; check:i18n clean;
  build OK.
- On a copy of the user's config (port 8093): the MacBook link label shows
  "5 GHz · 1.1 Gbit" from the host Wi-Fi, the router drawer shows "Spojení k
  Internet" with the manual value first and the note that the router's UPnP
  WAN speed (8.4/4.2 Mbit) is a default and not used; "⏱ Změřit spojení" is
  in the header.

## 2026-12-13 21:59: Link speed (roadmap phase 8) (`a10dab0`)

**What changed**
- New `backend/linkspeed.py`. A *link* is a node's uplink (the tree edge
  parent → node), keyed by the child id. Each link may carry `negotiated`
  (`mbit`, source `host_wifi` / `host_ethernet` / `upnp_wan`), `measured`
  (`down_mbit`, `up_mbit`, source `browser`), `estimate` (`mbit` or a reason,
  source `ping_slope`), `traffic` (`rx_mbit`, `tx_mbit` from router counters,
  memory only) and `notes` (reason codes), every value with `at`. Stored in
  `<DATA_DIR>/links.json`; `Runtime.poll_once` attaches them to
  `/api/status` as `status[id].link` (numbers and codes only). `/api/healthz`
  gets a `linkspeed` block (which node is the host / router, or why not).
  Slow work runs in background tasks started from the poll loop, never awaited
  by it; when a task finishes it re-attaches values to the live status.
- **This machine's link:** default-route interface → wired speed from
  `ifconfig` media (macOS) or `/sys/class/net/<if>/speed` (Linux), Wi-Fi tx
  rate + RSSI from `system_profiler SPAirPortDataType -json` (macOS, ~8 s, so
  every 5 min) or `iw dev <if> link`. Interfaces without a `device` link (veth
  in Docker) give `host_link_virtual` instead of a fake 10 Gbit. The host node
  is the one Tailscale reports as "this device", else the one whose address is
  this machine's.
- **Router WAN over UPnP IGD:** M-SEARCH for InternetGatewayDevice (multicast
  plus unicast to every router address in the config, which also works from a
  Docker bridge network), WANCommonInterfaceConfig control URL from the
  description, then read-only SOAP `GetCommonLinkProperties`,
  `GetTotalBytesReceived/Sent` each poll cycle. Byte counters → traffic, with
  32-bit wraparound handled. Attached to the uplink of the node with the
  router's address. No router → note `upnp_not_found` (search again every
  10 min).
- **Browser speed test:** public endpoints `GET /api/speedtest/whoami`,
  `POST /api/speedtest` (token), `GET …/{token}/down` (random bytes),
  `POST …/{token}/up` (timed by the server), `POST …/{token}/done`.
  Caps (`backend/speedtest.py`): 2 tests at a time, one start per address per
  10 s, token TTL 60 s, 1 GB download / 300 MB upload per test, 8 s per
  download stream, 15 s per upload; POSTs need the `X-LuNetka` header. The
  result is stored at the node whose address (or Tailscale address, or
  resolved host name) is the browser's address. A browser on the LuNetka
  machine itself (loopback, own address, or the host node's other addresses)
  only measures loopback: shown, not stored.
- **Ping estimate:** for ICMP-ping-monitored nodes (not the host), every
  30 min (first run 60 s after start, fresh stored estimates are not redone):
  5 pings × 7 payload sizes (16–1472 B, no fragmentation), minimum RTT per
  size, least-squares slope → `2 × 8 / slope` bit/s. Gives `estimate_too_fast`
  when the whole size range adds < 50 µs (≳ 470 Mbit), `estimate_noisy` when
  the fit is poor (R² < 0.5), `estimate_no_reply`.
- Frontend: `lib/linkspeed.js` builds the line label; the map merges values
  into tree edges (`withLinkLabels`) and re-places labels when their text
  changes. Drawer: new `LinkInfo.svelte` section "Spojení k …" with the manual
  value, link rate (source, PHY, RSSI), measured ↓/↑, ping estimate or its
  reason, router traffic, notes, all with relative times
  (`Intl.RelativeTimeFormat`). Header: "⏱ Změřit spojení" opens a panel with
  `SpeedTest.svelte` (also in the drawer of the device that is this browser).
  `flowSeconds` prefers `edge.speed` (the resolved speed) over parsing the label.
  All new strings in all 12 locales; new reason codes under `reason.*`.
- ROADMAP: new "Fáze 8: Rychlost spojů" (4 items done); publishing is now phase 9.
  README: feature + architecture lines.

**Why / decisions**
- Precedence: the manual label always wins. Automatic values only add what
  it does not say: a capacity when the label has no speed ("5 GHz" →
  "5 GHz · 1.2 Gbit"), the measured download after it ("1 Gbit · naměřeno
  612 Mbit"), and the ping estimate only when nothing else says anything
  about speed ("≈ 90 Mbit"). The drawer shows every value with its source so
  the user can compare.
- `links.json`, not `config.yaml` (runtime data must not rewrite what the user
  wrote) and not `history.sqlite` (a handful of latest values per node, no
  series; a JSON file is enough and easy to inspect/delete).
- The Archer AX10 (MiniUPnPd 1.8) answers UPnP IGD and its byte counters work,
  but it reports the WAN rate as 8388608/4194304 bit/s, MiniUPnPd's default.
  Known default pairs, and any rate lower than traffic actually seen, are
  marked `upnp_rate_unreliable` and never used as capacity; the traffic still is.
- Download speed is timed by the browser (only it knows when bytes arrive),
  but the server accepts no more bytes than it sent for that token; upload
  speed is timed by the server. Both exclude the first chunk (start-up).
  A spoofed result on a home LAN only changes a number on the map, so no
  admin login is required (the feature is for every device's browser).
- Ping slope instead of packet-pair or iperf: no root, no extra binary, works
  for any pingable device. It is labelled "≈ orientační odhad, jen pro
  porovnání" everywhere and never overrides negotiated or measured values.

**Verified**
- `.venv/bin/pytest`: 190 passed (30 new in `tests/test_linkspeed.py`, 1 in `test_i18n.py`:
  ifconfig / system_profiler / iw / route / ping parsers on fixtures, host
  link detection with a fake runner, IGD description + SOAP responses captured
  from the real Archer AX10, counter wraparound, default-rate detection,
  ping-slope estimator on synthetic data, speed-test caps (concurrency,
  cooldown, byte and time limits, other client's token), API end to end incl.
  CSRF, loopback not stored, `status[id].link`). `test_i18n.py` also checks
  the new reason codes and sources.
- Frontend: `npm test` 51 passed (new `tests/linkspeed.test.js`: formatting,
  precedence, flow speed, edge merging, relative time, upload sizing);
  `npm run check:i18n` clean; `npm run build` OK.
- Live on a scratch data dir (copy of the real config, port 8094) on the
  user's MacBook: host link = Wi-Fi 802.11ax ~1–1.2 Gbit, −50 dBm, attached to
  "MacBook Pro" via Tailscale self; the Archer AX10 found by multicast and
  unicast M-SEARCH, traffic ~1–4 Mbit/s, rate flagged unreliable; browser test
  from the same Mac gave loopback ~38/22 Gbit/s and was correctly not stored;
  a measured value shows as "1 Gbit · naměřeno 612 Mbit" on the map.

**Known limitations**
- Ping estimates from a Wi-Fi host are useless in practice (every node came
  out `estimate_too_fast` / `estimate_noisy`: Wi-Fi power save and jitter are
  larger than the serialization delay). From a wired host they can tell slow
  links (≤ ~300 Mbit) apart. Devices that rate-limit or deprioritise ICMP,
  switches (store-and-forward adds per-hop delay, so the estimate is lower
  than the slowest link) and Wi-Fi aggregation all distort it.
- The browser test is attributed by the client address as the server sees it:
  behind a reverse proxy or Docker port mapping with NAT, the address may be
  the proxy's (no `X-Forwarded-For` is trusted). It was not run from another
  device in this session (only from the LuNetka machine itself).
- UPnP from Docker needs the router to answer unicast M-SEARCH (the AX10 does);
  routers with UPnP off show `upnp_not_found` on the router's link.
- On TrueNAS in Docker the host link is `host_link_virtual`; the NAS NIC speed
  via the TrueNAS API is a later roadmap item, as are SNMP, iperf3 and flow
  animation driven by real traffic.

## 2026-12-13 21:58: Changelog for the port/subpath merge (`ade5623`)

**What changed**
- Records merge commit `87fe5e8`, which brought branch
  `claude/port-and-subpath-80bf82` (`d998984`, built in a parallel session)
  into main without conflicts: `LUNETKA_PORT` / `LUNETKA_HOST`, default port
  8467 instead of 8080 for Docker, relative asset URLs so LuNetka works under a
  subpath behind a reverse proxy. The merge commit itself was pushed without
  its changelog entry because the script that writes it failed; this commit
  adds it.

**Verified**
- After the merge: pytest 164 passed; npm test 43 passed; check:i18n clean;
  build OK. The built `index.html` uses only relative URLs.
- `test_built_index_has_no_absolute_urls` reads `frontend/dist`, so it fails
  until the frontend is rebuilt after pulling this change.

## 2026-12-13 21:53: Configurable port (default 8467) and subpath behind a reverse proxy (`d998984`)

**What changed**
- `Dockerfile`: the listen port and bind address come from `LUNETKA_PORT`
  (default **8467**) and `LUNETKA_HOST` (default `0.0.0.0`). `CMD` is now shell
  form, `exec uvicorn ... --host "$LUNETKA_HOST" --port "$LUNETKA_PORT"` (`exec`
  keeps uvicorn as PID 1 so it gets SIGTERM directly); the `HEALTHCHECK` curls
  `127.0.0.1:${LUNETKA_PORT}`; `EXPOSE 8467`. No entrypoint script, no new
  packages.
- `docker-compose.yml`: `8467:8467` and `LUNETKA_PORT` in `environment:`; the
  host-network comment says the port is set with `LUNETKA_PORT` there.
- `frontend/vite.config.js`: `base: './'`, so every URL in the built
  `index.html` (script, CSS, favicon) is relative. Dev proxy default
  (`LUNETKA_API`) is now `http://127.0.0.1:8467`.
- `frontend/index.html`: a one-line inline script adds the trailing slash when
  the page is opened as `/lunetka` (otherwise relative URLs resolve against `/`).
- README: new "Port" and "Behind a reverse proxy (also under a subpath)"
  sections (Caddy, Nginx / Nginx Proxy Manager, Traefik, Tailscale Serve
  `--set-path /lunetka`, a TrueNAS note, cookie/`FORWARDED_ALLOW_IPS` notes);
  quick start and development use 8467 and explain `LUNETKA_API`.
- ROADMAP phase 3: the "port" install parameter just sets `LUNETKA_PORT`; port
  and subpath items ticked.
- New `tests/test_packaging.py`: Dockerfile/compose/vite use the env port and
  the new default, the API client uses relative URLs, a built `index.html` has
  no absolute `src`/`href`, and login works with a stripped prefix (cookie
  path `/`, `SameSite=Strict`, `HttpOnly`).

**Why / decisions**
- Discovery needs `network_mode: host`, where Docker port mapping does not
  exist, so the port must be configurable inside the image or LuNetka collides
  with whatever else owns 8080 on the NAS.
- Why 8467: 8080 is the default of qBittorrent, many web UIs and every
  "alt HTTP" setup. 8467 has no IANA registration (checked 2026-12-13) and is
  not the default of common homelab apps (Home Assistant 8123, Portainer
  9000/9443, Proxmox 8006, Jellyfin 8096/8920, Plex 32400, Grafana 3000,
  Prometheus 9090, Syncthing 8384, Uptime Kuma 3001, *arr 7878/8989/9696/8686,
  Synology 5000/5001, Maltrail 8338, n8n 5678, Homarr 7575, Netdata 19999).
  It is below the Linux ephemeral range (32768+) and outside the 30000+ ports
  TrueNAS catalog apps get by default. Alternatives: 8585 (unregistered but a
  common "another web UI" pick), 6868 and 4747 (IANA-registered), the
  phone-keypad "LUNE" 5863 (registered, and in the VNC 5800–5900 neighbourhood).
- Existing users keep their address with `LUNETKA_PORT=8080`. The user's own
  local `uvicorn --port 8080` is unaffected (an explicit `--port` wins).
- Subpath: relative URLs instead of a configurable base path / FastAPI
  `root_path`, so one build works at the root and under any prefix with no
  setting. The backend needs nothing: API paths, the cookie (path `/`), the
  `X-LuNetka` header, the export download (`api/admin/config/export`) and hash
  routes were already prefix-agnostic. The only breakage was Vite's default
  `base: '/'`, which wrote `/assets/...` and `/favicon.svg` into `index.html`
  (blank page under a subpath).

**Verified**
- End to end in the built-in browser through a throwaway stdlib proxy on
  :8096 that strips `/lunetka` (LuNetka on :8095, a copy of the config in a
  scratch directory): `/lunetka` → `/lunetka/` redirect, map, first-run admin
  password, Settings, saving a change (title), config export (200,
  `Content-Disposition` attachment), device detail with history, reload on
  `#/settings`, logout. All 17 requests went under `/lunetka/` and returned 200.
- The Dockerfile `CMD` line and healthcheck run through `sh` with
  `LUNETKA_PORT=8095`: uvicorn listened on 8095 as the exec'd process, the
  healthcheck passed, and failed (exit 1) for a wrong port.
- pytest 164 passed (5 new); npm test 43 passed; check:i18n clean in all
  locales; build OK.

**Not verified / limitations**
- The Docker image was not built (Docker daemon not running here), so
  `LUNETKA_PORT` was not checked inside a real container; CI builds the image.
- Caddy / Nginx Proxy Manager / Traefik / Tailscale Serve snippets are written
  from their docs, not run; nor on the user's TrueNAS.
- Two LuNetka instances under different subpaths of one host share the cookie
  name (path `/`).

## 2026-12-13 21:36: Merge phase 4 (alerts) into main (`2d9e303`)

**What changed**
- Merged branch `claude/phase-4-alerts-659993` (`9a2bdac`), built in a
  parallel session. Phase 4 was committed from this session because the
  phase 4 session's permission check would not take the user's approval
  relayed through another session.
- Conflicts: the top of this changelog (all entries kept) and
  `Runtime.__init__` in `backend/main.py`, where both branches added one
  attribute (`self.history`, `self.alerts`); both kept. In `poll_once` the
  two hooks merged cleanly: alerts observe the cycle, then history records it.

**Verified**
- After the merge: pytest 159 passed; npm test 43 passed; check:i18n clean
  in all locales; build OK.

## 2026-12-13 21:35: Merge phase 5 (history) into main (`aba4535`)

**What changed**
- Merged branch `claude/phase-5-history-e27aa1` (`25096f4`), built in a
  parallel session. The only conflict was the top of this changelog; both
  entries are kept.

**Verified**
- After the merge: pytest 136 passed; npm test 38 passed; check:i18n clean in
  all locales; build OK.

## 2026-12-13 21:33: Alerts (roadmap phase 4) (`9a2bdac`)

**What changed**
- New `backend/alerts.py`: a `Tracker` state machine, message rendering and four
  channels (ntfy, Telegram, Home Assistant notify service, generic JSON webhook).
  `Runtime.poll_once` calls it with one line, `await self.alerts.observe(cfg, status)`,
  right after `self.status = status`; sending runs in background tasks so a slow
  channel never delays polling, and any error is logged, never raised.
- Config v2 gets an optional `alerts` section (`AlertSettings` in `schema.py`):
  `channels` (empty = off), `failures` (default 3, 1–20), `recovery` (default on),
  `exclude` (device ids that never alert), `language`, `ha_service`, `verify_tls`.
  Old configs load unchanged and `dump_config` leaves the section out while it
  has default values. New issue code `alert_ha_service_missing`.
- `secrets.yaml` gets an `alerts` key: ntfy topic URL + optional token, Telegram
  bot token + chat id, webhook URL. `GET /api/admin/secrets` shows the ntfy URL and
  the chat id (the user needs them), only "is set" for tokens, and only the origin
  of the webhook URL (Discord/Slack-style webhook URLs are credentials themselves).
  `PUT` keeps the existing rule: missing/null keeps a value, "" clears it.
- `POST /api/admin/alerts/test` sends a test message to one channel, using the
  unsaved form values (settings and typed secrets) over the stored ones. Results
  are status-like codes: `alert_sent`, `alert_not_configured`, `alert_unreachable`,
  `alert_unauthorized`, `alert_rejected`.
- Settings has a new **Alerts** tab (`AlertsForm.svelte`, helpers in
  `lib/alerts.js`): rules, message language, one box per channel with a
  "Send test" button, and checkboxes for which monitored devices alert. All
  strings in all 12 locales. `TestButton` got an optional `label`.

**Why / decisions**
- Tolerance: a device is down only after N failed checks in a row; one good check
  resets the counter (so flapping does not alert). `unknown` results (integration
  not configured, Tailscale CLI missing, poll error) are "no information": they
  neither count nor reset, so an HA outage does not turn into device alerts.
- No alert storm: the first time a device is seen (startup, new device, or its
  monitor/address/Tailscale name changed in a config save) its state is only a
  baseline. A device already down at that point stays silent, and so does its
  recovery (its outage was never announced). Unchanged devices keep their counters
  across config saves, so saving Settings does not reset a pending alert.
- Everything that changed in one poll cycle goes out as at most two messages per
  channel ("3 devices are down: …"), so a dead switch is one push, not ten.
- Message text: the backend still sends only codes to the browser, but a push
  must be text. Chosen: the backend renders it from a small per-language table
  (`alerts.TEXTS`, 7 strings × 12 languages) in `alerts.language`, defaulting to the
  map's default language. Rejected: reading the frontend locale JSON (the Docker
  image ships only `frontend/dist`), and sending codes to channels (phones cannot
  translate). `tests/test_alerts.py` checks every language has every template with
  the same placeholders. Durations are compact and language-neutral (`3 h 5 min`).
- ntfy is published as JSON to the server root (not with `Title` headers), so
  non-ASCII titles work. HA reuses the Integrations URL/token; only the notify
  service name is new (`notify.` prefix optional).
- Which devices alert is an `exclude` list, so newly added devices alert by default;
  unknown ids are ignored (and dropped by the UI on save) instead of being a
  validation error, so deleting a device needs no extra step.

**Verified**
- `.venv/bin/pytest` (152 passed, 23 new in `tests/test_alerts.py`: tolerance,
  flapping, unknown, startup baseline, recovery on/off, excluded/static devices,
  config change, grouping and duration, languages, schema, channel payloads and
  errors with `httpx.MockTransport`, secrets masking/merging, test endpoint).
- Frontend: `npm test` (new `tests/alerts.test.js`), `npm run check:i18n`, `npm run build`.
- End to end on a scratch data dir (port 8091) with a local fake HTTP receiver
  standing in for ntfy and the webhook: no message at startup, one "down" after
  2 failed checks, one "back online" after recovery, Czech text.

**Known limitations**
- Alert state lives in memory: after a restart every device starts from a new
  baseline (a device that went down just before a restart is not announced).
- No repeat reminders, quiet hours or per-channel device selection.
- A failed delivery is logged (and kept in `Alerts.last`) but not retried or shown
  in the UI.
- The Telegram/ntfy/HA/webhook payloads were checked against mocks and their
  documented APIs, not against the real services.
## 2026-12-13 21:30: Status history, sparklines and availability (phase 5) (`25096f4`)

**What changed**
- New `backend/history.py`: every poll cycle stores each node's state and
  latency in `<DATA_DIR>/history.sqlite` (standard-library `sqlite3`, WAL).
  Two tables keyed by a small integer per node id: `samples` (one row per node
  per cycle, kept 7 days) and `hourly` (online / down / unknown counts,
  latency sum, count and maximum per node per hour, kept 90 days). Pruning
  runs about once an hour on the writer thread, followed by an incremental
  vacuum, so the file does not grow forever.
- `Runtime` gets `self.history`; `poll_once` has one new line,
  `self.history.record(status, self.last_poll)`, which only queues the write
  on a single background thread. The app's shutdown closes it.
- New public endpoint `GET /api/history/{node_id}?range=24h|7d|30d`: buckets
  (`t`, `up`, `down`, `unknown`, `lat`, `lat_max`), `start`/`end`/`bucket_s`,
  average and maximum latency, and availability for all three ranges.
  404 for a node that is not in the current config, 400 for another range.
  Numbers only, no UI text.
- Node detail drawer: new `NodeHistory.svelte` (shown for devices with a
  check): 24 h / 7 d / 30 d switch, availability for each range, an inline
  SVG sparkline of latency over a state strip (green online, red down,
  faded red partly down, amber unknown), and a hover readout with time, state
  and latency. Refreshes every minute while open. Pure geometry in
  `frontend/src/lib/history.js`. New `history.*` strings in all 12 locales.
- README: history in the feature list and the architecture sketch.
- `ROADMAP.md`: phase 5 storage, sparklines and "Mapa i na mobilu" ticked.

**Why**
- Hourly aggregates are updated on every write (an upsert) instead of by a
  separate downsampling job: the cost per cycle is the same small
  transaction, the 7 d / 30 d views and their availability never scan raw
  samples, and there is no job to miss after a restart.
- Integer node keys and `WITHOUT ROWID` tables keep rows small (about 12 bytes
  per sample in a test: 12 devices, 30 days of synthetic data = 1.7 MB). With
  the default 30 s refresh, 50 devices make about 1 M raw rows for 7 days.
- One writer thread (not `asyncio.to_thread` per cycle) keeps writes in order
  and lets the writer keep one connection; readers open their own (WAL lets
  them run beside it). A failing disk is logged once and never stops polling.
- Availability = online / (online + down). "unknown" (for example an
  integration that is not configured) is left out, so it neither helps nor
  hurts. Static nodes (no check) are not recorded.
- Rename keeps history (it is keyed by id); a new id starts a new history; a
  deleted node is not served and its rows age out with the retention. The
  endpoint is public like `/api/status`, because the map is public.
- The 24 h view comes from raw samples (12 min buckets); 7 d from hourly rows
  (1 h buckets); 30 d from hourly rows (6 h buckets). About 120 to 170 points
  each, enough for a 290 px sparkline.
- "Mapa i na mobilu": checked at 375 px — no horizontal overflow
  (`scrollWidth` = 375), the map, header and drawer (with the new history) fit.
  The `min-width: 1560px` in the roadmap text is gone from the code.

**Verified**
- `pytest` (new `tests/test_history.py`: recording, hourly aggregation,
  static skipped, 24 h / 7 d / 30 d series, uptime math, retention and
  pruning, write errors, the API after a real poll, 404/400), `npm test`
  (new `tests/history.test.js`: bucket state, sparkline path with gaps,
  bars, hover lookup, percent format), `npm run check:i18n`, `npm run build`.
- In a browser against a scratch data directory with 30 days of synthetic
  history plus live polling: drawer at 1300 px and 375 px, range switch,
  hover readout, Czech number format.

**Known limitations**
- 7 d / 30 d availability counts whole hours starting inside the range, so
  the window can be up to an hour shorter than exact.
- Retention (7 / 90 days) is fixed in code, not configurable in Settings.
- `/metrics` for Prometheus and the SNMP poller were not done (still
  unticked).
## 2026-12-13 21:30: Hover lights the whole path to the top (`4dc0144`)

**What changed**
- Hovering a device now lights its direct links plus every device and line on
  the way up its tree to the top (usually the internet uplink). Before, only
  direct neighbours lit up, so the Internet node two hops away stayed dimmed.
- New pure helper `litPath` in `frontend/src/lib/path.js` (walks the parent
  chain, guarded against cycles), used by `TopologyMap.svelte` for node and
  line classes. Tests in `frontend/tests/path.test.js`.

**Why**
- The user wants the hover to show the full path the traffic takes. Siblings
  under the same router stay dimmed: traffic does not pass through them.

**Verified**
- npm test 32 passed; build OK.
- On the user's live map (read-only hover): MacBook Pro lights Internet,
  Archer AX10, itself and Tailscale; everything else is dimmed.

## 2026-12-13 21:11: Roadmap phase for a macOS app (`aa5930e`)

**What changed**
- `ROADMAP.md` has a new phase 7, macOS app. Publishing moves to phase 8.
  The phase covers a menu-bar app with a bundled backend, data in
  `~/Library/Application Support/LuNetka`, macOS local-network permission,
  the Tailscale CLI from Tailscale.app, a choice of who can see the map, and
  a signed, notarized `.dmg` with automatic updates.

**Why**
- The user wants LuNetka to be installable without GitHub, a terminal or
  Docker, not only on TrueNAS. Docker and the TrueNAS app stay.
- Signing and notarization need the Apple Developer Program (99 USD a year);
  without them macOS warns about or blocks the app.
- Left open: a Swift wrapper (more native) or pure Python (less code in a
  second language). It can be decided when the phase starts.

**Verified**
- Documentation only; no code changed.

## 2026-12-13 20:44: Roadmap phase for an AI assistant (`ef7e435`)

**What changed**
- `ROADMAP.md` has a new phase 6, AI assistant. Publishing moves to phase 7.
  The phase plans four steps: a read-only assistant, configuration changes
  proposed as unsaved changes for the user to confirm, a network review on
  request, and summaries over time (after the alerts and history phases).

**Why**
- The user wants an assistant for configuration, optimisation and monitoring.
  LuNetka already holds the data it needs, so the plan builds on that.
- Decisions recorded with it: the tool loop runs in the LuNetka backend, so
  every change can wait for confirmation; it is off until the user enters an
  API key; whoever's key it is pays (a Claude Console account, not a claude.ai
  subscription); device names from discovery are untrusted input (prompt
  injection); AI answers are free text, a deliberate exception to "the backend
  sends codes".

**Verified**
- Documentation only; no code changed.

## 2026-12-13 12:39: Ten more languages (`b531635`)

**What changed**
- New UI languages: German, Spanish, French, Italian, Hungarian, Norwegian
  (bokmål, `nb`), Polish, Finnish, Japanese and Simplified Chinese. Each is a
  full translation of `en.json` in `frontend/src/locales/<code>.json`.
- `i18n.svelte.js` registers them; each language is listed under its own name
  (Deutsch, 日本語, 中文（简体）…). Browser tags `no` and `nn` map to `nb`.
- `backend/schema.py` `LANGUAGES` lists all 12 codes, so any of them can be the
  default language in Settings.
- `scripts/check-i18n.js` now also reports strings whose `{placeholders}`
  differ from English, and exits 1 on any difference.
- `test_unknown_language_rejected` uses `xx`, because `de` is now supported.

**Why**
- The user asked for the common languages. The i18n layer was already generic
  (one JSON catalog per language), so adding languages needed no new mechanism.
- Ten new hand-written catalogs make a broken placeholder (e.g. a translated
  `{count}`) likely; it would show as raw text, so the check guards it.
- Norwegian is bokmål, the written standard most people use; Chinese is
  Simplified (mainland). Traditional Chinese or nynorsk could be added later.
- Brand names (Tailscale, Home Assistant, TrueNAS, LuNetka) stay untranslated.

**Verified**
- `check:i18n`: 0 missing, 0 extra, 0 placeholder mismatches in all 11 locales.
- pytest 129 passed; npm test 29 passed; build OK.
- In the browser, switching to Japanese and German translates the map and the
  header layout holds.

**Known limitations**
- The translations were not reviewed by native speakers; some wording may feel
  machine-like.

## 2026-12-13 12:25: Children arranged in an arc around their parent (`12b30bb`)

**What:**
- `flow.arcOffsets(parent, children)` (pure, tested): for three or more
  children in one row below their parent, a vertical offset per child so they
  sit on a half-ellipse around the parent's lower half. Vertical radius =
  max(row distance, min(0.32 × half the row's width, row distance + 150 px)):
  outer children are lifted towards the parent's height, the middle ones are
  lowered so a wide row still gets a visible arc.
- `TopologyMap.arrange()` (called at the start of every `measure()`): per
  location and row, groups the children by parent and applies the offsets as
  the cards' CSS `translate`. Lifts never go into another card (12 px margin,
  siblings already placed included) or above the location's heading; they are
  reduced in 4 px steps until free. The row gets `margin-bottom` equal to its
  largest lowering, so the arc stays inside the location box. Positions are read
  with `offsetLeft/Top` (`layoutBox`), which ignore `translate`, so the
  arrangement is stable between measurements; `translate` is excluded from the
  card transition because lines are measured right after it is set. Lines,
  labels and the flow follow, as they are measured from the DOM.
- Not applied to a row that wraps (a location narrowed into a grid), on phones,
  or to parents with fewer than three children.

**Why:** user request: devices plugged into a router or switch should
surround it in a 180° arc on its lower half when the location is wide enough,
instead of one long flat row with long shallow lines to the outer devices. A
first version only lifted the outer children; on a wide row (row distance
~130 px, row ~1300 px wide) that was a flat line with the outer cards jumping
up, so the middle is lowered too.

**Verified:** `npm test` 29 passed (`arcOffsets`: symmetric, middle lowered,
outer lifted, never above the parent, no extra depth on a narrow row, fewer
than three children flat); pytest 129; check:i18n; build. On a copy of the
user's config without location widths at 2000 px: Doma's seven devices form the
arc (Samsung TV and MacBook lifted 8 px, the middle lowered up to 100 px), no
card over another, no label over a card, every card inside its location. Phone
(375 px): no offsets, no extra margins.

**Known limitations:** the user's Doma currently has a width that wraps the
last device into a second row, so it keeps the grid until widened or reset to
automatic. The arc is per parent and row; very crowded locations get smaller
lifts where cards would collide.

## 2026-12-13 12:20: Logo and header, resizable locations, labels without overlaps (`e5a5822`)

**What:**
- **Logo** (`components/Logo.svelte`, `public/favicon.svg`, linked in
  `index.html`): a crescent moon (Luna) with three linked network nodes in its
  bite, gradient blue → violet (the map's cable and Tailscale colours). Also the
  browser tab icon (there was none, `/favicon.ico` was a 404).
- **Header** (`Header.svelte`): a three-column grid. Left: logo, wordmark
  "Lu**Neta**" ("Neta" in the gradient) and the claim (`app.claim`, "live network
  topology and monitoring" / "živá mapa a monitoring sítě"; replaces the unused
  `app.tagline`). Centre: the network's name (`config.title`, now the `h1`).
  Right: live state, Settings, language. Phone (≤ 760 px): brand and controls
  on the first row, the name centred below; claim and time hidden.
- **Resizable locations**: new optional `Site.width` (px, 200–4000). A grip on
  the right edge of each location (logged-in only, desktop only) changes the
  width by dragging (×2 of the pointer move, as the boxes are centred, so the
  edge follows the pointer), arrow keys (Shift = bigger steps), double-click =
  automatic. With a width the rows wrap into a grid (`.tree.fixed .level`).
  Saved on release through `PUT /api/admin/sites/{id}/width {width|null}`
  (clamped, validated, written like a config save); the view carries `width`.
  Lines are re-measured when a width changes (cards that only move do not
  trigger the ResizeObserver). On phones the width is ignored.
- **Labels without overlaps** (`flow.placeLabel`, `TopologyMap.placeLabels`,
  replaces the compact-only `spreadLabels`): after each measurement every label
  keeps its preferred point if it does not cover a card, a location heading or a
  label placed before it; otherwise it slides along its own line to the nearest
  free spot; on a line too short for that it shifts sideways. Tree links are
  placed first, lines between trees (Tailscale) after, as they have more room.
  In wrapped rows the label of a link to the second row goes just above the
  child (as in the compact layout).

**Why:** user feedback on the dashboard. The "Doma" location was too wide;
locations should be narrowed and their devices flow into a grid. The dashboard
needed a brand (logo top left, claim) with the network name in the middle. After
narrowing, the Tailscale IP labels of the home devices piled up on the bottom
edge of the location, over cards and the "Tailscale" heading. The width lives
in the config (not localStorage) so every viewer sees the same layout.

**Verified:** pytest 129 passed (site width API: auth, saved, clamped, reset,
unknown site); `npm test` 28 passed (`placeLabel`: free spot, slide along the
line, sideways fallback); check:i18n; build. On a copy of the user's config:
dragging Doma to 814 px wraps it into 4 + 3, the width survives a reload, lines
in Chalupa follow. On the user's map at 1600 px and 375 px: 18 labels, none over
another label, a card or a heading. Phone header checked at 375 px.

**Known limitations:** the grip only changes the width; the order of locations
and the height are automatic. Label placement is greedy: in a very crowded spot
with no free place a label keeps its preferred point.

## 2026-12-13 12:03: Device type for streaming boxes (Apple TV…) (`14fcdb4`)

**What:** new node type `streamer` ("Streaming box (Apple TV…)" /
"Multimediální box (Apple TV…)") after `tv`, in the device form and the wizard.
Icon: a low rounded box with "tv" on it, the shape of the Apple TV box.
`guess_type` now checks streaming boxes before TVs: Apple TV, Chromecast, Roku,
Fire TV and Nvidia Shield → `streamer`; TV sets (DLNA renderer, Samsung/Tizen,
LG webOS, Bravia, Android TV, port 8001) stay `tv`.

**Why:** the user asked for an Apple TV icon next to the TV one. An Apple TV
is not a TV set, so it gets its own type rather than a special case by name.
The Apple logo was deliberately not used: it is Apple's trademark and its
guidelines do not allow it in third-party apps; the device shape plus "tv"
reads as Apple TV without it.

**Verified:** pytest 128 passed (Apple TV and Chromecast → streamer); `npm test`
27; check:i18n; build; icon checked visually next to the TV and desktop icons.

**Known limitations:** existing devices keep their type; the user's Apple TV
has to be switched by hand.

## 2026-12-13 11:57: Flow inside the line, passive unreachable devices, HA entity picker, TV type (`a48d61d`)

**What:**
- **Data flow inside the line** (`TopologyMap.svelte`): the two flow lanes
  1.6 px either side of the line are gone; both directions now run on the line
  itself, thinner than it (1.5 px vs 2.2 px). Downlink (parent → device, the
  path drawn from `a` to `b`) is yellow `#ffd84a`, uplink ochre `#c98a2e`,
  half a period apart so the dots do not overlap.
- **Unreachable devices look passive** (`.node.off`, `status.state === 'down'`):
  darker opaque background (lines must not show through), faint border, no
  shadow, contents greyed and at 45 % (the red status dot stays visible). Full
  look again on hover/focus/highlight; still clickable to open the detail and
  edit. Lines to them are faint too (`.edge.off`), and carry no flow anyway.
- **Check validation in the device form** (`editing.js monitorProblem`,
  `DeviceForm.svelte`, `MonitorFields.svelte`): "Done" is blocked for a Home
  Assistant check without an entity and an HTTP check without a URL, with the
  field marked and a message. Before, the empty entity was dropped by
  `cleanMonitor` and saving answered the raw pydantic text "Invalid value: Field
  required (nodes.16.monitor.home_assistant.entity)".
- **Readable missing-value issue** (`schema._pydantic_issues`): pydantic's
  `missing` errors become `field_required {node, field}` with the device's name
  (looked up in the raw data by index) instead of `invalid_field` with the path.
- **Home Assistant entity picker**: `GET /api/admin/integrations/home_assistant/entities`
  lists `/api/states` of the connected HA (`{id, name, state}`, sorted) with the
  stored credentials, or `{available: false, reason}` (`integration_not_configured`,
  `_unreachable`, `_unauthorized`, `http_status`). The entity field offers them
  via a `<datalist>` and shows the picked entity's name and current state; when
  listing fails it says why and the ID can still be typed.
- **New device type `tv`** ("TV / media player", "Televize / multimédia") with
  its own icon, in the device form and the wizard. `guess_type` recognises TVs
  and streaming boxes (DLNA MediaRenderer, "[TV]", Samsung/Tizen, LG webOS, Sony
  Bravia, Android TV, Apple TV, Chromecast, Roku, Fire TV, or port 8001 — now
  probed — Samsung's remote API), checked before the phone guesses so
  "Android TV" is not a phone.

**Why:** user feedback on the live map and settings. The flow lanes beside
the line looked like the line had widened and white was too harsh; direction
colours make up/down readable. Unreachable devices drew as much attention as
working ones. The HA error came from a device added with an HA check but no
entity: the form must say what is missing before saving, and typing entity IDs
by heart is impractical, hence the picker. A TV type was requested; the user's
map has a Samsung TV and an Apple TV that were "other".

**Verified:** pytest 127 passed (new: `field_required` naming the device, HA
entities API incl. not configured, TV guesses; the old expectations "missing URL
→ invalid_field" and "[TV] Samsung → other" updated); `npm test` 27 passed
(`monitorProblem`); check:i18n; build. On the user's running map: yellow/ochre
dots inside the lines; Samsung TV, OFFICE-PC, GAMING-PC passive and full again on
hover. On a copy of the config: "Done" with an empty entity stays open with
the message, the entity field says HA is not configured.

**Known limitations:** the user's LuNetka has no Home Assistant credentials yet
(Settings → Integrations), so the picker shows "not configured" until they are
set. Existing devices keep their type; the Samsung TV and Apple TV have to be
switched to TV by hand.

## 2026-12-13 11:33: Map: link labels in the gaps, animated data flow (`35016b7`)

**What:**
- `frontend/src/lib/flow.js` (new, pure, tested in `tests/flow.test.js`):
  - `labelPoint(p, q)`: where a line's label goes. With one card above the
    other, the middle of the vertical gap between them, on the line; side by
    side, the middle of the visible part between the cards; overlapping cards,
    the plain midpoint.
  - `speedMbit(label)`: link speed from its label ("1Gbit", "100 Mbit",
    "1 Gbitt", "2,5 Gb/s"). A unit with "bit"/"bps" is required, so the Wi-Fi
    band label "5g" is not read as 5 Gbit.
  - `flowSeconds(edge)`: one dash period of the animation, on a log scale of the
    speed (1 Gbit 0.45 s, 100 Mbit 1.3 s, clamped 0.35–2.4 s); without a speed:
    Wi-Fi 0.8 s, Tailscale 1 s, internet 0.6 s, cable 0.9 s.
  - `isActive(edge, status)`: both ends online/static; a Tailscale overlay line
    follows the device's VPN state.
- `TopologyMap.svelte`: labels use `labelPoint` (the compact-layout adjustment
  for wrapped rows stays). Every active line gets a `g.flow` with two dotted
  paths 1.6 px either side of it, one drawn each way, animated by
  `stroke-dashoffset` with `--dur` from `flowSeconds`; hover dimming applies to
  them too. Hidden with `prefers-reduced-motion`.

**Why:** user feedback on the live map. Labels sat on the top edge of the
cards in the row below: the midpoint of the card centres lands there, and
slanted lines from a router run behind neighbouring cards, so "middle of the
visible segment" alone was not enough. The map felt static; the flow shows
which links carry traffic (only active ones), both directions, and faster links
visibly flow faster. CSS dash animation was chosen over SMIL or JS animation:
cheap, no per-frame script, re-measured lines just get new paths.

**Verified:** `npm test` 26 passed; build; on the user's running map: 13 active
links → 26 running animations, links to down devices (Samsung TV, offline
tailnet PCs) have none, labels sit in the row gaps.

**Known limitations:** the flow is decorative, not measured traffic (LuNetka has
no throughput data). Dots on blue cable lines are subtle.

## 2026-12-12 22:31: Tailscale layer; manage locations and devices from the map (`65f94fc`)

Feedback from the first real use (native run on the MacBook, the user's own
config with sites Doma, Chalupa and Tailscale).

**What:**
- **Location picker in the device form** (`DeviceForm.svelte`, `editing.js`
  `formSite`/`applyFormSite`/`defaultParent`). Adding a device offered no way to
  pick its location: a device with a parent inherits the parent's site, so the
  form hid the field. Now the location select is always shown; changing it picks
  that location's router (or 5G modem, hub, first device) as the parent. "Connected
  to" lists the location's devices first and other locations in an optgroup
  ("name — site"). A parent in another location is allowed (explicit `site` is
  then saved, with a hint); otherwise `site` is left out so it keeps inheriting.
  Settings gets "+ add device here" per location and renders the new-device form
  under that location.
- **New devices no longer fail to save:** `cleanNode` drops a ping/tailscale
  check when the device has no address and no target (it used to send it and the
  backend answered 422 `monitor_needs_target`).
- **Edit button in the map's device detail** (`Drawer.svelte`): "Edit this device"
  (or "Log in to edit") opens Settings with that device's form open and scrolled
  into view.
- **Map actions per location** (`TopologyMap.svelte`, logged-in only, dimmed until
  hover): + add device, 🔍 find devices, ✎ edit location; "+ Add location" under
  the map; an empty location says so. They route to `#/settings/<kind>/<id>`
  (`device|add|find|site|newsite`), parsed in `App.svelte` into an `intent` that
  `Settings.svelte` opens (`openRequested`). "Find" starts `Discover.svelte` for
  that location (`site` prop): its router as parent, or the Tailscale list for a
  Tailscale location. 5G modems count as routers here (the user's Chalupa router
  is an NE200).
- **Tailscale layer** (`backend/tailnet.py`, new `Node.tailscale` field). A device
  is drawn once, where it physically is; if it is also in the tailnet, the map
  draws a dashed Tailscale line from the tailnet node to it (labelled with its
  Tailscale IP) and its card/drawer show its VPN state next to its own status.
  - Sure match, automatic: the device's `address` is a Tailscale IP / MagicDNS
    name known to `tailscale status`. Explicit: the optional "Tailscale address"
    field (for devices with a LAN address, e.g. the NAS).
  - Backend: `poll_once` asks Tailscale whenever `needs_tailscale(cfg)` and adds
    `status[id].tailscale = {state, reason, params, ip, via, how}` from
    `overlay()`. Devices inside the Tailscale group are not overlaid.
    `TailscaleCache.device(key)` finds a tailnet device by IP, MagicDNS name, its
    short form or host name. A `tailscale` monitor uses `node.tailscale` as target
    when set (and that counts as a target in validation).
  - `GET /api/admin/tailscale/matches`: physical devices that are (or look like)
    tailnet devices: `match` explicit|address|name, `duplicate` = a card in the
    Tailscale group standing for the same device. Settings shows "These devices
    are also in Tailscale" with **Merge** (fills `tailscale`, removes the duplicate
    card and its extra links, unless devices hang below it), **Connect** (name
    match, fills `tailscale`) and **Not the same** (remembered in localStorage).
    The map shows a hint bar to logged-in users while suggestions are pending.
  - The frontend adds the VPN lines itself from `status` (not `view.edges`), so
    they follow the live state without a config change.

**Why:**
- The user added the Raspberry Pi with Home Assistant to Chalupa by its Tailscale
  IP, while the same device was already in the Tailscale group: one device drawn
  twice. Physical location is the truth; Tailscale is an overlay on top of it,
  like in the original example config (tailscale lines into both sites). Name
  matches are only suggested and nothing is deleted without a click, because a
  wrong automatic merge would remove a card the user made.
- Alternatives rejected: auto-merging by name (too risky); writing the overlay
  into `links` (would go stale when a peer changes its IP; derived from status
  instead).
- Map actions and deep links: the user wanted to manage locations and add/find
  devices directly from the map instead of hunting through Settings.

**Verified:** pytest 119 passed (new `tests/test_tailnet.py`: Tailscale address
detection, overlay auto/explicit, matches incl. duplicates and name matches, poll
loop, matches API, field round-trip); `npm test` 22 passed (form site helpers,
`needsAction`/`applyMatch`); check:i18n; build. In the browser on a copy of the
user's config with the real tailnet: all map actions open the right place; Settings
suggested merging both Home Assistant and True NAS; after merging, the map shows
Tailscale lines to Home Assistant in Chalupa (relay fra) and to True NAS at home
("Tailscale · offline").

**Known limitations:** right after saving, a device whose ping times out may get
its Tailscale line one status refresh later (the first poll waits for the
timeout). "Not the same" is per browser. A running server must be restarted to
know the new field (otherwise saving answers "Extra inputs are not permitted").

## 2026-12-12 21:24: Map fits narrow screens; README screenshot (`5705e68`)

**What:**
- `frontend/src/components/TopologyMap.svelte`: below 760 px width
  (`COMPACT` media query, kept in step with the `@media` block) the sites
  stack vertically and every row of children wraps (two columns on a phone).
  Lines and labels are still measured from the DOM. Labels of lines to a
  wrapped second row move into the gap just above the child (on the line),
  and overlapping sibling labels are pushed apart sideways (`spreadLabels`).
  The `ResizeObserver` now watches every card too, because a card can grow
  (status text arriving) without the map changing size. Size uses `offset*`
  instead of `scroll*`, so the SVG does not stop the map from shrinking.
  Desktop layout is unchanged.
- `README.md`: new "What it looks like" section with a screenshot of the
  live map, `docs/map-preview.webp` (the example config plus two extra
  Tailscale devices).

**Why:** During Phase 2 browser testing on a mobile viewport, the full-width
Tailscale group with three or more children overflowed past the right edge
and could not be reached. Done in a separate Claude session
("Fix topology map overflow on narrow screens"). The screenshot was added at the
user's request so the README shows what LuNetka looks like.

**Verified:** The session checked the map in the browser at mobile (375 px) and desktop width.
pytest (102), `npm test` (14), `npm run check:i18n` and the build pass.

**Note:** The screenshot shows the user's real network: hostnames, a LAN IP,
Tailscale IPs. That is fine while the repository is private; review it before
making the repository public.

## 2026-12-12 21:17: Changelog introduced (`1ea097d`)

**What:** Added this `CHANGELOG.md` with the full history so far, and a
`CLAUDE.md` with the rule to update it with every commit.

**Why:** The project is developed with AI assistance across several
conversations and sessions. The user wants any AI model (or person) that reads
the repository to understand the context, the decisions and the whole
development, not only the code. The git log is too brief for that.

---

## 2026-12-12 21:13: Phase 2: finding devices, YAML import/export (`7773a49`)

**What:**
- **LAN search** (`backend/discovery.py`), adapted from the user's earlier project
  [local-network-scanner](https://github.com/oskar-stierand/local-network-scanner)
  but rewritten as async and dependency-free:
  1. ping sweep of the subnet (64 concurrent pings, reusing `pollers._icmp_ping`);
  2. ARP cache (`/proc/net/arp` on Linux, `arp -an` on macOS), which also catches hosts that block ping;
  3. UPnP/SSDP M-SEARCH plus the device description XML (friendly name,
     manufacturer, model). Parsed with regex (no XML entity expansion), only
     from the IP that answered, max 64 KiB;
  4. per host: reverse DNS and a small set of TCP ports (`PROBE_PORTS`) used by
     `guess_type()` to suggest a device type.
  - Runs as a background `ScanJob` (phases ping → ssdp → details, progress
    `done/total`). Only private subnets of /22 or smaller are allowed
    (`SubnetError` codes `subnet_invalid|subnet_not_private|subnet_too_large`).
    Only one scan runs at a time (`scan_running`).
  - `suggest_subnets()` suggests a /24 around router addresses (from the
    wizard or config) and around this machine. It sets `container_network`
    when running in a Docker bridge network (172.16/12 + `/.dockerenv`).
- **Tailscale import**: `TailscaleCache` now also keeps a `devices` list.
  `tailscale_devices()` returns name, IPv4, OS, online, self and a type guess
  from OS and hostname. iOS reports `HostName: localhost`, so the DNS short
  name is used instead.
- **API**: `GET /api/admin/discover/subnets?address=…`,
  `POST /api/admin/discover/lan`, `GET /api/admin/discover/lan/{id}`,
  `GET /api/admin/discover/tailscale`, `GET /api/admin/config/export`
  (YAML download), `POST /api/admin/config/import` (`{yaml, apply}`: checks,
  migrates v1, returns a summary; `apply: true` saves and keeps `.bak`).
- **UI**: `LanScan.svelte` and `TailscaleList.svelte` (pick devices, edit name and
  type, mark ones already on the map), used in the wizard (site step: picking
  the router fills in the router fields; Tailscale step) and in
  Settings → Devices → "Find devices" (`settings/Discover.svelte`, with a
  "Connect to" picker; creates a Tailscale location when there is none).
  Settings → General → "Backup & import".
- Pure helpers in `frontend/src/lib/discover.js` (`knownAddresses`, `lanNodes`,
  `tailscaleAdditions`, `linkFor`) with node tests.

**Why and decisions:**
- **No MAC-vendor web lookup** (the old scanner used api.macvendors.com).
  It would send the user's MAC addresses to a third party and fail offline.
  Agreed with the user; UPnP names and reverse DNS give similar information.
- **No scapy / netifaces / root.** ARP scanning needs root and a large
  dependency, while ping + ARP cache + SSDP find the same devices.
- **Port 5000 alone does not mean a NAS:** macOS uses it for AirPlay. Port 62078
  (Apple lockdown) is checked first, so a Mac or iPhone is no longer guessed as a NAS.
- Import reuses the existing issue codes `yaml_error` and `not_a_mapping`.

**Verified:** On the real network the scan found 12 devices in about 9 s; the router was
recognised as "Archer AX10 (TP-Link)" and the TV by its UPnP name. The Tailscale
list showed the real tailnet. Wizard → save → live map, Settings import of
Tailscale devices, export, broken-YAML error and import + apply were all checked
in the browser. Tests: 102 pytest, 14 node.

**Known limitations:**
- In Docker with the default bridge network, the LAN search sees nothing.
  `network_mode: host` is needed (noted in `docker-compose.yml`; to be solved in Phase 3).
- On macOS a server started by an app without the "Local Network" permission finds only
  a few devices (OS privacy feature, not a LuNetka bug).
- Most devices have no reverse DNS name on a typical home router. mDNS names and an
  offline MAC-vendor table are listed as "later".

## 2026-12-12 20:53: Frontend test script fixed for Node 22 (`ad6a4c2`)

**What:** `npm test` is now `node --test tests/*.test.js` (was `node --test tests/`).

**Why:** CI for `81e6dc8` failed. Node 22 in CI treats `tests/` as a file
(`MODULE_NOT_FOUND`); it worked locally on Node 26. The shell glob works on both.

## 2026-12-12 20:53: Tailscale CLI discovery and direct/relay detection (`574de83`)

**What:**
- `tailscale_candidates()` lists every way to run the CLI: `TAILSCALE_BIN`,
  `tailscale` on PATH, `/usr/bin`, `/usr/local/bin`, `/opt/homebrew/bin`,
  `/Applications/Tailscale.app/Contents/MacOS/Tailscale`.
  `TailscaleCache.refresh()` tries them in order and uses the first whose
  `status --json` returns valid JSON. It remembers that one (`self.exe`) for the
  next cycles. `tailscale_cli_missing` only when nothing can be started,
  otherwise `tailscale_error` with the last error.
- Direct vs relay: `Relay` in the status JSON is the peer's **home DERP
  region and is always set**; a connection is direct only when `CurAddr` is
  set. New reason `tailscale_self` for the machine LuNetka runs on.
  `tailscale_relay` text: "online · no direct path now (relay {relay})".

**Why:** The user pointed out that Tailscale **is** installed on their Mac, yet
LuNetka reported it as missing. The App Store Tailscale app does not put the CLI on PATH.
A follow-up request from another session asked to always try both PATH and full
paths and fall back when one fails. Earlier code also wrongly reported every peer as
"relay". Idle peers have no `CurAddr`, hence the cautious wording.

## 2026-12-12 20:47: Phase 1: setup wizard, admin login, settings editor (`81e6dc8`)

**What:**
- **Wizard** (`components/setup/Wizard.svelte`) runs when no config exists. Steps:
  1. language and network name;
  2. admin password (only if none is set yet);
  3. locations;
  4. one step per location: internet type, provider and speed, router (name, IP, Test
     button), optional switch / Wi-Fi AP, important devices (quick buttons
     NAS / Server / Home Assistant / PC);
  5. Tailscale devices;
  6. Home Assistant / TrueNAS credentials (with Test);
  7. a review tree, then save → live map.

  `lib/wizard.js` `buildConfig()` turns the answers into a v2 config.
- **Auth** (`backend/auth.py`): scrypt hash in `data/auth.yaml` (mode 600),
  HMAC-signed `lunetka_session` cookie (HttpOnly, SameSite=Strict, 30 days),
  `X-LuNetka: 1` header required on mutating requests (CSRF), `LoginThrottle`
  (5 failures → 60 s lock). Changing the password rotates the session key, which logs
  out other browsers. The map stays public and read-only.
- **Admin API**: get or replace the config (validated, migrated, atomic save,
  applied immediately via a `_wake` event), run one check (`/api/admin/check`),
  masked secrets, integration test, password change.
- **Settings** (`components/settings/Settings.svelte`) edits a draft with a
  Save button. Tabs: devices (`DeviceForm.svelte` with type, parent, link, address,
  check type and fields, details), sites, extra links, general, integrations,
  password. Editing is blocked while the stored config is invalid, so a broken
  file cannot be overwritten blindly.
- `FrontendFiles` sends `no-cache` for index.html and immutable caching for hashed assets.

**Why and decisions:**
- User's request: after start the user should see a UI to set up the
  topology and everything to monitor, with no YAML.
- Password in the first wizard step: until it is set, whoever opens LuNetka first
  creates it, so do the setup right after install (documented in README).
  Forgotten password: delete `data/auth.yaml`.
- Dragging nodes between rows (from the original roadmap) was dropped: rows
  follow from "Connected to". A review tree replaced a live map preview in the wizard.
- Stdlib only for auth (no passlib/JWT): fewer dependencies.

**Fixed during browser testing:** a stale test result carried over to the next location's
step; login field not focused; panel not centred on mobile; two parents both called
"Internet" could not be told apart (now "name — site"); the browser cached an old
index.html.

## 2026-12-12 20:26: Phase 0: config v2, data dir, i18n-ready Svelte UI (`e5aeaf0`)

**What:**
- **Config v2**: nodes declare `parent` + `link` (cable / wifi / internet /
  tailscale + label) and `site`. The tree layout (levels) is derived instead of
  written by hand. Extra cross-links in `links`. v1 configs (`groups` / `levels` /
  `k` / `l`) are migrated on load (`backend/migrate.py`).
- Validation returns translatable `Issue` codes with a path (duplicate_id,
  parent_cycle, site_not_found, …).
- **DATA_DIR** store: `config.yaml`, `secrets.yaml` (mode 600), atomic writes
  plus `.bak`. Without a config the app shows the setup screen instead of an empty map.
- Pollers return reason codes + params instead of Czech sentences.
  `verify_tls` is set per check (it replaced a global `verify=False`). Fixed the macOS ping
  timeout: `-W` is in milliseconds on macOS, so the NAS showed as down locally.
- FastAPI lifespan; `/api/config` returns `{state, issues, migrated, config, view}`;
  `/api/healthz` reports the age of the last poll.
- New Svelte 5 / Vite frontend replaced the single `index.html`: map, legend,
  drawer, EN/CS language switcher (precedence localStorage → config language →
  browser → en), config error screen. The map polls quickly until every node has a status.
- Multi-stage Dockerfile (no config baked in), compose with a `./data` volume,
  GitHub Actions CI. 43 tests.

**Why:** User's request: keep it simple and clear, the UI must be in English
from the start, with a language switcher, and Czech as the first extra
language. The v1 format (hand-placed groups and levels) could not be edited
safely from a UI, so a tree model with a derived layout was the prerequisite for
Phase 1. Translatable codes mean that adding a language does not touch the backend.

## 2026-12-12 20:11: Goal and roadmap (`b4933bb`)

**What:** `ROADMAP.md`: goal (a first-run setup UI to build the topology and
monitors in the browser, running 24/7 as a TrueNAS app), key decisions and
phases 0–6. The README's Roadmap section points to it. The GitHub repository
was switched to private for now.

**Why:** The project was taken over as an MVP. The user wanted a clear goal and
plan before further development. Also answered: LuNetka can become a TrueNAS
catalog app (community train, via a PR to `truenas/apps` once the repo is
public; a Custom App until then). This is part of the roadmap.

## 2026-12-12 17:06: MVP (`2a0894c`, by the user)

**What:** The original prototype. A Python/FastAPI backend with pollers (ping,
http, tailscale, home_assistant, truenas), a single-page frontend
(`frontend/index.html`) drawing a tree from a hand-written v1 YAML
(groups / levels), Docker deploy, `config.example.yaml` with the user's real
network (Home "Domov" and the cottage "Chalupa Zelená", Tailscale devices). UI
texts were in Czech.

**Why:** Starting point. A config-driven, Tailscale-aware live topology map;
existing tools (Uptime Kuma, Gatus, …) show lists, not a tree of how the network is connected.
