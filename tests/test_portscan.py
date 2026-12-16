"""Open-port scan: target rules, probes against local test servers, diff, storage, API."""
import asyncio
import time

import httpx
import pytest

from backend import portscan
from backend.portscan import PortScanJob, PortStore

from .test_admin_api import PW, H, make, setup_admin
from .test_config import minimal


# ------------------------------------------------------------------ helpers
async def serve(handler):
    server = await asyncio.start_server(handler, "127.0.0.1", 0)
    return server, server.sockets[0].getsockname()[1]


async def ssh_like(reader, writer):
    writer.write(b"SSH-2.0-OpenSSH_9.6p1 Ubuntu-3ubuntu13\r\n")
    await writer.drain()
    writer.close()


async def web(reader, writer):
    await reader.readuntil(b"\r\n\r\n")
    body = b"<html><head><title>Home Assistant</title></head><body>hi</body></html>"
    writer.write(b"HTTP/1.1 200 OK\r\nServer: Python/3.12 aiohttp/3.9\r\nContent-Type: text/html\r\n"
                 b"Content-Length: %d\r\nConnection: close\r\n\r\n%s" % (len(body), body))
    await writer.drain()
    writer.close()


async def router_login(reader, writer):
    await reader.readuntil(b"\r\n\r\n")
    writer.write(b'HTTP/1.1 401 Unauthorized\r\nWWW-Authenticate: Basic realm="TP-Link Archer C6"\r\n'
                 b"Content-Length: 0\r\nConnection: close\r\n\r\n")
    await writer.drain()
    writer.close()


def free_port():
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


# ------------------------------------------------------------------ targets
@pytest.mark.parametrize("ip,ok", [
    ("192.168.1.10", True), ("10.0.0.1", True), ("172.20.1.1", True), ("100.101.102.103", True),
    ("127.0.0.1", True), ("169.254.1.1", True), ("fd7a:115c:a1e0::1", True),
    ("8.8.8.8", False), ("1.1.1.1", False), ("224.0.0.1", False), ("0.0.0.0", False),
    ("255.255.255.255", False), ("2001:4860:4860::8888", False), ("nonsense", False),
])
def test_allowed_ip(ip, ok):
    assert portscan.allowed_ip(ip) is ok


def test_resolve_target():
    run = asyncio.run
    assert run(portscan.resolve_target(" 192.168.0.5 ")) == "192.168.0.5"
    assert run(portscan.resolve_target("localhost")) in ("127.0.0.1", "::1")
    for host, code in [(None, "port_scan_no_address"), ("", "port_scan_no_address"),
                       ("8.8.8.8", "port_scan_not_private"), ("no-such-host.invalid", "port_scan_unresolved")]:
        with pytest.raises(portscan.TargetError) as e:
            run(portscan.resolve_target(host))
        assert str(e.value) == code


def test_port_lists():
    common = portscan.port_list("common")
    full = portscan.port_list("full")
    assert 22 in common and 8123 in common and 32400 in common
    assert len(full) == 65535 and len(set(full)) == 65535 and full[: len(common)] == common
    assert 16 <= portscan.concurrency() <= portscan.MAX_CONCURRENCY


# ------------------------------------------------------------------ parsing
def test_clean_banner_and_recognise():
    assert portscan.clean_banner(b"220 (vsFTPd 3.0.5)\r\n") == "220 (vsFTPd 3.0.5)"
    assert portscan.clean_banner(b"\x00\x01\x02\xff\xfe\x10") is None
    assert portscan.recognise(443, "TrueNAS - 192.168.1.5") == "truenas"
    assert portscan.recognise(8006, "pve - Proxmox Virtual Environment") == "proxmox"
    assert portscan.recognise(8007, "Proxmox Backup Server") == "proxmox_backup"
    # the title wins over what the body mentions
    assert portscan.recognise(6052, "ESPHome Dashboard", "works with home assistant") == "esphome"
    assert portscan.recognise(80, "", "a complex page") is None
    assert portscan.recognise(8123, "", "") == "home_assistant"  # the port alone


def test_tailscale_whois_page_is_not_the_scanner():
    """Tailscale's whois page echoes the asking device: LuNetka on a NAS named
    "truenas" must not take that for a TrueNAS UI."""
    body = ("<h1>Hello, Alex (100.70.10.10)</h1>This is my Tailscale device. "
            "Your device is truenas.<p>You are the owner of this node.")
    assert portscan.recognise(36931, "", body) == "tailscale"
    assert portscan.service_name(18555) == "webrtc"
    assert portscan.recognise(18555, "", "") == "go2rtc"
    assert portscan.service_name(5355) == "llmnr"


