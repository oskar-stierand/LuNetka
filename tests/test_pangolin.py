"""Pangolin: reading its API, matching what it publishes to devices, and what visitors may see."""
import asyncio
import json
import time

import httpx
import pytest

from backend import main, pangolin, pollers
from backend.main import Runtime
from backend.pangolin import PangolinCache, Settings, api_base, overlay, public_status
from backend.schema import parse_config
from backend.store import Secrets, Store

from .test_admin_api import H, make, setup_admin

URL, KEY = "https://pangolin.example.com", "id.secret-key"
S = Settings(URL, "home-org", KEY)


def site(nice, online=True, kind="newt", name=None):
    return {"siteId": 1, "niceId": nice, "name": name or nice, "type": kind, "online": online}


def resource(name, *targets, **kw):
    return {"name": name, "fullDomain": f"{name}.example.com", "ssl": True, "enabled": True,
            "targets": [{"ip": ip, "port": 80, "enabled": True, "healthStatus": "healthy", "siteNiceId": s}
                        for ip, s in targets], **kw}


SITES = [site("unraid", name="Unraid"), site("cabin", online=False)]
RESOURCES = [resource("photos", ("192.168.1.10", "unraid")), resource("films", ("jellyfin", "unraid")),
             resource("camera", ("192.168.1.99", "unraid"))]


class Api:
    """A Pangolin server. `old`: limit / offset instead of page / pageSize."""

    def __init__(self, sites=SITES, resources=RESOURCES, old=False, reply=None):
        self.lists, self.old, self.reply, self.asked = {"sites": sites, "resources": resources}, old, reply, []

    def __call__(self, request):
        self.asked.append(request)
        if self.reply:
            return self.reply(request)
        if request.headers.get("authorization") != f"Bearer {KEY}":
            return httpx.Response(401, json={"data": None, "message": "Unauthorized"})
        q, name = request.url.params, request.url.path.rsplit("/", 1)[-1]
        rows = self.lists[name]
        if self.old:
            limit, offset = int(q.get("limit", 1000)), int(q.get("offset", 0))
            page = {"total": len(rows), "limit": limit, "offset": offset}
        else:
            limit = int(q["pageSize"])
            offset = (int(q["page"]) - 1) * limit
            page = {"total": len(rows), "pageSize": limit, "page": int(q["page"])}
        return httpx.Response(200, json={"data": {name: rows[offset:offset + limit], "pagination": page}})

    def client(self, **kw):
        return httpx.AsyncClient(transport=httpx.MockTransport(self), **kw)


def read(api, s=S):
    cache = PangolinCache()

    async def go():
        async with api.client() as client:
            await cache.refresh(s, client)
    asyncio.run(go())
    return cache


def config(**changes):
    nodes = [
        {"id": "net", "type": "internet", "name": "Internet", "site": "home"},
        {"id": "nas", "type": "nas", "name": "NAS", "parent": "net", "address": "192.168.1.10"},
        {"id": "box", "type": "server", "name": "Unraid", "parent": "net", "address": "192.168.1.20", "pangolin": "unraid"},
        {"id": "far", "type": "pi", "name": "Cabin", "parent": "net", "pangolin": "cabin"},
        {"id": "pg", "type": "pangolin", "name": "Pangolin", "site": "home", "monitor": {"type": "pangolin"}},
    ]
    for n in nodes:
        n.update(changes.get(n["id"], {}))
    return parse_config({"version": 2, "sites": [{"id": "home", "name": "Home"}], "nodes": nodes})


# ------------------------------------------------------------------ reading the API
@pytest.mark.parametrize("typed,base", [
    ("https://p.example.com", "https://p.example.com/api/v1/integration"),
    ("p.example.com/", "https://p.example.com/api/v1/integration"),
    ("https://p.example.com/home-org/settings/sites?page=1", "https://p.example.com/api/v1/integration"),
    ("http://192.168.1.5:3000/auth/login", "http://192.168.1.5:3000/api/v1/integration"),
    ("https://p.example.com/api/v1/integration/", "https://p.example.com/api/v1/integration"),
    ("https://api.example.com/v1", "https://api.example.com/v1")])
