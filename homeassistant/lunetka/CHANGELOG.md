# Changelog

The full history of LuNetka is in
[CHANGELOG.md](https://github.com/oskar-stierand/LuNetka/blob/main/CHANGELOG.md)
in the repository.

## 0.9.22

- New: mesh networks. A router or access point can be marked as a mesh node;
  the map draws its backhaul as a mesh link and marks the nodes with MESH.
- New: virtual machines and containers as device types, drawn under the host
  they run on.
- New: a read-only Pangolin integration (Settings → Integrations): which
  devices run a site connector, whether their tunnel is up and what is
  published from them.
- Settings: opening a device no longer shows an unsaved change by itself, and
  "Unsaved changes" unfolds a list of what would be saved.

## 0.9.21

- New: once a day LuNetka asks GitHub whether a newer version is out and says
  so in its change log and in Settings → General. From the download counts the
  project learns how many servers run which version and how they were
  installed; nothing about your network is sent. Turn it off in Settings →
  General → New versions. Home Assistant itself still offers the update.
- The running version is shown on the map (the legend bar) and in Settings.
- "Measure connection" opens as a window over the map.

## 0.9.20

- Fixed: under 0.9.19 the app could not be stopped cleanly (every stop or
  restart ended with exit code 1), because its AppArmor profile did not let the
  init process pass the stop signal on.
- The speed test opened from the sidebar measures the download and links to
  LuNetka's own address (port 8467) for the full test; a result is stored only
  there, where LuNetka can tell which device is measuring.
- The app is no longer marked experimental.

## 0.9.19

- The app has its own AppArmor profile: LuNetka may read its image and run the
  programs in it, and write only to its data folder and `/tmp`. The security
  rating rises from 5 to 6.
- The device list loads its availability and latency charts faster: one request
  per screen instead of one per device.

## 0.9.18

- The Tailscale line on the map now works in this app too: where the Tailscale
  status cannot be read, the device's 100.x address is pinged.
- Internet traffic on the map: a router's card and the location's name show
  "↓ … · ↑ …" where the router shares its counters over UPnP (or hangs on an
  SNMP switch port). Routers in other locations are asked as well.
- Settings tabs by intent: Devices, Alerts, Integrations, AI assistant,
  General, Access. The AI assistant has a tab of its own.
- Found devices can be shown as a sortable table, with type or parent set for
  all ticked rows at once.
- Small "?" help at switch, access point, SNMP and Tailscale.
- A device added a minute ago, not saved yet, can be suggested as a parent.
- Opened directly on its port under a domain name of your own, LuNetka asks an
  administrator to log in once under that name (protection against DNS
  rebinding). The sidebar panel and IP addresses work as before.

## 0.9.17

- Settings has one save bar at the bottom edge: it saves the configuration,
  an open device form and all tokens together.
- A shorter device form: the basics first; ports, behaviour and advanced
  settings are folded.
- A simpler device search: one button, a list of checkboxes, and services in
  words with their port numbers.
- A shorter first-run wizard: the ticked devices are the map, with Back and
  Next always in view.
- Fixes in monitoring (no false "online" through Tailscale, no "back online"
  message without a "down" one) and in cable wiring.
- After moving Home Assistant, TrueNAS or UniFi to another address, enter the
  token or key again: a stored one is only sent to the address it was saved for.

## 0.9.16

- Every device connected by a cable has a port on the map and while wiring:
  an RJ45 jack, or an SFP slot for fiber. Nothing has to be set.
- A NAS can have a port count (LAN and SFP) in its settings.
- An extra cable between two devices takes a free port on the map.
- Before going back to 0.9.15 or older, remove the port count of a NAS: older
  versions refuse such a configuration.

## 0.9.15

- Wiring on the map: press "Wiring" and drag a device or a cable to another
  port, device or location, or take a cable out. Every change can be undone.
- A device plugged into another location is drawn at the bottom of its own
  location instead of the top.
- The legend of the map starts folded.
- Stopping the app is no longer reported as "did not handle SIGTERM". The
  update to this version still stops the old one, so the warning can appear
  one last time.

## 0.9.14

- SFP ports and fiber cables on the map: a router, a switch or an access
  point can have SFP ports next to the RJ45 ones, and a device can say which
  of its own ports leads to its parent.
- Lines between locations go around the cards instead of behind them.
- The device that hands out IP addresses can be marked as the DHCP server;
  its detail starts a device search of its network.
- Going back: 0.9.13 cannot read a configuration in which the new options
  were set. Make a backup before the update.

## 0.9.13

- A phone or a laptop that left is "not in the network", not an outage: no
  alert, no effect on availability. After 14 days LuNetka asks whether to
  keep it on the map.
- Devices are recognized by their MAC address when their IP address changes:
  phones and laptops are followed, for the others an update is offered.
- Device search: more sources of names, better types, new devices apart from
  those already on the map.
- When Home Assistant does not answer, its devices are "unknown" with one
  alert, not an outage of each of them. An outage of a whole remote site is
  reported.
- Going back: 0.9.12 cannot read a configuration in which the new options
  were set. Make a backup before the update.

## 0.9.12

- Fixes from a review of the whole code: the map can no longer be broken by
  a speed-test result or by two links between the same devices; a device
  with a failing HTTP check is not shown online just because it answers over
  Tailscale; the port scan does not write to print ports; "also send the
  weekly summary" survives a save; leaving Settings with unsaved changes by
  a reload asks first.

## 0.9.11

- A larger arrow for folding and opening the legend.

## 0.9.10

- The map header fits the panel beside the Home Assistant sidebar: the
  buttons show only their icons when space is short, and on a phone the AI
  assistant and the bell stay visible with a ☰ menu for the rest. The
  network name no longer runs over the LuNetka logo.
- The legend folds into one line and opens again on a click.

## 0.9.9

- First version of LuNetka as a Home Assistant app: the sidebar panel
  (Ingress) with your Home Assistant login, Home Assistant entities and
  notifications through the Supervisor without a token, and the option
  "Access from the network".
