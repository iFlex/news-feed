from __future__ import annotations

from typing import Any

import feedparser

from app.adapters.base import ConfigField, FetchContext, FetchResult, RawItem, SourceAdapter
from app.adapters.registry import register
from app.adapters.rss import entry_to_item

SEARCH_URL = "https://news.google.com/rss/search"


def clean_news_entry(entry: Any) -> RawItem | None:
    """Google News titles look like 'Headline - Publisher'; split the publisher out."""
    item = entry_to_item(entry)
    if item is None:
        return None
    publisher = ((entry.get("source") or {}).get("title") or "").strip()
    if publisher and item.title.endswith(f" - {publisher}"):
        item.title = item.title[: -len(publisher) - 3].rstrip()
    # The description is just the headline again as a link; show the publisher instead.
    item.excerpt = f"via {publisher}" if publisher else ""
    item.authors = []
    item.image_url = None
    return item


def parse_news_feed(content: bytes | str) -> list[RawItem]:
    parsed = feedparser.parse(content)
    if parsed.get("bozo") and not parsed.entries:
        raise ValueError(f"Could not parse news feed: {parsed.get('bozo_exception')}")
    return [i for e in parsed.entries if (i := clean_news_entry(e)) is not None]


class NewsSearchAdapter(SourceAdapter):
    type_id = "news_search"
    display_name = "News search (Google News)"
    description = "Recent news articles matching a search, e.g. coverage of or interviews with a person."
    config_fields = [
        ConfigField(
            key="query",
            label="Search query",
            required=True,
            placeholder='"Michael Lewis" author',
            help='Use quotes for exact names. Supports operators like OR and -word.',
        ),
        ConfigField(key="language", label="Language", default="en-US", help="e.g. en-US, en-GB, de-DE"),
        ConfigField(key="country", label="Country", default="US", help="Two-letter code, e.g. US, GB, DE"),
    ]
    enrich_images = False  # links are news.google.com redirects

    def default_name(self, config: dict[str, Any]) -> str:
        return f"News: {config['query']}"[:200]

    def fetch(self, config: dict[str, Any], ctx: FetchContext) -> FetchResult:
        language = config.get("language") or "en-US"
        country = (config.get("country") or "US").upper()
        resp = ctx.client.get(
            SEARCH_URL,
            params={
                "q": config["query"],
                "hl": language,
                "gl": country,
                "ceid": f"{country}:{language.split('-')[0]}",
            },
        )
        resp.raise_for_status()
        return FetchResult(items=parse_news_feed(resp.content))


register(NewsSearchAdapter())
