import asyncio
import json
from pathlib import Path

import httpx
import pytest
import yaml
from fastapi.testclient import TestClient

from backend import linkspeed as ls
from backend import speedtest as st
from backend.main import create_app
from backend.schema import parse_config
from backend.store import Store

FIX = Path(__file__).parent / "fixtures" / "linkspeed"


def fx(name: str) -> str:
    return (FIX / name).read_text()


# ---------------------------------------------------------------- parsers
def test_parse_ifconfig_media():
    assert ls.parse_ifconfig_media(fx("ifconfig_en7_ethernet.txt")) == 1000
    assert ls.parse_ifconfig_media(fx("ifconfig_en0_wifi.txt")) is None
    assert ls.parse_ifconfig_media("media: autoselect (2500Base-T <full-duplex>)") == 2500
    assert ls.parse_ifconfig_media("media: autoselect (10Gbase-T <full-duplex>)") == 10000
    assert ls.parse_ifconfig_media("media: autoselect (100baseTX <full-duplex>)") == 100


def test_parse_system_profiler():
    w = ls.parse_system_profiler(fx("system_profiler_wifi.json"), "en0")
    assert w == {"mbit": 960.0, "rssi": -50, "noise": -94, "phy": "802.11ax", "channel": "36 (5GHz, 80MHz)"}
    assert ls.parse_system_profiler(fx("system_profiler_wifi.json"), "en7") is None
    assert ls.parse_system_profiler("not json") is None


def test_parse_iw_link():
    w = ls.parse_iw_link(fx("iw_link.txt"))
    assert w == {"mbit": 866.7, "rx_mbit": 780.0, "rssi": -58, "freq_mhz": 5180}
    assert ls.parse_iw_link("Not connected.") is None


def test_parse_routes():
    assert ls.parse_route_get("   route to: default\n  interface: en0\n") == "en0"
    proc = ("Iface\tDestination\tGateway \tFlags\n"
            "eth0\t0000A8C0\t00000000\t0001\n"
            "eth0\t00000000\t0100A8C0\t0003\n")
    assert ls.parse_proc_route(proc) == "eth0"


def test_parse_ping_times():
    assert ls.parse_ping_times(fx("ping_darwin_1400.txt")) == [3.444, 26.531, 4.285]
    assert ls.parse_ping_times(fx("ping_linux_1400.txt")) == [0.612, 0.587]


def test_host_link_darwin_wifi_and_ethernet():
    async def wifi(cmd, timeout):
        return {"route": "  interface: en0\n", "ifconfig": fx("ifconfig_en0_wifi.txt"),
                "system_profiler": fx("system_profiler_wifi.json")}[cmd[0]]

    res = asyncio.run(ls.host_link(wifi, platform="darwin"))
    assert res["source"] == "host_wifi" and res["mbit"] == 960.0
    assert res["params"]["rssi"] == -50 and res["params"]["iface"] == "en0"

    async def wired(cmd, timeout):
        return {"route": "  interface: en7\n", "ifconfig": fx("ifconfig_en7_ethernet.txt")}[cmd[0]]

    res = asyncio.run(ls.host_link(wired, platform="darwin"))
    assert res == {"mbit": 1000.0, "source": "host_ethernet", "params": {"iface": "en7"}}

    async def nothing(cmd, timeout):
        return None

    assert asyncio.run(ls.host_link(nothing, platform="darwin")) == {"reason": "host_link_unknown"}
    assert asyncio.run(ls.host_link(nothing, platform="win32")) == {"reason": "host_link_unsupported"}


def test_find_host_node():
    cfg = parse_config({"version": 2, "sites": [{"id": "s", "name": "S"}], "nodes": [
        {"id": "net", "type": "internet", "name": "Net", "site": "s"},
        {"id": "r", "type": "router", "name": "R", "parent": "net"},
        {"id": "mac", "type": "laptop", "name": "Mac", "parent": "r", "address": "192.168.0.165"},
        {"id": "pc", "type": "desktop", "name": "PC", "parent": "r", "address": "192.168.0.20"},
    ]})
    assert ls.find_host_node(cfg, {}, {"192.168.0.165"}) == "mac"
    # Tailscale "this device" wins
    status = {"pc": {"tailscale": {"reason": "tailscale_self"}}}
    assert ls.find_host_node(cfg, status, {"192.168.0.165"}) == "pc"
    assert ls.find_host_node(cfg, {}, {"10.0.0.1"}) is None


