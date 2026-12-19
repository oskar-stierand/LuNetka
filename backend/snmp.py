"""A minimal SNMP v2c client (GET / GETNEXT) on the standard library, for
reading port speeds and traffic counters from managed switches (IF-MIB).

Read-only: only GetRequest and GetNextRequest are ever sent. BER encoding and
decoding cover what IF-MIB needs (INTEGER, OCTET STRING, OID, NULL,
Counter32/Gauge32/TimeTicks/Counter64 and the v2 exception values).
"""
from __future__ import annotations

import asyncio
import itertools
import socket

GET, GETNEXT, RESPONSE = 0xA0, 0xA1, 0xA2
NO_SUCH_OBJECT, NO_SUCH_INSTANCE, END_OF_MIB = 0x80, 0x81, 0x82
_EXCEPTIONS = {NO_SUCH_OBJECT, NO_SUCH_INSTANCE, END_OF_MIB}
_ids = itertools.count(1)


class SnmpError(Exception):
    """code: snmp_timeout | snmp_error | snmp_bad_response"""


# ---------------------------------------------------------------- BER
def _len(n: int) -> bytes:
    if n < 0x80:
        return bytes([n])
    b = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return bytes([0x80 | len(b)]) + b


def _tlv(tag: int, value: bytes) -> bytes:
    return bytes([tag]) + _len(len(value)) + value


