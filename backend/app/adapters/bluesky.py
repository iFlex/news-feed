from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

from app.adapters.base import ConfigField, FetchContext, FetchResult, RawItem, SourceAdapter
from app.adapters.registry import register
from app.util import truncate

API_URL = "https://public.api.bsky.app/xrpc/app.bsky.feed.getAuthorFeed"
_PROFILE_URL_RE = re.compile(r"bsky\.app/profile/([^/?#]+)")


def normalize_handle(value: str) -> str:
    value = value.strip()
    if match := _PROFILE_URL_RE.search(value):
        value = match.group(1)
    return value.lstrip("@")


def _parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed
    return parsed.astimezone(UTC).replace(tzinfo=None)


def _embed_image(embed: dict[str, Any] | None) -> str | None:
    if not embed:
        return None
    kind = embed.get("$type", "")
    if kind.startswith("app.bsky.embed.images"):
        images = embed.get("images") or []
        return images[0].get("thumb") if images else None
    if kind.startswith("app.bsky.embed.external"):
        return (embed.get("external") or {}).get("thumb")
    if kind.startswith("app.bsky.embed.video"):
        return embed.get("thumbnail")
    if kind.startswith("app.bsky.embed.recordWithMedia"):
        return _embed_image(embed.get("media"))
    return None


def _title(text: str) -> str:
    first_line = text.strip().splitlines()[0] if text.strip() else ""
    return truncate(first_line, 140) or "(post)"


def parse_author_feed(data: dict[str, Any], include_reposts: bool = False) -> tuple[list[RawItem], str | None]:
    """Convert a getAuthorFeed response into items. Returns (items, avatar_of_feed_owner)."""
    items: list[RawItem] = []
    avatar: str | None = None
    for entry in data.get("feed", []):
        post = entry.get("post") or {}
        is_repost = (entry.get("reason") or {}).get("$type", "").endswith("reasonRepost")
        author = post.get("author") or {}
        if not is_repost and avatar is None:
            avatar = author.get("avatar")
        if is_repost and not include_reposts:
            continue
        uri = post.get("uri", "")
        handle = author.get("handle", "")
        if not uri or not handle:
            continue
        record = post.get("record") or {}
        text = record.get("text") or ""
        items.append(
            RawItem(
                guid=uri,
                url=f"https://bsky.app/profile/{handle}/post/{uri.rsplit('/', 1)[-1]}",
                title=_title(text),
                excerpt=truncate(text.strip(), 600),
                image_url=_embed_image(post.get("embed")),
                published_at=_parse_time(record.get("createdAt") or post.get("indexedAt")),
                authors=[author.get("displayName") or handle],
            )
        )
    return items, avatar


class BlueskyAdapter(SourceAdapter):
    type_id = "bluesky"
    display_name = "Bluesky account"
    description = "Posts from a Bluesky account (public API, no login needed)."
    config_fields = [
        ConfigField(key="handle", label="Handle", required=True, placeholder="name.bsky.social"),
        ConfigField(key="include_replies", label="Include replies", type="bool", default=False),
        ConfigField(key="include_reposts", label="Include reposts", type="bool", default=False),
    ]
    enrich_images = False

    def validate(self, config: dict[str, Any]) -> dict[str, Any]:
        out = super().validate(config)
        out["handle"] = normalize_handle(out["handle"])
        if not out["handle"]:
            raise ValueError("Handle is required")
        return out

    def default_name(self, config: dict[str, Any]) -> str:
        return f"Bluesky @{config['handle']}"

    def fetch(self, config: dict[str, Any], ctx: FetchContext) -> FetchResult:
        resp = ctx.client.get(
            API_URL,
            params={
                "actor": config["handle"],
                "limit": 50,
                "filter": "posts_with_replies" if config.get("include_replies") else "posts_no_replies",
            },
        )
        resp.raise_for_status()
        items, avatar = parse_author_feed(resp.json(), bool(config.get("include_reposts")))
        return FetchResult(items=items, profile_image=avatar)


register(BlueskyAdapter())
