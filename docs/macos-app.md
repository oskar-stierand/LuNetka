# LuNetka for macOS: plan (Phase 7)

Status: **first unsigned build done on 2026-12-20** (`macos/`, `macos/build.sh`);
results are in "Verification" at the end. Plan approved on 2026-12-20.
Decided with the user:
- a native Swift app;
- bundled CPython 3.12 for arm64 (python-build-standalone);
- the map in the app's own window, never in a browser;
- port 8467, falling back to the next free one;
- after the window closes, LuNetka keeps running in the menu bar, like
  Tailscale;
- iperf3 bundled.

Goal: a third way to install LuNetka, for people without a NAS or Docker.
Download a `.dmg`, drag **LuNetka.app** to Applications, start it, and the map
runs. No GitHub, terminal, Python or Docker needed.

**LuNetka for macOS is a native app, not a launcher for a web page.** The map
lives in the app's window. The browser is used only for external links
(GitHub, documentation). There is no "open in browser" item.

**It is built for any Apple silicon Mac, not for the Mac it was built on.**
See "Target Macs and independence from the build machine".

Scope of this round: an **unsigned app for local testing** (ad-hoc signature
`codesign -s -` only). Developer ID signing, notarization, Sparkle updates and
a Homebrew cask stay unticked in the roadmap. The build is shaped so that
adding them later is a small change (see "Later: signing and notarization").

## Target Macs and independence from the build machine

