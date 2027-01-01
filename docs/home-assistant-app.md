# LuNetka for Home Assistant

The folder [`homeassistant/`](../homeassistant/) holds LuNetka as a Home
Assistant **app** (until 2025 called an "add-on"). It is the whole content of the
**`home-assistant` branch** of this repository, which users add to Home
Assistant as `https://github.com/oskar-stierand/LuNetka#home-assistant`
(created 2026-12-21). The Supervisor accepts `URL#branch` (`RE_REPOSITORY`
in its `validate.py`), clones only that branch and reads `repository.yaml`
from its root; every `config.yaml` it finds is an app, so `main` itself
cannot be the app repository (`backend/demo/config.yaml` would log a warning
in every Home Assistant). A branch rather than a separate repository: one
repository for everything (the user's choice); a git submodule would not
help, the Supervisor reads the root of what it clones.

**Why not in the default app store.** The app store shows five repositories
without the user adding one: Official apps, Home Assistant Community Apps,
ESPHome, Music Assistant and local apps; Community Apps does not accept
third-party apps (2026-12). Every other app comes from its own repository, so
the README and the website carry a My Home Assistant button that adds the
repository and opens LuNetka in the store in one click:
`https://my.home-assistant.io/redirect/supervisor_app/?app=83230b16_lunetka&repository_url=…`.
`83230b16` is the Supervisor's id of the repository (the first 8 characters
of the SHA-1 of its lowercased URL including `#home-assistant`), so the
button breaks if the repository or the branch is renamed.

**Change the app here, never in the branch**: `tools/ha_branch_sync.sh`
copies this folder to the `home-assistant` branch and pushes it.

| Path | What it is |
|---|---|
| `README.md` | The branch's front page with the button (user-facing) |
| `LICENSE` | AGPL-3.0-or-later, a copy of the main `LICENSE` |
| `.github/workflows/lint.yaml` | The app linter, run on pushes to the branch (inert on `main`, where it is not in the root `.github/`) |

| `repository.yaml` | The repository's name and maintainer |
| `lunetka/config.yaml` | The app: image, host network, `NET_RAW`, Ingress, Home Assistant API, the `lan_access` option |
| `lunetka/DOCS.md` | The **Documentation** tab: setup, options, network, Tailscale, password |
| `lunetka/README.md` | The short introduction shown before installing |
| `lunetka/CHANGELOG.md` | The **Changelog** tab |
| `lunetka/icon.png`, `lunetka/logo.png` | 128×128 icon and 250×100 logo (from `deploy/truenas-catalog/assets/icon.svg`) |
| `lunetka/translations/` | Names and descriptions of the options (en, cs) |

## How it works

- **Image**: the same multi-arch image as Docker and TrueNAS
  (`ghcr.io/oskar-stierand/lunetka`, amd64 + arm64), no Home Assistant build.
  The Supervisor pulls `image:version`, so **`version` must be a published
  tag** (the release workflow publishes `X.Y.Z`). The image and `url` are in
  `config.yaml` only; change them at the move to the organization.
