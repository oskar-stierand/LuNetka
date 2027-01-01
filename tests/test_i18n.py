"""Every reason / issue code the backend can emit must have a translation in every locale."""
import json
import re
from pathlib import Path

ROOT = Path(__file__).parent.parent
LOCALES = ROOT / "frontend" / "src" / "locales"


def emitted(pattern, *files):
    codes = set()
    for f in files:
        codes |= set(re.findall(pattern, (ROOT / "backend" / f).read_text()))
    return codes


def test_reason_and_issue_codes_are_translated():
    reasons = emitted(r'result\("\w+", "(\w+)"', "pollers.py", "main.py", "alerts.py")
    reasons |= emitted(r'\("(tailscale_\w+)", \{', "pollers.py")
    reasons |= emitted(r'(?:result\("\w+", |PangolinError\()"(\w+)"', "pangolin.py")
    assert {"pangolin_up", "pangolin_no_api", "pangolin_site_offline"} <= reasons
    reasons |= emitted(r'reason="(\w+)"', "presence.py")
    reasons |= emitted(r'reason="(\w+)"', "addresses.py")
    reasons |= emitted(r'reason(?:="|"\] = ")(\w+)"', "absence.py")
    assert {"absent", "absent_long", "not_answering", "in_client_list", "parent_down"} <= reasons
    issues = emitted(r'Issue\("(\w+)"', "schema.py", "store.py", "main.py")
    issues |= emitted(r'SubnetError\("(\w+)"\)', "discovery.py")
    issues |= emitted(r'job\.error(?:, job\.detail)? = "error", "(\w+)"', "discovery.py")
    issues |= emitted(r'ValueError\("(\w+)"\)', "auth.py")
    issues |= emitted(r'TargetError\("(\w+)"\)', "portscan.py")
    issues |= emitted(r'job\.error = "error", "(\w+)"', "portscan.py")
    assert {"reachable", "tailscale_relay", "poll_error", "integration_ok"} <= reasons
    assert {"this_host", "via_tailscale", "away_from_site"} <= reasons
    assert {"parent_cycle", "yaml_error", "password_too_short", "subnet_too_large", "scan_running",
            "scan_failed", "alert_ha_service_missing", "port_scan_not_private", "port_scan_failed",
            "port_scan_running", "port_scan_mode", "subnet_unreachable"} <= issues
    assert {"alert_sent", "alert_rejected"} <= reasons
    # client lists (backend/clients.py): source statuses and errors, shown as reasons
    reasons |= emitted(r'"(clients_\w+)"', "clients.py", "main.py")
    assert {"clients_ok", "clients_partial", "clients_pending", "clients_snmp_failed"} <= reasons
    for path in LOCALES.glob("*.json"):
        msgs = json.loads(path.read_text())
        assert not reasons - msgs["reason"].keys(), f"{path.name}: {reasons - msgs['reason'].keys()}"
        assert not issues - msgs["issue"].keys(), f"{path.name}: {issues - msgs['issue'].keys()}"


def test_languages_match_backend():
    from backend.schema import LANGUAGES
    assert {p.stem for p in LOCALES.glob("*.json")} == set(LANGUAGES)


def test_link_speed_codes_are_translated():
    """Reasons from backend/linkspeed.py and speedtest.py live in reason.*, sources in link.src_*."""
    sources = {"host_wifi", "host_ethernet", "upnp_wan"}
    not_codes = {"truenas_key", "truenas_url"}  # secrets attribute names in main.py
    codes = emitted(r'"((?:host|upnp|estimate|speedtest|snmp|truenas|iperf3)_\w+)"',
                    "linkspeed.py", "speedtest.py", "snmp.py", "main.py") - sources - not_codes
    codes |= {"speedtest_failed"}  # the frontend's own fallback
    assert {"upnp_rate_unreliable", "estimate_too_fast", "host_link_virtual", "speedtest_cooldown",
            "snmp_port_down", "truenas_no_speed", "iperf3_not_enabled"} <= codes
    used_sources = sources | {"manual", "browser", "ping_slope", "upnp", "snmp", "truenas", "iperf3"}
    for path in LOCALES.glob("*.json"):
        msgs = json.loads(path.read_text())
        assert not codes - msgs["reason"].keys(), f"{path.name}: {codes - msgs['reason'].keys()}"
        missing = {s for s in used_sources if f"src_{s}" not in msgs["link"]}
        assert not missing, f"{path.name}: {missing}"


