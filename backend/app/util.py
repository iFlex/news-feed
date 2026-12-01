import html
import re
import unicodedata
from datetime import UTC, datetime
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


def utcnow() -> datetime:
    """Naive UTC timestamp. All datetimes in the DB are naive UTC."""
    return datetime.now(UTC).replace(tzinfo=None)


_SCRIPT_RE = re.compile(r"(?is)<(script|style)[^>]*>.*?</\1>")
_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


def strip_html(value: str | None) -> str:
    if not value:
        return ""
    value = _SCRIPT_RE.sub(" ", value)
    value = _TAG_RE.sub(" ", value)
    value = html.unescape(value)
    return _WS_RE.sub(" ", value).strip()


def truncate(value: str, limit: int = 600) -> str:
    if len(value) <= limit:
        return value
    cut = value[:limit].rsplit(" ", 1)[0]
    return cut.rstrip(" ,.;:") + "…"


def normalize_name(name: str) -> str:
    return _WS_RE.sub(" ", unicodedata.normalize("NFKC", name)).strip().casefold()


def clean_keywords(keywords: list[str] | None) -> list[str]:
    return list(dict.fromkeys(k.strip() for k in keywords or [] if k and k.strip()))


_TRACKING_KEYS ={"fbclid", "gclid", "mc_cid", "mc_eid", "ref_src", "cmpid", "igshid"}


def canonicalize_url(url: str) -> str:
    """Normalize a URL for duplicate detection: drop tracking params, fragment, www., trailing slash."""
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return url
    query = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if not k.lower().startswith("utm_") and k.lower() not in _TRACKING_KEYS
    ]
    netloc = parts.netloc.lower()
    if netloc.startswith("www."):
        netloc = netloc[4:]
    path = parts.path.rstrip("/") or "/"
    return urlunsplit((parts.scheme.lower() or "https", netloc, path, urlencode(query), ""))
