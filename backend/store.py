"""Persistent storage in the data directory.

    <DATA_DIR>/config.yaml    topology + monitors (shareable, no credentials)
    <DATA_DIR>/secrets.yaml   integration credentials, assistant and /metrics settings
                              (mode 600, never sent to the browser)

Writes are atomic (temp file + rename) and keep one backup (`config.yaml.bak`).
For backwards compatibility a read-only config at `legacy_config` (the old
CONFIG_PATH / /app/config.yaml mount) is used when the data directory has none;
it is migrated in memory and written to the data directory on the next save.
"""
from __future__ import annotations

import logging
import os
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import yaml

from . import hassio
from .migrate import migrate
from .schema import Config, ConfigError, Issue, parse_config

log = logging.getLogger("lunetka.store")

State = Literal["ready", "setup", "error"]


@dataclass
class LoadResult:
    state: State
    config: Config | None = None
    issues: list[Issue] = field(default_factory=list)
    source: Path | None = None
    migrated: bool = False


@dataclass
class Secrets:
    ha_url: str | None = None
    ha_token: str | None = None
    truenas_url: str | None = None
    truenas_key: str | None = None
    # alert channels: {"ntfy": {"url", "token"}, "telegram": {"bot_token", "chat_id"},
    # "webhook": {"url"}}; see backend/alerts.py
    alerts: dict[str, dict[str, str]] = field(default_factory=dict)
    snmp_community: str | None = None   # SNMP v2c read community; None = "public"
    # UniFi Network controller (backend/clients.py): client lists for the device search
    unifi_url: str | None = None
    unifi_key: str | None = None        # API key (official Network API)
    unifi_user: str | None = None       # local read-only account (classic API: switch ports)
    unifi_password: str | None = None
    unifi_site: str | None = None       # None = "default"
    unifi_verify_tls: bool = False
    # Pangolin (backend/pangolin.py): the dashboard's or the API's address, the organization's ID
    # and an API key that may list its sites and resources
    pangolin_url: str | None = None
    pangolin_org: str | None = None
    pangolin_key: str | None = None
    pangolin_verify_tls: bool = True
    # AI assistant (backend/assistant.py): off until enabled; the key never leaves the server
    assistant_enabled: bool = False
    assistant_model: str | None = None  # None = assistant.DEFAULT_MODEL
    assistant_key: str | None = None
    # Prometheus /metrics (backend/metrics.py): off until enabled; optional bearer token
    metrics_enabled: bool = False
    metrics_token: str | None = None


def _atomic_write(path: Path, text: str, mode: int | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        if mode is not None:
            os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        raise


def dump_config(cfg: Config) -> str:
    data = cfg.model_dump(mode="json", exclude_none=True, exclude_defaults=True)
    data = {"version": cfg.version, **data}
    return yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=100)


