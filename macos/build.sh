#!/bin/bash
# Builds LuNetka.app and LuNetka-<version>.dmg into build/ (git-ignored).
#
#   macos/build.sh [--no-frontend] [--no-dmg]
#
# The result runs on any Apple silicon Mac with macOS 13 or newer: Python, the
# backend's dependencies, iperf3 and the frontend are inside the app, and step
# "check" fails the build if anything targets a newer macOS or links to
# Homebrew (/opt/homebrew, /usr/local). See docs/macos-app.md.
#
# Needs on the build machine: Command Line Tools (swift, codesign, iconutil,
# vtool, otool, hdiutil), Node/npm, curl and internet for the pinned downloads
# in macos/deps.lock (cached in build/cache/). Xcode is not needed.
#
# Signing: SIGN_IDENTITY defaults to "-" (ad-hoc, for local testing). With a
# Developer ID later: SIGN_IDENTITY="Developer ID Application: …" also turns on
# the hardened runtime and a secure timestamp; then notarize the .dmg
# (xcrun notarytool submit --wait; xcrun stapler staple).
set -euo pipefail

FRONTEND=1
DMG=1
for arg in "$@"; do
  case "$arg" in
    --no-frontend) FRONTEND=0 ;;
    --no-dmg) DMG=0 ;;
    *) echo "unknown option: $arg" >&2; exit 2 ;;
  esac
done

MACOS_DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$MACOS_DIR/.." && pwd)"
BUILD="$ROOT/build"
CACHE="$BUILD/cache"
APP="$BUILD/LuNetka.app"
MIN_MACOS=13.0
SIGN_IDENTITY="${SIGN_IDENTITY:--}"
PY=3.12

VERSION=$(sed -n 's/^ *"version": *"\([^"]*\)".*/\1/p' "$ROOT/frontend/package.json" | head -1)
BUILD_NO=$(git -C "$ROOT" rev-list --count HEAD 2>/dev/null || echo 1)
export MACOSX_DEPLOYMENT_TARGET=$MIN_MACOS

step() { printf '\n==> %s\n' "$*"; }
die() { echo "error: $*" >&2; exit 1; }

