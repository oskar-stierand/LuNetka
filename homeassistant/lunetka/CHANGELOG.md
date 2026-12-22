# Changelog

The full history of LuNetka is in
[CHANGELOG.md](https://github.com/oskar-stierand/LuNetka/blob/main/CHANGELOG.md)
in the repository.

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
