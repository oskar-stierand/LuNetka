import os
import stat

import pytest

from backend.auth import (RESET_ATTEMPTS, RESET_FILE, RESET_REQUEST_GAP, RESET_SECONDS, SESSION_SECONDS, Auth,
                          LoginThrottle, check_password, hash_password, normalize_code)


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


def test_rotate_sessions_keeps_password(tmp_path):
    a = Auth(tmp_path)
    a.set_password("long enough")
    tok = a.issue_token()
    a.rotate_sessions()
    assert not a.verify_token(tok) and a.verify_password("long enough")
    with pytest.raises(RuntimeError):
        Auth(tmp_path / "x").rotate_sessions()


def test_token_expires_and_reissue_keeps_expiry(tmp_path):
    a = Auth(tmp_path)
    a.set_password("long enough")
    tok = a.issue_token(now=1000, seconds=60)
    assert a.token_expires(tok, now=1001) == 1060 and a.token_expires(tok, now=1061) is None
    assert a.token_expires(a.issue_token(expires=5000), now=1001) == 5000


def test_normalize_code():
    assert normalize_code(" abcd-efgh ") == normalize_code("ABCD EFGH") == "ABCDEFGH"


def _code(a, now):
    code, _ = a.create_reset_code(now=now)
    return code


def test_reset_code_one_use_and_expiry(tmp_path):
    a = Auth(tmp_path)
    with pytest.raises(RuntimeError):
        a.create_reset_code()
    a.set_password("first password")
    code = _code(a, 1000)
    assert len(code) == 8 and a.reset_pending(now=1001)
    with pytest.raises(ValueError, match="reset_code_invalid"):
        a.use_reset_code(code, "second password", now=1000 + RESET_SECONDS)  # expired
    code = _code(a, 2000)
    with pytest.raises(ValueError, match="password_too_short"):
        a.use_reset_code(code, "short", now=2001)
    a.use_reset_code(code, "second password", now=2002)
    assert a.verify_password("second password") and not a.reset_pending(now=2003)
    with pytest.raises(ValueError, match="reset_code_invalid"):
        a.use_reset_code(code, "third password", now=2004)


def test_reset_code_wrong_guesses_void_it(tmp_path):
    a = Auth(tmp_path)
    a.set_password("first password")
    code = _code(a, 1000)
    for _ in range(RESET_ATTEMPTS):
        with pytest.raises(ValueError, match="reset_code_invalid"):
            a.use_reset_code("WRONGONE", "second password", now=1001)
    with pytest.raises(ValueError, match="reset_code_invalid"):
        a.use_reset_code(code, "second password", now=1002)
    assert a.verify_password("first password")


def test_reset_code_requests_within_a_minute_keep_the_code(tmp_path):
    a = Auth(tmp_path)
    a.set_password("first password")
    code = _code(a, 1000)
    assert a.create_reset_code(now=1000 + RESET_REQUEST_GAP - 1) == (None, 1000 + RESET_SECONDS)
    newer = _code(a, 1000 + RESET_REQUEST_GAP)
    assert newer and newer != code
    with pytest.raises(ValueError):
        a.use_reset_code(code, "second password", now=1000 + RESET_REQUEST_GAP + 1)


def test_restart_voids_a_pending_code_and_its_file(tmp_path):
    a = Auth(tmp_path)
    a.set_password("first password")
    _code(a, None)
    a.write_reset_file("code")
    assert (tmp_path / RESET_FILE).exists()
    b = Auth(tmp_path)  # a restarted server
    assert not (tmp_path / RESET_FILE).exists() and not b.reset_pending()
