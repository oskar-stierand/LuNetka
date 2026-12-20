"""A demo server for recording the promo video: the demo network plus two scripted moments.

    .venv/bin/python tools/video/record_server.py --port 8495 --data /tmp/scratch-data

It is the normal demo mode (`LUNETKA_DEMO=1`, the fictional network of
backend/demo/config.yaml, nothing read from or sent to a real network) with:

- **an outage on demand**: `touch DATA/nas-down` and the NAS is down from the
  file's mtime minus `--backdate` seconds on (the map turns it red at the next
  refresh, the change log gets a "down" entry, the drawer shows the outage);
  remove the file and it is back;
- **a scripted AI assistant**: no API key and no network call. A fake client
  plays the model's part: it calls the real `get_status` tool, then writes a
  short answer built from what that tool returned, streamed in small pieces.

Never point --data at the real data folder.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path
from types import SimpleNamespace as NS

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

DOWN_NODE = "nas"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--port", type=int, default=8495)
    ap.add_argument("--data", type=Path, required=True, help="an empty scratch DATA_DIR")
    ap.add_argument("--backdate", type=int, default=180, help="the outage starts this many seconds before the flag")
    args = ap.parse_args()
    data = args.data.resolve()
    if data == (ROOT / "data").resolve():
        sys.exit("refusing to use the real data folder")
    data.mkdir(parents=True, exist_ok=True)
    os.environ["DATA_DIR"] = str(data)
    os.environ["CONFIG_PATH"] = str(data / "none.yaml")
    os.environ["LUNETKA_DEMO"] = "1"
    os.environ["LUNETKA_DEMO_AI_KEY"] = "scripted-no-real-key"  # only turns the panel on; the fake ignores it
    flag = data / "nas-down"
    flag.unlink(missing_ok=True)

    from backend import demo
    from backend import main as server

    def down_from() -> float | None:
        try:
            return flag.stat().st_mtime - args.backdate
        except FileNotFoundError:
            return None

    state = demo.Model.state

    def patched_state(self, nid, t):
        start = down_from()
        if nid == DOWN_NODE and start is not None and t >= start:
            return "down"
        return state(self, nid, t)

    demo.Model.state = patched_state
    # no flaky Wi-Fi camera and no daily blip: the NAS is the newest thing in the change log
    for p in demo.PROFILES.values():
        p.pop("flaky", None)
        p.pop("blips", None)

    rt = demo.DemoRuntime()
    rt.loaded.config.title = "Home network"   # not "LuNetka demo": the video shows a network
    seen = {"start": None}
    status_prop = demo.DemoRuntime.status

    def status(self):
        start = down_from()
        if start != seen["start"]:  # the outage began or ended: drop everything computed before
            seen["start"] = start
            self.history._hour.cache_clear()
            self.history._runs.cache_clear()
            self._cycle, self._status, self._summary = None, {}, None
        return status_prop.fget(self)

    demo.DemoRuntime.status = property(status)

    app = server.create_app(demo_only=True, demo=rt, assistant_client=lambda key: ScriptedClient(rt, down_from))

    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")


# ------------------------------------------------------------------ the scripted assistant

class ScriptedStream:
    def __init__(self, msg, pieces):
        self.msg, self.pieces = msg, pieces

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    def __aiter__(self):
        async def gen():
            for p in self.pieces:
                await asyncio.sleep(0.02)
                yield NS(type="text", text=p)
        return gen()

    async def get_final_message(self):
        return self.msg


def _usage():
    return NS(input_tokens=0, output_tokens=0, cache_read_input_tokens=0, cache_creation_input_tokens=0)


class ScriptedClient:
    """Round 1: call get_status. Round 2: answer from the tool's result."""

    def __init__(self, rt, down_from):
        self.rt, self.down_from = rt, down_from
        self.messages = NS(stream=self._stream)
        self.beta = NS(messages=NS(stream=lambda **kw: self._stream(**kw)))
        self.models = NS(retrieve=self._retrieve)

    async def _retrieve(self, model):
        return NS(id=model)

    def _stream(self, **kw):
        msgs = kw["messages"]
        last = msgs[-1]
        results = [b for b in (last["content"] if isinstance(last["content"], list) else [])
                   if isinstance(b, dict) and b.get("type") == "tool_result"]
        if not results:
            msg = NS(content=[NS(type="tool_use", id="s1", name="get_status", input={})],
                     stop_reason="tool_use", usage=_usage())
            return ScriptedStream(msg, [])
        text = self._answer(json.loads(results[0]["content"]))
        pieces = [text[i:i + 3] for i in range(0, len(text), 3)]
        return ScriptedStream(NS(content=[NS(type="text", text=text)], stop_reason="end_turn", usage=_usage()),
                              pieces)

    def _answer(self, status: dict) -> str:
        nodes = status.get("status", {})
        names = {nid: s.get("name") or nid for nid, s in nodes.items()}
        down = [nid for nid, s in nodes.items() if isinstance(s, dict) and s.get("state") == "down"]
        online = [nid for nid, s in nodes.items() if isinstance(s, dict) and s.get("state") == "online"]
        if DOWN_NODE in down:
            start = self.down_from() or time.time()
            since = time.strftime("%H:%M", time.localtime(start))
            return (f"{names[DOWN_NODE]} stopped answering at {since} and is still down. "
                    f"The switch and the router are fine, so it is the NAS itself, not the network. "
                    f"{len(online)} other devices are online.")
        return f"Everything looks good: {len(online)} devices are online and nothing went down today."


if __name__ == "__main__":
    main()