def test_host_refresh_retries_until_the_host_node_is_known(tmp_path, monkeypatch):
    """Right after start-up Tailscale may not have answered yet; the next cycle
    must try again instead of waiting HOST_INTERVAL (seen on TrueNAS)."""
    cfg = parse_config({"version": 2, "sites": [{"id": "s", "name": "S"}], "nodes": [
        {"id": "net", "type": "internet", "name": "Net", "site": "s"},
        {"id": "r", "type": "router", "name": "R", "parent": "net"},
        {"id": "nas", "type": "nas", "name": "NAS", "parent": "r", "address": "192.168.0.210"},
    ]})
    calls = []

    async def fake_link():
        calls.append(1)
        return {"mbit": 1000.0, "source": "host_ethernet", "params": {"iface": "enp2s0"}}
    monkeypatch.setattr(ls, "host_link", fake_link)
    m = ls.LinkSpeed(tmp_path)
    m.own = set()
    m._host_at = 123.0
    asyncio.run(m._refresh_host(cfg, {}))
    assert m.diag["host"]["reason"] == "host_node_not_found" and m._host_at == 0.0 and not calls
    asyncio.run(m._refresh_host(cfg, {"nas": {"tailscale": {"reason": "tailscale_self"}}}))
    assert m.diag["host"] == {"reason": "ok", "params": {"node": "nas"}} and calls == [1]


# ---------------------------------------------------------------- UPnP IGD
def test_parse_igd_description_archer_ax10():
    loc = "http://192.168.0.1:1900/pvhcq/rootDesc.xml"
    assert ls.parse_igd_description(fx("igd_rootdesc_archer_ax10.xml"), loc) == "http://192.168.0.1:1900/pvhcq/ctl/CmnIfCfg"
    assert ls.parse_igd_description("<root><service>x</service></root>", loc) is None


def test_parse_soap_responses():
    props = ls.parse_soap(fx("upnp_link_properties_archer_ax10.xml"), "NewLayer1DownstreamMaxBitRate",
                          "NewLayer1UpstreamMaxBitRate", "NewPhysicalLinkStatus", "NewWANAccessType")
    assert props == {"NewLayer1DownstreamMaxBitRate": "8388608", "NewLayer1UpstreamMaxBitRate": "4194304",
                     "NewPhysicalLinkStatus": "Up", "NewWANAccessType": "Cable"}
    assert ls.parse_soap(fx("upnp_bytes_received.xml"), "NewTotalBytesReceived") == {"NewTotalBytesReceived": "4242847112"}


def test_counter_delta_wraps_at_32_bits():
    assert ls.counter_delta(100, 300) == 200
    assert ls.counter_delta(4_294_967_000, 200) == 496
    assert ls.counter_delta(1000, 10) is None  # reset (router restarted)


def test_igd_default_rate_is_not_capacity_but_traffic_is_counted():
    g = ls.Igd(ip="192.168.0.1", control="http://x")
    props = {"NewLayer1DownstreamMaxBitRate": "8388608", "NewLayer1UpstreamMaxBitRate": "4194304",
             "NewPhysicalLinkStatus": "Up"}
    first = g.interpret(props, "1000", "500", now=100.0)
    assert "negotiated" not in first and "traffic" not in first
    assert first["notes"][0]["reason"] == "upnp_rate_unreliable"
    second = g.interpret(props, str(1000 + 30 * 125_000), str(500 + 30 * 12_500), now=130.0)
    assert second["traffic"]["rx_mbit"] == 1.0 and second["traffic"]["tx_mbit"] == 0.1


