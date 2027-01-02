# LuNetka for OpenMediaVault (compose plugin example)

OpenMediaVault has no app store of its own. The closest thing is the
"Add from example" list of the `openmediavault-compose` plugin (omv-extras).
The plugin reads the list live from
<https://github.com/OpenMediaVault-Plugin-Developers/packages/tree/master/compose-files>,
so a merged example reaches every user without a plugin release.

The folder `lunetka/` here is the content of `compose-files/lunetka/` there.

| File | What it is |
|---|---|
| `lunetka/lunetka` | the icon: PNG 256×256, named like the folder, no extension (made from `docs/brand/logo-512.png`) |
| `lunetka/lunetka.yml` | the compose file, with the required `---` / `# Date:` header and links |
| `lunetka/lunetka.env` | the values the user can change (port, user, group) |
| `lunetka/readme` | the one-paragraph description shown in the list |

Rules: the `README.md` of that folder. In short: these four files, no
`env_file` lines, and the contributor leaves `list.json` and `icons.tar.gz`
alone (the maintainer updates them after the merge).

## What the example sets

- **Host network**, like the Unraid template: the LAN scan, UPnP and the NIC
  speed need it. No port mapping; LuNetka listens on `LUNETKA_PORT` (8467).
- **No extra capability and not privileged.** Docker's default set has
  `NET_RAW` (ping) and `SETUID`/`SETGID` (the entrypoint drops from root).
- **`PUID` 1000 / `PGID` 100** (the first user and OMV's `users` group), the
  same defaults as other examples in the list.
- **`:latest`**, as every example there; nothing to update per release.
- **Tailscale** (optional): a commented mount of `/var/run/tailscale`.
- `LUNETKA_INSTALL` is left at the image's `docker`.

## Try it on OpenMediaVault before submitting

1. Services → Compose → Files → **Add** → paste `lunetka.yml` into the file
   and `lunetka.env` into the environment field; replace
   `CHANGE_TO_COMPOSE_DATA_PATH` if the plugin has no shared folder set for it.
2. **Up**. Check: `http://<server>:8467/` opens the wizard, the search finds
   devices, ping works, and the data folder belongs to 1000:100.

## Tested

2027-01-02, in a virtual machine (Debian 13, arm64): openmediavault 8.11.0-3,
openmediavault-compose 8.2.11, Docker 29.10.2, Compose v5.8.1, LuNetka 0.9.22.
The file and its environment were stored through the plugin's RPC the way
"Add from example" stores them, then started with the plugin's **Up**.

- The plugin replaced `CHANGE_TO_COMPOSE_DATA_PATH` with the data shared
  folder and wrote the environment file as given.
- The container came up healthy on the host network; the server process runs
  as 1000:100 with only `NET_RAW`; the data folder and its files belong to
  1000:100 (no user with uid 1000 existed on the machine).
- `http://127.0.0.1:8467/` answered; the first password was set; the device
  search saw the subnet as local (`container_network: false`) and found the
  gateway with its MAC address.
- After a restart of Docker the container came back by itself.

Not covered: amd64 (the machine was arm64), a real home LAN (the machine sat
behind NAT, so the search had only the gateway to find), clicking through the
plugin's web pages, and the Tailscale mount.

## Submit

A pull request to `OpenMediaVault-Plugin-Developers/packages` that adds
`compose-files/lunetka/` with the four files. Say in it that the author of
LuNetka submits it, what the app does, why it uses the host network, and on
which OMV and plugin version it was tried. Recent examples of the same kind:
pull requests 57 (SolidPing) and 58 (Stackyard) there.