**Runtime (the user's Mac)**
- **Hardware and system:** Apple silicon (arm64), **macOS 13 Ventura or
  newer**. macOS 13 is the first with `SMAppService`.
- **Swift code:** compiled for `arm64-apple-macos13`. APIs newer than 13 are
  used only behind `#available` checks.
- **Self-contained:** the app carries everything it needs: Python, the
  backend's dependencies and the frontend. It needs nothing from the user's
  Mac beyond macOS itself: no Homebrew, Xcode, Command Line Tools, Python or
  Node.
- **Python wheels:** chosen for the target, not the build host:
  `pip install --platform macosx_13_0_arm64 --python-version 3.12
  --implementation cp --only-binary=:all:`. python-build-standalone runs on
  macOS 11 and newer.
- **Fixed `PATH`:** the backend gets
  `PATH=<app>/Contents/Resources/bin:/usr/bin:/bin:/usr/sbin:/sbin`, so it
  never picks up a tool that happens to be installed on one Mac. It calls only
  tools that ship with every macOS (`ping`, `arp`, `ifconfig`,
  `system_profiler`) plus what the app bundles.
- **Optional integrations stay optional:** Tailscale is looked up at its
  standard locations (`/Applications/Tailscale.app` and the CLI paths already
  in `pollers.py`). Without it the Tailscale group stays empty, as on any
  server without Tailscale.
- **No root:** macOS ping uses unprivileged ICMP sockets (`/sbin/ping` is not
  setuid on current macOS), so nothing needs root.

**Build machine (only for whoever builds the `.dmg`)**
- **Tools:**
  - Command Line Tools: Swift 5.9 or newer, `codesign`, `iconutil`, `vtool`,
    `otool`, `hdiutil`;
  - Node/npm for the frontend;
  - `curl` and internet for the pinned downloads.
- **Xcode is not needed.** The SwiftPM package also opens in Xcode for anyone
  who prefers it.
- **Icons:** rendered once by `macos/icons.sh` (needs `rsvg-convert`), and
  the results are committed. A normal build does not need librsvg.

**Testing limit:** this round is tested on one Mac (macOS 27.2). macOS 13 to
26 are targeted but untested until someone runs the app there or in a VM.

## Decisions

### 1. Shell: a native Swift/AppKit app *(decided)*
The app has:
- the map window as its main window;
- a standard app menu bar (LuNetka, Edit, View, Window, Help);
- a **menu-bar extra** (`NSStatusItem`) that shows the network state at a
  glance.

The app starts and watches the bundled Python backend.

Why Swift over pure Python (py2app or PyInstaller plus `rumps`):
- a real native window and menus;
- `SMAppService` for launch at login;
- the Local Network prompt names a proper app;
- clean supervision of the backend process.

Pure Python would need PyObjC for most of this, and py2app or PyInstaller
bundles are harder to sign and notarize correctly later.

Built with **SwiftPM** (`swift build -c release`); no Xcode project.

### 2. Python runtime and dependencies *(decided)*
- **Runtime:** **python-build-standalone** CPython **3.12**
  (`install_only_stripped`, aarch64-apple-darwin), the relocatable build that
  `uv` uses. 3.12 matches the Docker image. The build downloads it once into
  `build/cache/` and checks a pinned SHA-256.
- **Dependencies:** wheels for the target platform (see above) into the bundled
  `site-packages`. Wheels only, no compiler.
- **Trimming:** strip `__pycache__`, `test/`, `idlelib`, `tkinter` and
  `ensurepip`; precompile `.pyc` at build time.
- **Architecture: arm64 only** (decided). A universal build would double the
  runtime size and need merged wheels. Intel can be added later on request.
- **Size (measured on the first build):** **app 119 MB, `.dmg` 33 MB.**
  The Python runtime with dependencies is 111 MB of it; the `anthropic` SDK
  alone is 40 MB (with precompiled `.pyc`). `libpython3.12.dylib` is left out:
  the `python3` binary of python-build-standalone is linked statically.

### 3. The map window *(decided)*
The main window shows the map in a `WKWebView` that loads
`http://127.0.0.1:<port>/`.

**When it opens:** when the app starts (unless launched at login, see 9),
from the Dock icon, and from "Open map" in the menu-bar extra.

**What the window handles**, so that nothing in the web app breaks:
- **Downloads** (backup export in Settings): `WKDownloadDelegate` opens a save
  panel, Downloads by default.
- **File uploads** (backup import): `WKUIDelegate.runOpenPanel`.
- **`alert` / `confirm` / `prompt`:** native sheets.
- **External links** (GitHub, docs, anything outside the backend's own
  origin): open in the default browser. This is the only use of the browser.
- **Cookies** (admin login) persist in the default `WKWebsiteDataStore`.
- **Window and keys:** the window remembers its size and position. ⌘W closes,
  ⌘R reloads, ⌘+ and ⌘− zoom, and the Edit menu (copy, paste) works.
- **Starting and errors:** while the backend starts, the window shows a native
  "Starting LuNetka…" view instead of a browser error page. If the backend
  fails, a native error view offers "Show log" and "Try again".
- **Dock behaviour** *(decided: like Tailscale)*: closing the last window does
  not quit LuNetka. The network stays monitored and the menu-bar extra stays.
  The Dock icon goes away with the last window (`.accessory`) and comes back
  when the map is opened again (`.regular`). ⌘Q or "Quit LuNetka" ends the app
  and the backend.

### 4. Listening and port *(decided)*
- **Default: this Mac only** (`127.0.0.1`).
- **"Allow from local network"** (a switch in the menu) restarts the backend on
  `0.0.0.0`, so others at home can open the map. The menu then shows the LAN
  address (`http://192.168.x.y:8467`) to open on other devices.
- **Port 8467**, as in Docker and TrueNAS, so bookmarks and docs match. If it
  is taken, the next free port from 8468 up is used and shown in the menu.
- Both settings are stored in `UserDefaults` (`port`, `allowLAN`).

### 5. Data
**Where it lives**
- `DATA_DIR = ~/Library/Application Support/LuNetka`. The backend already reads
  `DATA_DIR` (see `backend/main.py: default_store`).
- `CONFIG_PATH` points into the same folder, so no legacy file outside it is
  read.
- Logs go to `~/Library/Logs/LuNetka/backend.log`, rotated at 5 MB.

**"Import data…"** (menu): an `NSOpenPanel` picks an existing `data/` folder,
then the app:
1. refuses a folder without `config.yaml`;
2. stops the backend;
3. moves the current content of Application Support to
   `…/LuNetka/backup-<date>/`;
4. copies `config.yaml`, `secrets.yaml`, `auth.yaml`, `links.json`,
   `ports.json`, `summaries.json` and `history.sqlite`. The database is copied
   with the SQLite backup API through the bundled Python, so a live database
   copies consistently;
5. keeps mode 600 on `secrets.yaml` and `auth.yaml`;
6. starts the backend again.

The import is tested on a scratch copy built from `backend/demo/config.yaml`,
never on real data.

**"Show data in Finder"** (menu) opens the data folder.

### 6. Tools the backend runs
`PATH` is fixed (see "Target Macs"): the app's own `Resources/bin`, then the
system directories only.
- **`ping`, `arp`, `ifconfig`, `system_profiler`:** part of every macOS, no
  root needed.
- **`iperf3`** *(decided: bundled)*, so that "measure with iperf3" works on
  every Mac, not only on Macs with Homebrew:
  - `build.sh` builds it from the pinned upstream source (BSD-3-Clause),
    statically, with `MACOSX_DEPLOYMENT_TARGET=13`;
  - `--without-openssl`: OpenSSL is used only for iperf3's optional
    authentication;
  - about 300 KB in `Resources/bin/iperf3`, with its license in
    `Resources/licenses/`.
- **Tailscale CLI inside Tailscale.app** needs `SHLVL` in its environment:
  the binary is both the GUI app and the CLI, and without `SHLVL` (which every
  shell sets) it starts as the app and never answers. Found while testing; the
  backend now sets `SHLVL=1` when it runs the CLI (`pollers.cli_env`), which
  also helps a backend started by launchd.
- **`iw`:** Linux only; `linkspeed.host_link` already takes the macOS branch.
- **Tailscale:** optional, see "Target Macs".

### 7. Local Network permission
macOS 15 and newer ask before an app talks to devices on the LAN. macOS 13 and
14 do not ask, and the key does no harm there. The backend and `ping` are
child processes of LuNetka.app, so the prompt names LuNetka.

`NSLocalNetworkUsageDescription`:
> "LuNetka checks the devices on your network (ping, web and port checks) and
> finds new ones, to draw the map and show whether they are online."

The Czech text is in `cs.lproj/InfoPlist.strings`.

**If the user denies it,** pings to LAN addresses fail with "no route". The
menu then shows a hint that opens System Settings → Privacy & Security → Local
Network.

**Known limitation of an ad-hoc signed build:** the permission is tied to the
code signature, so each rebuild may ask again.

### 8. Menu-bar extra and status at a glance
**Icon:** a monochrome **template** version of the LuNetka mark, so it adapts
to light and dark menu bars.
- When something is down, a small red dot is drawn on it (a non-template
  variant).
- It is grey while the backend starts or is stopped.

**Menu:**
```
  Open map                    ⌘O   ← brings the map window to front
● All 14 devices online          ← or "2 devices offline: NAS, Printer" / "Starting…" / "Backend stopped"
    ● NAS                        ← each offline device (up to 5, then "N more…"): the map with its detail
  Devices                     ⌘D   ← the device list (#/devices)
  ──────────────
  Allow from local network       ✓  (shows http://192.168.1.20:8467 when on)
  Launch at login                ✓
  Import data…
  Show data in Finder
  Password reset code…           ← shows the one-time code (Copy / Open sign-in page)
  Show log
  ──────────────
  Check for updates…
  ──────────────
  About LuNetka 0.9.8
  Quit LuNetka                ⌘Q
```

**Status source:** `GET /api/status` every 15 s counts the `down` states; the
names come from `/api/config`. Before the setup wizard is done, the menu shows
"Not set up yet: open the map to start".

**Pages:** the map window opens a page of the web app by its hash
(`MapWindowController.go`): `#/devices` (menu "Devices", Window → Devices ⌘2)
and `#/?node=<id>` (an offline device in the menu). A loaded page only changes
`location.hash` (the web app follows `popstate`); before the first load the
hash is kept and loaded with the page.

**Password reset code** (`PasswordReset.swift`): the backend writes a reset
code only to its log and `password-reset-code.txt` in the data folder. The Mac
app runs that backend and the folder is the user's own, so the menu item shows
a still-valid code from the file, or asks for a new one (`POST
/api/password-reset`, the same call as the login page) and then shows it. The
login page's macOS instructions point to this menu item.

### 9. Launch at login
- `SMAppService.mainApp.register()` / `unregister()`; the checkbox reflects
  `.status`.
- If the status is `.requiresApproval`, the app opens Login Items in System
  Settings.
- When started at login, the app starts the backend and the menu-bar extra
  but does not open the window.

### 10. Process supervision
- **Start:** `Resources/python/bin/python3 -I Resources/launcher.py`
  - environment: `DATA_DIR`, `CONFIG_PATH`, `LUNETKA_HOST`, `LUNETKA_PORT`,
    `LUNETKA_VERSION`, `PATH`, `PYTHONDONTWRITEBYTECODE=1`,
    `PYTHONNOUSERSITE=1`;
  - working directory: `Resources/app` (holds `backend/` and `frontend/dist/`).
- **No orphans:** `macos/launcher.py` runs uvicorn plus a watchdog thread. The
  watchdog exits when the parent PID changes, that is when the app crashed or
  was force-quit.
- **Ready:** `/api/healthz` answers (polled for up to 30 s).
- **Crash:** restart with back-off (1, 2, 5 and 10 s). After 5 failures the
  window and the menu show "Backend stopped" with "Show log".
- **Quit** (⌘Q, the menu, logout, or `SIGTERM` to the app): `SIGTERM` to the
  backend, wait up to 5 s, then `SIGKILL`. This is done synchronously in
  `applicationShouldTerminate`: while AppKit terminates, async callbacks are not
  delivered (found while testing: the first version hung there).
- **The backend itself is not changed.**

### 11. Localization
- Native strings are in `macos/Resources/<language>.lproj/Localizable.strings`
  and `InfoPlist.strings`: en, cs, ko, nl, pt-BR and zh-Hant (`build.sh` copies
  every `.lproj`; `CFBundleLocalizations` in `Info.plist.in` lists them).
- **Not translated natively in this round:** the other 10 web-app locales
  (de, es, fi, fr, hu, it, ja, nb, pl, zh). They fall back to English and are
  listed as a follow-up.
- "LuNetka" is never translated or declined.
- No new web-app strings are expected. Any that turn up get all 16 locales.

## Folder layout

```
macos/
  Package.swift                 SwiftPM, executable target "LuNetka", macOS 13+
  Sources/LuNetka/
    main.swift                  NSApplication bootstrap
    AppDelegate.swift           app menus, lifecycle, actions
    StatusItem.swift            menu-bar extra and its menu
    Backend.swift               process start/stop/restart, health check, port pick
    StatusPoller.swift          /api/status + /api/config → summary
    MapWindow.swift             main window: WKWebView (downloads, uploads, dialogs, external links), starting / error views
    DataImport.swift            import of an existing data/ folder
    LoginItem.swift             SMAppService wrapper
  Resources/
    Info.plist.in               template (version, bundle id, LSMinimumSystemVersion 13.0, NSLocalNetworkUsageDescription)
    <language>.lproj/           Localizable.strings, InfoPlist.strings (en cs ko nl pt-BR zh-Hant)
    AppIcon.icns, menubar*.png  rendered by icons.sh, committed
  icons/appicon.svg             app icon: the mark on a rounded dark plate
  icons/menubar.svg             monochrome template mark
  icons.sh                      renders the icons (rsvg-convert, iconutil)
  launcher.py                   uvicorn + parent watchdog
  build.sh                      the whole build (below)
  deps.lock                     pinned URLs + SHA-256: python-build-standalone, iperf3 source
build/                          (git-ignored) cache/, LuNetka.app, LuNetka-<ver>.dmg
```

## Build (`macos/build.sh`)

1. Read the version from `frontend/package.json`.
2. Run `npm ci && npm run build` in `frontend/` (skip with `--no-frontend`).
3. Run `swift build -c release --triple arm64-apple-macos13` in `macos/`.
4. Download python-build-standalone (cached in `build/cache/`), verify it and
   unpack it to `LuNetka.app/Contents/Resources/python`.
5. Install the dependencies: `pip install --platform macosx_13_0_arm64
   --python-version 3.12 --only-binary=:all: --target … -r requirements.txt`.
   Then strip and run `compileall`.
6. iperf3: download the source (cached), verify it, build it statically
   without OpenSSL and copy it to `Resources/bin/`.
7. Copy the app files:
   - `backend/` (without tests and `update_oui.py`) and `frontend/dist/` to
     `Resources/app/`;
   - `launcher.py` to `Resources/`;
   - the committed icons to `Resources/`.
8. Generate `Info.plist` from the template.
9. Check every Mach-O: it is arm64, its `minos` is 13.0 or lower
   (`vtool -show-build`), and nothing links to `/opt/homebrew` or `/usr/local`
   (`otool -L`). The build fails otherwise. This is the guard against "works
   only on this Mac".
10. Sign: `SIGN_IDENTITY` defaults to `-` (ad-hoc). Every Mach-O inside is
    signed first, then the app.
11. Make the `.dmg`: `hdiutil create -format UDZO` from a folder with the app
    and an `/Applications` symlink.

## Updates

Approved by the user on 2026-12-20 and built the same day. Sections marked
*(built)* describe the code; where the build differs from the draft, the
difference is noted.

Goal: LuNetka for macOS updates itself. Development runs several iterations a
day, and the app should follow them without anyone downloading a `.dmg`.

### The constraint
The app has only an ad-hoc signature, which changes with every build.
Replacing the whole app therefore:
- makes macOS ask for the Local Network permission again;
- may lose the Launch at Login item;
- rules out Sparkle, which expects a stable code signature.

So updates come in two layers.

### Layer A: LuNetka itself (backend + web), the everyday update *(built)*
Almost every change touches only `backend/` and `frontend/`: the package is
about 0.9 MB.
The Swift shell, Python and the dependencies stay the same.

- **Package:** `lunetka-<version>.tar.gz` (development:
  `lunetka-dev-<build>.tar.gz`) holds `package.json`, `backend/` and
  `frontend/dist/`, nothing native.
- **Where it goes:** the app installs it to
  `~/Library/Application Support/com.lunetka.LuNetka/updates/<build>/`.
  This is deliberately not the data folder, so "Import Data…" never moves
  the code with the data.
- **Starting:** the backend starts from the newest installed package that
  fits the app (see "Runtime fingerprint"). Otherwise it starts from the
  copy inside the app, which always stays as the fallback.
- **Switching:** install the new version, restart only the backend (a few
  seconds without the map) and wait for `/api/healthz`.
- **Rollback:** the previous version stays installed. A new version is on
  trial. The app marks it bad, starts the previous one at once and says so
  in the menu when the new one:
  - does not answer `/api/healthz` within 60 s, or
  - exits by itself within its first 2 minutes.

  (The draft said "crashes 3 times"; one failure is enough, because a fresh
  version that falls over at once is not worth a second try.)
  - After 2 minutes of running the version is marked `ok`.
  - A bad version keeps only a tombstone (`package.json` and `bad`), so the
    same build is never downloaded again.
  - The app keeps the new version and the previous one and removes older
    packages, and those its own code has outgrown.
- **What it avoids:** LuNetka.app does not change, so Gatekeeper and the
  Local Network permission are not involved and Launch at Login stays.

### Runtime fingerprint
A package may need a newer app, for example a new Python dependency.
`build.sh` computes a fingerprint of the runtime: SHA-256 over
- the bundled Python version;
- `macos/requirements.lock`, the exact versions of every dependency;
- the `launcher.py` contract.

`requirements.txt` gives only lower bounds. Without the lock, every build
could pick up a newer dependency, and every installed app would then need a
whole new app. `build.sh --relock` resolves the lock again. The build fails
when `requirements.txt` names a package the lock lacks.

It writes the fingerprint into the app's Info.plist (`LNRuntime`) and into
every package. A package with a different fingerprint is never started. The
menu then says "Version X needs a new app: Download…" (layer B).

### Layer B: the whole app, rarely *(built: manual; automatic later)*
- **Now:** the menu item downloads the `.dmg` into Downloads, checks its
  SHA-256 from the signed manifest and opens it. The user drags the app to
  Applications, as at the first install.
- **Later, option 1:** a stable self-signed code-signing certificate (no
  Apple account) keeps the designated requirement the same between builds.
  The app could then replace itself, and the Local Network permission should
  survive. To be tried before relying on it.
- **Later, option 2:** with a Developer ID, Sparkle with notarized updates
  (see "Later: signing and notarization").

### Channels *(built)*
| Channel | Built from | Who | Hosted as |
|---|---|---|---|
| **Stable** | tags `v*.*.*` (like the Docker release) | everyone, the default | the GitHub release of the tag: `.dmg`, package, `update.json` |
| **Development** | pushes to `main` that touch the Mac app or its dependencies, or a run by hand (every push once the channel is live) | the author, testers | one rolling pre-release `macos-dev`, assets replaced on every build |

- **Versions:** stable is `0.9.22`; development is
  `0.9.9-dev.<commits>+<short sha>`. Ordering uses the build number (the
  commit count of `main`, also in `CFBundleVersion`), so nothing goes
  backwards.
- **Choosing a channel:** in the menu (Updates ▸ Stable / Development). A
  build from `build.sh` starts on the channel it was built for (`CHANNEL`,
  default `dev`).
- **Stable before the first tag:** until the first release built by this
  workflow exists, the stable URL answers 404. Automatic checks stay quiet;
  only a manual check says so.
- **Manifest URLs:**
  - stable: `https://github.com/<owner>/LuNetka/releases/latest/download/update.json`
    (`latest` skips pre-releases);
  - development: `…/releases/download/macos-dev/update.json`.

  Both URLs live in Info.plist (`LNUpdateURLStable`, `LNUpdateURLDev`), so a
  move of the repo to the `LuNetka` organization is a build setting. GitHub
  also redirects renamed repos.

### The manifest and its signature
`update.json`, as `macos/package.sh` writes it:
```json
{"format": 1, "channel": "dev", "version": "0.9.9-dev.512+a1b2c3d", "build": 512,
 "commit": "a1b2c3d…", "runtime": "<fingerprint>", "published": "2026-12-20T10:00:00Z",
 "package": {"url": "…/lunetka-dev-512.tar.gz", "sha256": "…", "size": 843456},
 "app": {"url": "…/LuNetka-dev-512.dmg", "sha256": "…", "size": 33716145},
 "notes": "the title of the newest CHANGELOG entry"}
```
The app refuses a manifest of another channel or format.

**How it is signed and checked**
- `update.json.sig` is an **Ed25519** signature over the exact bytes of
  `update.json`.
- The app holds the public key (Info.plist `LNUpdateKey`) and checks it with
  CryptoKit (`Curve25519.Signing`, macOS 10.15+).
- It then checks the SHA-256 and size of the package against the manifest.
- Anything unsigned or not matching is discarded and logged.

**Keys**
- `macos/updatesign.swift` makes the key pair (`keygen`), signs (`sign`)
  and checks (`verify`). The same tool runs locally and in CI.
  - `keygen` writes the public key to `macos/update-public-key`; it refuses
    to replace an existing one.
  - `package.sh` checks the new signature against the public key inside
    the built app before anything is uploaded.
- The private key exists only:
  - in the GitHub secret `LUNETKA_UPDATE_KEY`;
  - in the author's password manager (the user puts it there; it is never
    in the repo or in a chat).

