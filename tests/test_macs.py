"""MAC addresses: the optional `Node.mac` config field and the runtime ARP fallback (backend/macs.py)."""
from __future__ import annotations

import asyncio

import httpx
import pytest

from backend import macs, pollers
from backend.demo import DemoRuntime
from backend.main import create_app
from backend.schema import ConfigError, normalize_mac, parse_config
from backend.store import Store
from fastapi.testclient import TestClient


def cfg(**node):
    return parse_config({"version": 2, "sites": [{"id": "home", "name": "Home"}], "nodes": [
        {"id": "router", "type": "router", "name": "Router", "site": "home", "address": "192.168.1.1", **node},
        {"id": "pc", "type": "desktop", "name": "PC", "parent": "router", "address": "192.168.1.20"},
        {"id": "ts", "type": "tailscale", "name": "Tailscale", "site": "home"},
    ]})


@pytest.mark.parametrize("raw", ["AA:BB:CC:DD:EE:FF", "aa-bb-cc-dd-ee-ff", "aabb.ccdd.eeff", "AABBCCDDEEFF"])
def test_normalize_mac_accepts_common_spellings(raw):
    assert normalize_mac(raw) == "aa:bb:cc:dd:ee:ff"


@pytest.mark.parametrize("raw", ["", "aa:bb:cc", "zz:bb:cc:dd:ee:ff", "aa:bb:cc:dd:ee:ff:00"])
def test_normalize_mac_rejects_the_rest(raw):
    assert normalize_mac(raw) is None


def test_config_mac_is_optional_and_normalized():
    assert cfg().nodes[0].mac is None
    assert cfg(mac="").nodes[0].mac is None
    assert cfg(mac="24-5A-4C-1E-20-01").nodes[0].mac == "24:5a:4c:1e:20:01"


def test_config_rejects_a_bad_mac():
    with pytest.raises(ConfigError) as e:
        cfg(mac="not a mac")
    assert e.value.issues[0]["code"] == "invalid_field"


def test_attach_prefers_the_config_then_the_arp_cache():
    c = cfg(mac="24:5a:4c:1e:20:01")
    cache = macs.MacCache()
    cache.update(c, {"192.168.1.1": "11:22:33:44:55:66", "192.168.1.20": "d8:3a:dd:42:17:20"})
    status = {n.id: {"state": "online"} for n in c.nodes}
    macs.attach(c, status, cache)
    assert status["router"]["mac"] == {"mac": "24:5a:4c:1e:20:01", "vendor": "Ubiquiti", "private": False,
                                       "source": "config"}
    assert status["pc"]["mac"]["source"] == "arp" and status["pc"]["mac"]["vendor"] == "Raspberry Pi Trading"
    assert "mac" not in status["ts"]


def test_arp_sighting_is_kept_but_not_after_the_address_changes():
    c = cfg()
    cache = macs.MacCache()
    cache.update(c, {"192.168.1.20": "0a:11:22:33:44:55"})
    cache.update(c, {})  # away from home: the ARP cache no longer has it
    status = {"pc": {}}
    macs.attach(c, status, cache)
    assert status["pc"]["mac"] == {"mac": "0a:11:22:33:44:55", "vendor": None, "private": True, "source": "arp"}
    c.nodes[1].address = "192.168.1.21"
    status = {"pc": {}}
    macs.attach(c, status, cache)
    assert "mac" not in status["pc"]


def test_poll_cycle_attaches_macs(tmp_path):
    store = Store(tmp_path)
    store.save(cfg())
    with TestClient(create_app(store, start_polling=False)) as c:
        rt = c.app.state.runtime
        for n in rt.loaded.config.nodes:
            n.monitor = None

        async def arp():
            return {"192.168.1.20": "d8:3a:dd:42:17:20"}
        rt.read_arp = arp
        client = httpx.AsyncClient()
        asyncio.run(rt.poll_once(pollers.PollContext(client=client, insecure_client=client)))
        st = c.get("/api/status").json()
        assert st["pc"]["mac"]["mac"] == "d8:3a:dd:42:17:20"
        assert "mac" not in st["router"]


def test_demo_shows_config_macs():
    rt = DemoRuntime(clock=lambda: 1_800_000_000)
    st = rt.status
    assert st["router"]["mac"]["vendor"] == "Ubiquiti"
    assert st["homeassistant"]["mac"]["source"] == "config"
