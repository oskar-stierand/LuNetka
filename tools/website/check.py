"""Check the lunetka.com pages: every language has the same page.

    python3 tools/website/check.py

- the pages are up to date with tools/website/page.html and strings/ (build.py --check);
- every language page has the same element ids, the same links (after its own
  language folder is taken out) and the same images, and every image exists;
- every image has a non-empty alt text, and no page has a leftover {{placeholder}};
- each page has <html lang>, a canonical link, hreflang alternates for all languages
  and x-default;
- "LuNetka" is never declined (the rule of tests/test_i18n.py for the app);
- the screenshots stay reasonably small.
Exit status 1 with a list of problems, else a summary line. Standard library only.
"""
from __future__ import annotations

import re
import sys
from html.parser import HTMLParser
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import build  # noqa: E402

SITE = build.SITE
DECLINED = re.compile(r"LuNetk(?!a(?![A-Za-z\u00C0-\u024F]))|LuNetce")  # as in tests/test_i18n.py
MAX_IMAGE = 300_000       # bytes, a still screenshot
MAX_ANIMATION = 800_000   # bytes, the flow animation


class Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.ids: list[str] = []
        self.links: list[str] = []
        self.images: list[tuple[str, str | None]] = []
        self.alternates: dict[str, str] = {}
        self.canonical = None
        self.lang = None
        self.text: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "html":
            self.lang = a.get("lang")
        if a.get("id"):
            self.ids.append(a["id"])
        if tag == "link" and a.get("rel") == "alternate":
            self.alternates[a.get("hreflang")] = a.get("href")
        if tag == "link" and a.get("rel") == "canonical":
            self.canonical = a.get("href")
        if tag == "a" and "href" in a:
            self.links.append(a["href"])
        if tag in ("img", "source"):
            src = a.get("src") or a.get("srcset")
            if not src:   # the lightbox's <img>, filled in by site.js
                return
            self.images.append((src, a.get("alt") if tag == "img" else "-"))
        if tag in ("script", "style"):
            self._skip += 1
        for k in ("alt", "aria-label", "content", "title"):
            if a.get(k):
                self.text.append(a[k])

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip:
            self.text.append(data)


def parse(path: Path) -> Page:
    p = Page()
    p.feed(path.read_text(encoding="utf-8"))
    return p


def normal(link: str, code: str) -> str:
    """A link with the page's own language taken out, so pages can be compared:
    "../" before site files dropped, img/<lang>/ → img/*/, a link to a language page → LANG."""
    if code != "en" and link.startswith("../"):
        link = link[3:]
    elif code != "en" and not link.startswith(("http", "#", "mailto:")) and link:
        link = f"{code}/{link}"   # relative to the language folder
    if link in ("", "./") or link.rstrip("/") in build.CODES and link.endswith("/"):
        return "LANG"
    return re.sub(r"^img/(%s)/" % "|".join(sorted(map(re.escape, build.CODES), key=len, reverse=True)), "img/*/", link)


def main() -> int:
    problems: list[str] = []
    pages = build.build()
    for path, text in pages.items():
        if not path.exists() or path.read_text(encoding="utf-8") != text:
            problems.append(f"{path.relative_to(SITE)} is out of date: run python3 tools/website/build.py")
    parsed = {code: parse(build.page_path(code)) for code in build.CODES if build.page_path(code).exists()}
    ref = parsed.get("en")
    if ref is None:
        problems.append("index.html is missing")
    for code, p in parsed.items():
        name = str(build.page_path(code).relative_to(SITE))
        if p.lang != build.HTML_LANG.get(code, code):
            problems.append(f"{name}: <html lang={p.lang!r}>")
        if p.canonical != build.url(code):
            problems.append(f"{name}: canonical {p.canonical!r}")
        want = {build.HREFLANG.get(c, c): build.url(c) for c in build.CODES} | {"x-default": build.BASE}
        if p.alternates != want:
            problems.append(f"{name}: hreflang alternates differ from {sorted(want)}")
        if ref and p is not ref:
            if p.ids != ref.ids:
                problems.append(f"{name}: element ids differ from English: {sorted(set(p.ids) ^ set(ref.ids))}")
            mine = [normal(link, code) for link in p.links]
            theirs = [normal(link, "en") for link in ref.links]
            if mine != theirs:
                diff = [f"{m} ≠ {t}" for m, t in zip(mine, theirs) if m != t] or ["a different number of links"]
                problems.append(f"{name}: links differ from English: {diff[:5]}")
            if [normal(s, code) for s, _ in p.images] != [normal(s, "en") for s, _ in ref.images]:
                problems.append(f"{name}: images differ from English")
        for src, alt in p.images:
            f = (build.page_path(code).parent / src).resolve()
            if not f.exists():
                problems.append(f"{name}: missing image {src}")
            elif f.suffix == ".webp":
                limit = MAX_ANIMATION if f.name == "flow.webp" else MAX_IMAGE
                if f.stat().st_size > limit:
                    problems.append(f"{name}: {src} is {f.stat().st_size // 1000} kB (limit {limit // 1000} kB)")
            if alt is None or (alt == "" and "favicon" not in src):
                problems.append(f"{name}: image {src} has no alt text")
        text = " ".join(p.text)
        if "{{" in text or "}}" in text:
            problems.append(f"{name}: a {{{{placeholder}}}} was left in the page")
        for m in DECLINED.finditer(text):
            problems.append(f"{name}: declined brand name {text[m.start():m.start() + 12]!r}")
        for link in p.links:
            if link.startswith(("#",)) and link[1:] and link[1:] not in p.ids:
                problems.append(f"{name}: link {link} has no target")
    if problems:
        print("\n".join(problems))
        return 1
    size = sum(f.stat().st_size for f in (SITE / "img").rglob("*") if f.is_file())
    print(f"{len(parsed)} pages OK; images {size / 1e6:.1f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