**Unpacking**
- The app lists the package first. Only plain files and folders under
  `package.json`, `backend/` and `frontend/` are accepted; absolute paths,
  `..` and links are refused.
- It unpacks with `/usr/bin/tar` into `updates/.staging-<build>` and checks
  again for links. `package.json` must match the manifest.
- It precompiles the `.pyc` with the bundled Python; a syntax error fails
  the install here, before anything starts. Then it renames the folder into
  place.

**Downgrade:** a manifest older than the running version is ignored, which
blocks replaying an old signed manifest. A switch of channel from
development to stable waits for the next stable version higher than the
installed one.

### When it checks and installs *(built)*
- **When it checks:**
  - at start and after the Mac wakes;
  - then every 30 minutes on development and every 6 hours on stable;
  - on demand from the menu ("Check for Updates…"). This one installs even
    with automatic install off and answers in a dialog.
- **Failed automatic checks** (offline, a release being uploaded) are only
  logged. The menu shows a failure from the third one in a row on.
- **Log:** every step goes to `~/Library/Logs/LuNetka/updates.log` (Updates ▸
  Show Update Log).
- **Installs automatically** (default on) right after the download. The
  backend restarts in a few seconds and the map window reloads itself.
  - With automatic install off, the menu shows "Install version X" instead.
