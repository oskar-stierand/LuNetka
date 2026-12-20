#!/bin/bash
# Renders the app icon (AppIcon.icns) and the menu-bar template images from
# macos/icons/*.svg into macos/Resources/. The results are committed, so a
# normal build (build.sh) does not need librsvg. Run again after the logo changes.
# Needs: rsvg-convert (brew install librsvg), iconutil (macOS).
set -euo pipefail
cd "$(dirname "$0")"
command -v rsvg-convert >/dev/null || { echo "rsvg-convert is missing (brew install librsvg)" >&2; exit 1; }

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
set_dir="$tmp/AppIcon.iconset"
mkdir -p "$set_dir"
for size in 16 32 128 256 512; do
  rsvg-convert -w $size -h $size icons/appicon.svg -o "$set_dir/icon_${size}x${size}.png"
  rsvg-convert -w $((size * 2)) -h $((size * 2)) icons/appicon.svg -o "$set_dir/icon_${size}x${size}@2x.png"
done
iconutil -c icns "$set_dir" -o Resources/AppIcon.icns

rsvg-convert -w 18 -h 18 icons/menubar.svg -o Resources/menubarTemplate.png
rsvg-convert -w 36 -h 36 icons/menubar.svg -o Resources/menubarTemplate@2x.png
echo "icons written to $(pwd)/Resources"
