"""The daily check for a newer LuNetka (the server part; the Mac app has its own
updater, macos/Sources/LuNetka/Updater.swift).

**What it does.** About an hour after the start and then once a day (both with a
random shift, so the installs do not all ask at the same minute) the server
downloads one small file from the project's newest GitHub release:

    https://github.com/<repo>/releases/latest/download/update-<install>.json
    {"version": "0.9.21"}

`<install>` is how this server was installed: docker, truenas, ha (Home
Assistant) or unraid. When the file names a newer version, the change log (the
bell) gets one `update_available` entry and Settings → General shows it. LuNetka
never updates itself: the user updates the way they installed it.

**The second request.** A server that is not on the newest version also
downloads the same file from the release of *its own* version
(`releases/download/v<own>/update-<install>.json`) and throws the answer away.
Its only purpose is counting: GitHub shows the project a download counter for
every release file, so the counters say roughly how many servers run which
version and how they were installed (tools/traffic_log.py keeps them). A server
on the newest version is counted by the first request already.

**What leaves the server.** Two plain GET requests to github.com, with the
User-Agent "LuNetka". GitHub sees the public IP address of the network, like any
website; the project only ever sees the counters, never an address. No
identifier of the install and nothing about the mapped network is sent, and
there is no request body. Config.update_check (Settings → General) turns it off.

**When it does not run at all.** In the demo, in the Mac app (its updater does
the job), and in a build that is not a release (version "dev" or "edge", run
from source).

**When it fails** (no network, a firewall, a 404 while a release is being built,
a file that is not what is expected) the server carries on as before: nothing is
shown to the user, one line with the reason goes to the log, and the check is
tried again about an hour later, up to RETRIES times, before the daily rhythm
returns. Without the retries one short outage meant a whole day with the
previous day's answer. Settings → General shows when the newest version was last
read, so an old answer is recognisable.

State (the newest version seen, when, and which version the change log was told
about) is kept in `<DATA_DIR>/update.json`, so a restart does not repeat the
entry.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import random
import re
import time
from pathlib import Path
from typing import Awaitable, Callable

import httpx

log = logging.getLogger("lunetka.updates")

REPO = "oskar-stierand/LuNetka"
# install kind → the release file it asks for (also written by tools/update_files.py)
FILES = {"docker": "update-docker.json", "truenas": "update-truenas.json",
         "homeassistant": "update-ha.json", "unraid": "update-unraid.json"}
RELEASE = re.compile(r"^\d{1,4}\.\d{1,4}\.\d{1,4}$")   # a released version, nothing else is compared
FIRST_AFTER = 3600      # seconds after the start
FIRST_JITTER = 1800     # plus up to this
EVERY = 86400
EVERY_JITTER = 3600     # plus or minus up to this
RETRY_AFTER = 3600      # after a check that failed
RETRY_JITTER = 600      # plus up to this
RETRIES = 3             # then back to once a day
TIMEOUT = 15.0
MAX_BYTES = 4096        # the file is a few dozen bytes; more is not ours
STATE_FILE = "update.json"
USER_AGENT = "LuNetka"


def install() -> str | None:
    """The install kind for the file name, None where no check is made (the Mac
    app, a run from source). LUNETKA_INSTALL is set by the Dockerfile and the
    apps' templates; an unknown value in a container counts as plain Docker."""
    kind = os.environ.get("LUNETKA_INSTALL", "").strip().lower()
    if kind in FILES:
        return kind
    if kind in ("macos", "manual"):
        return None
    if os.environ.get("SUPERVISOR_TOKEN"):
        return "homeassistant"
    return "docker" if kind or Path("/.dockerenv").exists() else None


def parse(version: str) -> tuple[int, ...] | None:
    """"0.9.21" → (0, 9, 21); None for anything that is not a released version."""
    version = str(version or "").strip().removeprefix("v")
    return tuple(int(p) for p in version.split(".")) if RELEASE.match(version) else None


def latest_url(kind: str) -> str:
    return f"https://github.com/{REPO}/releases/latest/download/{FILES[kind]}"


def own_url(kind: str, version: str) -> str:
    return f"https://github.com/{REPO}/releases/download/v{version}/{FILES[kind]}"


