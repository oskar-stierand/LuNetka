# lunetka.com

The project website: static HTML and CSS, no build step on the server, no
tracking, no external requests (no web fonts, no CDN, no analytics). Twelve
languages, the same as the app: English at the root, every other language in
its own folder.

```
index.html          English
<lang>/index.html   cs de es fi fr hu it ja ko nb nl pl pt zh zh-TW
assets/style.css    the app's palette (frontend/src/app.css)
assets/site.js      copy buttons, hidden empty support cards, the language
                    menu, the screenshot lightbox (all optional: without
                    JavaScript the menu still works and a click opens the image)
img/<lang>/         screenshots in each language (tools/website/shots.mjs)
img/social-preview.png
favicon.svg         the app logo (frontend/public/favicon.svg)
```

## Editing the pages

The HTML in this folder is **generated**; do not edit it by hand. The sources
are in `tools/website/`:

```
page.html               the page, {{key}} = a translated string
strings/<lang>.json     the strings of each language (en.json is the reference)
build.py                writes index.html and <lang>/index.html
check.py                every language has the same sections, links and images
```

```bash
python3 tools/website/build.py
python3 tools/website/check.py
```

`check.py` also runs in `pytest` (`tests/test_website.py`). It checks that the
pages are up to date, that all languages have the same element ids, links and
images, alt texts, `hreflang` alternates and a canonical link, that "LuNetka"
is never declined (the app's rule from `tests/test_i18n.py`), and the image
sizes.

Translations reuse the app's own words from `frontend/src/locales/*.json`
(setup wizard, change log, network review, weekly summary, AI assistant). A
new language: add it to `LANGUAGES` in `build.py`, copy `strings/en.json`,
take its screenshots, build.

## Preview

```bash
python3 -m http.server 8473 --bind 127.0.0.1 --directory website
```

Then open http://127.0.0.1:8473/ (and `/cs/`, `/ja/`…).

## Deploy

Upload the contents of this folder (not the folder itself) to the web root of
the hosting, e.g. over FTP. `README.md` does not need to go up. The sources in
`tools/website/` are not part of the site.

## Mac download

The "Download for Mac" button points to `download/LuNetka.dmg` on the same
host. The `.dmg` is not in git (`website/download/` is ignored). For each new
build, take `build/LuNetka-<version>.dmg` from `macos/build.sh`, rename it to
`LuNetka.dmg` and upload it to `download/` in the web root, so the link never
changes. The link carries the build number (`MAC_DMG` in
`tools/website/build.py`, e.g. `download/LuNetka.dmg?b=145`) so browsers do not
reuse a cached older file: raise it to the new build (`build/build-info.json`),
run `build.py` and upload the `.dmg` first, then the pages.

The app is not signed with a Developer ID yet, so the page explains
**Open Anyway** in System Settings → Privacy & Security. The right-click →
Open trick no longer works on macOS 15 and newer, so it is not mentioned. Once
the app is signed and notarized, drop that paragraph and the "beta" badges.

## Home Assistant

The Home Assistant card has three ways in, so it works wherever someone's
Home Assistant runs:

- **Add to Home Assistant**: a plain link to My Home Assistant
  (`my.home-assistant.io/redirect/supervisor_app`), which asks once for the
  address of the visitor's Home Assistant and remembers it. The official badge
  image is not used (it would be an external request); the button is our own.
- **The address field** (needs JavaScript; hidden without it): the visitor
  types the address they open Home Assistant at, `site.js` turns it into an
  origin (`homeassistant.local` or an IP → `http://…:8123`, a domain name →
  `https://`, a pasted URL keeps its scheme and port, a path is dropped) and
  opens `<origin>/_my_redirect/supervisor_app?app=…&repository_url=…` in a new
  tab: the same redirect, straight in their Home Assistant, without My Home
  Assistant. The address is kept in `localStorage` only.
- **By hand**: the repository URL with a copy button.

The app id (`83230b16_lunetka`) and the repository URL are in `page.html`;
`tests/test_packaging.py` checks them against the branch.

## Support links

The support section has cards for GitHub Sponsors, Ko-fi, a Bitcoin address and
a Lightning address. A card stays hidden until its link (`href`) or address is
filled in, in `tools/website/page.html` (then run `build.py`).

## Screenshots

The screenshots and the flow animation show the author's own home network
(its device names and addresses are visible on purpose) with live data
simulated by the demo mode. Each language has its own set, taken with the app
set to that language. To retake them:

```bash
# 1. the demo simulator on a copy of a config (a spare port, an empty scratch DATA_DIR)
.venv/bin/python tools/website/demo_server.py CONFIG.yaml --port 8491 --data /tmp/lunetka-shots-demo
# 2. the same, as a normal server on another empty folder: shows the setup wizard
.venv/bin/python tools/website/demo_server.py CONFIG.yaml --wizard --port 8492 --data /tmp/lunetka-shots-wizard
# 3. all languages (or --langs en,cs, --only flow,detail)
node tools/website/shots.mjs --demo http://127.0.0.1:8491 --wizard http://127.0.0.1:8492 --detail "True NAS"
python3 tools/website/build.py
```

- `demo_server.py` runs `backend/demo` on any config without changing the
  backend: it replaces the demo's per-device tables with ones derived by type
  (PCs and TVs on at their hours, a 5G modem's nightly reconnect, one flaky
  Wi-Fi device, Tailscale direct and relayed, link speeds, change-log edits).
  The weekly summary text is `tools/website/summary/<lang>.md`. It never reads
  or writes the real `data/` folder and never touches the real network.
- `shots.mjs` needs only Node.js 22+, Google Chrome (headless, a throwaway
  profile) and ImageMagick (`magick`). Pages are 1440×900 at 2×; panels are
  cropped and saved at 1100×813, the wizard at its card, the flow animation
  at the first site (40 frames, 80 ms, WebP quality 62). The demo banner and
  the summary's "example text" notes are hidden in the shots.
- The wizard server must start on an empty folder: the script sets a
  throwaway admin password there so the wizard skips its password step.
- The config itself is not in git. Expect about 0.9 MB of images per
  language, most of it the animation.