class Store:
    def __init__(self, data_dir: Path, legacy_config: Path | None = None):
        self.data_dir = Path(data_dir)
        self.legacy_config = Path(legacy_config) if legacy_config else None

    @property
    def config_path(self) -> Path:
        return self.data_dir / "config.yaml"

    @property
    def secrets_path(self) -> Path:
        return self.data_dir / "secrets.yaml"

    # ------------------------------------------------------------ config
    def load(self) -> LoadResult:
        source = None
        if self.config_path.exists():
            source = self.config_path
        elif self.legacy_config and self.legacy_config.is_file():
            source = self.legacy_config
        if source is None:
            return LoadResult("setup")
        try:
            raw = yaml.safe_load(source.read_text(encoding="utf-8"))
        except yaml.YAMLError as e:
            return LoadResult("error", issues=[Issue("yaml_error", message=str(e)[:300])], source=source)
        except (OSError, UnicodeDecodeError) as e:  # unreadable, a directory, not UTF-8
            return LoadResult("error", issues=[Issue("yaml_error", message=str(e)[:300])], source=source)
        if raw is None:
            return LoadResult("setup", source=source)
        try:
            data, migrated = migrate(raw)
            cfg = parse_config(data)
        except ConfigError as e:
            return LoadResult("error", issues=e.issues, source=source)
        except (KeyError, TypeError, ValueError, AttributeError) as e:
            return LoadResult("error", issues=[Issue("migration_failed", message=str(e)[:300])], source=source)
        return LoadResult("ready", cfg, source=source, migrated=migrated)

    def save(self, cfg: Config) -> None:
        cfg = parse_config(cfg.model_dump(mode="json"))  # never write an invalid file
        if self.config_path.exists():
            shutil.copy2(self.config_path, self.config_path.with_suffix(".yaml.bak"))
        _atomic_write(self.config_path, dump_config(cfg))

    # ------------------------------------------------------------ secrets
    def load_secrets_file(self) -> Secrets:
        """Only what is stored in secrets.yaml (what the UI edits)."""
        data: dict = {}
        if self.secrets_path.exists():
            try:
                data = yaml.safe_load(self.secrets_path.read_text(encoding="utf-8")) or {}
            # OSError: a wrong owner, or a directory after a wrong bind mount; the checks
            # that need no credentials must go on
            except (yaml.YAMLError, UnicodeDecodeError, OSError) as e:
                log.warning("secrets.yaml cannot be read, the integrations are off until it is fixed: %s",
                            type(e).__name__)
                data = {}
            if not isinstance(data, dict):
                log.warning("secrets.yaml is not a mapping, the integrations are off until it is fixed")
                data = {}
        section = lambda k: data.get(k) if isinstance(data.get(k), dict) else {}  # noqa: E731
        ha = section("home_assistant")
        tn = section("truenas")
        al = data.get("alerts") or {}
        alerts = {k: {kk: str(vv) for kk, vv in v.items() if vv}
                  for k, v in al.items() if isinstance(v, dict)} if isinstance(al, dict) else {}
        sn = data.get("snmp") or {}
        ai = data.get("assistant") if isinstance(data.get("assistant"), dict) else {}
        mx = data.get("metrics") if isinstance(data.get("metrics"), dict) else {}
        uf = data.get("unifi") if isinstance(data.get("unifi"), dict) else {}
        pg = section("pangolin")
        text = lambda v: str(v) if v else None  # noqa: E731
        return Secrets(ha_url=ha.get("url"), ha_token=ha.get("token"),
                       unifi_url=text(uf.get("url")), unifi_key=text(uf.get("api_key")),
                       unifi_user=text(uf.get("username")), unifi_password=text(uf.get("password")),
                       unifi_site=text(uf.get("site")), unifi_verify_tls=uf.get("verify_tls") is True,
                       pangolin_url=text(pg.get("url")), pangolin_org=text(pg.get("org")),
                       pangolin_key=text(pg.get("api_key")), pangolin_verify_tls=pg.get("insecure") is not True,
                       truenas_url=tn.get("url"), truenas_key=tn.get("api_key"), alerts=alerts,
                       snmp_community=str(sn["community"]) if isinstance(sn, dict) and sn.get("community") else None,
                       assistant_enabled=ai.get("enabled") is True,
                       assistant_model=str(ai["model"]) if ai.get("model") else None,
                       assistant_key=str(ai["api_key"]) if ai.get("api_key") else None,
                       metrics_enabled=mx.get("enabled") is True,
                       metrics_token=str(mx["token"]) if mx.get("token") else None)

    def load_secrets(self) -> Secrets:
        """Effective credentials: file values win; environment variables (HA_URL, …) fill the gaps."""
        f = self.load_secrets_file()
        env = os.environ.get
        ha_url = f.ha_url or env("HA_URL") or None
        ha_token = f.ha_token or env("HA_TOKEN") or None
        # the Home Assistant app: Core through the Supervisor, no long-lived token needed
        core = hassio.core_api()
        if core and not ha_token and (not ha_url or ha_url.rstrip("/") == core[0]):
            ha_url, ha_token = core
        return Secrets(
            ha_url=ha_url,
            ha_token=ha_token,
            truenas_url=f.truenas_url or env("TRUENAS_URL") or None,
            truenas_key=f.truenas_key or env("TRUENAS_KEY") or None,
            alerts=f.alerts,
            snmp_community=f.snmp_community or env("SNMP_COMMUNITY") or None,
            unifi_url=f.unifi_url, unifi_key=f.unifi_key, unifi_user=f.unifi_user,
            unifi_password=f.unifi_password, unifi_site=f.unifi_site, unifi_verify_tls=f.unifi_verify_tls,
            pangolin_url=f.pangolin_url, pangolin_org=f.pangolin_org, pangolin_key=f.pangolin_key,
            pangolin_verify_tls=f.pangolin_verify_tls,
            # no environment fallback: the assistant costs money, so only an explicit opt-in counts
            assistant_enabled=f.assistant_enabled, assistant_model=f.assistant_model,
            assistant_key=f.assistant_key,
            metrics_enabled=f.metrics_enabled, metrics_token=f.metrics_token,
        )

    def save_secrets(self, s: Secrets) -> None:
        data = {
            "home_assistant": {"url": s.ha_url, "token": s.ha_token},
            "truenas": {"url": s.truenas_url, "api_key": s.truenas_key},
            "alerts": {k: {kk: vv for kk, vv in v.items() if vv} for k, v in s.alerts.items()},
            "snmp": {"community": s.snmp_community},
            "unifi": {"url": s.unifi_url, "api_key": s.unifi_key, "username": s.unifi_user,
                      "password": s.unifi_password, "site": s.unifi_site, "verify_tls": s.unifi_verify_tls},
            # `insecure`: empty values are not written, so the exception is what is stored
            "pangolin": {"url": s.pangolin_url, "org": s.pangolin_org, "api_key": s.pangolin_key,
                         "insecure": not s.pangolin_verify_tls},
            "assistant": {"enabled": s.assistant_enabled, "model": s.assistant_model, "api_key": s.assistant_key},
            "metrics": {"enabled": s.metrics_enabled, "token": s.metrics_token},
        }
        data = {k: {kk: vv for kk, vv in v.items() if vv} for k, v in data.items()}
        data = {k: v for k, v in data.items() if v}
        _atomic_write(self.secrets_path, yaml.safe_dump(data, sort_keys=False), mode=0o600)
