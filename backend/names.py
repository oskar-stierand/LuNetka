"""Names for found devices: which sources know one, and which name to suggest;
and what mDNS says about the kind of device (`types_from_answers`).

Used by the device search (discovery.py) and the client lists (parents.py). A name is
only ever suggested for a device that is not on the map yet; nothing here renames a
device the user already has.

`rank` orders what the sources said (ORDER). A name that says nothing ("ESP_3F2A1B",
"dhcp-192-168-2-146") goes behind every real name, whatever its source.

`probe` asks the found addresses themselves:
  mDNS      multicast, only in a network this machine is in (Apple, printers, ESPHome,
            Chromecast): a reverse lookup per address and a few well-known services
  LLMNR     multicast, the same reverse lookup (Windows)
  NetBIOS   a node status request to each address (Windows, Samba, NAS)
  SNMP      sysName; the user's own community goes only to devices that have SNMP
            switched on in LuNetka, everything else is asked with "public"
"""
from __future__ import annotations

import asyncio
import ipaddress
import re
import socket
import struct
import time

from . import snmp

# best first; "model" and "vendor" are descriptions, used when nobody knows a name
ORDER = ("dns", "client_list", "upnp", "unifi", "tplink", "snmp", "mdns", "netbios", "llmnr", "model", "vendor")
MAX_NAME = 60
MAX_NAMES = 6

MDNS, LLMNR = ("224.0.0.251", 5353), ("224.0.0.252", 5355)
MULTICAST_WAIT = 2.5
NETBIOS_PORT, NETBIOS_TIMEOUT = 137, 1.2
SNMP_TIMEOUT = 0.8
SYS_NAME = "1.3.6.1.2.1.1.5.0"
CONCURRENCY = 64
MDNS_SERVICES = tuple(f"{s}._tcp.local" for s in (
    "_googlecast", "_airplay", "_companion-link", "_esphomelib", "_ipp", "_ipps", "_pdl-datastream", "_printer",
    "_sonos", "_hue", "_hap", "_androidtvremote2", "_http", "_smb", "_workstation"))
PRINTING = ("_ipp", "_ipps", "_pdl-datastream", "_printer")
A, PTR, TXT, SRV = 1, 12, 16, 33


# ---------------------------------------------------------------- choosing
_GENERIC = re.compile(
    r"localhost|_?gateway|unknown|none|null|espressif|wlan\d|android|"
    r"(esp|esp32|esp8266|android)[-_]?[0-9a-f]{4,}|"             # ESP_3F2A1B, android-8f3c…
    r"(dhcp|ip|host|client|static|unknown)?[-_.]?\d+([-_.]\d+)*|"  # dhcp-192-168-2-146
    r"(npi|brn|brw|epson|canon|hp|mac)[-_]?[0-9a-f]{6,12}|"      # printers' factory names, Samba's MAC-9196B6
    r".*-[0-9a-f]{32}", re.I)                                    # Google-Home-<id>
# only an identifier (a MAC address, a UUID, a hash): not a name at all
_IDENTIFIER = re.compile(r"[0-9a-f]{12}|[0-9a-f]{2}([-:_][0-9a-f]{2}){5}|[0-9a-f]{32,}|"
                         r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.I)


def is_generic(name: str) -> bool:
    """A name a device or a DHCP server made up, which tells the user nothing."""
    return bool(_GENERIC.fullmatch(name))


def clean(name) -> str:
    text = "".join(c if c.isprintable() else " " for c in str(name or "")).replace("\ufffd", "")
    return " ".join(text.split())[:MAX_NAME].strip()


def rank(found: list[tuple[str, str]]) -> list[dict]:
    """[(source, name)] → [{name, source}], the best first, each name once."""
    items = [(source, clean(name)) for source, name in found]
    items = [x for x in items if x[1] and x[0] in ORDER and not _IDENTIFIER.fullmatch(x[1])]

    def key(x):
        described = x[0] in ("model", "vendor")
        return (2 if described else 1 if is_generic(x[1]) else 0, ORDER.index(x[0]))

    out: dict[str, dict] = {}
    for source, name in sorted(items, key=key):
        out.setdefault(name.casefold(), {"name": name, "source": source})
    return list(out.values())[:MAX_NAMES]


