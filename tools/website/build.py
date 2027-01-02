"""Build the lunetka.com pages: one template, one strings file per language.

    python3 tools/website/build.py          # writes website/index.html and website/<lang>/index.html
    python3 tools/website/build.py --check  # only checks that the pages are up to date

Sources (edit these, not the HTML in website/):
    tools/website/page.html             the page, with {{key}} for a translated string and
                                        {{=name}} / {{img:name}} / {{img-src:name}} for values
                                        filled in here
    tools/website/strings/<lang>.json   the strings of each language (en is the reference)

English stays at the site root, every other language gets its own folder. Each page
gets <html lang>, a canonical link, hreflang alternates (plus x-default = English), a
language switcher that works without JavaScript (<details>) and a list of all
languages in the footer. Screenshots come from website/img/<lang>/ (tools/website/shots.mjs);
their width and height are read from the WebP files.
"""
from __future__ import annotations

import html
import json
import re
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SITE = HERE.parents[1] / "website"
BASE = "https://lunetka.com/"
# The Mac .dmg on the web (download/LuNetka.dmg, see website/README.md). The link
# carries its build so browsers fetch a new upload instead of a cached old one:
# change it with every new .dmg (build/build-info.json, "build").
MAC_DMG = "download/LuNetka.dmg?b=255"

# the same codes, names and order as the app (frontend/src/lib/i18n.svelte.js)
LANGUAGES = [
    ("en", "English", "en_GB"), ("cs", "Čeština", "cs_CZ"), ("de", "Deutsch", "de_DE"),
    ("es", "Español", "es_ES"), ("fr", "Français", "fr_FR"), ("it", "Italiano", "it_IT"),
    ("hu", "Magyar", "hu_HU"), ("nl", "Nederlands", "nl_NL"), ("nb", "Norsk", "nb_NO"),
    ("pl", "Polski", "pl_PL"), ("pt", "Português (Brasil)", "pt_BR"), ("fi", "Suomi", "fi_FI"),
    ("ja", "日本語", "ja_JP"), ("ko", "한국어", "ko_KR"), ("zh", "中文（简体）", "zh_CN"),
    ("zh-TW", "中文（繁體）", "zh_TW"),
]
HREFLANG = {"zh": "zh-Hans", "zh-TW": "zh-Hant", "pt": "pt-BR"}
HTML_LANG = {"pt": "pt-BR"}   # <html lang>: the page is Brazilian Portuguese, its folder is /pt/
CODES = [c for c, _, _ in LANGUAGES]
IMAGES = ["flow", "flow-static", "wizard", "detail", "review", "summary", "bell", "log"]
# strings that go into attributes or <title>: plain text, escaped here
PLAIN = {"title", "description", "og_title", "og_description", "language", "close", "lightbox_label",
         "logo_alt", "copied", "ha_invalid", "ha_opens"} | {k for k in json.load(open(HERE / "strings" / "en.json", encoding="utf-8")) if k.startswith("alt_")}


def page_path(code: str) -> Path:
    return SITE / "index.html" if code == "en" else SITE / code / "index.html"


def url(code: str) -> str:
    return BASE if code == "en" else f"{BASE}{code}/"


def webp_size(path: Path) -> tuple[int, int]:
    """(width, height) of a WebP file (VP8, VP8L or VP8X)."""
    b = path.read_bytes()[:40]
    if b[:4] != b"RIFF" or b[8:12] != b"WEBP":
        raise ValueError(f"{path}: not a WebP file")
    chunk = b[12:16]
    if chunk == b"VP8X":
        return 1 + int.from_bytes(b[24:27], "little"), 1 + int.from_bytes(b[27:30], "little")
    if chunk == b"VP8L":
        bits = struct.unpack("<I", b[21:25])[0]
        return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    if chunk == b"VP8 ":
        w, h = struct.unpack("<HH", b[26:30])
        return w & 0x3FFF, h & 0x3FFF
    raise ValueError(f"{path}: unknown WebP chunk {chunk!r}")


def app_string(code: str, key: str) -> str:
    d = json.loads((HERE.parents[1] / "frontend" / "src" / "locales" / f"{code}.json").read_text(encoding="utf-8"))
    for part in key.split("."):
        d = d[part]
    return d


