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


# The addresses hypervisors and Docker make up for their guests. The one of QEMU / KVM (also
# Unraid, Proxmox before 8.1) and Docker's have the "random address" bit, like a phone's.
VIRTUAL_MACS = {
    "525400": "vm", "BC2411": "vm",                                       # QEMU / KVM, Proxmox
    "005056": "vm", "000C29": "vm", "000569": "vm",                       # VMware
    "080027": "vm", "00155D": "vm", "00163E": "vm", "001C42": "vm",       # VirtualBox, Hyper-V, Xen, Parallels
    "0242": "container",                                                  # Docker (up to version 27)
}


def virtual_type(mac: str | None) -> str | None:
    """"vm" or "container" for an address made up by a hypervisor or by Docker, else None."""
    h = _hex(mac) or ""
    return VIRTUAL_MACS.get(h[:6]) or VIRTUAL_MACS.get(h[:4])


def is_private(mac: str | None) -> bool:
    """Locally administered (random) address: bit 1 of the first byte is set. Not the one of
    a virtual machine or a container: it does not mean a phone on Wi-Fi."""
    h = _hex(mac)
    return bool(h) and not virtual_type(h) and bool(int(h[:2], 16) & 0x02)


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
                   "irobot", "roborock", "dreame technology",
                   # Wi-Fi modules found in robot vacuums (seen on the user's network)
                   "earda technologies")),
)


def vendor_type(name: str | None) -> str | None:
    n = (name or "").lower()
    for kind, needles in VENDOR_TYPES:
        if any(k in n for k in needles):
            return kind
    return None


__all__ = ["is_private", "vendor", "vendor_type", "virtual_type"]