- **Version in the web app:** `LUNETKA_VERSION` is set to the package's
  version, so `/api/healthz` and the web app show what really runs.

### Menu *(built)*
```
  Check for Updates…
      Updated to version 0.9.9-dev.512          (a line only when there is news)
  Updates ▸  Version 0.9.9-dev.512 · Development
             ─────
             Stable
           ✓ Development
             ─────
           ✓ Install Updates Automatically
             Show Update Log
  ─────
  About LuNetka 0.9.9-dev.512
```
The news line is one of:
- Downloading version X…
- Starting version X…
- Updated to version X
- Version X did not start: back on Y
- Install Version X (automatic install off)
- Version X needs a new app: Download…
- The update check failed: see the log

A build without an update key shows "Updates are off in this build" instead.
Native strings in en and cs.

### CI: `.github/workflows/macos.yml` *(built, not run yet)*
- **Triggers:** tags `v*.*.*` (stable), pushes to `main` that change `macos/`,
  `requirements.txt` or the workflow (development), and by hand: Actions →
  macOS app → Run workflow. Other pushes do not build it (since 23 December
  2026): it takes 4–5 minutes plus a wait for a runner, and without the update
  key the result is not published. Remove `paths` when the channel goes live.
- **Runner:** `macos-15`, Apple silicon. It is free for public repos. Runs
  take a few minutes; the Python and iperf3 downloads are cached with
  `actions/cache` by the `deps.lock` hash.
