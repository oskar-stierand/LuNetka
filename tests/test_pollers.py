import asyncio

import httpx

from backend import pollers
from backend.schema import parse_config
from backend.store import Secrets


def node(monitor, address="10.0.0.5"):
    cfg = parse_config({"version": 2, "sites": [{"id": "s", "name": "S"}],
                        "nodes": [{"id": "n", "name": "N", "site": "s",
                                   "address": address, "monitor": monitor}]})
    return cfg.nodes[0]


def ctx(handler=None, secrets=None, tailscale=None):
    transport = httpx.MockTransport(handler or (lambda r: httpx.Response(200)))
    client = httpx.AsyncClient(transport=transport)
    return pollers.PollContext(client=client, insecure_client=client,
                               secrets=secrets or Secrets(), tailscale=tailscale)


def run(n, c):
    return asyncio.run(pollers.poll_node(n, c))


def test_static_node():
    cfg = parse_config({"version": 2, "sites": [{"id": "s", "name": "S"}],
                        "nodes": [{"id": "n", "name": "N", "site": "s"}]})
    r = run(cfg.nodes[0], ctx())
    assert (r["state"], r["reason"]) == ("static", "static") and "updated" in r


def test_http_online_and_down():
    r = run(node({"type": "http", "url": "http://x/"}), ctx(lambda q: httpx.Response(204)))
    assert (r["state"], r["reason"], r["params"]) == ("online", "http_status", {"status": 204})
    r = run(node({"type": "http", "url": "http://x/"}), ctx(lambda q: httpx.Response(503)))
    assert r["state"] == "down"


def test_http_unreachable():
    def boom(q):
        raise httpx.ConnectError("no route")
    r = run(node({"type": "http", "url": "http://x/"}), ctx(boom))
    assert (r["state"], r["reason"]) == ("down", "unreachable")


def test_home_assistant_needs_credentials():
    r = run(node({"type": "home_assistant", "entity": "sensor.x"}), ctx())
    assert r["reason"] == "integration_not_configured"
    assert r["params"] == {"integration": "home_assistant"}


def test_home_assistant_entity_state():
    seen = {}

    def handler(q):
        seen["auth"] = q.headers["authorization"]
        seen["url"] = str(q.url)
        return httpx.Response(200, json={"state": "off"})
    s = Secrets(ha_url="http://ha:8123/", ha_token="tok")
    r = run(node({"type": "home_assistant", "entity": "switch.pump"}), ctx(handler, s))
    assert seen == {"auth": "Bearer tok", "url": "http://ha:8123/api/states/switch.pump"}
    assert (r["state"], r["reason"], r["params"]) == (
        "down", "entity_state", {"entity": "switch.pump", "value": "off"})


def test_truenas_up():
    s = Secrets(truenas_url="https://nas", truenas_key="k")
    r = run(node({"type": "truenas", "verify_tls": False}),
            ctx(lambda q: httpx.Response(200, json={"version": "TrueNAS-25.10.8"}), s))
    assert (r["state"], r["reason"], r["params"]) == ("online", "truenas_up", {"version": "TrueNAS-25.10.8"})


def test_tailscale_lookup():
    ts = pollers.TailscaleCache()
    ts.load_status({
        "Self": {"HostName": "nas", "TailscaleIPs": ["100.1.1.1"]},
        "Peer": {
            "a": {"HostName": "Laptop", "DNSName": "laptop.tail.ts.net.", "Online": True,
                  "Relay": "fra", "TailscaleIPs": ["100.1.1.2"]},
            "b": {"HostName": "phone", "Online": True, "Relay": "fra", "CurAddr": "1.2.3.4:41641",
                  "TailscaleIPs": ["100.1.1.3"]},
            "c": {"HostName": "old", "Online": False, "TailscaleIPs": ["100.1.1.4"]},
        },
    })
    c = ctx(tailscale=ts)
    mon = {"type": "tailscale"}
    assert run(node(mon, "100.1.1.1"), c)["reason"] == "tailscale_self"
    r = run(node(mon, "laptop"), c)
    assert (r["reason"], r["params"]) == ("tailscale_relay", {"relay": "fra"})
    assert run(node(mon, "laptop.tail.ts.net"), c)["state"] == "online"
    assert run(node(mon, "100.1.1.3"), c)["reason"] == "tailscale_direct"
    assert run(node(mon, "100.1.1.4"), c)["state"] == "down"
    assert run(node(mon, "100.9.9.9"), c)["reason"] == "peer_not_found"



