from __future__ import annotations

import re
import threading
import time
from typing import Any

from app.adapters.base import ConfigField, FetchContext, FetchResult, SourceAdapter
from app.adapters.registry import register
from app.adapters.rss import parse_feed

API_URL = "https://export.arxiv.org/api/query"
_VERSION_RE = re.compile(r"v\d+$")
# arXiv asks API clients to wait ~3 seconds between requests; several arXiv sources refreshing at
# once would otherwise get "429 Too Many Requests".
_MIN_INTERVAL = 3.5
_lock = threading.Lock()
_last_request = 0.0


def _wait_turn() -> None:
    global _last_request
    with _lock:
        delay = _last_request + _MIN_INTERVAL - time.monotonic()
        if delay > 0:
            time.sleep(delay)
        _last_request = time.monotonic()


def build_query(category: str | None, query: str | None) -> str:
    parts: list[str] = []
    if category:
        parts.append(f"cat:{category}")
    if query:
        parts.append(f"({query})" if category else query)
    return " AND ".join(parts)


class ArxivAdapter(SourceAdapter):
    type_id = "arxiv"
    display_name = "arXiv papers"
    description = "Latest research papers from arXiv by category and/or search terms."
    config_fields = [
        ConfigField(
            key="category",
            label="arXiv category",
            placeholder="cs.DC",
            help="e.g. cs.DC (distributed), cs.CR (security), cs.RO (robotics), q-bio.NC (neuroscience).",
        ),
        ConfigField(
            key="query",
            label="Search terms",
            placeholder="abs:UAV OR abs:drone",
            help="Optional arXiv query syntax, combined with the category using AND.",
        ),
        ConfigField(key="max_results", label="Papers per fetch", type="int", default=50),
    ]
    enrich_images = False  # arXiv pages only have a generic logo

    def validate(self, config: dict[str, Any]) -> dict[str, Any]:
        out = super().validate(config)
        if not out.get("category") and not out.get("query"):
            raise ValueError("Provide an arXiv category, search terms, or both")
        out["max_results"] = max(1, min(int(out.get("max_results", 50)), 200))
        return out

    def default_name(self, config: dict[str, Any]) -> str:
        if config.get("category"):
            return f"arXiv {config['category']}"
        return f"arXiv: {config.get('query', '')}"[:200]

    def fetch(self, config: dict[str, Any], ctx: FetchContext) -> FetchResult:
        _wait_turn()
        resp = ctx.client.get(
            API_URL,
            params={
                "search_query": build_query(config.get("category"), config.get("query")),
                "sortBy": "submittedDate",
                "sortOrder": "descending",
                "max_results": config.get("max_results", 50),
            },
        )
        resp.raise_for_status()
        items = parse_feed(resp.content)
        for item in items:
            # Keep the guid stable across paper revisions (…/abs/2411.01234v2 → …/abs/2411.01234).
            item.guid = _VERSION_RE.sub("", item.guid)
        return FetchResult(items=items)


register(ArxivAdapter())