def apply(r: dict, found: list[tuple[str, str]]) -> None:
    """Add names to a search result and set its `names`, `name` and `name_from`."""
    have = r.get("names")
    if have is None:
        have = [{"name": r["name"], "source": r["name_from"]}] if r.get("name_from") not in (None, "ip") else []
    r["names"] = rank([(n["source"], n["name"]) for n in have] + found)
    best = r["names"][0] if r["names"] else {"name": r["ip"], "source": "ip"}
    r["name"], r["name_from"] = best["name"], best["source"]


# ---------------------------------------------------------------- DNS messages (mDNS, LLMNR)
def _encode_name(name: str) -> bytes:
    return b"".join(bytes([len(p)]) + p for p in (x.encode() for x in name.split("."))) + b"\0"


def dns_query(names: list[str], qid: int = 0) -> bytes:
    """PTR questions for `names`."""
    return struct.pack(">6H", qid, 0, len(names), 0, 0, 0) + b"".join(
        _encode_name(n) + struct.pack(">2H", PTR, 1) for n in names)


def _read_name(data: bytes, pos: int) -> tuple[tuple[str, ...], int]:
    """(labels, next position). Labels stay apart: a service name may hold dots."""
    labels: list[str] = []
    end = None
    for _ in range(128):  # bounds pointer loops
        n = data[pos]
        if n & 0xC0 == 0xC0:
            end = pos + 2 if end is None else end
            pos = (n & 0x3F) << 8 | data[pos + 1]
            continue
        pos += 1
        if not n:
            return tuple(labels), pos if end is None else end
        if pos + n > len(data):
            break
        labels.append(data[pos:pos + n].decode(errors="replace"))
        pos += n
    raise ValueError("bad name")


def parse_dns(data: bytes) -> list[tuple[tuple[str, ...], int, object]]:
    """The records of an answer: [(labels, type, value)]; what does not parse is left out."""
    out: list[tuple[tuple[str, ...], int, object]] = []
    try:
        _, flags, questions, *counts = struct.unpack_from(">6H", data)
        if not flags & 0x8000:
            return []
        pos = 12
        for _ in range(questions):
            pos = _read_name(data, pos)[1] + 4
        for _ in range(sum(counts)):
            name, pos = _read_name(data, pos)
            kind, _, _, size = struct.unpack_from(">2HIH", data, pos)
            pos += 10
            value: object = None
            if kind == A and size == 4:
                value = str(ipaddress.IPv4Address(data[pos:pos + 4]))
            elif kind == PTR:
                value = _read_name(data, pos)[0]
            elif kind == SRV:
                value = _read_name(data, pos + 6)[0]
            elif kind == TXT:
                value, p = {}, pos
                while p < min(pos + size, len(data)):
                    k, _, v = data[p + 1:p + 1 + data[p]].decode(errors="replace").partition("=")
                    value[k.lower()] = v
                    p += 1 + data[p]
            pos += size
            if value:
                out.append((name, kind, value))
    except (IndexError, ValueError, struct.error):
        pass
    return out


def _read_answers(answers: list[tuple[str, bytes]]) -> tuple[dict[str, list[tuple[int, str]]], list[dict]]:
    """[(sender, packet)] → ({ip: [(2, host name)]}, [{name: labels, kind: "_ipp", txt, ips}])"""
    found: dict[str, list[tuple[int, str]]] = {}
    hosts: dict[tuple, set[str]] = {}      # host name → addresses
    services: dict[tuple, dict] = {}       # service instance → {host, txt, sender}
    for sender, data in answers:
        for name, kind, value in parse_dns(data):
            low = tuple(x.lower() for x in name)
            if kind == A:
                hosts.setdefault(low, set()).add(value)
                found.setdefault(value, []).append((2, name[0]))
            elif kind == PTR and low[-2:] == ("in-addr", "arpa"):
                if len(low) == 6:
                    found.setdefault(".".join(reversed(low[:4])), []).append((2, value[0]))
            elif kind in (PTR, SRV, TXT):
                instance = value if kind == PTR else name
                s = services.setdefault(tuple(x.lower() for x in instance), {"name": instance, "sender": sender})
                if kind == SRV:
                    s["host"] = tuple(x.lower() for x in value)
                elif kind == TXT:
                    s["txt"] = value
    return found, [{"name": s["name"], "kind": key[1], "txt": s.get("txt") or {},
                    "ips": hosts.get(s.get("host"), {s["sender"]})}
                   for key, s in services.items() if len(key) >= 3]


