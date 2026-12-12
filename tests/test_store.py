import os
import stat

import pytest
import yaml

from backend.schema import ConfigError, parse_config
from backend.store import Secrets, Store

from .test_config import FIXTURES, minimal


def test_empty_data_dir_means_setup(tmp_path):
    assert Store(tmp_path).load().state == "setup"


def test_empty_file_means_setup(tmp_path):
    (tmp_path / "config.yaml").write_text("")
    assert Store(tmp_path).load().state == "setup"


def test_save_and_load_roundtrip(tmp_path):
    store = Store(tmp_path)
    cfg = parse_config(minimal(title="Domeček", language="cs"))
    store.save(cfg)
    text = (tmp_path / "config.yaml").read_text()
    assert text.startswith("version: 2")
    assert "null" not in text
    loaded = store.load()
    assert loaded.state == "ready" and not loaded.migrated
    assert loaded.config == cfg


def test_save_keeps_backup(tmp_path):
    store = Store(tmp_path)
    store.save(parse_config(minimal(title="one")))
    store.save(parse_config(minimal(title="two")))
    assert "one" in (tmp_path / "config.yaml.bak").read_text()
    assert "two" in (tmp_path / "config.yaml").read_text()
    assert [p.name for p in tmp_path.iterdir() if p.name.endswith(".tmp")] == []


def test_save_refuses_invalid_config(tmp_path):
    store = Store(tmp_path)
    cfg = parse_config(minimal())
    cfg.nodes[2].parent = "ghost"
    with pytest.raises(ConfigError):
        store.save(cfg)
    assert not (tmp_path / "config.yaml").exists()


def test_invalid_yaml_is_error_state(tmp_path):
    (tmp_path / "config.yaml").write_text("nodes: [unclosed")
    res = Store(tmp_path).load()
    assert res.state == "error" and res.issues[0]["code"] == "yaml_error"


def test_invalid_config_is_error_state(tmp_path):
    d = minimal()
    d["nodes"][2]["parent"] = "ghost"
    (tmp_path / "config.yaml").write_text(yaml.safe_dump(d))
    res = Store(tmp_path).load()
    assert res.state == "error"
    assert res.issues[0]["code"] == "parent_not_found"
    assert res.issues[0]["params"] == {"node": "nas", "parent": "ghost"}


def test_legacy_v1_config_is_migrated(tmp_path):
    store = Store(tmp_path / "data", legacy_config=FIXTURES / "config_v1.yaml")
    res = store.load()
    assert res.state == "ready" and res.migrated
    store.save(res.config)  # first save writes v2 into the data dir
    res2 = store.load()
    assert res2.source == store.config_path and not res2.migrated
    assert res2.config == res.config


def test_data_dir_wins_over_legacy(tmp_path):
    store = Store(tmp_path, legacy_config=FIXTURES / "config_v1.yaml")
    store.save(parse_config(minimal(title="new")))
    assert store.load().config.title == "new"


def test_secrets_file_is_private_and_wins_over_env(tmp_path, monkeypatch):
    monkeypatch.setenv("HA_URL", "http://env-ha")
    monkeypatch.setenv("HA_TOKEN", "env-token")
    monkeypatch.setenv("TRUENAS_KEY", "env-key")
    store = Store(tmp_path)
    assert store.load_secrets().ha_token == "env-token"
    store.save_secrets(Secrets(ha_url="http://file-ha", ha_token="file-token"))
    mode = stat.S_IMODE(os.stat(tmp_path / "secrets.yaml").st_mode)
    assert mode == 0o600
    s = store.load_secrets()
    assert (s.ha_url, s.ha_token, s.truenas_key) == ("http://file-ha", "file-token", "env-key")