def test_tailscale_stopped_on_this_host():
    # Tailscale switched off where LuNetka runs (common on a Mac): the status still
    # lists the last known peers with Online flags, which must not count.
    ts = pollers.TailscaleCache()
    ts.load_status({
        "BackendState": "Stopped",
        "Self": {"HostName": "mac", "TailscaleIPs": ["100.1.1.1"]},
        "Peer": {"a": {"HostName": "nas", "Online": True, "CurAddr": "1.2.3.4:41641",
                       "TailscaleIPs": ["100.1.1.2"]}},
    })
    c = ctx(tailscale=ts)
    mon = {"type": "tailscale"}
    me = run(node(mon, "100.1.1.1"), c)
    assert (me["state"], me["reason"], me["params"]) == ("down", "tailscale_stopped", {"backend": "Stopped"})
    peer = run(node(mon, "nas"), c)
    assert (peer["state"], peer["reason"]) == ("unknown", "tailscale_stopped")
    assert not any(d["online"] for d in ts.devices)
    assert ts.device("nas") is not None  # still known, so the map keeps its pairings
    # connected again
    ts.load_status({"BackendState": "Running", "Self": {"HostName": "mac", "TailscaleIPs": ["100.1.1.1"]}, "Peer": {}})
    assert run(node(mon, "100.1.1.1"), c)["reason"] == "tailscale_self"

def test_tailscale_unavailable():
    ts = pollers.TailscaleCache()
    ts.available, ts.error = False, ("tailscale_cli_missing", {})
    r = run(node({"type": "tailscale"}), ctx(tailscale=ts))
    assert (r["state"], r["reason"]) == ("unknown", "tailscale_cli_missing")


def test_tcp_ping_to_closed_port_is_down():
    r = run(node({"type": "ping", "port": 1, "timeout": 0.5}, "127.0.0.1"), ctx())
    assert (r["state"], r["reason"]) == ("down", "unreachable")


def test_crashing_poller_is_contained(monkeypatch):
    async def broken(*a):
        raise RuntimeError("kaboom")
    monkeypatch.setitem(pollers.POLLERS, "http", broken)
    r = run(node({"type": "http", "url": "http://x/"}), ctx())
    assert (r["state"], r["reason"], r["params"]) == ("unknown", "poll_error", {"error": "kaboom"})


def test_ping_timeout_units(monkeypatch):
    monkeypatch.setattr(pollers.sys, "platform", "linux")
    assert pollers._ping_cmd("h", 2) == ["ping", "-c", "1", "-W", "2", "h"]
    monkeypatch.setattr(pollers.sys, "platform", "darwin")
    assert pollers._ping_cmd("h", 2) == ["ping", "-c", "1", "-W", "2000", "h"]


def test_icmp_denied():
    msg = "ping: socktype: SOCK_RAW\nping: socket: Operation not permitted\nping: => missing cap_net_raw+p capability or setuid?\n"
    assert pollers.icmp_denied(2, msg)
    assert not pollers.icmp_denied(1, "")                          # no reply: the device is down
    assert not pollers.icmp_denied(2, "ping: unknown.invalid: Name or service not known")


def test_ping_without_icmp_permission_is_unknown(tmp_path, monkeypatch):
    _script(tmp_path / "ping", 'echo "ping: => missing cap_net_raw+p capability or setuid?" >&2; exit 2')
    monkeypatch.setenv("PATH", str(tmp_path))
    r = run(node({"type": "ping"}), ctx())
    assert (r["state"], r["reason"]) == ("unknown", "icmp_not_permitted")
    _script(tmp_path / "ping", "exit 1")
    r = run(node({"type": "ping"}), ctx())
    assert (r["state"], r["reason"]) == ("down", "unreachable")


def _script(path, body):
    path.write_text("#!/bin/sh\n" + body + "\n")
    path.chmod(0o755)
    return str(path)


STATUS_JSON = '{"Self": {"HostName": "me", "TailscaleIPs": ["100.1.1.1"]}, "Peer": {}}'


def test_tailscale_candidates_order_and_dedup(monkeypatch, tmp_path):
    full = _script(tmp_path / "Tailscale", "exit 0")
    monkeypatch.setenv("TAILSCALE_BIN", "/custom/tailscale")
    monkeypatch.delenv("TAILSCALE_SOCKET", raising=False)
    monkeypatch.setattr(pollers, "TAILSCALE_SOCKETS", ())
    monkeypatch.setattr(pollers.shutil, "which", lambda name: full)
    monkeypatch.setattr(pollers, "TAILSCALE_CANDIDATES", ("/nonexistent/tailscale", full))
    assert pollers.tailscale_candidates() == ["/custom/tailscale", full]
    monkeypatch.delenv("TAILSCALE_BIN")
    monkeypatch.setattr(pollers.shutil, "which", lambda name: None)
    monkeypatch.setattr(pollers, "TAILSCALE_CANDIDATES", ())
    assert pollers.tailscale_candidates() == []