def _shared(s: dict) -> bool:
    return "@" in s["name"][0]  # "HP @ iMac": a printer that a computer shares


def names_from_answers(answers: list[tuple[str, bytes]]) -> dict[str, list[str]]:
    """mDNS / LLMNR answers [(sender, packet)] → {ip: names, the friendliest first}."""
    found, services = _read_answers(answers)
    for s in services:
        named = [(0, s["txt"].get(k)) for k in ("fn", "friendly_name")]
        if s["kind"] in ("_airplay", "_companion-link"):
            named.append((1, s["name"][0]))
        elif s["kind"] in ("_ipp", "_ipps") and not _shared(s):
            named.append((3, s["name"][0]))
        for ip in s["ips"]:
            found.setdefault(ip, []).extend(x for x in named if x[1])
    return {ip: list(dict.fromkeys(n for _, n in sorted(v, key=lambda x: x[0]))) for ip, v in found.items()}


APPLE_MODELS = (("appletv", "streamer"), ("audioaccessory", "speaker"), ("macbook", "laptop"), ("iphone", "phone"),
                ("ipad", "phone"), ("imac", "desktop"), ("macmini", "desktop"), ("macpro", "desktop"))


def _service_type(s: dict) -> tuple[str, bool] | None:
    """(device type, sure) from one service. Not sure: only better than "other"."""
    kind, txt = s["kind"], s["txt"]
    if kind in ("_airplay", "_companion-link"):
        model = (txt.get("model") or txt.get("rpmd") or "").lower()
        for prefix, t in APPLE_MODELS:
            if model.startswith(prefix):
                return t, True
        if re.match(r"mac\d", model):  # "Mac14,2" no longer says which Mac; most are laptops
            name = s["name"][0].lower()
            return ("desktop" if any(x in name for x in ("imac", "mini", "studio", "mac pro")) else "laptop"), True
    elif kind == "_googlecast":
        md = (txt.get("md") or "").lower()
        if "chromecast" in md or "google tv" in md:
            return "streamer", True
        can = txt.get("ca") or ""
        if can.isdecimal() and len(can) < 12:  # bit 0: shows video
            return ("tv", False) if int(can) & 1 else ("speaker", True)
    elif kind == "_sonos":
        return "speaker", True
    elif kind == "_hue" or kind == "_hap" and txt.get("ci") == "2":  # HomeKit category 2: a bridge
        return "hub", False
    elif kind == "_androidtvremote2":
        return "tv", False
    elif kind in PRINTING and not _shared(s):
        return "printer", True
    return None


def types_from_answers(answers: list[tuple[str, bytes]]) -> dict[str, tuple[str, bool]]:
    """mDNS answers → {ip: (device type, sure)}. What the maker states (an Apple or
    Google model) goes before a printing service, which a computer can offer too."""
    out: dict[str, tuple[int, str, bool]] = {}
    for s in _read_answers(answers)[1]:
        guess = _service_type(s)
        if guess:
            rank_ = 0 if guess[1] and s["kind"] not in PRINTING else 1 if guess[1] else 2
            for ip in s["ips"]:
                if ip not in out or rank_ < out[ip][0]:
                    out[ip] = (rank_, *guess)
    return {ip: (t, sure) for ip, (_, t, sure) in out.items()}


def _multicast(target: tuple[str, int], packets: list[bytes], source: str, wait: float) -> list[tuple[str, bytes]]:
    """Send `packets` twice from an ordinary port, so the answers come back to it."""
    out: list[tuple[str, bytes]] = []
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    try:
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(source))
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 1)
        sock.settimeout(0.2)
        start, rounds = time.monotonic(), 0
        while (now := time.monotonic()) < start + wait:
            if rounds < 2 and now >= start + rounds * wait / 3:
                rounds += 1
                for p in packets:
                    sock.sendto(p, target)
            try:
                data, addr = sock.recvfrom(9000)
            except socket.timeout:
                continue
            out.append((addr[0], data))
    except OSError:
        pass  # no multicast here (a container network, a VPN): the other sources still work
    finally:
        sock.close()
    return out


