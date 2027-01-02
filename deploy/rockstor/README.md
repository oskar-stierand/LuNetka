# LuNetka as a Rockstor Rock-on

`lunetka.json` is a Rock-on profile for [Rockstor](https://rockstor.com), in the
format of [rockstor/rockon-registry](https://github.com/rockstor/rockon-registry).
It is not in Rockstor's registry yet: the submission is waiting for review
([issue 561](https://github.com/rockstor/rockon-registry/issues/561),
[pull request 562](https://github.com/rockstor/rockon-registry/pull/562)).
Until it is merged, it can be used as a local Rock-on (below).

## What it sets

- image `ghcr.io/oskar-stierand/lunetka` (tag `latest`, amd64 and arm64);
- `--net host`, so the device search sees the LAN (the same as the NetAlertX Rock-on);
- one Share mounted at `/data`; LuNetka hands it to its own user (568:568) at start
  and then drops root, so the Share needs no owner set beforehand;
- the Web-UI button opens port 8467. With the host network the port cannot be
  remapped, so the label says `[must be 8467]`;
- no environment fields: the Rock-on form has no defaults, and LuNetka needs none.

## Use it now (local Rock-on)

1. Have the Rock-on service configured and on (System → Services → Rock-on).
2. Copy `lunetka.json` to `/opt/rockstor/rockons-metastore/lunetka.json` on the NAS.
3. Rock-ons → Update, then install "LuNetka" from the All tab and pick a Share.
4. Open `http://<nas>:8467`.

## Tested

2027-01-02, in a throwaway virtual machine (arm64): Rockstor 5.5.6-0 installed from
Rockstor's package repository on openSUSE Leap 16.1, Docker 29.7.2, LuNetka 0.9.22.

- Rockstor loaded the profile from `rockons-metastore` and listed "LuNetka".
- Install through Rockstor's API: state `installed`, status `started`; the container
  runs with the host network, restart policy `unless-stopped`, `/mnt2/<share>:/data`.
- The server process runs as 568:568 with only `NET_RAW`; the Share's files belong
  to 568:568; the Share itself was created by Rockstor as root.
- Web-UI answers 200 on 8467; the first password can be set; the device search sees
  the host's subnet as local (`container_network: false`) and found the gateway
  with its MAC address.
- Stop and start through Rockstor work; after a reboot the Rock-on is running again
  and the data is still there; uninstall removes the container and keeps the Share.

Not covered: amd64; a real LAN; Rockstor's Web-UI itself (the install form, the
Web-UI button) — everything went through the API the Web-UI calls; Rockstor's own
installer image (the virtual machine was Leap with Rockstor's package, with the
root moved to btrfs and disk serial numbers faked by a udev rule, because the
hypervisor gives none); the `rockon-validator` tool.

## Submitting to the registry

Submitted on 2027-01-02 (links above). Rockstor's rules: open an issue first, then one pull request per Rock-on that
links the issue and says how it was tested; `lunetka.json` in the repository root
and a line `"lunetka": "lunetka.json",` in `root.json`, in alphabetical order
(between `luanti` and `lyrion music server`).