def test_igd_real_rate_until_traffic_disproves_it():
    g = ls.Igd(ip="192.168.0.1", control="http://x")
    props = {"NewLayer1DownstreamMaxBitRate": "100000000", "NewLayer1UpstreamMaxBitRate": "20000000"}
    res = g.interpret(props, "0", "0", now=0.0)
    assert res["negotiated"]["mbit"] == 100.0 and res["negotiated"]["source"] == "upnp_wan"
    assert res["negotiated"]["params"]["up_mbit"] == 20.0
    # 400 Mbit/s went through a "100 Mbit" line: the rate is not real
    res = g.interpret(props, str(10 * 50_000_000), "0", now=10.0)
    assert "negotiated" not in res and g.unreliable


def test_find_igd_uses_description(monkeypatch):
    xml = fx("igd_rootdesc_archer_ax10.xml")

    def handler(req):
        return httpx.Response(200, text=xml)

    def search(routers):
        return [("192.168.0.1", {"location": "http://192.168.0.1:1900/pvhcq/rootDesc.xml",
                                 "st": ls.IGD_TYPES[0]})]

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            return await ls.find_igd(c, ["192.168.0.1"], search=search)

    igd, reason = asyncio.run(go())
    assert igd.control.endswith("/pvhcq/ctl/CmnIfCfg") and reason == ""

    async def none():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            return await ls.find_igd(c, [], search=lambda r: [])

    assert asyncio.run(none()) == (None, "upnp_not_found")


def test_igd_read_over_soap():
    bodies = {"GetCommonLinkProperties": fx("upnp_link_properties_archer_ax10.xml"),
              "GetTotalBytesReceived": fx("upnp_bytes_received.xml"),
              "GetTotalBytesSent": "<NewTotalBytesSent>1793154439</NewTotalBytesSent>"}
    seen = []

    def handler(req):
        action = req.headers["SOAPAction"].strip('"').split("#")[1]
        seen.append((req.method, action))
        return httpx.Response(200, text=bodies[action])

    async def go():
        g = ls.Igd(ip="192.168.0.1", control="http://192.168.0.1:1900/ctl")
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            return await g.read(c, now=1.0), g

    res, g = asyncio.run(go())
    assert g.last == (1.0, 4242847112, 1793154439)
    assert [a for _, a in seen] == list(bodies) and all(m == "POST" for m, _ in seen)
    assert res["notes"][0]["reason"] == "upnp_rate_unreliable"


def test_router_node():
    cfg = parse_config({"version": 2, "sites": [{"id": "s", "name": "S"}], "nodes": [
        {"id": "net", "type": "internet", "name": "Net", "site": "s"},
        {"id": "r", "type": "router", "name": "R", "parent": "net", "address": "192.168.0.1"},
        {"id": "r2", "type": "router", "name": "R2", "parent": "r", "address": "10.0.0.1"},
    ]})
    assert ls.router_node(cfg, "10.0.0.1") == "r2"
    assert ls.router_node(cfg, "1.2.3.4") == "r"


# ---------------------------------------------------------------- ping-slope estimate
def synthetic(mbit: float, base: float = 0.5, jitter=(0.3, 0.0, 0.8, 0.1, 0.4)):
    """min RTT grows by 2 × 8 / bandwidth per payload byte; some samples queue."""
    per_byte_ms = 2 * 8 / (mbit * 1e6) * 1000
    return {s: [base + s * per_byte_ms + j for j in jitter] for s in ls.PING_SIZES}


def test_estimate_recovers_bandwidth():
    assert ls.estimate_bandwidth(synthetic(50))["mbit"] == pytest.approx(50, rel=0.01)
    assert ls.estimate_bandwidth(synthetic(300))["mbit"] == pytest.approx(300, rel=0.01)


