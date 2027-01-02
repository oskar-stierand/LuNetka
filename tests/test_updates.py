"""The daily check for a newer release (backend/updates.py). No test touches the network."""
import asyncio
import json

from fastapi.testclient import TestClient

from backend import updates
from backend.main import create_app
from backend.store import Store

from .test_admin_api import H, make, setup_admin
from .test_config import minimal


class Net:
    """Stands in for GitHub: url → body (None = 404)."""

    def __init__(self, latest: str | None = "0.9.21", body: bytes | None = None):
        self.latest, self.body, self.calls = latest, body, []

    async def __call__(self, url: str):
        self.calls.append(url)
        if self.body is not None:
            return self.body
        return json.dumps({"version": self.latest}).encode() if self.latest else None


def checker(tmp_path, net, version="0.9.20", kind="docker", on=True, notes=None):
    return updates.UpdateCheck(tmp_path, enabled=lambda: on, version=version, kind=kind, fetch=net,
                               notify=None if notes is None else lambda v, c: notes.append((v, c)),
                               clock=lambda: 1000.0)


def test_newer_version_is_reported_once(tmp_path):
    net, notes = Net(), []
    u = checker(tmp_path, net, notes=notes)
    assert asyncio.run(u.check()) is True
    assert u.state() == {"supported": True, "enabled": True, "current": "0.9.20", "install": "docker",
                         "latest": "0.9.21", "newer": True, "checked_at": 1000.0}
    # the newest release's file, then the file of this server's own version (the count)
    assert net.calls == [
        "https://github.com/oskar-stierand/LuNetka/releases/latest/download/update-docker.json",
        "https://github.com/oskar-stierand/LuNetka/releases/download/v0.9.20/update-docker.json"]
    assert notes == [("0.9.21", "0.9.20")]
    asyncio.run(u.check())
    assert len(notes) == 1
    # a restart reads the state file: still known, still not repeated
    again = checker(tmp_path, net, notes=notes)
    assert again.newer and again.latest == "0.9.21"
    asyncio.run(again.check())
    assert len(notes) == 1
    net.latest = "0.9.22"
    asyncio.run(again.check())
    assert notes[-1] == ("0.9.22", "0.9.20") and len(notes) == 2


def test_on_the_newest_version_one_request_and_no_notice(tmp_path):
    net, notes = Net("0.9.21"), []
    u = checker(tmp_path, net, version="0.9.21", kind="truenas", notes=notes)
    asyncio.run(u.check())
    assert net.calls == ["https://github.com/oskar-stierand/LuNetka/releases/latest/download/update-truenas.json"]
    assert not u.newer and notes == [] and u.state()["latest"] == "0.9.21"


def test_file_per_install_kind(tmp_path):
    for kind, name in (("docker", "update-docker.json"), ("truenas", "update-truenas.json"),
                       ("homeassistant", "update-ha.json"), ("unraid", "update-unraid.json")):
        net = Net("0.9.20")
        asyncio.run(checker(tmp_path, net, kind=kind).check())
        assert net.calls[0].endswith("/" + name)


def test_switched_off_sends_nothing_and_shows_nothing(tmp_path):
    net = Net()
    asyncio.run(checker(tmp_path, net).check())          # something was seen before
    net.calls.clear()
    u = checker(tmp_path, net, on=False)
    assert asyncio.run(u.check()) is False and net.calls == []
    assert u.state() == {"supported": True, "enabled": False, "current": "0.9.20", "install": "docker",
                         "latest": None, "newer": False, "checked_at": None}


def test_not_a_release_or_no_install_kind_never_asks(tmp_path):
    for version, kind in (("dev", "docker"), ("edge", "docker"), ("0.9.20", None), ("0.9.20", "macos")):
        net = Net()
        u = checker(tmp_path, net, version=version, kind=kind)
        assert not u.supported
        assert asyncio.run(u.check()) is False and net.calls == []
        asyncio.run(u.run())   # returns at once instead of sleeping for a day