async def fetch(url: str) -> bytes | None:
    """The body of a 200 answer, None for anything else. Never raises; the
    reason goes to the log."""
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=True,
                                     headers={"User-Agent": USER_AGENT}) as client:
            r = await client.get(url)
            if r.status_code == 200:
                return r.content
            log.warning("update check: %s answered HTTP %s", url, r.status_code)
    except Exception as e:
        log.warning("update check: %s could not be read (%s)", url, type(e).__name__)
    return None


class UpdateCheck:
    def __init__(self, data_dir: Path, enabled: Callable[[], bool], version: str | None = None,
                 kind: str | None = None, fetch: Callable[[str], Awaitable[bytes | None]] = fetch,
                 notify: Callable[[str, str], None] | None = None,
                 clock: Callable[[], float] = time.time, off: bool = False):
        self.path = Path(data_dir) / STATE_FILE
        self.enabled = enabled
        self.current = (os.environ.get("LUNETKA_VERSION", "dev") if version is None else version).strip()
        self.current = self.current.removeprefix("v")
        self.kind = install() if kind is None else kind
        self.fetch = fetch
        self.notify = notify
        self.clock = clock
        # is there anything to check at all (a released version of a known install kind)
        self.supported = not off and parse(self.current) is not None and self.kind in FILES
        self.latest: str | None = None
        self.checked_at: float | None = None
        self.notified: str | None = None
        self.failed = False   # the last check could not read the newest version
        self._load()

    # ------------------------------------------------------------ state file
    def _load(self) -> None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(data, dict):
            return
        if parse(data.get("latest")):
            self.latest = str(data["latest"])
        if isinstance(data.get("checked_at"), (int, float)):
            self.checked_at = float(data["checked_at"])
        if parse(data.get("notified")):
            self.notified = str(data["notified"])

    def _save(self) -> None:
        try:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"latest": self.latest, "checked_at": self.checked_at,
                                       "notified": self.notified}), encoding="utf-8")
            tmp.replace(self.path)
        except OSError:
            pass   # the check still works, only a restart repeats the change log entry

    # ------------------------------------------------------------ the check
    @property
    def newer(self) -> bool:
        """Is the newest version seen newer than this server?"""
        mine, theirs = parse(self.current), parse(self.latest)
        return bool(mine and theirs and theirs > mine)

    def state(self) -> dict:
        """For /api/admin/update. `latest` only while the check is on: what was
        seen before it was turned off is not shown as news."""
        on = self.supported and self.enabled()
        return {"supported": self.supported, "enabled": on, "current": self.current, "install": self.kind,
                "latest": self.latest if on else None, "newer": on and self.newer,
                "checked_at": self.checked_at if on else None}

    async def check(self) -> bool:
        """One check; True when the newest version was read."""
        self.failed = False
        if not (self.supported and self.enabled()):
            return False
        body = await self.fetch(latest_url(self.kind))
        version = None
        if body is not None and len(body) <= MAX_BYTES:
            try:
                data = json.loads(body)
                version = str(data.get("version", "")) if isinstance(data, dict) else None
            except ValueError:
                version = None
        if parse(version) is None:
            if body is not None:
                log.warning("update check: the answer is not a version file (%d bytes)", len(body))
            self.failed = True
            return False
        self.latest = version.strip().removeprefix("v")
        self.checked_at = self.clock()
        if parse(self.latest) != parse(self.current):
            # not on the newest version: this server is counted on its own release's file
            await self.fetch(own_url(self.kind, self.current))
        if self.newer and self.notified != self.latest:
            self.notified = self.latest
            if self.notify:
                try:
                    self.notify(self.latest, self.current)
                except Exception:
                    log.exception("update notice failed")
        self._save()
        return True

    async def run(self) -> None:
        if not self.supported:
            return
        await asyncio.sleep(FIRST_AFTER + random.uniform(0, FIRST_JITTER))
        failures = 0
        while True:
            try:
                await self.check()
            except Exception:   # never the server's problem
                self.failed = True
                log.warning("update check failed", exc_info=True)
            failures = failures + 1 if self.failed else 0
            if 0 < failures <= RETRIES:
                await asyncio.sleep(RETRY_AFTER + random.uniform(0, RETRY_JITTER))
            else:
                failures = 0
                await asyncio.sleep(EVERY + random.uniform(-EVERY_JITTER, EVERY_JITTER))