def test_parse_http():
    h = httpx.Headers({"server": "nginx", "location": "/ui/", "www-authenticate": 'Digest realm="ASUS RT-AX86U"'})
    out = portscan.parse_http(302, h, b"<TITLE>\n  Router &amp; more </TITLE>")
    assert out == {"status": 302, "server": "nginx", "location": "/ui/", "realm": "ASUS RT-AX86U",
                   "title": "Router & more"}


def test_decode_cert_garbage():
    assert portscan.decode_cert(b"not a certificate") is None


# ------------------------------------------------------------------ probes on real sockets
def test_identify_banner_http_and_realm():
    async def go():
        s1, p_ssh = await serve(ssh_like)
        s2, p_web = await serve(web)
        s3, p_auth = await serve(router_login)
        async with httpx.AsyncClient(verify=False) as client:
            ssh = await portscan.identify("127.0.0.1", p_ssh, client)
            www = await portscan.identify("127.0.0.1", p_web, client)
            auth = await portscan.identify("127.0.0.1", p_auth, client)
        for s in (s1, s2, s3):
            s.close()
        return ssh, www, auth

    ssh, www, auth = asyncio.run(go())
    assert ssh["service"] == "ssh" and ssh["banner"].startswith("SSH-2.0-OpenSSH_9.6p1")
    assert "tls" not in www and www["http"]["scheme"] == "http" and www["http"]["title"] == "Home Assistant"
    assert www["app"] == "home_assistant" and www["http"]["server"].startswith("Python")
    assert auth["http"]["status"] == 401 and auth["http"]["realm"] == "TP-Link Archer C6"


def test_run_scan_finds_open_ports_and_diffs():
    async def go():
        s1, p_ssh = await serve(ssh_like)
        s2, p_web = await serve(web)
        closed = free_port()
        job = PortScanJob("nas", "127.0.0.1", "common")
        previous = {"target": "127.0.0.1", "at": 1.0, "ports": [{"port": p_ssh}, {"port": closed}, {"port": 1}]}
        await portscan.run_scan(job, ports=[p_ssh, p_web, closed], previous=previous)
        s1.close(), s2.close()
        return job, p_ssh, p_web, closed

    job, p_ssh, p_web, closed = asyncio.run(go())
    assert job.state == "done" and job.phase == "done"
    assert [p["port"] for p in job.ports] == sorted([p_ssh, p_web])
    assert job.new == [p_web] and job.previous_at == 1.0
    # port 1 was not in this scan's list, so it cannot be called closed
    assert job.closed == ([closed] if closed in portscan.port_list("common") else [])


def test_diff_rules():
    job = PortScanJob("n", "10.0.0.2", "common")
    job.ports = [{"port": 22}, {"port": 80}]
    portscan.diff({"target": "10.0.0.2", "at": 5, "ports": [{"port": 22}, {"port": 443}, {"port": 4242}]}, job)
    assert (job.new, job.closed) == ([80], [443])  # 4242 is not a common port
    job2 = PortScanJob("n", "10.0.0.3", "full")
    job2.ports = [{"port": 22}]
    portscan.diff({"target": "10.0.0.2", "at": 5, "ports": [{"port": 80}]}, job2)  # other address
    assert (job2.new, job2.closed, job2.previous_at) == ([], [], None)


def test_run_scan_error_and_cancel():
    async def boom(*a):
        raise RuntimeError("x")

    job = PortScanJob("n", "10.0.0.2")
    asyncio.run(portscan.run_scan(job, ports=[1], connect=boom))
    assert job.state == "error" and job.error == "port_scan_failed"

    async def slow(*a):
        await asyncio.sleep(10)

    async def go():
        j = PortScanJob("n", "10.0.0.2")
        t = asyncio.create_task(portscan.run_scan(j, ports=[1, 2], connect=slow))
        await asyncio.sleep(0.05)
        t.cancel()
        with pytest.raises(asyncio.CancelledError):
            await t
        return j

    assert asyncio.run(go()).state == "cancelled"