def test_estimate_limits():
    # gigabit LAN: under 30 µs across all sizes → can't tell
    assert ls.estimate_bandwidth(synthetic(1000))["reason"] == "estimate_too_fast"
    assert ls.estimate_bandwidth({16: [1.0], 512: []})["reason"] == "estimate_no_reply"
    noisy = {16: [3.0], 256: [1.0], 512: [4.0], 768: [0.9], 1024: [3.9], 1280: [1.1], 1472: [3.2]}
    assert ls.estimate_bandwidth(noisy)["reason"] in ("estimate_noisy", "estimate_too_fast")
    flat = {s: [1.0] for s in ls.PING_SIZES}
    assert ls.estimate_bandwidth(flat)["reason"] == "estimate_too_fast"


def test_ping_samples_builds_commands():
    calls = []

    async def run(cmd, timeout):
        calls.append(cmd)
        return fx("ping_darwin_1400.txt")

    out = asyncio.run(ls.ping_samples("192.168.0.1", run, platform="darwin", sizes=(16, 1400), count=3))
    assert out == {16: [3.444, 26.531, 4.285], 1400: [3.444, 26.531, 4.285]}
    assert calls[1][-3:] == ["-s", "1400", "192.168.0.1"] and "-c" in calls[0]


def test_estimate_targets_only_icmp_ping_nodes(tmp_path):
    cfg = parse_config({"version": 2, "sites": [{"id": "s", "name": "S"}], "nodes": [
        {"id": "net", "type": "internet", "name": "Net", "site": "s"},
        {"id": "r", "type": "router", "name": "R", "parent": "net", "address": "192.168.0.1",
         "monitor": {"type": "ping"}},
        {"id": "tcp", "name": "T", "parent": "r", "address": "192.168.0.2", "monitor": {"type": "ping", "port": 22}},
        {"id": "web", "name": "W", "parent": "r", "monitor": {"type": "http", "url": "http://x"}},
        {"id": "me", "name": "Me", "parent": "r", "address": "192.168.0.165", "monitor": {"type": "ping"}},
    ]})
    m = ls.LinkSpeed(tmp_path, enabled=False)
    m.own = {"192.168.0.165"}
    assert m.estimate_targets(cfg) == [("r", "192.168.0.1")]


# ---------------------------------------------------------------- storage
def test_store_roundtrip_and_prune(tmp_path):
    m = ls.LinkSpeed(tmp_path, enabled=False)
    m.set_measured("pc", 410.5, 380.0)
    m.store.put("tv", "estimate", {"mbit": 90, "source": "ping_slope", "at": 1})
    m.store.save()
    m2 = ls.LinkSpeed(tmp_path, enabled=False)
    assert m2.view("pc")["measured"]["down_mbit"] == 410.5
    assert m2.store.prune({"pc"}) and m2.view("tv") is None
    m2.traffic["pc"] = {"upnp": {"rx_mbit": 1, "source": "upnp"}}
    status = {"pc": {"state": "online"}, "x": {"state": "online", "link": {}}}
    m2.attach(status)
    assert status["pc"]["link"]["traffic"]["rx_mbit"] == 1 and "link" not in status["x"]
    assert json.loads((tmp_path / "links.json").read_text())["version"] == 2


def test_node_for_ip(tmp_path):
    cfg = parse_config({"version": 2, "sites": [{"id": "s", "name": "S"}], "nodes": [
        {"id": "net", "type": "internet", "name": "Net", "site": "s"},
        {"id": "ts", "type": "tailscale", "name": "TS", "site": "s"},
        {"id": "r", "type": "router", "name": "R", "parent": "net", "address": "192.168.0.1"},
        {"id": "pc", "name": "PC", "parent": "r", "address": "pc.lan", "tailscale": "100.64.0.9"},
        {"id": "pc-vpn", "name": "PC VPN", "parent": "ts", "address": "100.64.0.9", "link": {"kind": "tailscale"}},
    ]})

    async def resolve(name):
        return {"192.168.0.50"} if name == "pc.lan" else set()

    assert asyncio.run(ls.node_for_ip(cfg, {}, "192.168.0.1")) == "r"
    assert asyncio.run(ls.node_for_ip(cfg, {}, "100.64.0.9")) == "pc"  # physical uplink wins
    assert asyncio.run(ls.node_for_ip(cfg, {}, "192.168.0.50", resolve)) == "pc"
    assert asyncio.run(ls.node_for_ip(cfg, {}, "192.168.0.99", resolve)) is None
    assert ls.normalize_ip("::ffff:192.168.0.5") == "192.168.0.5"
    assert ls.is_local_client("127.0.0.1", set()) and ls.is_local_client("192.168.0.165", {"192.168.0.165"})


