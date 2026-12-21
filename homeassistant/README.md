# LuNetka for Home Assistant

This folder holds LuNetka as a Home Assistant **app** (until 2025 called an
"add-on"). It is the whole content of a separate app repository,
`github.com/LuNetka/home-assistant`, which is created when the project moves to
the `LuNetka` organization. A separate repository, because the Supervisor reads
`repository.yaml` from the root of the repository, clones all of it and
treats every `config.yaml` in it as an app (LuNetka's own
`backend/demo/config.yaml` would log a warning in every Home Assistant).

| Path | What it is |
|---|---|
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
  (`NET_RAW`) = **5**.
- `stage: experimental` until it ran on a real Home Assistant OS.

## Checks

- **Linter**: `frenck/action-app-linter` (the former
  `frenck/action-addon-linter`). In CI of the app repository:

  ```yaml
  - uses: frenck/action-app-linter@v3.0.0
    with:
      path: ./lunetka
  ```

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

## Before publishing

1. A release with `backend/hassio.py` exists (0.9.9 or newer) and `version`
   is that tag.
2. Create `github.com/LuNetka/home-assistant`, copy this folder's content
   to its root, add the linter workflow, and change `image` / `url` to the
   organization.
3. Test on a real Home Assistant OS (amd64 and, ideally, a Raspberry Pi):
   install from the repository, the panel, ping, the device search, a Home
   Assistant entity check and notification, `lan_access` off, an update and
   a backup restore. Then remove `stage: experimental`.
4. Optional: the "Add repository" My button in the README:
   `https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2FLuNetka%2Fhome-assistant`.

## Draft for the website (install section)

> **Home Assistant.** In Home Assistant open *Settings → Apps → Install app*
> → ⋮ → *Repositories* and add `https://github.com/LuNetka/home-assistant`.
> Install **LuNetka**, start it and open it from the sidebar: you are already
> logged in with your Home Assistant account, and Home Assistant entities and
> notifications work without a token. The map is also at
> `http://<home-assistant>:8467` in your network.
