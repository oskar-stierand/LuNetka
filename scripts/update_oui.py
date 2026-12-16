#!/usr/bin/env python3
"""Rebuild backend/oui.tsv.gz, LuNetka's offline MAC-vendor table, from the
IEEE MA-L registry (https://standards-oui.ieee.org/oui/oui.csv).

    python3 scripts/update_oui.py                 # download and rebuild
    python3 scripts/update_oui.py path/to/oui.csv # rebuild from a downloaded file

The output has one line per prefix, `AABBCC<TAB>Vendor`, sorted, gzip-compressed;
vendor names are shortened ("TP-LINK TECHNOLOGIES CO.,LTD." → "TP-Link
Technologies") so the UI can show them. Only the standard library is used.
Note: IEEE refuses requests that look like a browser; plain urllib works.
"""
from __future__ import annotations

import csv
import gzip
import io
import re
import sys
import urllib.request
from pathlib import Path

URL = "https://standards-oui.ieee.org/oui/oui.csv"
OUT = Path(__file__).resolve().parent.parent / "backend" / "oui.tsv.gz"

# legal-form suffixes dropped from the end of a name (repeatedly)
SUFFIX = re.compile(
    r"[\s,.]*\b(co|company|corp|corporation|inc|incorporated|ltd|limited|llc|l\.l\.c|gmbh|ag|sa|s\.a|"
    r"srl|s\.r\.l|spa|s\.p\.a|bv|b\.v|nv|ab|as|a/s|oy|kg|plc|pty|pte|sas|s\.a\.s|kk|k\.k|"
    r"sdn bhd|bhd|co\.?,?\s*ltd|co\s*\.?\s*,?\s*limited)\b\.?\s*$", re.I)
UPPER_KEEP = {"TP-LINK": "TP-Link", "D-LINK": "D-Link", "ASUSTEK COMPUTER": "ASUSTek Computer", "AVM": "AVM",
              "QNAP SYSTEMS": "QNAP Systems", "LG ELECTRONICS": "LG Electronics", "HUAWEI TECHNOLOGIES": "Huawei Technologies",
              "ZTE": "ZTE", "HP": "HP", "IBM": "IBM", "NEC": "NEC", "TCL": "TCL", "BSH": "BSH"}


def short_name(name: str) -> str:
    n = " ".join(name.replace(" ", " ").split()).strip(" ,.")
    for _ in range(4):
        m = SUFFIX.sub("", n).strip(" ,.")
        if m == n or not m:
            break
        n = m
    if n in UPPER_KEEP:
        return UPPER_KEEP[n]
    if n.isupper() and len(n) > 4:  # "TP-LINK TECHNOLOGIES" → "Tp-Link Technologies"
        n = " ".join(UPPER_KEEP.get(w, w if len(w) <= 3 else w.capitalize()) for w in n.split())
    return n[:48]


def build(text: str) -> list[tuple[str, str]]:
    rows = {}
    for r in csv.DictReader(io.StringIO(text)):
        prefix = (r.get("Assignment") or "").strip().upper()
        name = (r.get("Organization Name") or "").strip()
        if r.get("Registry") == "MA-L" and re.fullmatch(r"[0-9A-F]{6}", prefix) and name:
            rows[prefix] = short_name(name)
    return sorted(rows.items())


def main(argv: list[str]) -> int:
    if len(argv) > 1:
        text = Path(argv[1]).read_text(encoding="utf-8")
    else:
        with urllib.request.urlopen(URL, timeout=60) as r:  # noqa: S310 (fixed https URL)
            text = r.read().decode("utf-8")
    rows = build(text)
    if len(rows) < 10_000:
        print(f"only {len(rows)} prefixes: refusing to overwrite {OUT}", file=sys.stderr)
        return 1
    data = "".join(f"{p}\t{n}\n" for p, n in rows).encode()
    OUT.write_bytes(gzip.compress(data, compresslevel=9, mtime=0))
    print(f"{len(rows)} prefixes → {OUT} ({OUT.stat().st_size // 1024} KiB)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