def test_failures_are_silent(tmp_path):
    for net in (Net(None), Net(body=b"<html>not found</html>"), Net(body=b'["0.9.21"]'),
                Net(body=b'{"version": "9.9.9; rm -rf"}'), Net(body=b"x" * 5000), Net(body=b'{"version": 7}')):
        u = checker(tmp_path, net)
        assert asyncio.run(u.check()) is False
        assert u.latest is None and not u.newer and len(net.calls) == 1
    assert not (tmp_path / "update.json").exists()


def test_failed_check_is_retried_hourly_then_daily(tmp_path, monkeypatch):
    """One outage must not cost a whole day: RETRIES tries an hour apart, then daily again."""
    net = Net(None)
    u = checker(tmp_path, net)
    sleeps = []

    async def sleep(seconds):
        sleeps.append(seconds)
        if len(sleeps) == 3:
            net.latest = "0.9.21"      # the network is back
        if len(sleeps) == 12:
            raise asyncio.CancelledError
        if len(sleeps) == 5:
            net.latest = None          # and gone for good
    monkeypatch.setattr(updates.asyncio, "sleep", sleep)
    try:
        asyncio.run(u.run())
    except asyncio.CancelledError:
        pass
    hour = lambda s: updates.RETRY_AFTER <= s <= updates.RETRY_AFTER + updates.RETRY_JITTER
    day = lambda s: updates.EVERY - updates.EVERY_JITTER <= s <= updates.EVERY + updates.EVERY_JITTER
    # the wait before the first check is judged by its place: its range overlaps the retry's
    assert updates.FIRST_AFTER <= sleeps[0] <= updates.FIRST_AFTER + updates.FIRST_JITTER
    kinds = ["hour" if hour(s) else "day" if day(s) else "?" for s in sleeps[1:]]
    # two failures, a success, a daily success, then three retries and a day, again
    assert kinds == ["hour", "hour", "day", "day", "hour", "hour", "hour", "day", "hour", "hour", "hour"]
    assert u.latest == "0.9.21" and u.failed


def test_failure_reason_goes_to_the_log(tmp_path, monkeypatch, caplog):
    class Answer:
        status_code, content = 404, b"Not Found"

    class Client:
        def __init__(self, **kw): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def get(self, url): return Answer()
    monkeypatch.setattr(updates.httpx, "AsyncClient", Client)
    with caplog.at_level("WARNING", logger="lunetka.updates"):
        assert asyncio.run(updates.fetch("https://example.invalid/x")) is None
        u = checker(tmp_path, Net(body=b"<html>captive portal</html>"))
        assert asyncio.run(u.check()) is False and u.failed
    text = caplog.text
    assert "HTTP 404" in text and "not a version file" in text
    assert "captive portal" not in text     # a foreign answer is never copied into the log


def test_switched_off_is_no_failure(tmp_path):
    u = checker(tmp_path, Net(None), on=False)
    assert asyncio.run(u.check()) is False and not u.failed


def test_older_or_odd_latest_is_not_news(tmp_path):
    notes = []
    u = checker(tmp_path, Net("0.9.3"), version="0.9.20", notes=notes)   # 3 < 20: numbers, not text
    asyncio.run(u.check())
    assert not u.newer and notes == []


def test_broken_state_file_is_ignored(tmp_path):
    (tmp_path / "update.json").write_text('{"latest": "<script>", "checked_at": "x", "notified": 5}')
    u = checker(tmp_path, Net())
    assert u.latest is None and u.checked_at is None and u.notified is None
    (tmp_path / "update.json").write_text("nonsense")
    assert checker(tmp_path, Net()).latest is None


