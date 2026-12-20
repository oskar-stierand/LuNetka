#!/bin/bash
# Makes the update package and the signed manifest from the last macos/build.sh
# (docs/macos-app.md, "Updates").
#
#   macos/package.sh BASE_URL
#
# BASE_URL is where the files will be downloadable from:
#   development: https://github.com/<owner>/<repo>/releases/download/macos-dev/
#   stable:      https://github.com/<owner>/<repo>/releases/download/v0.9.9/
#
# Writes build/update/:
#   lunetka-<version | dev-BUILD>.tar.gz  backend/ + frontend/dist + package.json
#   LuNetka-<version | dev-BUILD>.dmg     the whole app (when build.sh made one)
# (development files carry the build number, so a new build never replaces a
# file that an older update.json still points to)
#   update.json                   the manifest the app reads
#   update.json.sig               with LUNETKA_UPDATE_KEY set (Ed25519 private
#                                 key, base64): checked against the public key
#                                 inside the built app before anything is written
#
# For tests of the updater: SRC_ROOT (a folder with backend/ and frontend/dist;
# default: this repo), BUILD_OVERRIDE and VERSION_OVERRIDE (pretend another
# build), RUNTIME_OVERRIDE (pretend another runtime).
set -euo pipefail

MACOS_DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$MACOS_DIR/.." && pwd)"
BUILD="$ROOT/build"
OUT="$BUILD/update"
APP="$BUILD/LuNetka.app"
INFO="$BUILD/build-info.json"
SRC_ROOT="${SRC_ROOT:-$ROOT}"
BASE_URL="${1:?usage: macos/package.sh BASE_URL}"
[[ "$BASE_URL" == */ ]] || BASE_URL="$BASE_URL/"

die() { echo "error: $*" >&2; exit 1; }
[[ -f "$INFO" && -d "$APP" ]] || die "run macos/build.sh first"
PYBIN="$APP/Contents/Resources/python/bin/python3"
field() { "$PYBIN" -I -c 'import json,sys; print(json.load(open(sys.argv[1]))[sys.argv[2]])' "$INFO" "$1"; }

CHANNEL=$(field channel)
VERSION="${VERSION_OVERRIDE:-$(field version)}"
BUILD_NO="${BUILD_OVERRIDE:-$(field build)}"
RUNTIME="${RUNTIME_OVERRIDE:-$(field runtime)}"
COMMIT=$(field commit)
DMG_NAME=$(field dmg)
if [[ $CHANNEL == dev ]]; then TAG="dev-$BUILD_NO"; else TAG="$VERSION"; fi
PKG="lunetka-$TAG.tar.gz"
[[ -f "$SRC_ROOT/frontend/dist/index.html" && -d "$SRC_ROOT/backend" ]] || die "$SRC_ROOT has no backend/ or frontend/dist"

rm -rf "$OUT" && mkdir -p "$OUT"
STAGE="$BUILD/package-stage"
rm -rf "$STAGE" && mkdir -p "$STAGE/frontend"
rsync -a --exclude __pycache__ --exclude 'update_oui.py' "$SRC_ROOT/backend" "$STAGE/"
cp -R "$SRC_ROOT/frontend/dist" "$STAGE/frontend/dist"
"$PYBIN" -I - "$STAGE/package.json" "$VERSION" "$BUILD_NO" "$RUNTIME" "$COMMIT" "$CHANNEL" <<'PY'
import json, sys
path, version, build, runtime, commit, channel = sys.argv[1:]
json.dump({"format": 1, "version": version, "build": int(build), "runtime": runtime,
           "commit": commit, "channel": channel}, open(path, "w"), indent=1)
PY
# plain files and folders only (the app refuses anything else)
[[ -z "$(find "$STAGE" ! -type f ! -type d)" ]] || die "the package would contain links or special files"
(cd "$STAGE" && COPYFILE_DISABLE=1 tar --no-mac-metadata --uid 0 --gid 0 -czf "$OUT/$PKG" package.json backend frontend)
rm -rf "$STAGE"

if [[ -n "$DMG_NAME" && -f "$BUILD/$DMG_NAME" ]]; then
  APP_DMG="LuNetka-$TAG.dmg"
  cp "$BUILD/$DMG_NAME" "$OUT/$APP_DMG"
else
  APP_DMG=""
fi

NOTES=$(grep -m1 -E '^## [0-9]{4}-' "$ROOT/CHANGELOG.md" | sed -E 's/^## [0-9-]+ [0-9:]+: //; s/ \((this commit|`[0-9a-f]+`)[^)]*\)$//')
"$PYBIN" -I - "$OUT" "$BASE_URL" "$PKG" "$APP_DMG" "$CHANNEL" "$VERSION" "$BUILD_NO" "$RUNTIME" "$COMMIT" "$NOTES" <<'PY'
import datetime, hashlib, json, os, sys
out, base, pkg, dmg, channel, version, build, runtime, commit, notes = sys.argv[1:]
def asset(name):
    path = os.path.join(out, name)
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return {"url": base + name, "sha256": h.hexdigest(), "size": os.path.getsize(path)}
manifest = {
    "format": 1, "channel": channel, "version": version, "build": int(build),
    "commit": commit, "runtime": runtime,
    "published": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    "package": asset(pkg), "notes": notes,
}
if dmg:
    manifest["app"] = asset(dmg)
with open(os.path.join(out, "update.json"), "w") as f:
    json.dump(manifest, f, indent=1)
    f.write("\n")
PY

if [[ -n "${LUNETKA_UPDATE_KEY:-}" ]]; then
  swift "$MACOS_DIR/updatesign.swift" sign "$OUT/update.json"
  TRUSTED=$(plutil -extract LNUpdateKey raw -o - "$APP/Contents/Info.plist" 2>/dev/null || true)
  [[ -n "$TRUSTED" ]] || die "the built app trusts no update key (macos/update-public-key is missing)"
  swift "$MACOS_DIR/updatesign.swift" verify "$OUT/update.json" "$TRUSTED" \
    || die "LUNETKA_UPDATE_KEY does not belong to the public key inside the app"
else
  echo "note: LUNETKA_UPDATE_KEY is not set: update.json is not signed, apps will refuse it"
fi
ls -l "$OUT" | tail -n +2
echo "update $VERSION (build $BUILD_NO, $CHANNEL, runtime $RUNTIME)"