def test_store_roundtrip_and_prune(tmp_path):
    st = PortStore(tmp_path)
    assert st.get("a") is None
    job = PortScanJob("a", "10.0.0.2")
    job.ports, job.state, job.finished = [{"port": 22, "service": "ssh"}], "done", time.time()
    st.save(job)
    st.save(PortScanJob("b", "10.0.0.3"), keep={"b"})
    assert set(st.load()) == {"b"}
    st.save(job)
    assert st.get("a")["ports"] == [{"port": 22, "service": "ssh"}] and "phase" not in st.get("a")
    (tmp_path / "ports.json").write_text("{broken")
    assert st.load() == {}


# ------------------------------------------------------------------ API
def scan_config(address):
    cfg = minimal()
    cfg["nodes"][2]["address"] = address  # "nas"
    return cfg


def wait_done(c, node_id):
    for _ in range(100):
        r = c.get(f"/api/admin/ports/{node_id}").json()
        if r["state"] != "running":
            return r
        time.sleep(0.05)
    raise AssertionError("scan did not finish")


def test_api_scan_flow(tmp_path, monkeypatch):
    calls = []

    async def fake_connect(ip, port, timeout):
        calls.append((ip, port))
        return port in (22, 80)

    async def fake_identify(ip, port, client):
        return {"port": port, "service": portscan.service_name(port)}

    monkeypatch.setattr(portscan, "_connect", fake_connect)
    monkeypatch.setattr(portscan, "identify", fake_identify)
    cfg = scan_config("127.0.0.1")
    node = "nas"
    with make(tmp_path, cfg) as c:
        assert c.post(f"/api/admin/ports/{node}", json={}, headers=H).status_code == 401
        setup_admin(c)
        assert c.get(f"/api/admin/ports/{node}").json() == {"node": node, "state": "none"}
        assert c.post("/api/admin/ports/nope", json={}, headers=H).status_code == 404
        r = c.post(f"/api/admin/ports/{node}", json={"mode": "bogus"}, headers=H)
        assert r.status_code == 422 and r.json()["issues"][0]["code"] == "port_scan_mode"
        r = c.post(f"/api/admin/ports/{node}", json={"mode": "common"}, headers=H)
        assert r.status_code == 200 and r.json()["target"] == "127.0.0.1"
        done = wait_done(c, node)
        assert done["state"] == "done" and [p["port"] for p in done["ports"]] == [22, 80]
        assert {ip for ip, _ in calls} == {"127.0.0.1"}
        assert (tmp_path / "ports.json").exists()
    # after a restart the stored scan is still there
    with make(tmp_path) as c:
        assert c.post("/api/login", json={"password": PW}, headers=H).status_code == 200
        last = c.get(f"/api/admin/ports/{node}").json()
        assert last["state"] == "done" and [p["port"] for p in last["ports"]] == [22, 80]


def test_api_refuses_public_and_missing_address(tmp_path):
    with make(tmp_path, scan_config("8.8.8.8")) as c:
        setup_admin(c)
        r = c.post("/api/admin/ports/nas", json={}, headers=H)
        assert r.status_code == 422 and r.json()["issues"][0]["code"] == "port_scan_not_private"
    (tmp_path / "b").mkdir()
    with make(tmp_path / "b", minimal()) as c:
        setup_admin(c)
        r = c.post("/api/admin/ports/net", json={}, headers=H)  # the internet node has no address
        assert r.json()["issues"][0]["code"] == "port_scan_no_address"


def test_api_one_scan_at_a_time_and_cancel(tmp_path, monkeypatch):
    async def slow(ip, port, timeout):
        await asyncio.sleep(5)
        return False

    monkeypatch.setattr(portscan, "_connect", slow)
    cfg = scan_config("127.0.0.1")
    node = "nas"
    with make(tmp_path, cfg) as c:
        setup_admin(c)
        assert c.post(f"/api/admin/ports/{node}", json={}, headers=H).json()["state"] == "running"
        r = c.post(f"/api/admin/ports/{node}", json={"mode": "full"}, headers=H)
        assert r.status_code == 409 and r.json()["issues"][0]["code"] == "port_scan_running"
        r = c.delete(f"/api/admin/ports/{node}", headers=H)
        assert r.json()["state"] == "cancelled"
        assert not (tmp_path / "ports.json").exists()