def _reverse(ip: str) -> str:
    return ipaddress.IPv4Address(ip).reverse_pointer


async def ask_multicast(ips: list[str], source: str, wait: float = MULTICAST_WAIT,
                        ) -> tuple[dict[str, list[tuple[str, str]]], dict[str, tuple[str, bool]]]:
    """({ip: [(source, name)]}, {ip: (device type, sure)})"""
    rev = [_reverse(ip) for ip in ips]
    mdns = [dns_query([s]) for s in MDNS_SERVICES] + [dns_query(rev[i:i + 10]) for i in range(0, len(rev), 10)]
    # LLMNR allows one question per packet
    llmnr = [dns_query([r], qid=i + 1) for i, r in enumerate(rev)]
    a, b = await asyncio.gather(asyncio.to_thread(_multicast, MDNS, mdns, source, wait),
                                asyncio.to_thread(_multicast, LLMNR, llmnr, source, wait))
    out: dict[str, list[tuple[str, str]]] = {}
    for kind, answers in (("mdns", a), ("llmnr", b)):
        for ip, found in names_from_answers(answers).items():
            out.setdefault(ip, []).extend((kind, n) for n in found)
    return out, types_from_answers(a)


# ---------------------------------------------------------------- NetBIOS
NETBIOS_QUERY = (struct.pack(">6H", 0x4C4E, 0, 1, 0, 0, 0)
                 + b"\x20CK" + b"A" * 30 + b"\0" + struct.pack(">2H", 0x21, 1))  # "*", NBSTAT


def parse_netbios(data: bytes) -> str | None:
    """The computer name in a node status answer: suffix 00, not a group."""
    try:
        _, flags, questions, answers = struct.unpack_from(">4H", data)
        if not flags & 0x8000 or not answers:
            return None
        pos = 12
        for _ in range(questions):
            pos = _read_name(data, pos)[1] + 4
        pos = _read_name(data, pos)[1]
        if struct.unpack_from(">H", data, pos)[0] != 0x21:
            return None
        pos += 10
        for i in range(data[pos]):
            entry = data[pos + 1 + 18 * i:pos + 19 + 18 * i]
            if len(entry) == 18 and entry[15] == 0 and not entry[16] & 0x80:
                return clean(entry[:15].decode("cp437")) or None
    except (IndexError, ValueError, struct.error):
        pass
    return None


# ---------------------------------------------------------------- asking everything
async def probe(ips: list[str], query, source: str | None = None, communities: dict[str, str] | None = None,
                ) -> tuple[dict[str, list[tuple[str, str]]], dict[str, tuple[str, bool]]]:
    """({ip: [(source, name)]}, {ip: (device type, sure)}). `query`: discovery.udp_query. `source`: this machine's
    address in the searched network, None when it is not in it (no multicast there).
    `communities`: {ip: community} of the devices with SNMP switched on."""
    sem = asyncio.Semaphore(CONCURRENCY)
    out: dict[str, list[tuple[str, str]]] = {ip: [] for ip in ips}
    types: dict[str, tuple[str, bool]] = {}

    async def netbios(ip: str):
        data = await query(ip, NETBIOS_PORT, NETBIOS_QUERY, NETBIOS_TIMEOUT, sem)
        name = parse_netbios(data) if data else None
        if name:
            out[ip].append(("netbios", name))

    async def sysname(ip: str):
        async with sem:
            try:
                got = await snmp.get(ip, (communities or {}).get(ip) or "public", [SYS_NAME], timeout=SNMP_TIMEOUT)
            except Exception:  # no SNMP there, or an answer that does not parse
                return
        name = clean(got.get(SYS_NAME))
        if name:  # "switch.home.lan" → "switch", like a DNS name
            out[ip].append(("snmp", name.split(".")[0] if " " not in name and not name[0].isdigit() else name))

    async def multicast():
        if source:
            found_names, found_types = await ask_multicast(ips, source)
            types.update(found_types)
            for ip, found in found_names.items():
                if ip in out:
                    out[ip].extend(found)

    await asyncio.gather(multicast(), *(netbios(ip) for ip in ips), *(sysname(ip) for ip in ips),
                         return_exceptions=True)
    return out, types