- **Steps:**
  1. the tests (reuses `ci.yml` through `workflow_call`, as the Docker
     release does);
  2. `macos/build.sh`;
  3. `macos/package.sh`: package, `update.json`, signature;
  4. the files are kept as a workflow artifact for 14 days;
  5. upload:
     - a tag: `gh release create` (or upload into a release that exists);
       the tag must match `frontend/package.json`;
     - `main`: moves the tag `macos-dev`, uploads the package and the
       `.dmg` first and the manifest with its signature last, then deletes
       older files of the pre-release.
- **Without the secret** `LUNETKA_UPDATE_KEY` or `macos/update-public-key`,
  it builds and keeps the artifact but publishes nothing.
- **Never published:** a build whose check or tests fail.
- The Docker workflows are not touched.

### What the user does once
1. In the repository, run in your own terminal:
   `swift macos/updatesign.swift keygen --github`.
   - It writes `macos/update-public-key` (to commit).
   - It stores the private key as the GitHub secret `LUNETKA_UPDATE_KEY`
     through `gh secret set`, never on a command line.
   - It prints the private key once, for the password manager. The
     assistant never sees it.
2. Commit the public key and push to `main`. The workflow publishes the
   first development build.
3. Install that build once from its `.dmg` (the `macos-dev` pre-release, or
   a local `macos/build.sh`, which also trusts the key). From then on it
   updates itself.

