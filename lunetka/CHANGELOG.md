# Changelog

The full history of LuNetka is in
[CHANGELOG.md](https://github.com/oskar-stierand/LuNetka/blob/main/CHANGELOG.md)
in the repository.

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
