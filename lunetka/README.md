# LuNetka

A live map of your home network: internet → router → switch / access point →
devices, with each device's status (ping, HTTP, Home Assistant entities,
TrueNAS, UniFi, Tailscale), outage alerts, history and a change log. It opens
in the Home Assistant sidebar.

- Finds the devices in your network and proposes the map.
- Checks Home Assistant entities and sends alerts to Home Assistant
  notifications with no access token to create.
- Works in your network only: no cloud account. On its own it only asks GitHub
  once a day whether a newer version is out (you can turn that off in Settings).

See the **Documentation** tab for the setup, the options and the limits.