### Where the code is
- `macos/updatesign.swift`: keys, signing, checking.
- `macos/package.sh`: the package and the manifest.
- `macos/build.sh`:
  - versions and the channel;
  - the update key and URLs in Info.plist;
  - `requirements.lock` and the runtime fingerprint;
  - `BUNDLE_ID` and `DATA_FOLDER` for a separate test copy.
- `macos/Sources/LuNetka/Updater.swift`:
  - `UpdateStore`: the installed packages, best choice, bad/ok, pruning,
    safe install;
  - `Updater`: schedule, checking, download, menu state, the `.dmg` for
    layer B.
- `Backend.swift`: starts from `UpdateStore.best()` and runs the trial.
- `StatusItem.swift`: the menu.
- `.github/workflows/macos.yml`.

### Verification (2026-12-20, this Mac)
Tried on a separate test copy, so the user's installed app and data were
not touched:
- test bundle id and data folder;
- a test key from the scratchpad;
- a local web server instead of GitHub.

Results:
- [x] **Update:** build 134 found 135 ten seconds after start. It downloaded,
      checked, unpacked and precompiled it within a second, and the backend
      restarted on it. `/api/healthz` then reported `0.9.8-dev.135+test1`.
      After 2 minutes the version was marked `ok`.
- [x] **Tampered manifest:** the build number was changed without signing
      again. The app refused it ("no valid signature") and kept running 135.
