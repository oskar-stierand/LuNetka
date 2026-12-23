"""Repeated outages (backend/outages.py): episodes from the change log and the rules."""
from datetime import timezone

from backend import outages, review
from backend.demo import DemoRuntime
from backend.history import History
from backend.schema import parse_config

UTC = timezone.utc
DAY = 86400
T0 = 1_766_966_400  # Monday 2025-12-29 00:00 UTC


def cfg():
    return parse_config({"version": 2, "sites": [{"id": "home", "name": "Home"}, {"id": "cabin", "name": "Cabin"}],
                         "nodes": [
        {"id": "net", "type": "internet", "name": "Internet", "site": "home"},
        {"id": "router", "type": "router", "name": "Router", "parent": "net", "address": "10.0.0.1",
         "link": {"kind": "internet"}, "monitor": {"type": "ping"}},
        {"id": "switch", "type": "switch", "name": "Switch", "parent": "router"},   # no check
        {"id": "cam1", "type": "other", "name": "Cam 1", "parent": "switch", "address": "10.0.0.11",
         "always_on": True,
         "monitor": {"type": "ping"}},
        {"id": "cam2", "type": "other", "name": "Cam 2", "parent": "switch", "address": "10.0.0.12",
         "always_on": True,
         "monitor": {"type": "ping"}},
        {"id": "nas", "type": "nas", "name": "NAS", "parent": "router", "address": "10.0.0.5",
         "monitor": {"type": "ping"}},
        {"id": "pc", "type": "desktop", "name": "PC", "parent": "router", "address": "10.0.0.20",
         "monitor": {"type": "ping"}},
        {"id": "lte", "type": "modem5g", "name": "LTE", "site": "cabin", "address": "10.1.0.1",
         "monitor": {"type": "ping"}},
        {"id": "pi", "type": "pi", "name": "Pi", "parent": "lte", "address": "10.1.0.2",
         "monitor": {"type": "ping"}},
    ]})


def out(node, start, dur):
    """A down entry (confirmed a little later) and the up that ends it."""
    return [{"ts": start + 30, "kind": "down", "node": node, "params": {}},
            {"ts": start + dur, "kind": "up", "node": node, "params": {"duration_s": dur}}]


def run(entries, start=T0, end=T0 + 7 * DAY):
    return outages.analyze(cfg(), outages.episodes(entries), outages.reboots(entries), start, end, UTC)


def codes(res):
    return sorted((f["code"], f["nodes"][0]) for f in res["findings"])


# ------------------------------------------------------------------ episodes
def test_episodes_pair_down_and_up():
    eps = outages.episodes(out("nas", T0, 300) + [
        {"ts": T0 + 1000, "kind": "up", "node": "pi", "params": {"duration_s": 100}},   # its down is older
        {"ts": T0 + 2000, "kind": "down", "node": "lte", "params": {}},                  # still down
        {"ts": T0 + 50, "kind": "node_added", "node": "x", "params": {}}])
    assert eps["nas"] == [{"start": T0, "end": T0 + 300, "duration_s": 300}]
    assert eps["pi"] == [{"start": T0 + 900, "end": T0 + 1000, "duration_s": 100}]
    assert eps["lte"] == [{"start": T0 + 2000, "end": None, "duration_s": None}]
    assert "x" not in eps


# ------------------------------------------------------------------ rules
def test_three_outages_are_repeated_two_are_not():
    assert codes(run(out("nas", T0 + 3600, 60) + out("nas", T0 + 2 * DAY + 50_000, 120))) == []
    res = run(out("nas", T0 + 3600, 60) + out("nas", T0 + 2 * DAY + 50_000, 120) + out("nas", T0 + 5 * DAY, 600))
    assert codes(res) == [("repeated_outages", "nas")]
    f = res["findings"][0]
    assert f["params"] == {"outages": 3, "down_s": 780, "longest_s": 600, "days": 7}
    assert res["nodes"]["nas"]["own"] == 3


def test_outages_outside_the_window_do_not_count():
    entries = out("nas", T0 - DAY, 60) + out("nas", T0 + 7 * DAY + 10, 60) + out("nas", T0 + DAY, 60)
    assert run(entries)["nodes"]["nas"]["outages"] == 1


def test_same_time_of_day_is_a_pattern():
    entries = [e for d in (0, 1, 3, 5) for e in out("lte", T0 + d * DAY + 3 * 3600 + 120 + d * 300, 180)]
    res = run(entries)
    assert codes(res) == [("outage_time_pattern", "lte")]
    p = res["findings"][0]["params"]
    assert (p["hour"], p["on_days"], p["outages"]) == (3, 4, 4)
    assert 5 <= p["minute"] <= 20


def test_pattern_across_midnight():
    entries = [e for d, m in ((1, -10), (2, 5), (3, 15)) for e in out("nas", T0 + d * DAY + m * 60, 60)]
    assert codes(run(entries)) == [("outage_time_pattern", "nas")]


