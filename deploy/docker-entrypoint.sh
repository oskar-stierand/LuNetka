#!/bin/sh
# LuNetka's container entrypoint: run the server as an unprivileged user.
#
# - Started as a non-root user (the TrueNAS catalog app, `user:` in compose):
#   nothing to do, the server runs as that user. Pings use unprivileged ICMP
#   sockets (net.ipv4.ping_group_range) or NET_RAW, whichever the host allows.
# - Started as root (the default of the image, so docker-compose and the
#   TrueNAS Custom App YAML keep working unchanged): give DATA_DIR to
#   PUID:PGID (default 568:568, TrueNAS's "apps") once, then drop to that user,
#   keeping only NET_RAW (for ping) as an ambient capability.
# - LUNETKA_RUN_AS_ROOT=1 skips the drop (an escape hatch, not recommended).
set -eu

data="${DATA_DIR:-/data}"

if [ "$(id -u)" != "0" ] || [ "${LUNETKA_RUN_AS_ROOT:-0}" = "1" ]; then
    exec "$@"
fi

uid="${PUID:-568}"
gid="${PGID:-568}"

# Is capability number $2 set in the hex mask of line $1 of /proc/self/status?
has_cap() {
    mask=$(sed -n "s/^$1:[[:space:]]*//p" /proc/self/status)
    [ -n "$mask" ] && [ $(( (0x$mask >> $2) & 1 )) -eq 1 ]
}

# Without SETUID/SETGID (e.g. cap_drop: ALL) root cannot become another user.
if ! has_cap CapEff 6 || ! has_cap CapEff 7; then
    echo "LuNetka: running as root, cannot switch to $uid:$gid (no SETUID/SETGID capability)" >&2
    exec "$@"
fi

mkdir -p "$data"
# Installs created before 0.9.8 have root-owned data: hand it over once.
if [ -n "$(find "$data" \( ! -user "$uid" -o ! -group "$gid" \) -print -quit 2>/dev/null)" ]; then
    echo "LuNetka: changing the owner of $data to $uid:$gid" >&2
    chown -R "$uid:$gid" "$data" || echo "LuNetka: could not change the owner of $data" >&2
fi

# CAP_NET_RAW is 13; keep it only if the container has it at all.
caps=""
if has_cap CapBnd 13; then
    caps="--inh-caps=-all,+net_raw --ambient-caps=-all,+net_raw"
else
    caps="--inh-caps=-all"
fi

export HOME=/tmp
# shellcheck disable=SC2086
exec setpriv --reuid="$uid" --regid="$gid" --clear-groups $caps -- "$@"
