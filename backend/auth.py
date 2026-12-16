"""Admin password + browser sessions, using only the standard library.

<DATA_DIR>/auth.yaml (mode 600) holds the scrypt hash of the admin password
and a random key that signs session cookies. Changing the password rotates
the key, which logs out every browser.

Session token: "<expires>.<nonce>.<hmac-sha256>" in an HttpOnly, SameSite=Strict
cookie. State-changing requests must also send the `X-LuNetka: 1` header, which
a cross-site form cannot set (CSRF protection on top of SameSite).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import time
from pathlib import Path

import yaml

from .store import _atomic_write

COOKIE = "lunetka_session"
SESSION_SECONDS = 30 * 24 * 3600
MIN_PASSWORD = 8
_SCRYPT = {"n": 2**14, "r": 8, "p": 1}


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, dklen=32, **_SCRYPT)
    return f"scrypt${_SCRYPT['n']}${_SCRYPT['r']}${_SCRYPT['p']}${_b64(salt)}${_b64(digest)}"


def check_password(password: str, stored: str) -> bool:
    try:
        algo, n, r, p, salt, digest = stored.split("$")
        if algo != "scrypt":
            return False
        got = hashlib.scrypt(password.encode(), salt=_unb64(salt), dklen=32, n=int(n), r=int(r), p=int(p))
        return hmac.compare_digest(got, _unb64(digest))
    except (ValueError, TypeError):
        return False


class Auth:
    def __init__(self, data_dir: Path):
        self.path = Path(data_dir) / "auth.yaml"

    def _read(self) -> dict:
        if not self.path.exists():
            return {}
        return yaml.safe_load(self.path.read_text(encoding="utf-8")) or {}

    def password_set(self) -> bool:
        return bool(self._read().get("password"))

    def set_password(self, password: str) -> None:
        if len(password) < MIN_PASSWORD:
            raise ValueError("password_too_short")
        data = {"password": hash_password(password), "session_key": _b64(secrets.token_bytes(32))}
        _atomic_write(self.path, yaml.safe_dump(data), mode=0o600)

    def verify_password(self, password: str) -> bool:
        stored = self._read().get("password")
        return bool(stored) and check_password(password, stored)

    # ------------------------------------------------------------ sessions
    def _key(self) -> bytes | None:
        k = self._read().get("session_key")
        return _unb64(k) if k else None

    def _sign(self, key: bytes, payload: str) -> str:
        return _b64(hmac.new(key, payload.encode(), hashlib.sha256).digest())

    def issue_token(self, now: float | None = None) -> str:
        key = self._key()
        if key is None:
            raise RuntimeError("no password set")
        payload = f"{int((now or time.time()) + SESSION_SECONDS)}.{_b64(secrets.token_bytes(12))}"
        return f"{payload}.{self._sign(key, payload)}"

    def verify_token(self, token: str | None, now: float | None = None) -> bool:
        key = self._key()
        if not token or key is None:
            return False
        try:
            expires, nonce, sig = token.split(".")
        except ValueError:
            return False
        if not hmac.compare_digest(sig, self._sign(key, f"{expires}.{nonce}")):
            return False
        try:
            return int(expires) > (now or time.time())
        except ValueError:
            return False


class LoginThrottle:
    """After `limit` failed logins from one client, refuse further attempts for `lock_seconds`."""

    def __init__(self, limit: int = 5, lock_seconds: int = 60):
        self.limit, self.lock_seconds = limit, lock_seconds
        self.failures: dict[str, tuple[int, float]] = {}

    def retry_after(self, client: str, now: float | None = None) -> int:
        count, since = self.failures.get(client, (0, 0.0))
        now = now or time.time()
        if count >= self.limit and now - since < self.lock_seconds:
            return int(self.lock_seconds - (now - since)) + 1
        return 0

    def failed(self, client: str, now: float | None = None) -> None:
        now = now or time.time()
        count, since = self.failures.get(client, (0, now))
        if now - since >= self.lock_seconds:
            count, since = 0, now
        self.failures[client] = (count + 1, now if count + 1 >= self.limit else since)

    def succeeded(self, client: str) -> None:
        self.failures.pop(client, None)