# fetch NAME → path of the verified download in build/cache
fetch() {
  local name=$1 url sha file
  read -r _ url sha < <(grep "^$name " "$MACOS_DIR/deps.lock") || die "$name missing in deps.lock"
  file="$CACHE/$(basename "${url//%2B/+}")"
  mkdir -p "$CACHE"
  if [[ ! -f "$file" ]] || [[ "$(shasum -a 256 "$file" | cut -d' ' -f1)" != "$sha" ]]; then
    echo "downloading $url" >&2
    curl -fsSL --retry 3 -o "$file.part" "$url"
    mv "$file.part" "$file"
  fi
  [[ "$(shasum -a 256 "$file" | cut -d' ' -f1)" == "$sha" ]] || die "checksum mismatch for $file"
  echo "$file"
}

[[ "$(uname -m)" == arm64 ]] || die "build on an Apple silicon Mac (the bundled Python is arm64)"

step "LuNetka $VERSION (build $BUILD_NO), macOS $MIN_MACOS+, arm64"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
RES="$APP/Contents/Resources"

# ---------------------------------------------------------------- frontend
if [[ $FRONTEND == 1 ]]; then
  step "frontend (npm ci, npm run build)"
  (cd "$ROOT/frontend" && npm ci --no-audit --no-fund && npm run build)
fi
[[ -f "$ROOT/frontend/dist/index.html" ]] || die "frontend/dist is missing (run without --no-frontend)"

# ---------------------------------------------------------------- Swift shell
step "Swift app"
swift_opts=(-c release --triple "arm64-apple-macos$MIN_MACOS" --package-path "$MACOS_DIR")
swift build "${swift_opts[@]}"
cp "$(swift build "${swift_opts[@]}" --show-bin-path)/LuNetka" "$APP/Contents/MacOS/LuNetka"
sed -e "s/@VERSION@/$VERSION/" -e "s/@BUILD@/$BUILD_NO/" "$MACOS_DIR/Resources/Info.plist.in" > "$APP/Contents/Info.plist"
plutil -lint "$APP/Contents/Info.plist" >/dev/null
printf 'APPL????' > "$APP/Contents/PkgInfo"
cp "$MACOS_DIR/Resources/AppIcon.icns" "$MACOS_DIR"/Resources/menubarTemplate*.png "$RES/"
cp -R "$MACOS_DIR/Resources/en.lproj" "$MACOS_DIR/Resources/cs.lproj" "$RES/"

# ---------------------------------------------------------------- Python
step "Python runtime (python-build-standalone)"
tarball=$(fetch python)
tar -xzf "$tarball" -C "$RES"          # → Resources/python
PYDIR="$RES/python"
PYBIN="$PYDIR/bin/python3"
SITE="$PYDIR/lib/python$PY/site-packages"

step "backend dependencies (wheels for macOS $MIN_MACOS arm64)"
"$PYBIN" -I -m pip install --quiet --disable-pip-version-check --no-compile \
  --target "$SITE" --upgrade \
  --platform "macosx_${MIN_MACOS/./_}_arm64" --python-version "$PY" --implementation cp --only-binary=:all: \
  -r "$ROOT/requirements.txt"

step "trim the runtime"
rm -rf "$SITE"/pip "$SITE"/pip-*.dist-info "$SITE/README.txt" \
  "$PYDIR/include" "$PYDIR/share" \
  "$PYDIR"/lib/tcl* "$PYDIR"/lib/tk* "$PYDIR"/lib/itcl* "$PYDIR"/lib/thread* "$PYDIR"/lib/libtcl* "$PYDIR"/lib/libtk* \
  "$PYDIR"/lib/pkgconfig "$PYDIR/lib/libpython$PY.dylib" \
  "$PYDIR/lib/python$PY"/{test,idlelib,tkinter,turtledemo,ensurepip,lib2to3,pydoc_data,config-$PY-darwin} \
  "$PYDIR/lib/python$PY"/lib-dynload/_tkinter* \
  "$PYDIR"/bin/{2to3*,idle3*,pip*,pydoc3*,python3*-config}
find "$PYDIR" -name __pycache__ -type d -prune -exec rm -rf {} +
find "$SITE" -path '*/tests' -type d -prune -exec rm -rf {} +
# uvicorn's --reload helper is not used inside the app
rm -rf "$SITE"/watchfiles "$SITE"/watchfiles-*.dist-info

# ---------------------------------------------------------------- iperf3
step "iperf3 (static, without OpenSSL)"
iperf_tar=$(fetch iperf3)
IPERF_SRC="$BUILD/iperf-src"
rm -rf "$IPERF_SRC" && mkdir -p "$IPERF_SRC"
tar -xzf "$iperf_tar" -C "$IPERF_SRC" --strip-components 1
(
  cd "$IPERF_SRC"
  CFLAGS="-arch arm64 -mmacosx-version-min=$MIN_MACOS -O2" LDFLAGS="-arch arm64 -mmacosx-version-min=$MIN_MACOS" \
    ./configure --quiet --without-openssl --disable-shared --enable-static --without-sctp >/dev/null
  make -j"$(sysctl -n hw.ncpu)" >/dev/null 2>&1 || make
)
mkdir -p "$RES/bin" "$RES/licenses"
cp "$IPERF_SRC/src/iperf3" "$RES/bin/iperf3"
strip -x "$RES/bin/iperf3"
cp "$IPERF_SRC/LICENSE" "$RES/licenses/iperf3-LICENSE.txt"
rm -rf "$IPERF_SRC"

# ---------------------------------------------------------------- LuNetka itself
step "LuNetka backend and frontend"
mkdir -p "$RES/app/frontend"
rsync -a --exclude __pycache__ --exclude 'update_oui.py' "$ROOT/backend" "$RES/app/"
cp -R "$ROOT/frontend/dist" "$RES/app/frontend/dist"
cp "$MACOS_DIR/launcher.py" "$RES/launcher.py"
cp "$ROOT/LICENSE" "$RES/licenses/LuNetka-LICENSE.txt"
cp "$PYDIR/lib/python$PY/LICENSE.txt" "$RES/licenses/Python-LICENSE.txt" 2>/dev/null || true

step "precompile Python (unchecked-hash .pyc: valid whatever the file times)"
"$PYBIN" -I -m compileall -q -j 0 --invalidation-mode unchecked-hash "$PYDIR/lib/python$PY" "$RES/app/backend" >/dev/null

step "smoke test: imports inside the bundle"
(cd "$RES/app" && env -i HOME="$HOME" PATH=/usr/bin:/bin "$PYBIN" -I -B -c '
import sys; sys.path.insert(0, ".")
import ssl, sqlite3, ctypes, zlib, lzma, uuid, asyncio
import uvloop, httptools, pydantic_core, yaml, httpx, anthropic, uvicorn, fastapi
import backend.main
print("ok", sys.version.split()[0], ssl.OPENSSL_VERSION)
')
"$RES/bin/iperf3" --version | head -1

# ---------------------------------------------------------------- check
step "check: arm64, macOS <= $MIN_MACOS, no links outside macOS and the app"
bad=0
while IFS= read -r -d '' f; do
  file -b "$f" | grep -q 'Mach-O' || continue
  archs=$(lipo -archs "$f" 2>/dev/null || echo "?")
  [[ " $archs " == *" arm64 "* ]] || { echo "not arm64 ($archs): $f"; bad=1; }
  minos=$(vtool -arch arm64 -show-build "$f" 2>/dev/null | awk '/minos/ {print $2; exit}')
  if [[ -n "$minos" ]] && [[ "$(printf '%s\n%s\n' "$minos" "$MIN_MACOS" | sort -V | tail -1)" != "$MIN_MACOS" ]]; then
    echo "needs macOS $minos: $f"; bad=1
  fi
  if otool -L "$f" | tail -n +2 | grep -E '/opt/homebrew|/usr/local|libpython' >/dev/null; then
    echo "links outside the app: $f"; otool -L "$f" | grep -E '/opt/homebrew|/usr/local|libpython'; bad=1
  fi
done < <(find "$APP" -type f -print0)
[[ $bad == 0 ]] || die "the check failed (see above)"
echo "all Mach-O files: arm64, macOS <= $MIN_MACOS, system libraries only"

# ---------------------------------------------------------------- sign
step "sign ($([[ $SIGN_IDENTITY == - ]] && echo ad-hoc || echo "$SIGN_IDENTITY"))"
sign_opts=(--force --sign "$SIGN_IDENTITY")
[[ $SIGN_IDENTITY == - ]] || sign_opts+=(--options runtime --timestamp)
# inside out: every binary first, then the app
while IFS= read -r -d '' f; do
  if file -b "$f" | grep -q "Mach-O"; then codesign "${sign_opts[@]}" "$f" 2>/dev/null; fi
done < <(find "$RES" -type f -print0)
codesign "${sign_opts[@]}" "$APP" 2>/dev/null
codesign --verify --deep --strict "$APP"
echo "signature ok"

du -sh "$APP" | awk '{print "app size: " $1}'

# ---------------------------------------------------------------- dmg
if [[ $DMG == 1 ]]; then
  step "disk image"
  DMG_FILE="$BUILD/LuNetka-$VERSION.dmg"
  STAGE="$BUILD/dmg"
  rm -rf "$STAGE" "$DMG_FILE"
  mkdir -p "$STAGE"
  cp -R "$APP" "$STAGE/"
  ln -s /Applications "$STAGE/Applications"
  hdiutil create -quiet -volname "LuNetka" -srcfolder "$STAGE" -fs HFS+ -format UDZO -imagekey zlib-level=9 -ov "$DMG_FILE"
  rm -rf "$STAGE"
  [[ $SIGN_IDENTITY == - ]] || codesign --force --sign "$SIGN_IDENTITY" --timestamp "$DMG_FILE"
  du -sh "$DMG_FILE" | awk '{print "dmg size: " $1}'
fi

step "done: $APP"