# ---------------------------------------------------------------- speed test caps
def test_speedtest_concurrency_and_cooldown():
    s = st.SpeedTests(max_active=2, cooldown=10, ttl=60)
    a = s.start("10.0.0.1", now=0)
    s.start("10.0.0.2", now=1)
    with pytest.raises(st.SpeedTestError) as e:
        s.start("10.0.0.3", now=2)
    assert e.value.code == "speedtest_busy"
    with pytest.raises(st.SpeedTestError) as e:
        s.start("10.0.0.1", now=3)  # (also busy, but the same address is told to wait)
    assert e.value.code == "speedtest_cooldown" and e.value.retry_after == 8
    with pytest.raises(st.SpeedTestError):
        s.get(a.token, "10.0.0.9", now=3)  # someone else's token
    s.finish(a.token, "10.0.0.1", now=3)
    assert s.start("10.0.0.3", now=4)
    # tokens expire
    assert s.start("10.0.0.4", now=100)


def test_speedtest_download_is_capped():
    s = st.SpeedTests(down_max=1_500_000, stream_seconds=5)
    t = s.start("10.0.0.1", now=0)

    async def drain(want):
        n = 0
        async for chunk in s.download(t, want):
            n += len(chunk)
        return n

    assert asyncio.run(drain(1_000_000)) == 1_000_000
    assert asyncio.run(drain(10_000_000)) == 500_000  # rest of the budget
    assert asyncio.run(drain(10_000_000)) == 0
    assert t.sent == 1_500_000
    assert st.download_mbit(t, 99_000_000, 1.0) == 12.0  # no more than was sent
    assert st.download_mbit(t, 1000, 0.01) is None


def test_speedtest_download_stops_after_time():
    s = st.SpeedTests(stream_seconds=0.0)
    t = s.start("10.0.0.1", now=0)

    async def drain():
        return [c async for c in s.download(t, 10_000_000)]

    assert asyncio.run(drain()) == []


def test_speedtest_upload_cap():
    s = st.SpeedTests(up_max=1000)
    t = s.start("10.0.0.1", now=0)

    async def chunks(n, size):
        for _ in range(n):
            yield b"x" * size

    with pytest.raises(st.SpeedTestError) as e:
        asyncio.run(s.upload(t, chunks(1, 10), length=5000))
    assert e.value.code == "speedtest_too_large"
    with pytest.raises(st.SpeedTestError):
        asyncio.run(s.upload(t, chunks(5, 300), length=None))  # no Content-Length: counted
    res = asyncio.run(s.upload(t, chunks(2, 100), length=200))
    assert res["bytes"] == 200


# ---------------------------------------------------------------- API
def config():
    return {"version": 2, "sites": [{"id": "s", "name": "S"}], "nodes": [
        {"id": "net", "type": "internet", "name": "Net", "site": "s"},
        {"id": "r", "type": "router", "name": "R", "parent": "net", "address": "192.168.0.1"},
        {"id": "pc", "name": "PC", "parent": "r", "address": "testclient"},
    ]}


def app_client(tmp_path):
    (tmp_path / "config.yaml").write_text(yaml.safe_dump(config()))
    return TestClient(create_app(Store(tmp_path), start_polling=False))


