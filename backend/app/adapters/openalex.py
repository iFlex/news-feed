"""Research papers by an author, from OpenAlex (free, no API key)."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from app.adapters.base import ConfigField, FetchContext, FetchResult, RawItem, SourceAdapter
from app.adapters.registry import register
from app.util import strip_html, truncate

API = "https://api.openalex.org"
_ID_RE = re.compile(r"(?:openalex\.org/)?(A\d{5,})$", re.IGNORECASE)
# Not papers: peer-review reports, author responses, errata, front matter.
_SKIP_TYPES = {"peer-review", "erratum", "paratext", "retraction"}
_SKIP_TITLE_RE = re.compile(r"^(author response for|review for|decision letter for|reply to reviewers)", re.IGNORECASE)


def author_id_from_input(value: str) -> str | None:
    match = _ID_RE.search(value.strip())
    return match.group(1).upper() if match else None


def abstract_from_index(index: dict[str, list[int]] | None) -> str:
    """OpenAlex ships abstracts as {word: [positions]}; rebuild the text."""
    if not index:
        return ""
    words: dict[int, str] = {}
    for word, positions in index.items():
        for pos in positions:
            words[pos] = word
    return " ".join(words[i] for i in sorted(words))


def _date(value: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat(value) if value else None
    except ValueError:
        return None


def parse_works(works: list[dict[str, Any]]) -> list[RawItem]:
    items: list[RawItem] = []
    for work in works:
        title = strip_html(work.get("display_name") or work.get("title") or "")
        if not title or work.get("type") in _SKIP_TYPES or _SKIP_TITLE_RE.match(title):
            continue
        location = work.get("primary_location") or {}
        venue = ((location.get("source") or {}).get("display_name")) or ""
        url = work.get("doi") or location.get("landing_page_url") or work.get("id")
        abstract = abstract_from_index(work.get("abstract_inverted_index"))
        meta = " · ".join(p for p in [venue, (work.get("type") or "").replace("-", " ")] if p)
        items.append(
            RawItem(
                guid=work["id"],
                url=url,
                title=title,
                excerpt=truncate(f"{meta}. {abstract}" if abstract else meta),
                published_at=_date(work.get("publication_date")),
                authors=[a["author"]["display_name"] for a in work.get("authorships", []) if a.get("author")][:8],
            )
        )
    return items


class OpenAlexAdapter(SourceAdapter):
    type_id = "papers"
    display_name = "Research papers (OpenAlex)"
    description = "New research papers by an author, across all journals and preprint servers (OpenAlex)."
    config_fields = [
        ConfigField(
            key="author",
            label="Author",
            required=True,
            placeholder="Daniel J. Levitin",
            help="Author name, or an OpenAlex author id (A…) for an exact match.",
        ),
    ]
    enrich_images = False

    def validate(self, config: dict[str, Any]) -> dict[str, Any]:
        out = super().validate(config)
        if author_id := author_id_from_input(out["author"]):
            out["author_id"] = author_id
        return out

    def default_name(self, config: dict[str, Any]) -> str:
        return f"Papers by {config['author']}"[:200]

    def fetch(self, config: dict[str, Any], ctx: FetchContext) -> FetchResult:
        updates: dict[str, Any] = {}
        author_id = config.get("author_id")
        if not author_id:
            resp = ctx.client.get(f"{API}/authors", params={"search": config["author"], "per-page": 1})
            resp.raise_for_status()
            results = resp.json().get("results", [])
            if not results:
                raise ValueError(f"No OpenAlex author found for '{config['author']}'")
            author_id = results[0]["id"].rsplit("/", 1)[-1]
            updates["author_id"] = author_id
        resp = ctx.client.get(
            f"{API}/works",
            params={"filter": f"author.id:{author_id}", "sort": "publication_date:desc", "per-page": 30},
        )
        resp.raise_for_status()
        return FetchResult(items=parse_works(resp.json().get("results", [])), config_updates=updates)


register(OpenAlexAdapter())


class OpenAlexSearchAdapter(SourceAdapter):
    """Papers on a topic (any field), newest first, matched in titles and abstracts."""

    type_id = "papers_search"
    display_name = "Research papers on a topic (OpenAlex)"
    description = "New papers in any field whose title or abstract matches a search."
    config_fields = [
        ConfigField(key="query", label="Search", required=True, placeholder="Lyme disease vaccine"),
        ConfigField(key="max_results", label="Papers per fetch", type="int", default=25),
    ]
    enrich_images = False

    def validate(self, config: dict[str, Any]) -> dict[str, Any]:
        out = super().validate(config)
        out["max_results"] = max(5, min(int(out.get("max_results", 25)), 100))
        return out

    def default_name(self, config: dict[str, Any]) -> str:
        return f"Papers: {config['query']}"[:200]

    def fetch(self, config: dict[str, Any], ctx: FetchContext) -> FetchResult:
        query = config["query"].replace(",", " ")
        resp = ctx.client.get(
            f"{API}/works",
            params={"filter": f"title_and_abstract.search:{query}", "sort": "publication_date:desc",
                    "per-page": config.get("max_results", 25)},
        )
        resp.raise_for_status()
        return FetchResult(items=parse_works(resp.json().get("results", [])))


register(OpenAlexSearchAdapter())