def test_api_address(typed, base):
    assert api_base(typed) == base


def test_reads_both_lists():
    api = Api()
    c = read(api)
    assert c.error is None and [s["id"] for s in c.sites] == ["unraid", "cabin"] and len(c.resources) == 3
    assert api.asked[0].url.path == "/api/v1/integration/org/home-org/sites"
    st = c.server()
    assert (st["state"], st["reason"], st["params"]) == ("online", "pangolin_up", {"online": 1, "total": 2})


@pytest.mark.parametrize("old", [False, True])
def test_every_page_is_read(old):
    many = [resource(f"r{i}", ("10.0.0.1", "unraid")) for i in range(250)]
    c = read(Api(resources=many, old=old))
    assert [r["name"] for r in c.resources] == [f"r{i}" for i in range(250)]


def test_a_version_that_refuses_the_page_parameters():
    api = Api(old=True)
    plain = Api(old=True)
    api.reply = lambda r: httpx.Response(400, json={}) if "page" in r.url.params else plain(r)
    assert len(read(api).resources) == 3


@pytest.mark.parametrize("reply,state,reason", [
    (lambda r: httpx.Response(401, json={}), "unknown", "integration_unauthorized"),
    (lambda r: httpx.Response(403, json={}), "unknown", "pangolin_forbidden"),   # another organization's key
    (lambda r: httpx.Response(502, text="bad gateway"), "down", "integration_unreachable"),
    (lambda r: httpx.Response(200, text="<!doctype html>"), "unknown", "pangolin_no_api"),   # the dashboard's page
    (lambda r: httpx.Response(404, json={"data": None}), "unknown", "pangolin_no_api"),
    (lambda r: httpx.Response(200, json=["odd"]), "unknown", "pangolin_no_api")])
def test_failures(reply, state, reason):
    c = read(Api(reply=reply))
    assert (c.server()["state"], c.server()["reason"]) == (state, reason)
    # nothing is known of the tunnels then: they are not reported as down
    assert c.site("unraid")["state"] == "unknown" and c.resources == []


def test_the_key_does_not_follow_a_redirect():
    api = Api(reply=lambda r: httpx.Response(302, headers={"location": "https://elsewhere.example.org/"}))
    assert read(api).server()["reason"] == "pangolin_redirect"
    assert {r.url.host for r in api.asked} == {"pangolin.example.com"}


def test_a_silent_server_does_not_hold_the_poll_cycle(monkeypatch):
    monkeypatch.setattr(pangolin, "READ_TIMEOUT", 0.05)

    async def hang(request):
        await asyncio.sleep(30)
    cache = PangolinCache()

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(hang)) as client:
            await cache.refresh(S, client)
    start = time.monotonic()
    asyncio.run(go())
    assert time.monotonic() - start < 5 and cache.server()["reason"] == "integration_unreachable"


def test_asked_at_most_once_a_minute_and_again_for_new_settings():
    api, cache = Api(), PangolinCache()

    async def go():
        async with api.client() as client:
            await asyncio.gather(*(cache.refresh(S, client) for _ in range(3)))
            first = len(api.asked)
            await cache.refresh(Settings(URL, "other", KEY), client)
            return first, len(api.asked)
    assert asyncio.run(go()) == (2, 4)


def test_not_configured_asks_nobody():
    api = Api()
    assert read(api, Settings(URL, None, KEY)).server()["reason"] == "integration_not_configured" and api.asked == []


# ------------------------------------------------------------------ matching
def layer(resources=RESOURCES, cfg=None, sites=SITES):
    return overlay(cfg or config(), read(Api(sites=sites, resources=resources)))


def names(entry):
    return [r["name"] for r in entry.get("resources", [])]


