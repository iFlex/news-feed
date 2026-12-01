"""Turn whatever the user pastes (a website, a feed, a YouTube/Bluesky/arXiv link) into addable sources."""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urljoin, urlsplit

import feedparser
import httpx

from app.adapters.bluesky import normalize_handle
from app.adapters.youtube import channel_id_from_input

_LINK_TAG_RE = re.compile(r"<link\b[^>]*>", re.IGNORECASE)
_ATTR_RE = re.compile(r"""([a-zA-Z][\w-]*)\s*=\s*(?:"([^"]*)"|'([^']*)')""")
_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)
_FEED_TYPES = {"application/rss+xml", "application/atom+xml", "application/rdf+xml"}
_COMMON_PATHS = ["/feed", "/rss", "/feed.xml", "/rss.xml", "/atom.xml", "/index.xml", "/feeds/posts/default"]
_ARXIV_RE = re.compile(r"arxiv\.org/(?:list|archive)/([a-z\-]+(?:\.[A-Za-z\-]+)?)", re.IGNORECASE)
_MAX_HTML = 600_000


@dataclass
class Candidate:
    type: str
    name: str
    config: dict[str, Any]
    description: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


class DiscoveryError(Exception):
    pass


def normalize_input(raw: str) -> str:
    value = raw.strip()
    if not value:
        raise DiscoveryError("Paste a website, feed, YouTube channel, Bluesky profile or arXiv link")
    if not re.match(r"^[a-z][a-z0-9+.-]*://", value, re.IGNORECASE):
        value = "https://" + value
    return value


def special_candidates(url: str) -> list[Candidate]:
    """Links that map to a dedicated adapter rather than an RSS feed."""
    host = urlsplit(url).netloc.lower().removeprefix("www.").removeprefix("m.")
    if host in {"youtube.com", "youtu.be"} and (
        "/@" in url or "/channel/" in url or "/c/" in url or "/user/" in url
    ):
        label = channel_id_from_input(url) or url.rstrip("/").rsplit("/", 1)[-1]
        return [Candidate("youtube", f"YouTube {label}", {"channel": url}, "New uploads from this channel")]
    if host == "bsky.app" and "/profile/" in url:
        handle = normalize_handle(url)
        return [Candidate("bluesky", f"Bluesky @{handle}", {"handle": handle}, "Posts from this account")]
    if host.endswith("arxiv.org") and (match := _ARXIV_RE.search(url)):
        category = match.group(1)
        return [Candidate("arxiv", f"arXiv {category}", {"category": category, "max_results": 30}, "Latest papers")]
    return []


def _attrs(tag: str) -> dict[str, str]:
    return {m.group(1).lower(): html.unescape(m.group(2) if m.group(2) is not None else m.group(3)) for m in _ATTR_RE.finditer(tag)}


def feed_links_from_html(page: str, base_url: str) -> list[tuple[str, str]]:
    """Return (url, title) for every RSS/Atom <link rel="alternate"> on a page."""
    found: list[tuple[str, str]] = []
    for tag in _LINK_TAG_RE.findall(page):
        attrs = _attrs(tag)
        rels = attrs.get("rel", "").lower().split()
        if "alternate" in rels and attrs.get("type", "").lower() in _FEED_TYPES and attrs.get("href"):
            found.append((urljoin(base_url, attrs["href"]), attrs.get("title", "").strip()))
    return found


def page_title(page: str) -> str:
    match = _TITLE_RE.search(page)
    return html.unescape(re.sub(r"\s+", " ", match.group(1))).strip() if match else ""


def _parse_feed(content: bytes) -> feedparser.FeedParserDict | None:
    parsed = feedparser.parse(content)
    if parsed.get("version") and (parsed.entries or parsed.feed.get("title")):
        return parsed
    return None


def _feed_candidate(url: str, parsed: feedparser.FeedParserDict, fallback_title: str = "") -> Candidate:
    title = clean_feed_title(parsed.feed.get("title") or "") or fallback_title or urlsplit(url).netloc
    count = len(parsed.entries)
    return Candidate("rss", title[:200], {"url": url}, f"{count} recent items" if count else "RSS/Atom feed")


def discover(client: httpx.Client, raw: str) -> list[Candidate]:
    url = normalize_input(raw)
    if specials := special_candidates(url):
        return specials

    try:
        resp = client.get(url)
        resp.raise_for_status()
    except httpx.HTTPError as exc:
        raise DiscoveryError(f"Couldn't open {url}: {exc}") from None
    final_url = str(resp.url)
    content = resp.content

    # Is it already a feed?
    content_type = resp.headers.get("content-type", "").lower()
    if "html" not in content_type and (parsed := _parse_feed(content)) is not None:
        return [_feed_candidate(final_url, parsed)]

    page = content[:_MAX_HTML].decode(resp.encoding or "utf-8", errors="ignore")
    site_title = page_title(page)
    candidates: list[Candidate] = []
    comment_feeds: list[Candidate] = []
    seen: set[str] = set()
    for feed_url, title in feed_links_from_html(page, final_url):
        if feed_url in seen:
            continue
        seen.add(feed_url)
        name = clean_feed_title(title) or site_title or urlsplit(feed_url).netloc
        candidate = Candidate("rss", name[:200], {"url": feed_url}, feed_url)
        (comment_feeds if _is_comments_feed(feed_url, title) else candidates).append(candidate)

    if not candidates:
        # No (non-comment) feed advertised: probe the usual locations.
        origin = f"{urlsplit(final_url).scheme}://{urlsplit(final_url).netloc}"
        for path in _COMMON_PATHS:
            probe = origin + path
            try:
                probe_resp = client.get(probe)
            except httpx.HTTPError:
                continue
            if probe_resp.status_code == 200 and (parsed := _parse_feed(probe_resp.content)) is not None:
                candidates.append(_feed_candidate(str(probe_resp.url), parsed, site_title))
                break

    candidates = candidates or comment_feeds  # comments feeds only as a last resort
    if not candidates:
        raise DiscoveryError(f"No RSS or Atom feed found on {urlsplit(final_url).netloc}")
    return candidates


def _is_comments_feed(url: str, title: str) -> bool:
    return "comment" in url.lower() or "comment" in title.lower()


_GENERIC_TITLES = {"rss", "atom", "feed", "rss feed", "atom feed", "rss 2.0", "posts"}


def clean_feed_title(title: str) -> str:
    """'Krebs on Security » Feed' → 'Krebs on Security'; generic titles like 'RSS' → ''."""
    title = title.strip()
    for sep in (" » ", " - ", " | ", " — "):
        if sep in title:
            head, _, tail = title.rpartition(sep)
            if tail.strip().lower() in _GENERIC_TITLES:
                title = head.strip()
    return "" if title.lower() in _GENERIC_TITLES else title