def test_install_kind_from_the_environment(monkeypatch):
    monkeypatch.delenv("SUPERVISOR_TOKEN", raising=False)
    for value, kind in (("docker", "docker"), ("truenas", "truenas"), ("homeassistant", "homeassistant"),
                        ("unraid", "unraid"), ("macos", None), ("manual", None), ("something", "docker")):
        monkeypatch.setenv("LUNETKA_INSTALL", value)
        assert updates.install() == kind
    monkeypatch.setenv("LUNETKA_INSTALL", "")
    monkeypatch.setenv("SUPERVISOR_TOKEN", "t")
    assert updates.install() == "homeassistant"


def test_fetch_never_raises(monkeypatch):
    class Boom:
        def __init__(self, **kw):
            raise OSError("no network")
    monkeypatch.setattr(updates.httpx, "AsyncClient", Boom)
    assert asyncio.run(updates.fetch("https://example.invalid/x")) is None


# ------------------------------------------------------------------ the app
def test_admin_update_endpoint_and_setting(tmp_path, monkeypatch):
    monkeypatch.setenv("LUNETKA_VERSION", "0.9.20")
    monkeypatch.setenv("LUNETKA_INSTALL", "docker")
    with make(tmp_path, minimal()) as c:
        assert c.get("/api/admin/update").status_code == 401
        setup_admin(c)
        u = c.app.state.update_check
        u.fetch = Net("0.9.21")
        assert c.get("/api/admin/update").json() == {
            "supported": True, "enabled": True, "current": "0.9.20", "install": "docker",
            "latest": None, "newer": False, "checked_at": None}
        asyncio.run(u.check())
        body = c.get("/api/admin/update").json()
        assert body["newer"] is True and body["latest"] == "0.9.21"
        c.app.state.runtime.history.flush()
        entries = c.get("/api/admin/changes").json()["entries"]
        assert [(e["kind"], e["params"]) for e in entries if e["kind"] == "update_available"] == [
            ("update_available", {"version": "0.9.21", "current": "0.9.20"})]
        # the switch in Settings → General
        cfg = c.get("/api/admin/config").json()["config"]
        assert cfg["update_check"] is True
        cfg["update_check"] = False
        assert c.put("/api/admin/config", json=cfg, headers=H).status_code == 200
        u.fetch = Net("0.9.22")
        assert asyncio.run(u.check()) is False and u.fetch.calls == []
        assert c.get("/api/admin/update").json()["newer"] is False


def test_no_check_in_the_demo_or_without_a_config(tmp_path, monkeypatch):
    monkeypatch.setenv("LUNETKA_VERSION", "0.9.20")
    monkeypatch.setenv("LUNETKA_INSTALL", "docker")
    with TestClient(create_app(Store(tmp_path), start_polling=False, demo_only=True)) as c:
        assert c.app.state.update_check.supported is False
    with make(tmp_path / "empty") as c:   # the wizard has not run yet: no config, no request
        u = c.app.state.update_check
        u.fetch = Net()
        assert asyncio.run(u.check()) is False and u.fetch.calls == []


# ------------------------------------------------------------------ the release files
def test_release_files_match_what_servers_ask_for(tmp_path):
    import sys
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(root / "tools"))
    try:
        import update_files
    finally:
        sys.path.pop(0)
    assert set(update_files.NAMES) == set(updates.FILES.values())
    paths = update_files.write("v0.9.21", tmp_path / "out")
    assert sorted(p.name for p in paths) == sorted(updates.FILES.values())
    for p in paths:
        body = p.read_bytes()
        assert len(body) <= updates.MAX_BYTES and updates.parse(json.loads(body)["version"]) == (0, 9, 21)
    for bad in ("v1.0.0-rc1", "edge", "main"):
        try:
            update_files.write(bad, tmp_path / "bad")
        except SystemExit:
            continue
        raise AssertionError(bad)
    workflow = (root / ".github" / "workflows" / "release.yml").read_text()
    assert "tools/update_files.py" in workflow and "update-*.json" in workflow
    # the Unraid template names its install kind (new installs; older ones count as docker)
    assert 'Target="LUNETKA_INSTALL" Default="unraid"' in (root / "deploy/unraid/templates/lunetka.xml").read_text()
