import os
import stat

import pytest

from backend.auth import SESSION_SECONDS, Auth, LoginThrottle, check_password, hash_password


def test_hash_and_check():
    h = hash_password("correct horse")
    assert h.startswith("scrypt$") and "correct" not in h
    assert check_password("correct horse", h)
    assert not check_password("wrong", h)
    assert not check_password("x", "garbage")


def test_set_password_rules_and_file_mode(tmp_path):
    a = Auth(tmp_path)
    assert not a.password_set()
    with pytest.raises(ValueError):
        a.set_password("short")
    a.set_password("long enough")
    assert a.password_set()
    assert stat.S_IMODE(os.stat(tmp_path / "auth.yaml").st_mode) == 0o600
    assert a.verify_password("long enough") and not a.verify_password("nope")


def test_tokens_expire_and_reject_tampering(tmp_path):
    a = Auth(tmp_path)
    a.set_password("long enough")
    tok = a.issue_token(now=1000)
    assert a.verify_token(tok, now=1001)
    assert not a.verify_token(tok, now=1000 + SESSION_SECONDS + 1)
    exp, nonce, sig = tok.split(".")
    assert not a.verify_token(f"{int(exp) + 999}.{nonce}.{sig}", now=1001)
    assert not a.verify_token("junk", now=1001) and not a.verify_token(None)


def test_password_change_invalidates_sessions(tmp_path):
    a = Auth(tmp_path)
    a.set_password("first password")
    tok = a.issue_token()
    a.set_password("second password")
    assert not a.verify_token(tok)


def test_no_password_no_tokens(tmp_path):
    a = Auth(tmp_path)
    assert not a.verify_token("1.2.3")
    with pytest.raises(RuntimeError):
        a.issue_token()


def test_login_throttle():
    t = LoginThrottle(limit=3, lock_seconds=60)
    for i in range(3):
        assert t.retry_after("ip", now=100 + i) == 0
        t.failed("ip", now=100 + i)
    assert t.retry_after("ip", now=103) > 0
    assert t.retry_after("other", now=103) == 0
    assert t.retry_after("ip", now=103 + 61) == 0
    t.succeeded("ip")
    assert "ip" not in t.failures
