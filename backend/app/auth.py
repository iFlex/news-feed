"""Single-user login.

The password is set with `python -m app set-password` (stored scrypt-hashed in the data folder) or
the NEWSFEED_PASSWORD environment variable. With neither, login is disabled, which is fine on a
private machine but never for an internet-facing deployment.

Sessions are a signed, expiring cookie (HMAC-SHA256 with a secret kept in the data folder).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import secrets
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from app.config import settings

log = logging.getLogger(__name__)

COOKIE_NAME = "newsfeed_session"
SESSION_DAYS = 30
_SCRYPT = {"n": 2**14, "r": 8, "p": 1, "dklen": 32}


def auth_file() -> Path:
    return settings.data_dir / "auth.json"


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, **_SCRYPT)
    return f"scrypt${base64.b64encode(salt).decode()}${base64.b64encode(digest).decode()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, salt_b64, digest_b64 = stored.split("$")
    except ValueError:
        return False
    if scheme != "scrypt":
        return False
    expected = base64.b64decode(digest_b64)
    actual = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt_b64), **_SCRYPT)
    return hmac.compare_digest(actual, expected)


@dataclass
class AuthConfig:
    password_hash: str | None
    secret: bytes

    @property
    def enabled(self) -> bool:
        return self.password_hash is not None


_lock = threading.Lock()
_config: AuthConfig | None = None


def _read_file() -> dict:
    try:
        return json.loads(auth_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write_file(data: dict) -> None:
    path = auth_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass


def load_config(force: bool = False) -> AuthConfig:
    global _config
    with _lock:
        if _config is not None and not force:
            return _config
        data = _read_file()
        if not data.get("secret"):
            data["secret"] = secrets.token_hex(32)
            _write_file(data)
        password_hash = data.get("password_hash")
        if settings.password:  # environment variable wins (handy for Docker)
            password_hash = hash_password(settings.password)
        _config = AuthConfig(password_hash=password_hash, secret=bytes.fromhex(data["secret"]))
        if not _config.enabled:
            log.warning("login is DISABLED: run `python -m app set-password` before exposing this server")
        return _config


def set_password(password: str) -> None:
    data = _read_file()
    data["password_hash"] = hash_password(password)
    data["secret"] = secrets.token_hex(32)  # rotating the secret signs everyone out
    _write_file(data)
    load_config(force=True)


# ── Session cookies ───────────────────────────────────────────────────────────


def _sign(payload: bytes, secret: bytes) -> str:
    return base64.urlsafe_b64encode(hmac.new(secret, payload, hashlib.sha256).digest()).decode().rstrip("=")


def make_session(days: int = SESSION_DAYS) -> str:
    cfg = load_config()
    payload = json.dumps({"exp": int(time.time()) + days * 86400}).encode()
    body = base64.urlsafe_b64encode(payload).decode().rstrip("=")
    return f"{body}.{_sign(payload, cfg.secret)}"


def session_valid(token: str | None) -> bool:
    if not token or "." not in token:
        return False
    body, signature = token.rsplit(".", 1)
    try:
        payload = base64.urlsafe_b64decode(body + "=" * (-len(body) % 4))
        if not hmac.compare_digest(_sign(payload, load_config().secret), signature):
            return False
        return int(json.loads(payload)["exp"]) > time.time()
    except (ValueError, KeyError, TypeError):
        return False


# ── Brute-force protection ────────────────────────────────────────────────────


class LoginThrottle:
    """After 5 failures, each further attempt must wait exponentially longer (capped at 15 min)."""

    FREE_ATTEMPTS = 5

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.failures = 0
        self.locked_until = 0.0

    def retry_after(self) -> float:
        with self._lock:
            return max(0.0, self.locked_until - time.time())

    def record(self, success: bool) -> None:
        with self._lock:
            if success:
                self.failures = 0
                self.locked_until = 0.0
                return
            self.failures += 1
            if self.failures >= self.FREE_ATTEMPTS:
                delay = min(2 ** (self.failures - self.FREE_ATTEMPTS + 1), 900)
                self.locked_until = time.time() + delay


throttle = LoginThrottle()