def test_decode_cert_real_root_ca():
    import re
    import ssl

    import certifi
    pem = re.search(r"-----BEGIN CERTIFICATE-----.+?-----END CERTIFICATE-----",
                    open(certifi.where()).read(), re.S).group(0)
    out = portscan.decode_cert(ssl.PEM_cert_to_DER_cert(pem), now=0)
    assert out["self_signed"] is True  # a root CA signs itself
    assert out["subject"] and out["issuer"] and re.fullmatch(r"\d{4}-\d\d-\d\d", out["expires"])
    assert out["days_left"] > 0


def test_boilerplate_titles_and_same_origin():
    h = httpx.Headers({})
    assert "title" not in portscan.parse_http(302, h, b"<title>302 Found</title>")
    assert "title" not in portscan.parse_http(501, h, b"<title>Error response</title>")
    assert portscan.parse_http(200, h, b"<title>Error log viewer</title>")["title"] == "Error log viewer"
    assert portscan.same_origin("http://10.0.0.5:80/", "/ui/") == "http://10.0.0.5:80/ui/"
    assert portscan.same_origin("http://10.0.0.5:80/", "http://10.0.0.5:80/ui/") == "http://10.0.0.5:80/ui/"
    assert portscan.same_origin("http://10.0.0.5:80/", "http://10.0.0.5/ui/") == "http://10.0.0.5/ui/"
    assert portscan.same_origin("https://10.0.0.5:443/", "https://10.0.0.5/ui/") == "https://10.0.0.5/ui/"
    assert portscan.same_origin("http://10.0.0.5:80/", "https://10.0.0.5/ui/") is None
    assert portscan.same_origin("http://10.0.0.5:80/", "http://10.0.0.5:x/") is None
    assert portscan.same_origin("http://10.0.0.5:80/", "http://example.com/") is None


def test_identify_follows_same_origin_redirect():
    async def handler(reader, writer):
        head = await reader.readuntil(b"\r\n\r\n")
        if head.startswith(b"GET /ui/"):
            body = b"<title>TrueNAS - Dashboard</title>"
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\nConnection: close\r\n\r\n%s" % (len(body), body))
        else:
            writer.write(b"HTTP/1.1 302 Found\r\nLocation: /ui/\r\nServer: nginx\r\nContent-Length: 22\r\n"
                         b"Connection: close\r\n\r\n<title>302 Found</title>"[:-2])
        await writer.drain()
        writer.close()

    async def go():
        s, port = await serve(handler)
        async with httpx.AsyncClient(verify=False) as client:
            out = await portscan.identify("127.0.0.1", port, client)
        s.close()
        return out

    out = asyncio.run(go())
    assert out["http"]["status"] == 302 and out["http"]["location"] == "/ui/"
    assert out["http"]["title"] == "TrueNAS - Dashboard" and out["app"] == "truenas"


def test_tplink_and_upnp():
    assert portscan.recognise(443, " tplinkwifi.net ") == "tplink"
    assert portscan.recognise(1900, "server: TP-LINK/TP-LINK UPnP/1.1 MiniUPnPd/1.8") == "tplink"


def test_upnp_port_keeps_its_name(monkeypatch):
    async def fake_http(client, ip, port, scheme):
        return {"status": 404, "server": "MiniUPnPd/1.8"}, "server: MiniUPnPd/1.8", ""

    async def no_tls(ip, port):
        return None

    monkeypatch.setattr(portscan, "http_probe", fake_http)
    monkeypatch.setattr(portscan, "tls_probe", no_tls)
    out = asyncio.run(portscan.identify("127.0.0.1", 1900, None))
    assert out["service"] == "upnp" and out["http"]["status"] == 404


def test_share_apps_between_web_pairs():
    ports = [{"port": 80, "http": {"status": 302}}, {"port": 443, "http": {"status": 302}, "app": "truenas"},
             {"port": 445}, {"port": 8080, "http": {"status": 200}, "app": "lunetka"},
             {"port": 8443, "http": {"status": 200}, "app": "unifi"}]
    portscan.share_apps(ports)
    assert ports[0]["app"] == "truenas"
    assert "app" not in ports[2]
    assert (ports[3]["app"], ports[4]["app"]) == ("lunetka", "unifi")  # both known: kept
    only_80 = [{"port": 80}, {"port": 443, "http": {}, "app": "x"}]  # 80 without HTTP: nothing shared
    portscan.share_apps(only_80)
    assert "app" not in only_80[0]