- **`LUNETKA_INSTALL=homeassistant`** (set in `config.yaml`) turns on
  `backend/hassio.py`:
  - **Ingress login**: a request from the Supervisor (`172.30.32.2`) with
    `X-Remote-User-Id` is LuNetka's admin. The panel is admin-only
    (`panel_admin` defaults to true). `FORWARDED_ALLOW_IPS=""` stops uvicorn
    from taking the peer address from `X-Forwarded-For`, so no local process
    can pose as the Supervisor.
  - **First password only from the panel**: `/api/setup/password` from the
    LAN answers 403 `set_password_in_home_assistant`; the panel sets and
    changes the password without the current one.
  - **Home Assistant API**: without a Home Assistant URL and token of its own
    (or with the URL `http://supervisor/core` and no token), LuNetka uses
    `http://supervisor/core` with `SUPERVISOR_TOKEN` (`homeassistant_api: true`).
  - **`lan_access: false`** (`/data/options.json`): only `172.30.32.2` and
    loopback (the image's `HEALTHCHECK`) get an answer, everything else 403
    `lan_access_disabled`.
- **Port 8467** is both the LAN port and `ingress_port`. With the host network
  the Supervisor connects to it on the host; the server is the same.
- **Data**: the Supervisor mounts `/data` (= LuNetka's `DATA_DIR`) and writes
  `options.json` there. The image's entrypoint hands `/data` to uid 568 and
  drops to it, keeping `NET_RAW`.
- **Security rating** (Supervisor): 5 + 2 (Ingress) − 1 (host network) − 1
  (`NET_RAW`) + 1 (its own AppArmor profile, `apparmor.txt`) = **6**.
- `stage`: stable (the default) since 2026-12-29; `experimental` until the
  tests on a real Home Assistant OS were done.

## Checks

- **Linter**: `frenck/action-app-linter` (the former
  `frenck/action-addon-linter`) `v2.21.3` in the branch's CI
  (`.github/workflows/lint.yaml`; its README shows `@v3.0.0`, a tag that
  does not exist yet).

  Locally: `uvx --from git+https://github.com/frenck/action-app-linter app-linter ./lunetka`.
  On 2026-12-21 the config was checked against the linter's schema
  (`src/applinter/schemas/config.schema.json`: 0 errors) and against the
  rules in its source (`rules/config.py`, `rules/translations.py`); the
  linter itself was not run.
- `tests/test_hassio.py` (backend) and `tests/test_packaging.py` (this
  folder agrees with the Dockerfile and the backend).
- **Local run without Home Assistant** (2026-12-21): the image on a Docker
  network `172.30.32.0/23` like `hassio`, an nginx at `172.30.32.2` with the
  alias `supervisor` as the fake Supervisor (Ingress at
  `/api/hassio_ingress/<token>/` with the `X-Remote-User-*` and
  `X-Ingress-Path` / `X-Forwarded-Prefix` headers, and `/core/api/states`
  checking the bearer token). See the changelog entry for the results.

## Publishing

1. ~~A release with `backend/hassio.py` exists and `version` is that tag.~~
   0.9.9 (2026-12-21), 0.9.10, 0.9.11 (2026-12-21), 0.9.12 (2026-12-22),
   0.9.13 (2026-12-24), 0.9.14 (2026-12-28),
   0.9.15 (2026-12-28), 0.9.16 (2026-12-28),
   0.9.17 (2026-12-28), 0.9.18 (2026-12-29), 0.9.19 (2026-12-29), 0.9.20 (2026-12-29),
   0.9.21 (2026-12-31), 0.9.22 (2027-01-01). Every new LuNetka release: raise `version` in
   `lunetka/config.yaml` and add a section to `lunetka/CHANGELOG.md` **after**
   the image of that tag is published, then run `tools/ha_branch_sync.sh`.
   The Supervisor offers the update when `version` changes.
2. ~~Create the app repository~~ the `home-assistant` branch with the
   linter in CI (2026-12-21).
3. Test on a real Home Assistant OS (amd64 and, ideally, a Raspberry Pi):
   install with the button, the panel, ping, the device search, a Home
   Assistant entity check and notification, `lan_access` off, an update and
   a backup restore. Then remove `stage: experimental`. First run on
   2026-12-21 (the author's Home Assistant OS): the button, install, the
   panel with the Home Assistant login, the wizard, a backup upload and ping.
   Done on 2026-12-29: the user reported all of it as passed, including a
   backup restore and the second architecture, and `stage: experimental`
   was removed.
4. Optional: list `https://github.com/oskar-stierand/LuNetka#home-assistant` in the unofficial catalog
   [Gluxur/ha-community-apps](https://github.com/Gluxur/ha-community-apps)
   and post in the *Share your Projects* category of the Home Assistant
   forum.
