# LuNetka for Synology (a package for Package Center)

**Status: experimental, never installed on a Synology NAS.** The package is
built and its structure is checked by tests, but nobody has installed it on
DSM yet. So that a tester can find it, each release has the `.spk` attached
(a step in `.github/workflows/release.yml`), the main README describes it as
experimental, and issue #9 ("Synology package: testers wanted") asks for the
test below and collects the results.

A Synology `.spk` that runs LuNetka as a **Container Manager project**. DSM
7.2.1 and later let a package hand a compose file to Container Manager (the
"Docker Project" resource worker): the project is created when the package is
installed, starts and stops with the package, and is removed with it. So the
user installs one file in Package Center and writes no compose file.

| Path | What it is |
|---|---|
| `package/INFO.in` | the package's properties; `@VERSION@` and `@BUILD@` are filled in by the build |
| `package/conf/resource` | the `docker-project` resource: project `lunetka` from `target/app` |
| `package/conf/privilege` | the package's scripts run as the package's own user, not root |
| `package/target/app/compose.yaml` | the project; the image tag is the package's version |
| `package/target/ui/` | the entry in DSM's main menu (opens port 8467) and its icons |
| `package/scripts/` | the lifecycle scripts; only `start-stop-status` does anything (asks `/api/healthz`) |
| `package/PACKAGE_ICON*.PNG` | icons for Package Center, made from `docs/brand/logo-512.png` |
| `build.py` | builds `dist/lunetka-<version>.spk` |

## Build

```
python3 deploy/synology/build.py            # version from frontend/package.json
python3 deploy/synology/build.py --version 0.9.22 --out /tmp/spk
```

An `.spk` is a plain tar, so the build needs only Python, not Synology's
toolkit (`pkgscripts-ng`); it writes what that toolkit's `pkg_make_package`
and `pkg_make_spk` write. `tests/test_synology_package.py` checks the result.

## What the package sets

- **Needs** DSM 7.2 and Container Manager 20.10.23-1432 or newer
  (`install_dep_packages`); Package Center offers to install it.
- **`arch="noarch"`**: one file for every model. The image itself exists for
  amd64 and arm64 only, so it does not run on 32-bit ARM models.
- **Host network**, as everywhere else: the LAN search needs it. The page is
  on port 8467 of the NAS; `checkport` makes Package Center refuse the
  install if the port is taken.
- **Image pinned to the package's version** (`:0.9.22`, not `:latest`), so a
  package and what it runs always belong together. A new version is a new
  `.spk`.
- **Data in the package's own folder**, `/var/packages/lunetka/var/data`
  (that is `/volumeN/@appdata/lunetka/data`), not in a shared folder. Shared
  folders on DSM are governed by ACLs, and a container that switches to its
  own user often cannot write there; the package folder has plain Unix
  permissions, which is what the image's entrypoint expects (it gives the
  folder to 568:568 and drops root).
- **Not privileged, no added capability.** Docker's defaults have `NET_RAW`.
- `LUNETKA_INSTALL` stays `docker`: the daily check for a new version then
  advises to pull the image, which is the wrong advice for a package. A
  `synology` install kind (backend + texts) is the fix once the package works.
- No Tailscale socket mount and no install wizard yet.

Modelled on a package that does the same and is in real use:
<https://github.com/PBH-BTN/PeerBanHelper/tree/dev/pkg/synopkg/PeerBanHelperPackage>.
Synology's description of the worker:
<https://help.synology.com/developer-guide/resource_acquisition/docker-project.html>.

## What is not known (nothing here was run on DSM)

1. Whether Package Center accepts the file at all (INFO, the tar layout with
   a gzip `package.tgz`; Synology's toolkit writes xz under the same name).
2. Whether Container Manager may bind-mount `/var/packages/lunetka/var/data`
   and whether the folder's owner may be changed to 568:568 by the container.
3. Whether ping works in the container on DSM after the drop from root.
4. What the package's status shows while the container is still starting
   (`start-stop-status status` says "not running" until the page answers).
5. Whether the data survives an upgrade and what an uninstall does with it
   (DSM is expected to remove `@appdata/lunetka`).
6. Whether the main-menu entry opens `http://<nas>:8467/`.

## Checklist for the first test on a NAS

DSM 7.2.1 or newer, Container Manager installed.

1. Package Center → **Manual Install** → `lunetka-<version>.spk`. DSM warns
   that the package is from an unknown publisher; continue.
2. The package shows **Running**; Container Manager → Project has `lunetka`
   and its container is healthy.
3. `http://<nas>:8467/` opens the wizard; **Open** in Package Center and the
   LuNetka icon in the main menu lead there too.
4. Set a password, run the device search: it finds devices of the LAN and the
   subnet is not reported as a container network.
5. Add the router to the map: its ping is green.
6. Stop and start the package in Package Center: the container stops and
   starts; the map and the password are still there.
7. Reboot the NAS: LuNetka comes back by itself.
8. Install the same `.spk` again (an upgrade): the data is still there.
9. Uninstall: the project and the container are gone. Note whether
   `/volumeN/@appdata/lunetka` is gone too.

If a step fails: Package Center's message, `/var/log/packages/lunetka.log`
and the container's log in Container Manager say why.

## Distribution, once it works

- Drop "experimental" in the main README and close issue #9. The `.spk` is
  already attached to each release.
- Synology's own Package Center takes third-party packages after a developer
  application and a review on several DSM versions and models
  (<https://help.synology.com/developer-guide/publish_package/get_start.html>);
  a free package must stay free. Not started.
