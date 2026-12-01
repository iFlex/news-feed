"""Web push (VAPID). Keys are generated once and kept in the data folder."""

from __future__ import annotations

import base64
import json
import logging
import threading
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from app.config import settings

log = logging.getLogger(__name__)
_lock = threading.Lock()


def _key_path() -> Path:
    return settings.data_dir / "vapid_private.pem"


def ensure_keys() -> tuple[Path, str]:
    """Return (private key PEM path, public key as base64url for the browser's applicationServerKey)."""
    path = _key_path()
    with _lock:
        if not path.exists():
            key = ec.generate_private_key(ec.SECP256R1())
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(
                key.private_bytes(
                    serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
                )
            )
            try:
                path.chmod(0o600)
            except OSError:
                pass
            log.info("generated web push (VAPID) keys at %s", path)
        key = serialization.load_pem_private_key(path.read_bytes(), password=None)
    public = key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return path, base64.urlsafe_b64encode(public).decode().rstrip("=")


class SubscriptionGone(Exception):
    """The browser unsubscribed or the subscription expired; delete it."""


def send(endpoint: str, p256dh: str, auth: str, payload: dict[str, Any]) -> None:
    from pywebpush import WebPushException, webpush  # heavy import; only when sending

    key_path, _ = ensure_keys()
    try:
        webpush(
            subscription_info={"endpoint": endpoint, "keys": {"p256dh": p256dh, "auth": auth}},
            data=json.dumps(payload),
            vapid_private_key=str(key_path),
            vapid_claims={"sub": settings.vapid_subject},
            ttl=86400,
            timeout=10,
        )
    except WebPushException as exc:
        status = getattr(exc.response, "status_code", None)
        if status in (404, 410):
            raise SubscriptionGone() from None
        raise