def test_a_device_that_drops_all_day_has_no_time_pattern():
    entries = [e for d in range(7) for h in range(0, 24, 3) for e in out("nas", T0 + d * DAY + h * 3600, 60)]
    assert codes(run(entries)) == [("repeated_outages", "nas")]


def test_devices_behind_a_down_parent_are_not_counted_twice():
    entries = []
    for d in (0, 1, 2, 4):
        t = T0 + d * DAY + 3 * 3600
        entries += out("lte", t, 300) + out("pi", t + 15, 280)
    res = run(entries)
    assert codes(res) == [("outage_time_pattern", "lte")]
    assert res["nodes"]["pi"] == {"outages": 4, "own": 0, "down_s": 1120, "own_down_s": 0, "longest_s": 280}


def test_together_behind_a_parent_that_stayed_up():
    entries = []
    for t in (T0 + 1000, T0 + 2 * DAY + 7000):
        entries += out("cam1", t, 120) + out("cam2", t + 40, 100)
    res = run(entries)
    f = [f for f in res["findings"] if f["code"] == "outages_common_parent"]
    assert f == [{"code": "outages_common_parent", "severity": "warning", "nodes": ["switch", "cam1", "cam2"],
                  "params": {"times": 2, "devices": 2, "monitored": False, "days": 7}}]
    # once is a coincidence
    assert not [f for f in run(out("cam1", T0, 60) + out("cam2", T0, 60))["findings"]]


def test_together_while_the_parent_was_down_is_the_parents_outage():
    entries = []
    for t in (T0 + 1000, T0 + 2 * DAY):
        entries += out("router", t, 300) + out("cam1", t + 20, 200) + out("cam2", t + 25, 200)
    assert not [f for f in run(entries)["findings"] if f["code"] == "outages_common_parent"]


def test_devices_switched_off_by_their_owner_are_ignored():
    entries = [e for d in range(5) for e in out("pc", T0 + d * DAY + 23 * 3600, 8 * 3600)]
    res = run(entries)
    assert codes(res) == [] and "pc" not in res["nodes"]


def test_repeated_reboots():
    entries = [{"ts": T0 + d * DAY, "kind": "reboot", "node": "router", "params": {}} for d in (1, 4)]
    assert codes(run(entries)) == [("repeated_reboots", "router")]
    assert run(entries)["findings"][0]["severity"] == "info"


def test_a_parents_reboot_explains_the_childs_outage():
    entries = [{"ts": T0 + d * DAY, "kind": "reboot", "node": "router", "params": {}} for d in (1, 3, 5)]
    entries += [e for d in (1, 3, 5) for e in out("nas", T0 + d * DAY - 60, 90)]
    res = run(entries)
    assert codes(res) == [("repeated_reboots", "router")]


# ------------------------------------------------------------------ report, review, change log
def test_report_reads_the_change_log(tmp_path):
    h = History(tmp_path)
    now = T0 + 7 * DAY
    entries = out("nas", T0 + DAY, 60) + out("nas", T0 + 2 * DAY + 5 * 3600, 60) + out("nas", T0 + 3 * DAY + 9 * 3600, 60)
    for e in entries:
        h.log([{**e, "site": "home"}], e["ts"])
    h.flush()
    rep = outages.report(cfg(), h, now, UTC)
    assert codes(rep) == [("repeated_outages", "nas")]
    assert outages.repeats(rep) == {"nas": 3}
    one = outages.report(cfg(), h, now, UTC, node="nas")
    assert [e["start"] for e in one["episodes"]] == [T0 + 3 * DAY + 9 * 3600, T0 + 2 * DAY + 5 * 3600, T0 + DAY]
    assert outages.report(cfg(), h, now, UTC, node="router")["findings"] == []
    h.close()


def test_review_does_not_repeat_what_flapping_already_says():
    c = cfg()
    uptime = {"nas": {"up": 1000, "down": 6, "flaps": 6}}
    rep = [review.finding("repeated_outages", "warning", ["nas"], outages=6),
           review.finding("outage_time_pattern", "warning", ["lte"], hour=3)]
    got = [(f["code"], f["nodes"][0]) for f in review.run(c, {}, uptime, rep)
           if f["code"] in ("flapping", "repeated_outages", "outage_time_pattern")]
    assert got == [("flapping", "nas"), ("outage_time_pattern", "lte")]


def test_codes_have_meanings():
    assert set(outages.CODES) <= set(review.CODES)
    assert all(c in review.CODE_MEANINGS for c in outages.CODES)


def test_demo_has_a_nightly_reconnect_and_repeated_outages():
    rt = DemoRuntime(clock=lambda: 1_766_150_000)
    found = {(f["code"], f["nodes"][0]) for f in rt.outage_report()["findings"]}
    assert ("outage_time_pattern", "lte-router") in found
    assert ("repeated_outages", "garden-cam") in found
    # the cabin behind the LTE router is not reported on its own
    assert not any(n in ("cabin-ap", "subnet-router") for _, n in found)
    assert any(f["code"] == "outage_time_pattern" for f in rt.review()["findings"])