def test_speedtest_api_end_to_end(tmp_path, monkeypatch):
    # TestClient's client address is "testclient"; let that be the PC's address
    monkeypatch.setattr(ls, "normalize_ip", lambda ip: "testclient")
    H = {"X-LuNetka": "1"}
    with app_client(tmp_path) as c:
        assert c.get("/api/speedtest/whoami").json() == {"ip": "testclient", "node": "pc", "local": False}
        assert c.post("/api/speedtest").status_code == 403  # CSRF header required
        start = c.post("/api/speedtest", headers=H).json()
        assert start["node"] == "pc"
        tok = start["token"]
        body = c.get(f"/api/speedtest/{tok}/down?bytes=3000000").content
        assert len(body) == 3_000_000
        up = c.post(f"/api/speedtest/{tok}/up", headers=H, content=b"x" * 2_000_000).json()
        assert up["bytes"] == 2_000_000
        done = c.post(f"/api/speedtest/{tok}/done", headers=H,
                      json={"down_bytes": 3_000_000, "down_seconds": 0.5}).json()
        assert done["node"] == "pc" and done["stored"] and done["down_mbit"] == 48.0
        assert c.post(f"/api/speedtest/{tok}/done", headers=H, json={}).status_code == 404  # used up
        # stored for the node, visible to the map
        app = c.app
        assert app.state.runtime.linkspeed.view("pc")["measured"]["down_mbit"] == 48.0
        # the same address has to wait before the next test
        r = c.post("/api/speedtest", headers=H)
        assert r.status_code == 429 and r.json()["error"] == "speedtest_cooldown"


def test_speedtest_busy_and_unknown_token(tmp_path, monkeypatch):
    ips = iter(f"10.0.0.{i}" for i in range(1, 100))
    monkeypatch.setattr(ls, "normalize_ip", lambda ip: next(ips))
    H = {"X-LuNetka": "1"}
    with app_client(tmp_path) as c:
        assert c.post("/api/speedtest", headers=H).status_code == 200
        assert c.post("/api/speedtest", headers=H).status_code == 200
        r = c.post("/api/speedtest", headers=H)
        assert r.status_code == 429 and r.json()["error"] == "speedtest_busy"
        assert c.get("/api/speedtest/nope/down").status_code == 404


def test_local_speedtest_is_not_stored(tmp_path, monkeypatch):
    monkeypatch.setattr(ls, "normalize_ip", lambda ip: "127.0.0.1")
    H = {"X-LuNetka": "1"}
    with app_client(tmp_path) as c:
        tok = c.post("/api/speedtest", headers=H).json()["token"]
        c.get(f"/api/speedtest/{tok}/down?bytes=1000000")
        done = c.post(f"/api/speedtest/{tok}/done", headers=H,
                      json={"down_bytes": 1_000_000, "down_seconds": 0.5}).json()
        assert done["local"] and not done["stored"] and done["down_mbit"] == 16.0


def test_status_carries_link_values(tmp_path, monkeypatch):
    from backend import pollers

    async def fake_poll(node, ctx):
        return pollers.result("online", "reachable", 1.0)

    monkeypatch.setattr(pollers, "poll_node", fake_poll)
    with app_client(tmp_path) as c:
        rt = c.app.state.runtime
        rt.linkspeed.set_measured("pc", 900.0, 850.0)

        async def go():
            async with httpx.AsyncClient() as client:
                await rt.poll_once(pollers.PollContext(client=client, insecure_client=client))

        asyncio.run(go())
        body = c.get("/api/status").json()
        assert body["pc"]["link"]["measured"]["up_mbit"] == 850.0
        assert "link" not in body["r"]
        assert "linkspeed" in c.get("/api/healthz").json()


def test_speedtest_from_the_host_node_is_local(tmp_path, monkeypatch):
    # LuNetka's own machine reached over another of its addresses (e.g. Tailscale)
    monkeypatch.setattr(ls, "normalize_ip", lambda ip: "testclient")
    monkeypatch.setattr(ls, "host_addresses", lambda: {"testclient-not", "pc-own"})
    monkeypatch.setattr(ls, "find_host_node", lambda cfg, status, own: "pc")
    with app_client(tmp_path) as c:
        assert c.get("/api/speedtest/whoami").json() == {"ip": "testclient", "node": "pc", "local": True}