- [x] **Package with a syntax error:** refused at install (compileall); the
      backend was never stopped.
- [x] **Package that fails at start (137):** marked bad within a second,
      and 135 started again. The menu reports it. After a restart, 137 was
      skipped and not downloaded again.
- [x] **Another runtime (138):** not installed; the menu offers the new app.
- [x] **Same lock, same fingerprint:** two builds gave the same fingerprint
      (`4653293a389abddb`).
- [ ] Seen on screen: the menu lines and the dialogs.
- [ ] Downloading the `.dmg` from the menu (layer B).
- [ ] The workflow on GitHub (needs the key) and a real update from
      `macos-dev`.
- [ ] Local Network permission and the login item unchanged after an
      update (expected, because the app bundle does not change; to be seen
      on the user's Mac).

### Risks and limits
- **Config written by a newer backend after a rollback:** a rollback to the
  previous version could meet a config the newer one wrote. Rollbacks happen
  only within the first minutes. The config schema has its own `version` and
  migrations.
- **Files at rest:** the code in Application Support is as writable for the
  user's processes as the data next to it. The signature protects the
  download, not files at rest. The same is true for any app the user could
  overwrite.
- **Not for Docker or TrueNAS:** they keep their own update path (image tags,
  Renovate in the catalog).

## Later: signing and notarization (not now)
With a Developer ID:
1. Set `SIGN_IDENTITY="Developer ID Application: …"`.
2. Add `--options runtime --timestamp` and `macos/entitlements.plist`.
   `com.apple.security.cs.disable-library-validation` is likely *not* needed,
   because everything is signed by one team.
3. Run `xcrun notarytool submit --wait`, then `xcrun stapler staple` on the
   `.dmg`.

Sparkle needs the signed app and an appcast; until then see "Updates: plan". A Homebrew cask needs a stable
download URL (a GitHub release).

## Opening an unsigned app locally
Gatekeeper blocks an unsigned app downloaded from the internet. For local
testing, either:
- right-click LuNetka.app → **Open** → **Open**; or
- open System Settings → **Privacy & Security** → "LuNetka was blocked…" →
  **Open Anyway**.

A build made on the same Mac has no quarantine flag and opens directly.

## Verification (first build, 2026-12-20, macOS 27.2, this Mac)

Tested with the preferred port set to 18467 (`defaults write
com.lunetka.LuNetka port -int 18467`) so nothing touched 8467; the test data
was removed afterwards, so the next start is a clean first run.

**Done**
- [x] `build.sh` produces `build/LuNetka.app` (119 MB) and
      `build/LuNetka-0.9.8.dmg` (33 MB).
- [x] The build's own check passes: every Mach-O is arm64, `minos` 13.0 or
      lower (python-build-standalone and the wheels are 11.0), and nothing
      links to Homebrew or `libpython`.
- [x] Smoke test in a clean environment (`env -i`, system `PATH`): ssl,
      sqlite3, uvloop, httptools, pydantic_core, yaml, httpx, anthropic,
      fastapi and `backend.main` import from the bundle.
- [x] Started with `open`: the backend comes up, `/api/healthz` answers
      (`version 0.9.8`, `state setup`), it listens on `127.0.0.1` only.
- [x] The map window loads the page, its assets and `/api/config` (seen in the
      app's network cache).
- [x] Data lands in `~/Library/Application Support/LuNetka` (`auth.yaml` and
      `config.yaml` with mode 600), the log in `~/Library/Logs/LuNetka`.
- [x] Served by the bundle: the setup wizard and the demo network work
      (screenshots from the demo only).
- [x] Without root, from the app's backend: ping to 127.0.0.1 and to the
      gateway; the Tailscale lookup through Tailscale.app (7 devices, after the
      `SHLVL` fix); the bundled iperf3 against `iperf3 -s` on 127.0.0.1.
- [x] LAN switch: on → listens on `*:port`; off → `127.0.0.1` only.
- [x] Import (`DataImport` run by a small test harness against a scratch copy
      built from `backend/demo/config.yaml`): its own folder and a folder
      without `config.yaml` are refused; the old data moves to
      `backup-<date>/`; `secrets.yaml` becomes 600; a WAL database copies with
      every row; the app then starts with the imported 24 nodes.
- [x] Force quit (`kill -9` of the app): the backend shuts down cleanly within
      1 s (watchdog). `killall LuNetka` (= ⌘Q): app and backend gone within
      0.5 s, nothing left.
- [x] `.venv/bin/pytest`, `npm test`, `npm run check:i18n`, `npm run build`.

**Checked by the user (2026-12-20 morning)**
- [x] Local Network permission allowed: the wizard found the devices and
      the map shows them live.
- [x] The map window and the menu-bar extra: the icon with the red dot, the
      summary ("Offline 11 z 17: …") and the Czech menu.
- [x] Launch at Login switched on (the checkmark follows `SMAppService`).
- [x] Import Data… through the menu works (the open panel, the dialogs and
      the restart with the imported data).
- [x] Backup download in the window: the save panel works and the
      downloaded file is fine.
- [x] Backup upload in the window: the open panel works and the backup
      loads.
- [x] Closing the window: the Dock icon goes away and LuNetka stays in the
      menu bar.
- [x] External links open in the default browser.
- [x] Installed from the `.dmg` into Applications; Launch at Login starts
      the installed app after a login.
- [x] Found by it: devices at the cottage (a Tailscale subnet route) were
      unreachable because Tailscale on the Mac was switched off, yet the map
      showed this Mac's Tailscale as running. Fixed: `TailscaleCache` reads
      `BackendState`; when it is not `Running`, this host's Tailscale is
      `down` and every peer `unknown`, with the reason `tailscale_stopped`.

**Waiting for the user (needs someone at the screen)**
- [ ] A start at login does not open the window.
- [ ] Confirm dialogs in the window.
- [ ] macOS 13–26: untested (needs another Mac or a VM).

**Known limitations and follow-ups**
- No hint in the menu yet when the Local Network permission is denied (macOS
  has no API to ask for its state; it would need a heuristic).
- Native menu strings are in English and Czech only (see Localization).
- An ad-hoc signature changes with every build, so macOS may ask for the
  Local Network permission again after a rebuild.
