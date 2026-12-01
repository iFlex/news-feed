import logging
from typing import Any

import httpx

from app.config import settings

log = logging.getLogger(__name__)


def make_client() -> httpx.Client:
    return httpx.Client(
        timeout=httpx.Timeout(20.0, connect=10.0),
        follow_redirects=True,
        headers={
            "User-Agent": settings.user_agent,
            "Accept": "application/rss+xml, application/atom+xml, application/xml;q=0.9, text/html;q=0.8, */*;q=0.5",
        },
    )


def get_with_retry(
    client: httpx.Client, url: str, *, params: dict[str, Any] | None = None, attempts: int = 3, timeout: float = 30.0
) -> httpx.Response:
    """GET that retries timeouts, connection errors and 5xx responses (for slow, flaky public APIs)."""
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            resp = client.get(url, params=params, timeout=timeout)
            if resp.status_code < 500 or attempt == attempts:
                return resp
            last_error = httpx.HTTPStatusError(f"{resp.status_code}", request=resp.request, response=resp)
        except httpx.TransportError as exc:
            last_error = exc
            if attempt == attempts:
                raise
        log.info("retrying %s after %s (attempt %d/%d)", url, last_error, attempt, attempts)
    raise last_error or RuntimeError("unreachable")
