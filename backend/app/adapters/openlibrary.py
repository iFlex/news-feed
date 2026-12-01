"""New books by an author, from Open Library (free, no API key)."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from app.adapters.base import ConfigField, FetchContext, FetchResult, RawItem, SourceAdapter
from app.adapters.registry import register
from app.http import get_with_retry
from app.util import normalize_name, utcnow

SEARCH_URL = "https://openlibrary.org/search.json"
AUTHOR_KEY_RE = re.compile(r"^OL\d+A$")
MAX_BOOKS = 25


def _title_key(title: str) -> str:
    # Editions and subtitles vary ("Successful Aging" vs "Successful Aging: A Neuroscientist…").
    return normalize_name(re.split(r"[:(]", title, maxsplit=1)[0])


def parse_books(docs: list[dict[str, Any]], now: datetime | None = None) -> list[RawItem]:
    """Newest first; one item per distinct title.

    Recent books (this year or later) get no publish date, so they show up as new when first seen;
    older ones are dated January 1st of their first publication year.
    """
    now = now or utcnow()
    seen: set[str] = set()
    items: list[RawItem] = []
    for doc in docs:
        title = (doc.get("title") or "").strip()
        year = doc.get("first_publish_year")
        key = doc.get("key")
        if not title or not year or not key:
            continue
        title_key = _title_key(title)
        if title_key in seen:
            continue
        seen.add(title_key)
        subtitle = (doc.get("subtitle") or "").strip()
        publisher = (doc.get("publisher") or [""])[0]
        items.append(
            RawItem(
                guid=f"openlibrary:{key}",
                url=f"https://openlibrary.org{key}",
                title=f"{title}: {subtitle}" if subtitle else title,
                excerpt=" · ".join(p for p in ["Book", f"first published {year}", publisher] if p),
                image_url=f"https://covers.openlibrary.org/b/id/{doc['cover_i']}-L.jpg" if doc.get("cover_i") else None,
                published_at=None if year >= now.year else datetime(year, 1, 1),
                authors=list(doc.get("author_name") or [])[:5],
            )
        )
        if len(items) >= MAX_BOOKS:
            break
    return items


class OpenLibraryAdapter(SourceAdapter):
    type_id = "books"
    display_name = "Books (Open Library)"
    description = "New books by an author, from Open Library."
    config_fields = [
        ConfigField(
            key="author",
            label="Author",
            required=True,
            placeholder="Daniel Levitin",
            help="Author name, or an Open Library author id (e.g. OL1234567A) for an exact match.",
        )
    ]
    enrich_images = False

    def default_name(self, config: dict[str, Any]) -> str:
        return f"Books by {config['author']}"[:200]

    def fetch(self, config: dict[str, Any], ctx: FetchContext) -> FetchResult:
        author = config["author"].strip()
        params: dict[str, Any] = {
            "sort": "new",
            "limit": 60,
            "fields": "key,title,subtitle,first_publish_year,author_name,cover_i,publisher",
        }
        params["author_key" if AUTHOR_KEY_RE.match(author) else "author"] = author
        resp = get_with_retry(ctx.client, SEARCH_URL, params=params)  # Open Library is often slow
        resp.raise_for_status()
        return FetchResult(items=parse_books(resp.json().get("docs", [])))


register(OpenLibraryAdapter())
