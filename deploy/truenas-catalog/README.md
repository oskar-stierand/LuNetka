# LuNetka for the TrueNAS app catalog

This folder holds LuNetka as an app of the official TrueNAS catalog
([truenas/apps](https://github.com/truenas/apps), `community` train). **Listed
since 2026-12-22**: <https://apps.truenas.com/catalog/lunetka/>, merged as
[#7051](https://github.com/truenas/apps/pull/7051). The catalog's copy is the
one that counts; `lunetka/` here is the state at the merge (0.9.12), and later
version bumps happen only there.

| Path | What it is |
|---|---|
| `lunetka/` | The app, exactly as `ix-dev/community/lunetka/` in `truenas/apps` |
| `assets/icon.svg`, `assets/icon.png` | The icon: the LuNetka mark on the app's dark background (the light nodes of `frontend/public/favicon.svg` vanish on a light page) |
| `assets/screenshot1-3.png` | Screenshots of the demo network (`LUNETKA_DEMO=1`): the map, a device's details, the network review |
| `APP-REQUEST.md` | Drafts of the *App Request* issue and the PR description, ready to paste |
| `POSTUP-ZALISTOVANI.md` | The step-by-step procedure from the fork to the listing (Czech, for the author) |
| `truenas-test-app.yaml` | The rendered app as a Custom App YAML, for a trial on your own NAS ([TEST-NA-TRUENASU.md](TEST-NA-TRUENASU.md)) |

## The app

- **Image**: `ix_values.yaml` → `images.image` (`repository` + `tag`). It is
  the only place with the image path: `ghcr.io/oskar-stierand/lunetka` (the
  repository stays under the author's account, see
  [docs/move-to-organization.md](../../docs/move-to-organization.md)). The
  catalog wants the tag pinned by digest (`"0.9.8@sha256:…"`); Renovate then
  bumps it with every release.
- **Runs as** `run_as` (default 568:568, TrueNAS's `apps`): the container
  starts as root with only `NET_RAW`, `SETUID` and `SETGID` (all others
  dropped, `no-new-privileges`), and the image's entrypoint switches at once
  to `LUNETKA_UID:LUNETKA_GID`, keeping `NET_RAW` as an ambient capability.
  The catalog's permissions container makes an ixVolume writable for that
  user; the entrypoint changes no owners here (it has no `CHOWN`).
- **Why not `user: 568:568` directly**: under `no-new-privileges` a non-root
  user gets no capabilities, so ping would depend on the host allowing
  unprivileged ICMP (`net.ipv4.ping_group_range`). TrueNAS 25.10 does not
  (`1 0`), and on the host network that is what counts. When ICMP is not
  allowed anyway, ping checks show `icmp_not_permitted` (unknown) instead of
  "down".
- **Network**: *Host Network* on by default, because device discovery, UPnP
  and the NIC speed need it; the README of the app shows the
  *Host Networking* risk. Port **30688** (from `port_validation.py`, unique
  in the catalog; 30684 was taken by `cleanuparr` on 2026-12-21); with host
  network it is the port LuNetka listens on (`LUNETKA_PORT`).
- **Storage**: `data` (ixVolume by default, or a host path) at `/data`; an
  optional read-only mount of the Tailscale app's socket directory at
  `/var/run/tailscale` (like the `docktail` app does).
- Everything else (Home Assistant, TrueNAS API, alerts, the AI assistant) is
  set in LuNetka's own wizard and Settings; the form only has the standard
  groups.

## Checking it locally

With a clone of `truenas/apps`, Docker and the Python packages of its
`pyproject.toml`:

```bash
cp -R deploy/truenas-catalog/lunetka <apps>/ix-dev/community/
cd <apps>
./.github/scripts/ci.py --app lunetka --train community --test-file basic-values.yaml
./.github/scripts/ci.py --app lunetka --train community --test-file host-network-values.yaml
./.github/scripts/check_metadata.py --train community --app lunetka
./.github/scripts/port_validation.py
```

`ci.py` vendors the library, fills `lib_version_hash`, regenerates the
metadata (`capabilities`, `run_as_context`, `risks`, `item.yaml`, the
README's warnings) and starts the app until it is healthy. Copy `app.yaml`,
`item.yaml` and `README.md` back here when they change.

On a Mac with Apple silicon the renderer image (amd64 only) runs under
emulation, which lacks the `openat2` system call; a local wrapper image that
falls back to `open` was used for the run on 2026-12-19. Both test files
passed there, the app was healthy.

## Before the pull request (done, kept for reference)

The whole procedure, step by step: [POSTUP-ZALISTOVANI.md](POSTUP-ZALISTOVANI.md).

1. A release with the non-root image (0.9.8 or newer) exists; pin
   `tag: "<version>@sha256:<digest>"` and set `app_version` to it. Done for
   0.9.9 on 2026-12-21.
2. The test on your own TrueNAS passed ([TEST-NA-TRUENASU.md](TEST-NA-TRUENASU.md)).
3. Open an *App Request* issue in `truenas/apps` first (the PR template asks
   for it; the text is drafted in [APP-REQUEST.md](APP-REQUEST.md)), then the PR
   from the fork **`oskar-stierand/apps`** (on `truenas/apps` click *Fork*,
   owner `oskar-stierand`, the same account as the repository and the
   image), with *Allow edits by maintainers* ticked so that reviewers can push
   small fixes themselves; copy any change made in the fork back here. In
   the fork: copy `lunetka/` to
   `ix-dev/community/lunetka/`, run the checks above, rebase on `master`,
   check `port_validation.py` again (30688 must still be free), and add
   `lunetka`, `netka`, `oskar` and `stierand` (the image path) to
   `cspell.config.yaml`.
4. PR description: the template `.github/PULL_REQUEST_TEMPLATE/app_addition.md`,
   tick that an LLM wrote part of it, link the icon and screenshots as raw
   GitHub URLs of `assets/` (the reviewer uploads them to the TrueNAS CDN,
   the URLs in `app.yaml` follow their pattern), and note: why it starts as
   root (ping on TrueNAS's host network, `ping_group_range` is `1 0`) and
   that the server itself runs as `run_as` with `NET_RAW` only; host network
   on by default and why.
5. Updates afterwards are automatic (Renovate); no PRs just to bump the
   version.
