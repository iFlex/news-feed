from __future__ import annotations

import calendar
import hashlib
import re
import time
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

import feedparser

from app.adapters.base import ConfigField, FetchContext, FetchResult, RawItem, SourceAdapter
from app.adapters.registry import register
from app.util import strip_html, truncate

_IMG_RE = re.compile(r"""<img[^>]+src=["']([^"']+)["']""", re.IGNORECASE)
_AGGREGATOR_BOILERPLATE_RE = re.compile(r"^(Article URL:|Comments URL:)", re.IGNORECASE)
_IMAGE_EXT_RE =re.compile(r"\.(jpe?g|png|gif|webp|avif)(\?|$)", re.IGNORECASE)


_EPOCH = datetime(1970, 1, 1)


def _to_datetime(value: time.struct_time | None) -> datetime | None:
    if not value:
        return None
    try:
        # Not datetime.fromtimestamp(): on Windows it raises OSError for dates outside 1970–3000.
        return _EPOCH + timedelta(seconds=calendar.timegm(value))
    except (OverflowError, ValueError, TypeError, OSError):
        return None


def _find_image(entry: Any) -> str | None:
    for thumb in entry.get("media_thumbnail") or []:
        if thumb.get("url"):
            return thumb["url"]
    for media in entry.get("media_content") or []:
        url = media.get("url")
        if not url:
            continue
        if media.get("medium") == "image" or (media.get("type") or "").startswith("image/"):
            return url
        if _IMAGE_EXT_RE.search(url):
            return url
    for enc in entry.get("enclosures") or []:
        if (enc.get("type") or "").startswith("image/") and enc.get("href"):
            return enc["href"]
    html_parts = [entry.get("summary") or ""] + [c.get("value") or "" for c in entry.get("content") or []]
    for part in html_parts:
        match = _IMG_RE.search(part)
        if match:
            return match.group(1)
    return None


def _authors(entry: Any, feed_author: str | None) -> list[str]:
    names: list[str] = []
    for author in entry.get("authors") or []:
        name = (author.get("name") or "").strip()
        if name:
            names.append(name)
    if not names:
        detail = entry.get("author_detail") or {}
        name = (detail.get("name") or entry.get("author") or "").strip()
        if name:
            names.append(name)
    if not names and feed_author:
        names.append(feed_author.strip())
    return names


def entry_to_item(entry: Any, feed_author: str | None = None) -> RawItem | None:
    title = strip_html(entry.get("title")) or "(untitled)"
    link = (entry.get("link") or "").strip()
    guid = (entry.get("id") or "").strip()
    if not link and guid.startswith(("http://", "https://")):
        link = guid
    if not link:
        return None
    if not guid:
        guid = link or hashlib.sha1(title.encode()).hexdigest()

    raw_summary = entry.get("summary") or ""
    if not raw_summary and entry.get("content"):
        raw_summary = entry["content"][0].get("value") or ""
    excerpt = strip_html(raw_summary)
    if _AGGREGATOR_BOILERPLATE_RE.match(excerpt):
        excerpt = ""  # e.g. hnrss: "Article URL: … Comments URL: … Points: …"

    return RawItem(
        guid=guid,
        url=link,
        title=title,
        excerpt=truncate(excerpt),
        image_url=_find_image(entry),
        published_at=_to_datetime(entry.get("published_parsed") or entry.get("updated_parsed")),
        authors=_authors(entry, feed_author),
    )


def parse_feed(content: bytes | str) -> list[RawItem]:
    parsed = feedparser.parse(content)
    if parsed.get("bozo") and not parsed.entries:
        raise ValueError(f"Could not parse feed: {parsed.get('bozo_exception')}")
    feed_author = parsed.feed.get("author") if parsed.get("feed") else None
    items = [entry_to_item(e, feed_author) for e in parsed.entries]
    return [i for i in items if i is not None]


def parse_header_lines(text: str) -> dict[str, str]:
    headers: dict[str, str] = {}
    for line in text.splitlines():
        name, sep, value = line.partition(":")
        if sep and name.strip() and value.strip():
            headers[name.strip()] = value.strip()
    return headers


class RssAdapter(SourceAdapter):
    type_id = "rss"
    display_name = "RSS / Atom feed"
    description = (
        "Any RSS or Atom feed: blogs, news sites, Substack newsletters, "
        "YouTube channels (youtube.com/feeds/videos.xml?channel_id=…), podcasts."
    )
    config_fields = [
        ConfigField(
            key="url",
            label="Feed URL",
            type="url",
            required=True,
            placeholder="https://example.com/feed.xml",
            help="Tip: most sites expose /feed, /rss or /atom.xml. Private subscriber feed links work too.",
        ),
        ConfigField(
            key="username",
            label="Username",
            advanced=True,
            help="Only for feeds behind HTTP login (Basic auth).",
        ),
        ConfigField(key="password", label="Password", type="secret", advanced=True),
        ConfigField(
            key="extra_headers",
            label="Extra request headers",
            type="secret",
            advanced=True,
            placeholder="Cookie: session=…",
            help="For subscriber feeds that need a token or session cookie. One 'Header: value' per line. "
            "Cookies copied from your browser expire eventually.",
        ),
    ]

    def default_name(self, config: dict[str, Any]) -> str:
        host = urlsplit(config["url"]).netloc
        return host[4:] if host.startswith("www.") else host

    def fetch(self, config: dict[str, Any], ctx: FetchContext) -> FetchResult:
        headers = parse_header_lines(config.get("extra_headers") or "")
        auth = (config["username"], config.get("password") or "") if config.get("username") else None
        if ctx.etag:
            headers["If-None-Match"] = ctx.etag
        if ctx.last_modified:
            headers["If-Modified-Since"] = ctx.last_modified
        resp = ctx.client.get(config["url"], headers=headers, auth=auth)
        if resp.status_code in (401, 403) and (auth or headers):
            raise PermissionError(f"Login rejected ({resp.status_code}). Check the username/password or headers.")
        if resp.status_code == 304:
            return FetchResult(items=[], etag=ctx.etag, last_modified=ctx.last_modified, not_modified=True)
        resp.raise_for_status()
        return FetchResult(
            items=parse_feed(resp.content),
            etag=resp.headers.get("ETag"),
            last_modified=resp.headers.get("Last-Modified"),
        )


register(RssAdapter())
