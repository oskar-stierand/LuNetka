# lunetka.com

The project website: static HTML and CSS, no build step, no tracking, no
external requests (no web fonts, no CDN, no analytics).

```
index.html          English
cs/index.html       Czech
assets/style.css    the app's palette (frontend/src/app.css)
assets/site.js      copy buttons; hides support options that are not filled in
img/                screenshots of the demo network (English and Czech)
favicon.svg         the app logo (frontend/public/favicon.svg)
```

## Preview

```bash
python3 -m http.server 8473 --bind 127.0.0.1 --directory website
```

Then open http://127.0.0.1:8473/ (and `/cs/`).

## Deploy

Upload the contents of this folder (not the folder itself) to the web root of
the hosting, e.g. over FTP. `README.md` does not need to go up.

## Support links

The support section has cards for GitHub Sponsors, Ko-fi, a Bitcoin address and
a Lightning address. A card stays hidden until its link (`href`) or address is
filled in, in both `index.html` and `cs/index.html`.

## Screenshots

All images come from the built-in demo network (`LUNETKA_DEMO=1`), never from a
real network. To retake them, run the demo on a spare port with an empty
`DATA_DIR` and take 1440×900 screenshots at 2× scale; the animation is 40
frames of the map at 100 % joined into an animated WebP
(`magick -delay 8 -loop 0 frame-*.png -quality 72 flow-en.webp`).
