"""Admin password + browser sessions, using only the standard library.

<DATA_DIR>/auth.yaml (mode 600) holds the scrypt hash of the admin password
and a random key that signs session cookies. Changing the password rotates
the key, which logs out every browser.

Session token: "<expires>.<nonce>.<hmac-sha256>" in an HttpOnly, SameSite=Strict
cookie. State-changing requests must also send the `X-LuNetka: 1` header, which
a cross-site form cannot set (CSRF protection on top of SameSite).

Forgotten password: anyone may ask for a one-time reset code, but the code is
only written to the server's own output (its log) and to
<DATA_DIR>/password-reset-code.txt, so only someone who can reach the server
(TrueNAS app logs, `docker logs`, the Mac app's data folder, the terminal)
can use it. No e-mail, no cloud. The code lives in memory (hashed), expires
after RESET_SECONDS, survives RESET_ATTEMPTS wrong guesses and is used once.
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
SESSION_SECONDS = 30 * 24 * 3600        # "Stay logged in"
SHORT_SESSION_SECONDS = 12 * 3600        # without it: a browser-session cookie, 12 h at most
RESET_FILE = "password-reset-code.txt"
RESET_SECONDS = 15 * 60
RESET_ATTEMPTS = 5
RESET_REQUEST_GAP = 60                   # a new code at most once a minute (the old one stays valid)
_CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no 0/O, 1/I/L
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


def normalize_code(code: str) -> str:
    """'abcd efgh', 'ABCD-EFGH' → 'ABCDEFGH' (what people type from a log line)."""
    return "".join(ch for ch in str(code).upper() if ch.isalnum())


def format_code(code: str) -> str:
    return f"{code[:4]}-{code[4:]}"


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
        self.reset_path = Path(data_dir) / RESET_FILE
        # (sha256 of the code, created, expires, wrong attempts left); memory only,
        # so a restart voids a pending code (and its stale file)
        self._reset: tuple[str, float, float, int] | None = None
        self._remove_reset_file()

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
        self.clear_reset()

    def rotate_sessions(self) -> None:
        """A new signing key, same password: every session cookie stops working."""
        data = self._read()
        if not data.get("password"):
            raise RuntimeError("no password set")
        data["session_key"] = _b64(secrets.token_bytes(32))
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

    def issue_token(self, now: float | None = None, seconds: int = SESSION_SECONDS,
                    expires: int | None = None) -> str:
        """A signed token valid for `seconds` (or until `expires`, to re-issue one
        after the key changed without extending it)."""
        key = self._key()
        if key is None:
            raise RuntimeError("no password set")
        until = expires if expires is not None else int((now or time.time()) + seconds)
        payload = f"{until}.{_b64(secrets.token_bytes(12))}"
        return f"{payload}.{self._sign(key, payload)}"

    def token_expires(self, token: str | None, now: float | None = None) -> int | None:
        """When a valid token expires (epoch seconds); None if it is not valid."""
        key = self._key()
        if not token or key is None:
            return None
        try:
            expires, nonce, sig = token.split(".")
        except ValueError:
            return None
        # bytes: compare_digest raises on non-ASCII text, which a cookie can carry
        if not hmac.compare_digest(sig.encode(), self._sign(key, f"{expires}.{nonce}").encode()):
            return None
        try:
            until = int(expires)
        except ValueError:
            return None
        return until if until > (now or time.time()) else None

    def verify_token(self, token: str | None, now: float | None = None) -> bool:
        return self.token_expires(token, now) is not None

    # ------------------------------------------------------------ reset code
    def create_reset_code(self, now: float | None = None) -> tuple[str | None, int]:
        """A new one-time code → (code, expires). Within RESET_REQUEST_GAP of the
        last one → (None, its expiry): the pending code stays, so a stranger
        clicking the button over and over cannot keep replacing the admin's code."""
        if not self.password_set():
            raise RuntimeError("no password set")
        now = now or time.time()
        if self._reset and now - self._reset[1] < RESET_REQUEST_GAP and now < self._reset[2]:
            return None, int(self._reset[2])
        code = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(8))
        expires = now + RESET_SECONDS
        self._reset = (hashlib.sha256(code.encode()).hexdigest(), now, expires, RESET_ATTEMPTS)
        return code, int(expires)

    def write_reset_file(self, text: str) -> None:
        _atomic_write(self.reset_path, text, mode=0o600)

    def use_reset_code(self, code: str, password: str, now: float | None = None) -> None:
        """Set `password` if `code` is the pending one. ValueError("reset_code_invalid")
        for a wrong, expired, used or missing code (one code, no hints which);
        ValueError("password_too_short") leaves the code usable."""
        now = now or time.time()
        if not self._reset or now >= self._reset[2]:
            self.clear_reset()
            raise ValueError("reset_code_invalid")
        digest, created, expires, left = self._reset
        if not hmac.compare_digest(digest, hashlib.sha256(normalize_code(code).encode()).hexdigest()):
            left -= 1
            self._reset = (digest, created, expires, left) if left > 0 else None
            if self._reset is None:
                self._remove_reset_file()
            raise ValueError("reset_code_invalid")
        self.set_password(password)  # raises password_too_short; clears the code on success

    def reset_pending(self, now: float | None = None) -> bool:
        return bool(self._reset) and (now or time.time()) < self._reset[2]

    def clear_reset(self) -> None:
        self._reset = None
        self._remove_reset_file()

    def _remove_reset_file(self) -> None:
        try:
            self.reset_path.unlink()
        except (FileNotFoundError, OSError):
            pass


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
