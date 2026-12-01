"""Discover new GitHub repositories early: recently created repos that are gaining stars fast."""

from __future__ import annotations

import threading
import time
from datetime import datetime, timedelta
from typing import Any

from app.adapters.base import ConfigField, FetchContext, FetchResult, RawItem, SourceAdapter
from app.adapters.registry import register
from app.util import truncate, utcnow

SEARCH_URL = "https://api.github.com/search/repositories"
# Unauthenticated search allows ~10 requests/minute; space them out so many GitHub sources
# refreshing at once don't trip the limit.
_MIN_INTERVAL = 6.5
_lock = threading.Lock()
_last_request = 0.0


def _wait_turn() -> None:
    global _last_request
    with _lock:
        delay = _last_request + _MIN_INTERVAL - time.monotonic()
        if delay > 0:
            time.sleep(delay)
        _last_request = time.monotonic()


def build_query(config: dict[str, Any], now: datetime | None = None) -> str:
    since = (now or utcnow()) - timedelta(days=config.get("created_within_days", 7))
    parts = [f"created:>{since:%Y-%m-%d}", f"stars:>={config.get('min_stars', 100)}"]
    if config.get("query"):
        parts.append(config["query"])
    if config.get("language"):
        parts.append(f"language:{config['language']}")
    for topic in (config.get("topic") or "").split(","):
        if topic.strip():
            parts.append(f"topic:{topic.strip()}")
    return " ".join(parts)


def _date(value: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).replace(tzinfo=None) if value else None
    except ValueError:
        return None


def parse_repos(items: list[dict[str, Any]]) -> list[RawItem]:
    out: list[RawItem] = []
    for repo in items:
        name = repo["full_name"]
        stars = repo.get("stargazers_count", 0)
        created = _date(repo.get("created_at"))
        meta = [f"★ {stars:,} when spotted"] + ([f"created {created:%b %d}"] if created else [])
        if repo.get("language"):
            meta.append(repo["language"])
        if repo.get("topics"):
            meta.append(", ".join(repo["topics"][:5]))
        description = (repo.get("description") or "").strip()
        out.append(
            RawItem(
                guid=f"github:{name.lower()}",
                url=repo["html_url"],
                title=f"{name}: {truncate(description, 110)}" if description else name,
                excerpt=" · ".join(meta) + (f". {description}" if description else ""),
                # GitHub's social preview card: repo name, description and stats.
                image_url=f"https://opengraph.githubassets.com/1/{name}",
                # Dated by when we first spot it (not repo creation), so a newly rising repo surfaces at the top.
                published_at=None,
                authors=[repo.get("owner", {}).get("login", "")] if repo.get("owner") else [],
            )
        )
    return out


class GitHubRisingAdapter(SourceAdapter):
    type_id = "github"
    display_name = "GitHub: rising new repositories"
    description = (
        "Recently created repositories that are quickly gaining stars, to spot interesting projects early. "
        "Narrow it with keywords, a language or topics."
    )
    config_fields = [
        ConfigField(key="query", label="Keywords", placeholder="emulator", help="Optional. Matched against name, description and README."),
        ConfigField(key="language", label="Language", placeholder="Rust", help="Optional, e.g. Rust, Go, Python, TypeScript."),
        ConfigField(key="topic", label="Topics", placeholder="kubernetes, observability", help="Optional, comma-separated GitHub topics (all must match)."),
        ConfigField(key="created_within_days", label="Created within (days)", type="int", default=7),
        ConfigField(key="min_stars", label="Minimum stars", type="int", default=100),
        ConfigField(key="max_results", label="Repositories per fetch", type="int", default=30),
        ConfigField(
            key="token",
            label="GitHub token",
            type="secret",
            advanced=True,
            help="Optional personal access token (no scopes needed). Raises GitHub's rate limit if you add many GitHub sources.",
        ),
    ]
    enrich_images = False

    def validate(self, config: dict[str, Any]) -> dict[str, Any]:
        out = super().validate(config)
        out["created_within_days"] = max(1, min(int(out.get("created_within_days", 7)), 365))
        out["min_stars"] = max(0, int(out.get("min_stars", 100)))
        out["max_results"] = max(5, min(int(out.get("max_results", 30)), 100))
        return out

    def default_name(self, config: dict[str, Any]) -> str:
        focus = config.get("query") or config.get("topic") or config.get("language")
        return f"GitHub rising: {focus}"[:200] if focus else "GitHub rising: all"

    def fetch(self, config: dict[str, Any], ctx: FetchContext) -> FetchResult:
        headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
        if config.get("token"):
            headers["Authorization"] = f"Bearer {config['token']}"
        else:
            _wait_turn()
        resp = ctx.client.get(
            SEARCH_URL,
            params={"q": build_query(config), "sort": "stars", "order": "desc", "per_page": config.get("max_results", 30)},
            headers=headers,
        )
        if resp.status_code == 403 and resp.headers.get("x-ratelimit-remaining") == "0":
            raise RuntimeError("GitHub rate limit reached; it resets within a minute (add a token for more headroom)")
        resp.raise_for_status()
        return FetchResult(items=parse_repos(resp.json().get("items", [])))


register(GitHubRisingAdapter())
