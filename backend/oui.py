"""Offline MAC-vendor lookup: the first three bytes of a MAC address (the OUI)
→ the company it was assigned to, from the IEEE MA-L registry shipped in
`oui.tsv.gz` (rebuild with `update_oui.py` next to this file). Nothing is looked up on
the internet.

Also tells random ("private") addresses apart: phones and laptops use a
locally administered MAC per Wi-Fi network, which belongs to no vendor.
"""
from __future__ import annotations

import gzip
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).with_name("oui.tsv.gz")


@lru_cache(maxsize=1)
def _table() -> dict[str, str]:
    try:
        text = gzip.decompress(DATA.read_bytes()).decode()
    except OSError:
        return {}
    out = {}
    for line in text.splitlines():
        prefix, _, name = line.partition("\t")
        if name:
            out[prefix] = name
    return out


def _hex(mac: str | None) -> str | None:
    h = "".join(c for c in str(mac or "") if c.isalnum()).upper()
    return h if len(h) == 12 and all(c in "0123456789ABCDEF" for c in h) else None


def is_private(mac: str | None) -> bool:
    """Locally administered (random) address: bit 1 of the first byte is set."""
    h = _hex(mac)
    return bool(h) and bool(int(h[:2], 16) & 0x02)


def vendor(mac: str | None) -> str | None:
    """The vendor of a MAC address, or None (unknown, random or invalid)."""
    h = _hex(mac)
    if not h or is_private(h):
        return None
    name = _table().get(h[:6])
    return None if name in (None, "Private") else name


# vendor → device type. Matched as lowercase substrings of the vendor name.
# nas / pi / ap: vendors that make (almost) one kind of thing at home, they
# decide (see discovery.guess_type). The rest only fills in when nothing else
# gave a hint: an Apple device with no services is usually an iPhone/iPad
# (a Mac or Apple TV offers AirPlay). Intel is not here: its NICs are in
# desktops and laptops alike (the user's Intel device was a desktop).
VENDOR_TYPES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("nas", ("synology", "qnap", "asustor", "terramaster", "ixsystems", "drobo")),
    ("pi", ("raspberry pi",)),
    ("ap", ("ubiquiti",)),
    ("speaker", ("sonos", "bose", "bang & olufsen")),
    ("streamer", ("roku",)),
    ("printer", ("brother ind", "seiko epson", "lexmark", "kyocera document")),
    ("phone", ("apple",)),
    # washing machines, ovens, robot vacuums… (Haier's TVs come from "Haier Multimedia")
    ("appliance", ("bsh ", "miele", "whirlpool", "electrolux", "liebherr", "arcelik", "beko ", "gd midea",
                   "midea group", "haier technology", "haiertechnology", "haier intelligent", "dyson",
                   "irobot", "roborock", "dreame technology")),
)


def vendor_type(name: str | None) -> str | None:
    n = (name or "").lower()
    for kind, needles in VENDOR_TYPES:
        if any(k in n for k in needles):
            return kind
    return None


__all__ = ["is_private", "vendor", "vendor_type"]
