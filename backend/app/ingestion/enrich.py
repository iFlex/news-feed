"""Best-effort lookup of a page's preview image (og:image / twitter:image)."""

from __future__ import annotations

import html
import logging
import re
from urllib.parse import urljoin

import httpx

log = logging.getLogger(__name__)

_META_RE = re.compile(
    r"""<meta[^>]+(?:property|name)\s*=\s*["'](?:og:image|og:image:url|twitter:image)["'][^>]*>""",
    re.IGNORECASE,
)
_CONTENT_RE = re.compile(r"""content\s*=\s*["']([^"']+)["']""", re.IGNORECASE)
_MAX_BYTES = 400_000


def extract_preview_image(page_html: str, base_url: str) -> str | None:
    for meta in _META_RE.finditer(page_html):
        content = _CONTENT_RE.search(meta.group(0))
        if content:
            return urljoin(base_url, html.unescape(content.group(1).strip()))
    return None


def find_preview_image(client: httpx.Client, url: str) -> str | None:
    try:
        with client.stream("GET", url, timeout=8.0) as resp:
            if resp.status_code != 200 or "html" not in resp.headers.get("content-type", ""):
                return None
            buf = bytearray()
            for chunk in resp.iter_bytes():
                buf.extend(chunk)
                if len(buf) > _MAX_BYTES or b"</head>" in buf:
                    break
        return extract_preview_image(buf.decode("utf-8", errors="ignore"), str(resp.url))
    except httpx.HTTPError as exc:
        log.debug("preview image lookup failed for %s: %s", url, exc)
        return None
