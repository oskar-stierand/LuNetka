"""A tiny fake SNMP v2c agent for tests: answers GET and GETNEXT from a table."""
from __future__ import annotations

import socket
import threading

from backend import snmp


def _key(oid: str) -> tuple[int, ...]:
    return tuple(int(x) for x in oid.split("."))


class Agent:
    def __init__(self, table: dict[str, tuple[int, object]], community: str = "public"):
        self.table = table          # oid → (tag, value)
        self.community = community
        self.requests: list[int] = []
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        self.sock.settimeout(0.2)
        self._stop = False
        self.thread = threading.Thread(target=self._run, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self._stop = True
        self.thread.join()
        self.sock.close()

    def _answer(self, pdu: int, oid: str) -> tuple[str, int, object]:
        if pdu == snmp.GET:
            tag, val = self.table.get(oid, (snmp.NO_SUCH_OBJECT, None))
            return oid, tag, val
        after = sorted((k for k in self.table if _key(k) > _key(oid)), key=_key)
        if not after:
            return oid, snmp.END_OF_MIB, None
        tag, val = self.table[after[0]]
        return after[0], tag, val

    def _run(self):
        while not self._stop:
            try:
                data, addr = self.sock.recvfrom(65535)
            except (socket.timeout, OSError):
                continue
            community, pdu, rid, _, binds = snmp.decode_message(data)
            self.requests.append(pdu)
            if community != self.community:
                continue  # real agents stay silent on a wrong community
            reply = snmp.encode_response(community, rid, [self._answer(pdu, oid) for oid, _, _ in binds])
            self.sock.sendto(reply, addr)
