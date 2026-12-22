"""Browser speed test ("Změřit spojení"): download + upload between a browser
and the LuNetka server, a few seconds each.

Public (the map is public), so it must not be usable to flood the server:
  * at most MAX_ACTIVE tests at a time (each gets a token, which expires),
  * one new test per client address every COOLDOWN seconds,
  * every download and upload is capped in bytes and in time.

The upload speed is measured by the server (bytes over the time between the
first and the last chunk). The download speed is measured by the browser
(only it knows when the bytes arrived); the server caps the bytes it accepts
in the result at what it actually sent for that token.

The result belongs to the node whose address is the browser's address (see
`main.py`). It measures the whole path browser → LuNetka, so it is the speed of
the slowest link on that path.
"""
from __future__ import annotations

import math
import os
import secrets
import time
from dataclasses import dataclass, field

MAX_ACTIVE = 2
COOLDOWN = 10.0             # s between two tests from one address
TOKEN_TTL = 60.0            # s a test may take in total
DOWN_MAX_BYTES = 1_000_000_000   # per test; ~8 s at 1 Gbit
UP_MAX_BYTES = 300_000_000       # per test
STREAM_SECONDS = 8.0        # one download stream stops after this
UPLOAD_SECONDS = 15.0       # an upload is cut off after this
CHUNK = 256 * 1024
_BLOCK = os.urandom(4 * CHUNK)   # incompressible payload, generated once


class SpeedTestError(Exception):
    """code: speedtest_busy | speedtest_cooldown | speedtest_unknown | speedtest_too_large"""

    def __init__(self, code: str, retry_after: int = 0):
        super().__init__(code)
        self.code = code
        self.retry_after = retry_after


@dataclass
class Test:
    token: str
    client: str
    started: float
    sent: int = 0          # bytes the server streamed for this test
    received: int = 0      # bytes uploaded
    up_seconds: float = 0.0
    up_mbit: float | None = None
    streams: int = 0


@dataclass
class SpeedTests:
    max_active: int = MAX_ACTIVE
    cooldown: float = COOLDOWN
    ttl: float = TOKEN_TTL
    down_max: int = DOWN_MAX_BYTES
    up_max: int = UP_MAX_BYTES
    stream_seconds: float = STREAM_SECONDS
    upload_seconds: float = UPLOAD_SECONDS
    tests: dict[str, Test] = field(default_factory=dict)
    last_start: dict[str, float] = field(default_factory=dict)

    def _expire(self, now: float) -> None:
        for tok, t in list(self.tests.items()):
            if now - t.started > self.ttl:
                del self.tests[tok]
        for ip, at in list(self.last_start.items()):
            if now - at > self.cooldown:
                del self.last_start[ip]

    def start(self, client: str, now: float | None = None) -> Test:
        now = now if now is not None else time.monotonic()
        self._expire(now)
        if client in self.last_start:
            raise SpeedTestError("speedtest_cooldown", int(self.cooldown - (now - self.last_start[client])) + 1)
        if len(self.tests) >= self.max_active:
            raise SpeedTestError("speedtest_busy", 5)
        t = Test(token=secrets.token_urlsafe(12), client=client, started=now)
        self.tests[t.token] = t
        self.last_start[client] = now
        return t

    def get(self, token: str, client: str, now: float | None = None) -> Test:
        now = now if now is not None else time.monotonic()
        self._expire(now)
        t = self.tests.get(token)
        if not t or t.client != client:
            raise SpeedTestError("speedtest_unknown")
        return t

    def finish(self, token: str, client: str, now: float | None = None) -> Test:
        t = self.get(token, client, now)
        del self.tests[token]
        return t

    async def download(self, t: Test, want: int):
        """Async generator of random bytes: at most `want`, what is left of the
        test's byte budget and `stream_seconds` of time."""
        budget = max(0, min(int(want), self.down_max - t.sent))
        t.streams += 1
        start = time.monotonic()
        try:
            while budget > 0 and time.monotonic() - start < self.stream_seconds:
                n = min(budget, len(_BLOCK))
                t.sent += n
                budget -= n
                yield _BLOCK[:n]
        finally:
            t.streams -= 1

    async def upload(self, t: Test, chunks, length: int | None) -> dict:
        """Read an upload body, timing it on the server. `chunks` is an async
        iterator of bytes (request.stream())."""
        if length is not None and length > self.up_max - t.received:
            raise SpeedTestError("speedtest_too_large")
        first = last = None
        got = first_len = 0
        async for chunk in chunks:
            now = time.monotonic()
            if first is None:
                first, first_len = now, len(chunk)
            got += len(chunk)
            last = now
            if t.received + got > self.up_max:
                raise SpeedTestError("speedtest_too_large")
            if now - first > self.upload_seconds:
                break
        t.received += got
        seconds = (last - first) if first is not None and last is not None else 0.0
        # the first chunk's own transfer is not timed: leave it out of the bytes
        if got > first_len and seconds > 0.05:
            t.up_mbit = round((got - first_len) * 8 / seconds / 1e6, 1)
            t.up_seconds = seconds
        return {"bytes": got, "seconds": round(seconds, 3), "up_mbit": t.up_mbit}


def download_mbit(t: Test, reported_bytes: int, seconds: float) -> float | None:
    """The browser's download result, trusting no more bytes than were sent."""
    try:
        got = min(int(reported_bytes), t.sent)
        secs = float(seconds)
    except (TypeError, ValueError, OverflowError):  # int(inf) overflows
        return None
    # NaN passes every comparison as False: it would be stored and then break the JSON of /api/status
    if got <= 0 or not math.isfinite(secs) or secs < 0.05:
        return None
    return round(got * 8 / secs / 1e6, 1)