def test_assistant_codes_are_translated():
    """assistant_* reasons from backend/assistant.py (shown in the AI panel and the Test button)."""
    codes = emitted(r'"(assistant_\w+)"', "assistant.py")
    assert {"assistant_off", "assistant_auth", "assistant_limit", "assistant_expired"} <= codes
    for path in LOCALES.glob("*.json"):
        msgs = json.loads(path.read_text())
        assert not codes - msgs["reason"].keys(), f"{path.name}: {codes - msgs['reason'].keys()}"
        assert "assistant" in msgs["integration"]


def test_parent_suggestion_codes_are_translated():
    """Reasons of backend/parents.py (discover.why.*), confidences and client-list sources."""
    from backend.parents import RANK, REASONS
    from backend.clients import SOURCES
    for path in LOCALES.glob("*.json"):
        msgs = json.loads(path.read_text())["discover"]
        assert not set(REASONS) - msgs["why"].keys(), f"{path.name}: {set(REASONS) - msgs['why'].keys()}"
        assert not set(RANK) - msgs["confidence"].keys(), path.name
        assert not {f"src_{s}" for s in SOURCES} - msgs.keys(), path.name
        assert "unifi" in json.loads(path.read_text())["integration"], path.name


def test_proposal_codes_are_translated():
    """proposal_* issue codes from backend/proposals.py (sent to the model, shown on a failed
    proposal card) and the review codes its warnings reuse."""
    codes = emitted(r'"(proposal_\w+)"', "proposals.py")
    assert {"proposal_unknown_node", "proposal_duplicate_id", "proposal_outdated"} <= codes
    for path in LOCALES.glob("*.json"):
        msgs = json.loads(path.read_text())
        assert not codes - msgs["issue"].keys(), f"{path.name}: {codes - msgs['issue'].keys()}"
        assert "proposal" in msgs and "assistant" in msgs


def test_brand_name_is_never_declined():
    """LuNetka is a brand: it stays "LuNetka" in every language, never
    declined (no "LuNetky", "LuNetkou", "LuNetkan", "LuNetkát"…). A hyphen
    compound like "LuNetka-Server" keeps the name whole and is fine."""
    declined = re.compile(r"LuNetk(?!a(?![A-Za-z\u00C0-\u024F]))|LuNetce")  # Latin letters only: "LuNetkaが" is fine
    texts = {p.name: p.read_text(encoding="utf-8") for p in LOCALES.glob("*.json")}
    texts["alerts.py"] = (ROOT / "backend" / "alerts.py").read_text(encoding="utf-8")
    bad = {name: sorted(set(m.group(0) + text[m.end():m.end() + 6] for m in declined.finditer(text)))
           for name, text in texts.items()}
    assert not {k: v for k, v in bad.items() if v}


def test_summary_codes_are_translated():
    """Errors of backend/weekly.py (summary_*, assistant_*) and the outage findings of backend/outages.py."""
    from backend import outages
    reasons = emitted(r'AssistantError\("(\w+)"\)', "weekly.py")
    reasons |= emitted(r'"reason": "(\w+)"', "weekly.py")
    assert "summary_no_config" in reasons
    for path in LOCALES.glob("*.json"):
        msgs = json.loads(path.read_text())
        assert not reasons - msgs["reason"].keys(), f"{path.name}: {reasons - msgs['reason'].keys()}"
        assert not set(outages.CODES) - msgs["review"]["code"].keys(), path.name
        assert {"weekly_summary", "weekly_summary_manual"} <= msgs["log"]["kind"].keys(), path.name


def test_update_notice_is_translated():
    """The change log entry of backend/updates.py and the texts of Settings → General."""
    from backend import netlog
    for path in LOCALES.glob("*.json"):
        msgs = json.loads(path.read_text())
        assert set(netlog.UPDATE_KINDS) <= msgs["log"]["kind"].keys(), path.name
        assert {"check", "hint", "available", "how"} <= msgs["update"].keys(), path.name