def test_who_a_resource_belongs_to():
    out = layer()
    assert names(out["nas"]) == ["photos"]      # its address
    assert names(out["box"]) == ["films"]       # a container next to the connector
    assert names(out["pg"]) == ["camera"]       # no device has that address: not guessed
    assert (out["box"]["state"], out["box"]["reason"], out["box"]["via"], out["box"]["site"]) == \
        ("online", "pangolin_site_online", "pg", "Unraid")
    assert (out["far"]["state"], out["far"]["reason"]) == ("down", "pangolin_site_offline")
    assert "state" not in out["nas"]            # runs no connector


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1", "::1", "host.docker.internal", "my_app"])
def test_targets_on_the_connectors_machine(host):
    assert names(layer([resource("x", (host, "unraid"))])["box"]) == ["x"]


def test_a_container_of_an_unknown_site_is_not_matched():
    assert names(layer([resource("x", ("app", "elsewhere"))])["pg"]) == ["x"]


def test_a_local_site_is_the_pangolin_server_itself():
    sites = [*SITES, site("vps", kind="local", online=None)]
    out = layer([resource("login", ("auth", "vps")), resource("lost", ("192.168.1.99", "vps"))], sites=sites)
    assert {r["name"]: r.get("here", False) for r in out["pg"]["resources"]} == {"login": True, "lost": False}
    assert "resources" not in out["box"]


def test_targets_on_two_devices_and_the_worst_health():
    r = resource("x", ("192.168.1.10", "unraid"), ("app", "unraid"), ("192.168.1.10", "unraid"))
    r["targets"][2]["healthStatus"] = "unhealthy"
    out = layer([r])
    assert out["nas"]["resources"][0]["health"] == "unhealthy" and out["box"]["resources"][0]["health"] == "healthy"


def test_disabled_resources_and_targets_are_left_out():
    off = resource("off", ("192.168.1.10", "unraid"), enabled=False)
    half = resource("half", ("192.168.1.10", "unraid"), ("app", "unraid"))
    half["targets"][1]["enabled"] = False
    out = layer([off, half])
    assert names(out["nas"]) == ["half"] and "resources" not in out["box"]


def test_an_older_server_names_no_site():
    r = resource("x", ("app", None))
    assert names(layer([r])["pg"]) == ["x"]                               # two sites: unclear which
    assert names(layer([r], sites=SITES[:1])["box"]) == ["x"]             # one site: no doubt


def test_the_same_network_in_two_locations():
    cfg = parse_config({"version": 2, "sites": [{"id": "a", "name": "A"}, {"id": "b", "name": "B"}], "nodes": [
        {"id": "a1", "name": "A1", "site": "a", "address": "192.168.1.10"},
        {"id": "b1", "name": "B1", "site": "b", "address": "192.168.1.10"},
        {"id": "bx", "name": "BX", "site": "b", "pangolin": "unraid"}]})
    out = layer([resource("x", ("192.168.1.10", "unraid"))], cfg)
    assert names(out["b1"]) == ["x"] and "a1" not in out


def test_local_and_unknown_sites():
    out = layer(sites=[site("unraid", kind="local", online=None)])
    assert out["box"]["reason"] == "pangolin_site_local" and out["far"]["reason"] == "pangolin_site_unknown"


# ------------------------------------------------------------------ the app around it
@pytest.fixture
def server(monkeypatch):
    """Every client the app makes talks to this fake Pangolin."""
    api, real = Api(), httpx.AsyncClient
    monkeypatch.setattr(main.httpx, "AsyncClient",
                        lambda *a, **kw: real(transport=httpx.MockTransport(api)))
    return api