def test_tailscale_falls_back_to_next_candidate(monkeypatch, tmp_path):
    broken = _script(tmp_path / "broken", "echo 'not running' >&2; exit 1")
    garbage = _script(tmp_path / "garbage", "echo 'not json'")
    good = _script(tmp_path / "good", f"echo '{STATUS_JSON}'")
    monkeypatch.setattr(pollers, "tailscale_candidates", lambda: [broken, "/nonexistent/x", garbage, good])
    ts = pollers.TailscaleCache()
    asyncio.run(ts.refresh())
    assert ts.available and ts.exe == good
    assert ts.lookup("100.1.1.1")["reason"] == "tailscale_self"
    # the working one is tried first next time
    calls = []
    real = pollers._tailscale_status

    async def spy(exe):
        calls.append(exe)
        return await real(exe)
    monkeypatch.setattr(pollers, "_tailscale_status", spy)
    asyncio.run(ts.refresh())
    assert calls == [good]


def test_tailscale_all_candidates_fail(monkeypatch, tmp_path):
    broken = _script(tmp_path / "broken", "echo 'daemon not running' >&2; exit 1")
    monkeypatch.setattr(pollers, "tailscale_candidates", lambda: ["/nonexistent/x", broken])
    ts = pollers.TailscaleCache()
    asyncio.run(ts.refresh())
    assert ts.error == ("tailscale_error", {"error": "daemon not running"}) and ts.exe is None
    monkeypatch.setattr(pollers, "tailscale_candidates", lambda: ["/nonexistent/x"])
    asyncio.run(ts.refresh())
    assert ts.error == ("tailscale_cli_missing", {})
    monkeypatch.setattr(pollers, "tailscale_candidates", lambda: [])
    asyncio.run(ts.refresh())
    assert ts.error == ("tailscale_cli_missing", {})


# ---------- LocalAPI over the tailscaled socket (a container next to the TrueNAS app) ----------
def _serve_localapi(path, status=200, body=STATUS_JSON):
    """A minimal tailscaled stand-in on a unix socket; records request heads."""
    seen = []

    async def handle(reader, writer):
        head = await reader.readuntil(b"\r\n\r\n")
        seen.append(head.decode())
        data = body.encode()
        writer.write(f"HTTP/1.1 {status} X\r\nContent-Type: application/json\r\n"
                     f"Content-Length: {len(data)}\r\nConnection: close\r\n\r\n".encode() + data)
        await writer.drain()
        writer.close()
    return seen, asyncio.start_unix_server(handle, path)


def test_localapi_socket_is_read_first(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)  # short relative path: unix socket paths are limited to ~100 chars
    sock = "ts.sock"
    monkeypatch.setenv("TAILSCALE_SOCKET", sock)
    monkeypatch.delenv("TAILSCALE_BIN", raising=False)
    monkeypatch.setattr(pollers.shutil, "which", lambda name: None)
    monkeypatch.setattr(pollers, "TAILSCALE_CANDIDATES", ())
    assert pollers.tailscale_candidates() == ["socket:ts.sock"]

    async def go():
        seen, starting = _serve_localapi(sock)
        server = await starting
        async with server:
            ts = pollers.TailscaleCache()
            await ts.refresh()
            return ts, seen
    ts, seen = asyncio.run(go())
    assert ts.available and ts.exe == "socket:ts.sock"
    assert ts.lookup("100.1.1.1")["reason"] == "tailscale_self"
    assert seen[0].startswith("GET /localapi/v0/status ")
    assert "host: local-tailscaled.sock" in seen[0].lower()


def test_localapi_errors(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    # no socket at all: the same "not available" as a missing CLI
    monkeypatch.setattr(pollers, "tailscale_candidates", lambda: ["socket:missing.sock"])
    ts = pollers.TailscaleCache()
    asyncio.run(ts.refresh())
    assert ts.error == ("tailscale_cli_missing", {})

    async def go():
        seen, starting = _serve_localapi("err.sock", status=403, body="access denied")
        server = await starting
        async with server:
            return await pollers._tailscale_status("socket:err.sock")
    assert asyncio.run(go()) == (None, "access denied")


def test_tailscale_cli_timeout(monkeypatch, tmp_path):
    slow = _script(tmp_path / "slow", "sleep 5")
    monkeypatch.setattr(pollers, "TAILSCALE_TIMEOUT", 0.2)
    data, error = asyncio.run(pollers._tailscale_status(slow))
    assert data is None and "no answer" in error


def test_tailscale_cli_gets_shlvl(monkeypatch, tmp_path):
    # Tailscale.app's binary acts as the CLI only when SHLVL is set (a shell is around);
    # LuNetka.app and launchd start the backend without one.
    cli = _script(tmp_path / "ts", "echo '" + STATUS_JSON + "'")
    monkeypatch.delenv("SHLVL", raising=False)
    seen = {}
    real = asyncio.create_subprocess_exec

    async def spy(*args, **kw):
        seen.update(kw.get("env") or {})
        return await real(*args, **kw)
    monkeypatch.setattr(pollers.asyncio, "create_subprocess_exec", spy)
    data, error = asyncio.run(pollers._tailscale_status(cli))
    assert error is None and data is not None
    assert seen.get("SHLVL") == "1"
    monkeypatch.setenv("SHLVL", "3")
    assert pollers.cli_env()["SHLVL"] == "3"  # a real shell's value is kept
