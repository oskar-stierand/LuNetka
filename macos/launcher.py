"""LuNetka for macOS: the backend launcher inside LuNetka.app.

The Swift app runs it with the bundled Python, in Resources/app (which holds
backend/ and frontend/dist/):

    python3 -I -B launcher.py serve
        runs uvicorn with backend.main:app on LUNETKA_HOST:LUNETKA_PORT, and a
        watchdog that stops the server when the app that started it is gone
        (crash, force quit), so no backend is left behind.

    python3 -I -B launcher.py copy-sqlite SRC DST
        copies a SQLite database with the backup API (consistent even while
        another LuNetka still writes to it); used by "Import Data…".

Only the standard library and the bundled dependencies are used.
"""
from __future__ import annotations

import os
import signal
import sqlite3
import sys
import threading
import time

GRACE_S = 5  # after the parent is gone: time for a clean shutdown before a hard exit


def watch_parent(parent: int) -> None:
    """Exit when the parent process changes (the app died and launchd adopted us)."""
    while True:
        time.sleep(1)
        if os.getppid() != parent:
            os.kill(os.getpid(), signal.SIGTERM)  # uvicorn shuts down cleanly on SIGTERM
            time.sleep(GRACE_S)
            os._exit(0)


def serve() -> None:
    sys.path.insert(0, os.getcwd())  # -I leaves the working directory off sys.path
    import uvicorn

    threading.Thread(target=watch_parent, args=(os.getppid(),), daemon=True).start()
    # the "Forgot password?" page then points to the data folder (menu: Show Data in Finder)
    os.environ.setdefault("LUNETKA_INSTALL", "macos")
    uvicorn.run(
        "backend.main:app",
        host=os.environ.get("LUNETKA_HOST", "127.0.0.1"),
        port=int(os.environ.get("LUNETKA_PORT", "8467")),
        log_level="info",
        access_log=False,
    )


def copy_sqlite(src: str, dst: str) -> None:
    source = sqlite3.connect(f"file:{src}?mode=ro", uri=True)
    target = sqlite3.connect(dst)
    with target:
        source.backup(target)
    source.close()
    target.close()


def main(argv: list[str]) -> int:
    if argv[:1] == ["serve"]:
        serve()
        return 0
    if argv[:1] == ["copy-sqlite"] and len(argv) == 3:
        copy_sqlite(argv[1], argv[2])
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