def test_poll_and_what_visitors_see(tmp_path, server):
    with make(tmp_path, config().model_dump(mode="json", exclude_none=True)) as c:
        setup_admin(c)
        c.put("/api/admin/secrets", headers=H, json={"pangolin": {"url": URL, "org": "home-org", "api_key": KEY}})
        ctx = pollers.PollContext(client=server.client(), insecure_client=server.client(), secrets=Secrets())
        asyncio.run(c.app.state.runtime.poll_once(ctx))
        mine = c.get("/api/status").json()
        assert "photos.example.com" in json.dumps(mine)
        c.cookies.clear()
        text = c.get("/api/status").text + c.get("/api/config").text
        for secret in ("photos", "films", "camera", "192.168.1.99", "jellyfin", '"unraid"', "resources", KEY):
            assert secret not in text, secret
        assert '"pangolin_site_online"' in text and '"pangolin_up"' in text


def test_public_status_keeps_the_rest():
    st = {"a": {"state": "online", "pangolin": {"resources": [1]}}, "b": {"state": "down"}}
    assert public_status(st) == {"a": {"state": "online"}, "b": {"state": "down"}}
    assert "pangolin" in st["a"]  # the original is not changed


def test_a_broken_layer_does_not_break_the_cycle(tmp_path, monkeypatch, server):
    rt = Runtime(Store(tmp_path), linkspeed_enabled=False)
    monkeypatch.setattr(pangolin, "overlay", lambda *a: 1 / 0)
    ctx = pollers.PollContext(client=server.client(), insecure_client=None, secrets=Secrets())
    assert asyncio.run(rt.pangolin_layer(config(), ctx)) == {}


def test_nobody_is_asked_without_pangolin_on_the_map():
    cfg = parse_config({"version": 2, "sites": [{"id": "s", "name": "S"}], "nodes": [{"id": "a", "name": "A", "site": "s"}]})
    assert not pangolin.needed(cfg) and pangolin.needed(config())


def test_the_key_is_kept_and_never_returned(tmp_path, server):
    with make(tmp_path) as c:
        setup_admin(c)
        put = lambda **kw: c.put("/api/admin/secrets", headers=H, json={"pangolin": kw})  # noqa: E731
        assert KEY not in put(url=URL, org="home-org", api_key=KEY, verify_tls=False).text
        assert c.get("/api/admin/secrets").json()["pangolin"] == {
            "url": URL, "org": "home-org", "verify_tls": False, "api_key_set": True}
        put(url=URL + "/", org="home-org", api_key=None)
        assert c.get("/api/admin/secrets").json()["pangolin"]["api_key_set"] is True
        # another server: the key is forgotten, not sent there
        put(url="https://elsewhere.example.org", api_key=None)
        assert c.get("/api/admin/secrets").json()["pangolin"]["api_key_set"] is False


def test_test_button_and_site_picker(tmp_path, server):
    with make(tmp_path) as c:
        assert c.get("/api/admin/pangolin/sites").status_code == 401
        setup_admin(c)
        test = lambda **kw: c.post("/api/admin/integrations/test", headers=H,  # noqa: E731
                                   json={"integration": "pangolin", **kw}).json()
        assert test(url=URL, org="home-org", token=KEY)["reason"] == "pangolin_up"
        assert test(url=URL, org="home-org", token="wrong")["reason"] == "integration_unauthorized"
        c.put("/api/admin/secrets", headers=H, json={"pangolin": {"url": URL, "org": "home-org", "api_key": KEY}})
        assert test(url=URL, org="home-org")["reason"] == "pangolin_up"  # the saved key
        server.asked.clear()
        assert test(url="https://elsewhere.example.org", org="home-org")["reason"] == "integration_credential_needed"
        assert server.asked == []
        got = c.get("/api/admin/pangolin/sites").json()
        assert got["available"] and [s["id"] for s in got["sites"]] == ["unraid", "cabin"]


def test_configs_without_pangolin_are_written_as_before():
    from backend.store import dump_config
    cfg = parse_config({"version": 2, "sites": [{"id": "s", "name": "S"}], "nodes": [{"id": "a", "name": "A", "site": "s"}]})
    assert "pangolin" not in dump_config(cfg)
    assert "pangolin: unraid" in dump_config(config())
