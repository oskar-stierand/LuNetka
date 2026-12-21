# LuNetka for Home Assistant

[![Open your Home Assistant instance and show LuNetka in the app store.](https://my.home-assistant.io/badges/supervisor_app.svg)](https://my.home-assistant.io/redirect/supervisor_app/?app=83230b16_lunetka&repository_url=https%3A%2F%2Fgithub.com%2Foskar-stierand%2FLuNetka%23home-assistant)

A live map of your home network with monitoring, as a Home Assistant app
(formerly "add-on") with a sidebar panel. Website:
[lunetka.com](https://lunetka.com), source code:
[oskar-stierand/LuNetka](https://github.com/oskar-stierand/LuNetka).

## Install

Click the button above: Home Assistant asks to add the repository and opens
LuNetka in the app store. Then **Install**, **Start** and turn on **Show in
sidebar**.

Without the button: **Settings → Apps → Install app** → the **⋮** menu (top
right) → **Repositories**, add
`https://github.com/oskar-stierand/LuNetka#home-assistant` (with
`#home-assistant`: this branch), then find
**LuNetka** in the store.

Requires Home Assistant OS or a Supervised install, amd64 or aarch64.
The app is marked **experimental** until it has run on more installations.

## What you get

- The map in the Home Assistant sidebar, logged in with your Home Assistant
  account (only administrators see the panel).
- Home Assistant entities as checks and Home Assistant notifications as
  alerts, with no access token to create.
- The device search in your network, link speeds, history and a change log;
  the map is also at `http://<home-assistant>:8467` in your network (the
  option *Access from the network* turns that off).

More in the app's **Documentation** tab ([DOCS.md](lunetka/DOCS.md)).

## About this branch

This is the `home-assistant` branch of the LuNetka repository. It holds only
the app's description for the Supervisor, which reads the root of the
branch; the app itself is the multi-arch image
`ghcr.io/oskar-stierand/lunetka`. The branch is generated from the
[`homeassistant/`](https://github.com/oskar-stierand/LuNetka/tree/main/homeassistant)
folder on `main` by `tools/ha_branch_sync.sh`: change the app there, never
here. Issues go to the [LuNetka repository](https://github.com/oskar-stierand/LuNetka/issues).

License: AGPL-3.0-or-later.
