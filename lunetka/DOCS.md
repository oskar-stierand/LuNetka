# LuNetka

LuNetka draws a live map of your home network and watches every device on it.
This app runs it next to Home Assistant and puts it in the sidebar.

## Installation

1. Add the repository: the **Add to Home Assistant** button in
   [LuNetka's Home Assistant page](https://github.com/oskar-stierand/LuNetka/tree/home-assistant)
   does it in one click; or **Settings → Apps → Install app** → the **⋮**
   menu (top right) → **Repositories**, and add
   `https://github.com/oskar-stierand/LuNetka#home-assistant`.
2. Find **LuNetka** in the store, **Install**, then **Start**. Turn on
   **Show in sidebar**.
3. Open **LuNetka** from the sidebar. The setup wizard starts: pick the
   language, name your network and let LuNetka find your devices (or load a
   backup from another LuNetka).

You are logged in with your Home Assistant account: in the sidebar panel
you are LuNetka's admin and no LuNetka password is needed. Only
Home Assistant administrators see the panel.

## Options

### Access from the network (`lan_access`)

On (the default): LuNetka is also at `http://<home-assistant>:8467` in your
network, for example on a tablet on the wall or a phone. Anyone in your
network can see the map there (read-only, as in every LuNetka install);
changing anything needs LuNetka's admin password.

The first password can only be set from the sidebar panel: **Settings →
Access**. Until then the network address shows the map and points to Home
Assistant for the setup, so nobody else in your network can claim the admin.

Off: LuNetka answers only the Home Assistant sidebar (and its own health
check). The port stays in use, because the app runs on the host network.

## Network and privileges

- **Host network.** LuNetka sees your network like any other device. The
  device search (ping sweep, ARP, UPnP), UniFi and TP-Link discovery, the
  router's speed over UPnP and the network card's speed all need it. LuNetka
  listens on port **8467**; it cannot be changed in this app, so the port
  must be free on the Home Assistant host.
- **`NET_RAW`.** For ping. The server itself runs as an unprivileged user
  (uid 568) and keeps only this capability.
- **Home Assistant API.** LuNetka checks entities and sends notifications
  through the Supervisor. In **Settings → Integrations** the Home Assistant
  address shows `http://supervisor/core`, and there is no token to create.
  To watch another Home Assistant instead, enter its address and a
  long-lived token there; they take precedence.

## Tailscale

The Tailscale app for Home Assistant keeps its control socket inside its own
container, so LuNetka cannot read the tailnet status:

- **Tailscale checks** (online, direct or relayed) show "unknown". Choose
  **Ping** instead for devices in your tailnet: with the Tailscale app's
  default settings (*userspace networking* off) the Home Assistant host has a
  `tailscale0` interface, so LuNetka can ping `100.x.y.z` addresses.
- **Remote sites:** turn on **Accept routes** in the Tailscale app (and keep
  *userspace networking* off). LuNetka then pings and scans the subnets other
  sites offer, as if they were at home. See "Remote sites over Tailscale" in
  the [README](https://github.com/oskar-stierand/LuNetka#remote-sites-over-tailscale-subnet-router).
- The **Tailscale step of the wizard** (the list of your tailnet devices)
  stays empty. Add those devices by hand.

## Data and backups

LuNetka keeps its settings, password, history and change log in the app's
data folder, which Home Assistant backups include. **Settings → General →
Backup** also downloads the configuration as YAML.

## Forgot the password?

Open LuNetka from the sidebar. You are logged in there, and **Settings →
Access** sets a new password without the old one. The login page's
**Forgot password?** also works: the one-time code is in the app's **Log**
tab (the line "LuNetka password reset code").

## Limitations

- The port is fixed at 8467.
- In the sidebar there is no logout. Home Assistant owns the session.
- Tailscale checks need the tailnet status, which this app cannot read (see
  above).

## Support

Questions and bugs:
[GitHub issues](https://github.com/oskar-stierand/LuNetka/issues).
LuNetka is free software under the AGPL-3.0-or-later license.
