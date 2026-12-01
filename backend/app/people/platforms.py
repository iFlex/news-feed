"""Platform presets for a person's identities.

Each preset turns a few user-friendly values (a handle, a Substack name, …) into either a
source (adapter type + config) or an author-name match. The UI renders forms from these.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal
from urllib.parse import quote, urlsplit

Prefill = Literal["name", "quoted_name"] | None


@dataclass(frozen=True)
class PlatformField:
    key: str
    label: str
    placeholder: str = ""
    help: str = ""
    required: bool = True
    prefill: Prefill = None  # pre-fill from the person's name in the UI


@dataclass
class Built:
    adapter_type: str | None = None
    config: dict[str, Any] = field(default_factory=dict)
    author_name: str | None = None
    # When set, config["url"] may be any web page; the actual feed is discovered when saving.
    discover: bool = False


@dataclass(frozen=True)
class Platform:
    id: str
    label: str
    icon: str
    description: str
    relation: str
    fields: list[PlatformField]
    build: Callable[[dict[str, str], str], Built]
    creates_source: bool = True


def _value(values: dict[str, str], key: str, label: str) -> str:
    value = (values.get(key) or "").strip()
    if not value:
        raise ValueError(f"{label} is required")
    return value


def _rss(values: dict[str, str], _name: str) -> Built:
    return Built("rss", {"url": _value(values, "url", "Address")}, discover=True)


def _books(values: dict[str, str], name: str) -> Built:
    return Built("books", {"author": (values.get("author") or "").strip() or name})


def _papers(values: dict[str, str], name: str) -> Built:
    return Built("papers", {"author": (values.get("author") or "").strip() or name})


def _substack(values: dict[str, str], _name: str) -> Built:
    value = _value(values, "name", "Substack")
    if value.startswith(("http://", "https://")):
        host = urlsplit(value).netloc
    elif "." in value:
        host = value.strip("/")
    else:
        host = f"{value}.substack.com"
    return Built("rss", {"url": f"https://{host}/feed"})


def _youtube(values: dict[str, str], _name: str) -> Built:
    return Built("youtube", {"channel": _value(values, "channel", "Channel")})


def _bluesky(values: dict[str, str], _name: str) -> Built:
    return Built("bluesky", {"handle": _value(values, "handle", "Handle")})


def mastodon_feed_url(value: str) -> str:
    value = value.strip()
    if value.startswith(("http://", "https://")):
        parts = urlsplit(value)
        path = parts.path.rstrip("/")
        return f"{parts.scheme}://{parts.netloc}{path}.rss"
    user, _, instance = value.lstrip("@").partition("@")
    if not user or not instance:
        raise ValueError("Use the full handle, e.g. @user@mastodon.social")
    return f"https://{instance}/@{user}.rss"


def _mastodon(values: dict[str, str], _name: str) -> Built:
    return Built("rss", {"url": mastodon_feed_url(_value(values, "handle", "Handle"))})


def _reddit(values: dict[str, str], _name: str) -> Built:
    user = _value(values, "username", "Username").removeprefix("u/").removeprefix("/u/")
    return Built("rss", {"url": f"https://www.reddit.com/user/{quote(user)}/submitted.rss"})


def _hackernews(values: dict[str, str], _name: str) -> Built:
    user = _value(values, "username", "Username")
    return Built("rss", {"url": f"https://hnrss.org/submitted?id={quote(user)}"})


def _arxiv(values: dict[str, str], _name: str) -> Built:
    return Built("arxiv", {"query": _value(values, "query", "Author query"), "max_results": 30})


def _news(values: dict[str, str], name: str) -> Built:
    query = (values.get("query") or "").strip() or f'"{name}"'
    return Built("news_search", {"query": query})


def _author(values: dict[str, str], name: str) -> Built:
    return Built(author_name=(values.get("name") or "").strip() or name)


PLATFORMS: list[Platform] = [
    Platform(
        "author", "Byline", "✍️",
        "Matches articles credited to this name in any of your sources (e.g. a journalist's pieces).",
        "by", [PlatformField("name", "Author name as it appears on articles", prefill="name")], _author,
        creates_source=False,
    ),
    Platform(
        "website", "Website / blog", "🌐", "Their personal site or blog. Paste the homepage; the feed is found automatically.",
        "by", [PlatformField("url", "Website or feed address", "https://example.com")], _rss,
    ),
    Platform(
        "author_page", "Author page", "🗞️",
        "Their author or columnist page at a publication (e.g. theguardian.com/profile/…). "
        "New articles are picked up from the page's feed.",
        "by", [PlatformField("url", "Author page address", "https://www.theguardian.com/profile/…")], _rss,
    ),
    Platform(
        "books", "Books", "📚", "New books by them, from Open Library.",
        "by", [PlatformField("author", "Author name or Open Library id", "Daniel Levitin",
                             "Defaults to their name.", required=False, prefill="name")], _books,
    ),
    Platform(
        "papers", "Research papers", "🎓", "New papers across all journals and preprint servers, from OpenAlex.",
        "by", [PlatformField("author", "Author name or OpenAlex id", "Daniel J. Levitin",
                             "Defaults to their name. Use the id (A…) from 'Find their platforms' for an exact match.",
                             required=False, prefill="name")], _papers,
    ),
    Platform(
        "substack", "Substack / newsletter", "✉️", "A Substack (or any custom-domain Substack) newsletter.",
        "by", [PlatformField("name", "Substack name or URL", "levitin  or  https://example.substack.com")], _substack,
    ),
    Platform(
        "youtube", "YouTube", "▶️", "Uploads from their channel.",
        "by", [PlatformField("channel", "Channel URL, @handle or id", "https://www.youtube.com/@name")], _youtube,
    ),
    Platform(
        "podcast", "Podcast", "🎙️", "Episodes from their podcast's RSS feed.",
        "by", [PlatformField("url", "Podcast feed or website", "https://feeds.example.com/show.xml",
                             "The podcast's RSS feed, or its website.")], _rss,
    ),
    Platform(
        "bluesky", "Bluesky", "🦋", "Their Bluesky posts (replies and reposts skipped).",
        "by", [PlatformField("handle", "Handle", "name.bsky.social")], _bluesky,
    ),
    Platform(
        "mastodon", "Mastodon", "🐘", "Their public Mastodon posts.",
        "by", [PlatformField("handle", "Handle or profile URL", "@user@mastodon.social")], _mastodon,
    ),
    Platform(
        "arxiv", "arXiv papers", "📄", "Papers they author on arXiv.",
        "by", [PlatformField("query", "arXiv author query", "au:levitin_d",
                             "arXiv syntax, e.g. au:hinton_g or au:\"Hinton, Geoffrey\".")], _arxiv,
    ),
    Platform(
        "reddit", "Reddit", "🗨️", "Posts they submit on Reddit.",
        "by", [PlatformField("username", "Username", "spez")], _reddit,
    ),
    Platform(
        "hackernews", "Hacker News", "🟧", "Stories they submit on Hacker News.",
        "by", [PlatformField("username", "Username", "pg")], _hackernews,
    ),
    Platform(
        "news", "In the news", "📰", "News coverage, interviews and appearances (via Google News).",
        "about", [PlatformField("query", "Search query", '"Michael Lewis"', "Defaults to their name in quotes.",
                                required=False, prefill="quoted_name")], _news,
    ),
    Platform(
        "rss", "Other feed", "📡", "Any other RSS/Atom feed by or about them.",
        "by", [PlatformField("url", "Feed or page address", "https://example.com/feed.xml")], _rss,
    ),
]

_BY_ID = {p.id: p for p in PLATFORMS}


def get_platform(platform_id: str) -> Platform:
    try:
        return _BY_ID[platform_id]
    except KeyError:
        raise ValueError(f"Unknown platform '{platform_id}'") from None