def _int(n: int) -> bytes:
    return _tlv(0x02, n.to_bytes(max(1, (n.bit_length() + 8) // 8), "big", signed=True))


def _oid(oid: str) -> bytes:
    parts = [int(x) for x in oid.strip(".").split(".")]
    out = bytearray([40 * parts[0] + parts[1]])
    for p in parts[2:]:
        chunk = [p & 0x7F]
        p >>= 7
        while p:
            chunk.append(0x80 | (p & 0x7F))
            p >>= 7
        out.extend(reversed(chunk))
    return _tlv(0x06, bytes(out))


def encode_request(pdu: int, community: str, oids: list[str], request_id: int) -> bytes:
    binds = b"".join(_tlv(0x30, _oid(o) + b"\x05\x00") for o in oids)
    body = _int(request_id) + _int(0) + _int(0) + _tlv(0x30, binds)
    return _tlv(0x30, _int(1) + _tlv(0x04, community.encode()) + _tlv(pdu, body))  # version 1 = v2c


def _read(data: bytes, pos: int) -> tuple[int, bytes, int]:
    """(tag, value, next position)"""
    if pos + 2 > len(data):
        raise SnmpError("snmp_bad_response")
    tag = data[pos]
    n = data[pos + 1]
    pos += 2
    if n & 0x80:
        k = n & 0x7F
        n = int.from_bytes(data[pos:pos + k], "big")
        pos += k
    if pos + n > len(data):
        raise SnmpError("snmp_bad_response")
    return tag, data[pos:pos + n], pos + n


def _decode_oid(v: bytes) -> str:
    if not v:
        return ""
    parts = [v[0] // 40, v[0] % 40]
    n = 0
    for b in v[1:]:
        n = (n << 7) | (b & 0x7F)
        if not b & 0x80:
            parts.append(n)
            n = 0
    return ".".join(map(str, parts))


def _value(tag: int, v: bytes, raw: bool = False):
    """`raw`: OCTET STRINGs stay bytes (MAC addresses in the bridge and ARP tables)."""
    if tag == 0x02:
        return int.from_bytes(v, "big", signed=True)
    if tag in (0x41, 0x42, 0x43, 0x46):  # Counter32, Gauge32, TimeTicks, Counter64
        return int.from_bytes(v, "big")
    if tag == 0x04:
        return bytes(v) if raw else v.decode(errors="replace")
    if tag == 0x06:
        return _decode_oid(v)
    if tag == 0x40 and len(v) == 4:
        return ".".join(map(str, v))
    return None  # NULL and the v2 exceptions


def decode_message(data: bytes, raw: bool = False) -> tuple[str, int, int, int, list[tuple[str, object, int]]]:
    """(community, pdu tag, request id, error status, [(oid, value, tag)])"""
    tag, msg, _ = _read(data, 0)
    if tag != 0x30:
        raise SnmpError("snmp_bad_response")
    _, _, pos = _read(msg, 0)           # version
    _, community, pos = _read(msg, pos)
    tag, pdu, _ = _read(msg, pos)
    _, rid, p = _read(pdu, 0)
    _, err, p = _read(pdu, p)
    _, _, p = _read(pdu, p)             # error index
    _, binds, _ = _read(pdu, p)
    out = []
    q = 0
    while q < len(binds):
        _, vb, q = _read(binds, q)
        _, oid, r = _read(vb, 0)
        vtag, val, _ = _read(vb, r)
        out.append((_decode_oid(oid), _value(vtag, val, raw), vtag))
    return (community.decode(errors="replace"), tag, int.from_bytes(rid, "big", signed=True),
            int.from_bytes(err, "big"), out)


def decode_response(data: bytes, raw: bool = False) -> tuple[int, int, list[tuple[str, object, int]]]:
    """(request id, error status, [(oid, value, tag)]) of a Response PDU."""
    _, tag, rid, err, binds = decode_message(data, raw)
    if tag != RESPONSE:
        raise SnmpError("snmp_bad_response")
    return rid, err, binds


def encode_value(tag: int, value) -> bytes:
    """BER for one value (used by the test agent and for completeness)."""
    if tag == 0x02:
        return _int(value)
    if tag in (0x41, 0x42, 0x43, 0x46):
        raw = value.to_bytes(max(1, (value.bit_length() + 8) // 8), "big")
        return _tlv(tag, raw)
    if tag == 0x04:
        return _tlv(0x04, value if isinstance(value, bytes) else str(value).encode())
    if tag == 0x06:
        return _oid(value)
    return bytes([tag, 0])


def encode_response(community: str, request_id: int, binds: list[tuple[str, int, object]]) -> bytes:
    vbs = b"".join(_tlv(0x30, _oid(o) + encode_value(t, v)) for o, t, v in binds)
    body = _int(request_id) + _int(0) + _int(0) + _tlv(0x30, vbs)
    return _tlv(0x30, _int(1) + _tlv(0x04, community.encode()) + _tlv(RESPONSE, body))


# ---------------------------------------------------------------- client
class _Proto(asyncio.DatagramProtocol):
    def __init__(self):
        self.queue: asyncio.Queue[bytes] = asyncio.Queue()

    def datagram_received(self, data, addr):
        self.queue.put_nowait(data)


async def request(host: str, community: str, pdu: int, oids: list[str], port: int = 161,
                  timeout: float = 2.0, retries: int = 1, raw: bool = False) -> list[tuple[str, object, int]]:
    loop = asyncio.get_running_loop()
    try:
        transport, proto = await loop.create_datagram_endpoint(
            _Proto, remote_addr=(host, port), family=socket.AF_INET)
    except OSError as e:
        raise SnmpError("snmp_error") from e
    try:
        rid = next(_ids) & 0x7FFFFFFF
        msg = encode_request(pdu, community, oids, rid)
        for _ in range(retries + 1):
            transport.sendto(msg)
            try:
                while True:
                    data = await asyncio.wait_for(proto.queue.get(), timeout)
                    got, err, binds = decode_response(data, raw)
                    if got != rid:
                        continue  # a late answer to an earlier try
                    if err:
                        raise SnmpError("snmp_error")
                    return binds
            except asyncio.TimeoutError:
                continue
        raise SnmpError("snmp_timeout")
    finally:
        transport.close()


async def get(host: str, community: str, oids: list[str], **kw) -> dict[str, object]:
    """{oid: value} for the oids that exist (in batches of 16)."""
    out: dict[str, object] = {}
    for i in range(0, len(oids), 16):
        for oid, val, tag in await request(host, community, GET, oids[i:i + 16], **kw):
            if tag not in _EXCEPTIONS and val is not None:
                out[oid] = val
    return out


async def walk(host: str, community: str, prefix: str, limit: int = 512, **kw) -> dict[str, object]:
    """{oid: value} under `prefix`, by GETNEXT (works on v1-style agents too)."""
    out: dict[str, object] = {}
    cur = prefix
    for _ in range(limit):
        binds = await request(host, community, GETNEXT, [cur], **kw)
        if not binds:
            break
        oid, val, tag = binds[0]
        if tag in _EXCEPTIONS or not oid.startswith(prefix + ".") or oid == cur:
            break
        out[oid] = val
        cur = oid
    return out


# ---------------------------------------------------------------- IF-MIB
IF_DESCR = "1.3.6.1.2.1.2.2.1.2"
IF_SPEED = "1.3.6.1.2.1.2.2.1.5"          # bit/s, tops out at 4.29 Gbit
IF_OPER = "1.3.6.1.2.1.2.2.1.8"           # 1 = up
IF_IN = "1.3.6.1.2.1.2.2.1.10"            # 32-bit octets
IF_OUT = "1.3.6.1.2.1.2.2.1.16"
IF_NAME = "1.3.6.1.2.1.31.1.1.1.1"
IF_HC_IN = "1.3.6.1.2.1.31.1.1.1.6"       # 64-bit octets
IF_HC_OUT = "1.3.6.1.2.1.31.1.1.1.10"
IF_HIGH_SPEED = "1.3.6.1.2.1.31.1.1.1.15"  # Mbit/s


def index_of(port: str, names: dict[int, str], descrs: dict[int, str]) -> int | None:
    """ifIndex for a port as the user wrote it: ifName, then ifDescr (case
    insensitive), then a plain number as an ifIndex."""
    want = port.strip().lower()
    for table in (names, descrs):
        for idx, name in table.items():
            if str(name).strip().lower() == want:
                return idx
    if want.isdigit() and (int(want) in names or int(want) in descrs or not (names or descrs)):
        return int(want)
    return None


def column(table: dict[str, object], prefix: str) -> dict[int, object]:
    return {int(oid.rsplit(".", 1)[1]): v for oid, v in table.items() if oid.startswith(prefix + ".")}


def port_reading(values: dict[str, object], idx: int) -> dict:
    """{mbit, up, in_octets, out_octets, bits} of one port from a GET result."""
    v = lambda base: values.get(f"{base}.{idx}")  # noqa: E731
    high, speed = v(IF_HIGH_SPEED), v(IF_SPEED)
    mbit = float(high) if isinstance(high, int) and high > 0 else (
        speed / 1e6 if isinstance(speed, int) and speed > 0 else None)
    hc_in, hc_out = v(IF_HC_IN), v(IF_HC_OUT)
    if isinstance(hc_in, int) and isinstance(hc_out, int):
        octets, bits = (hc_in, hc_out), 64
    else:
        octets, bits = (v(IF_IN), v(IF_OUT)), 32
    oper = v(IF_OPER)
    return {"mbit": mbit, "up": oper == 1 if isinstance(oper, int) else None,
            "in_octets": octets[0] if isinstance(octets[0], int) else None,
            "out_octets": octets[1] if isinstance(octets[1], int) else None, "bits": bits}


def port_oids(idx: int) -> list[str]:
    return [f"{b}.{idx}" for b in (IF_HIGH_SPEED, IF_SPEED, IF_OPER, IF_HC_IN, IF_HC_OUT, IF_IN, IF_OUT)]