def strings(code: str) -> dict[str, str]:
    return json.loads((HERE / "strings" / f"{code}.json").read_text(encoding="utf-8"))


def render(code: str, template: str, en: dict[str, str]) -> str:
    s = strings(code)
    missing = set(en) - set(s)
    extra = set(s) - set(en)
    if missing or extra:
        raise SystemExit(f"strings/{code}.json: missing {sorted(missing)}, extra {sorted(extra)}")
    root = "" if code == "en" else "../"
    here = dict((c, n) for c, n, _ in LANGUAGES)

    def link(c: str, attrs: str = "") -> str:
        target = root + ("" if c == "en" else f"{c}/") or "./"
        cur = ' aria-current="page"' if c == code else ""
        return f'<a href="{target}" hreflang="{HREFLANG.get(c, c)}" lang="{c}"{cur}{attrs}>{html.escape(here[c])}</a>'

    switcher = (f'<details class="langs"><summary aria-label="{html.escape(s["language"])}: {html.escape(here[code])}">'
                f'<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M8 1a7 7 0 100 14A7 7 0 008 1zm4.9 6.25h-2.2a11 11 0 00-.9-4.1 5.5 5.5 0 013.1 4.1zM8 2.6c.6.8 1.3 2.4 1.4 4.65H6.6C6.7 5 7.4 3.4 8 2.6zM6.2 3.15a11 11 0 00-.9 4.1H3.1a5.5 5.5 0 013.1-4.1zM3.1 8.75h2.2a11 11 0 00.9 4.1 5.5 5.5 0 01-3.1-4.1zM8 13.4c-.6-.8-1.3-2.4-1.4-4.65h2.8C9.3 11 8.6 12.6 8 13.4zm1.8-.55a11 11 0 00.9-4.1h2.2a5.5 5.5 0 01-3.1 4.1z"/></svg>'
                f'<span>{html.escape(here[code])}</span></summary>'
                f'<ul>{"".join(f"<li>{link(c)}</li>" for c in CODES)}</ul></details>')
    alternates = "\n".join([f'<link rel="alternate" hreflang="{HREFLANG.get(c, c)}" href="{url(c)}">' for c in CODES]
                           + [f'<link rel="alternate" hreflang="x-default" href="{BASE}">'])
    footer = f'<nav class="footer-langs" aria-label="{html.escape(s["language"])}">' + " ".join(link(c) for c in CODES) + "</nav>"
    values = {"lang": HTML_LANG.get(code, code), "root": root, "url": url(code), "locale": dict((c, l) for c, _, l in LANGUAGES)[code],
              "alternates": alternates, "switcher": switcher, "footer_langs": footer,
              "mac_dmg": root + MAC_DMG}

    def sub(m: re.Match) -> str:
        key = m.group(1)
        if key.startswith("="):
            return values[key[1:]]
        if key.startswith("app:"):   # a string of the app itself (frontend/src/locales), the same words
            return html.escape(app_string(code, key[4:]))
        if key.startswith("img-src:"):
            return f"{root}img/{code}/{key[8:]}.webp"
        if key.startswith("img:"):
            name = key[4:]
            w, h = webp_size(SITE / "img" / code / f"{name}.webp")
            return f'src="{root}img/{code}/{name}.webp" width="{w}" height="{h}"'
        if key not in s:
            raise SystemExit(f"page.html: unknown key {key!r}")
        return html.escape(s[key]) if key in PLAIN else s[key]

    return re.sub(r"\{\{([^{}]+)\}\}", sub, template)


def build() -> dict[Path, str]:
    template = (HERE / "page.html").read_text(encoding="utf-8")
    en = strings("en")
    return {page_path(c): render(c, template, en) for c in CODES}


def main() -> int:
    pages = build()
    if "--check" in sys.argv:
        stale = [str(p.relative_to(SITE)) for p, text in pages.items()
                 if not p.exists() or p.read_text(encoding="utf-8") != text]
        if stale:
            print("out of date (run python3 tools/website/build.py):", ", ".join(stale))
            return 1
        print(f"{len(pages)} pages up to date")
        return 0
    for p, text in pages.items():
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    print(f"wrote {len(pages)} pages")
    return 0


if __name__ == "__main__":
    sys.exit(main())
