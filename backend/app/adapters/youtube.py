from __future__ import annotations

import re
from typing import Any

from app.adapters.base import ConfigField, FetchContext, FetchResult, SourceAdapter
from app.adapters.registry import register
from app.adapters.rss import parse_feed

FEED_URL = "https://www.youtube.com/feeds/videos.xml"
_CHANNEL_ID_RE = re.compile(r"^UC[\w-]{22}$")
_CHANNEL_URL_RE = re.compile(r"youtube\.com/channel/(UC[\w-]{22})")
_PAGE_ID_RES = [
    re.compile(r'<link rel="canonical" href="https://www\.youtube\.com/channel/(UC[\w-]{22})"'),
    re.compile(r'"externalId":"(UC[\w-]{22})"'),
    re.compile(r'"channelId":"(UC[\w-]{22})"'),
]
# Skip the EU cookie-consent interstitial when resolving @handles.
_CONSENT_COOKIES = {"SOCS": "CAI", "CONSENT": "YES+1"}


def channel_id_from_input(value: str) -> str | None:
    """Return the channel id if the input already contains one (id or /channel/ URL)."""
    value = value.strip()
    if _CHANNEL_ID_RE.match(value):
        return value
    match = _CHANNEL_URL_RE.search(value)
    return match.group(1) if match else None


def channel_page_url(value: str) -> str:
    value = value.strip()
    if value.startswith(("http://", "https://")):
        return value
    handle = value if value.startswith("@") else f"@{value}"
    return f"https://www.youtube.com/{handle}"


def extract_channel_id(page_html: str) -> str | None:
    for pattern in _PAGE_ID_RES:
        match = pattern.search(page_html)
        if match:
            return match.group(1)
    return None


class YouTubeAdapter(SourceAdapter):
    type_id = "youtube"
    display_name = "YouTube channel"
    description = "New uploads from a YouTube channel."
    config_fields = [
        ConfigField(
            key="channel",
            label="Channel",
            required=True,
            placeholder="https://www.youtube.com/@veritasium",
            help="Channel URL, @handle, or channel id (UC…).",
        )
    ]

    def validate(self, config: dict[str, Any]) -> dict[str, Any]:
        out = super().validate(config)
        if channel_id := channel_id_from_input(out["channel"]):
            out["channel_id"] = channel_id
        return out

    def default_name(self, config: dict[str, Any]) -> str:
        return f"YouTube {config['channel']}"[:200]

    def _resolve(self, config: dict[str, Any], ctx: FetchContext) -> str:
        resp = ctx.client.get(channel_page_url(config["channel"]), cookies=_CONSENT_COOKIES)
        resp.raise_for_status()
        channel_id = extract_channel_id(resp.text)
        if not channel_id:
            raise ValueError("Couldn't find the channel id on the channel page; enter the UC… id instead")
        return channel_id

    def fetch(self, config: dict[str, Any], ctx: FetchContext) -> FetchResult:
        updates: dict[str, Any] = {}
        channel_id = config.get("channel_id")
        if not channel_id:
            channel_id = self._resolve(config, ctx)
            updates["channel_id"] = channel_id
        resp = ctx.client.get(FEED_URL, params={"channel_id": channel_id})
        resp.raise_for_status()
        return FetchResult(items=parse_feed(resp.content), config_updates=updates)


register(YouTubeAdapter())
