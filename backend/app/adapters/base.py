from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, ClassVar, Literal

import httpx

FieldType = Literal["string", "url", "int", "text", "bool", "secret"]
# Shown instead of a stored secret in API responses; sending it back means "keep the saved value".
SECRET_MASK = "••••••••"
_TRUTHY = {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class ConfigField:
    """Describes one config value of a source type. The UI renders a form from these."""

    key: str
    label: str
    type: FieldType = "string"
    required: bool = False
    default: Any = None
    help: str = ""
    placeholder: str = ""
    advanced: bool = False  # tucked away under "Login / advanced" in the UI


@dataclass
class RawItem:
    """An item as produced by an adapter, before storage."""

    guid: str
    url: str
    title: str
    excerpt: str = ""
    image_url: str | None = None
    published_at: datetime | None = None  # naive UTC
    authors: list[str] = field(default_factory=list)


@dataclass
class FetchContext:
    client: httpx.Client
    etag: str | None = None
    last_modified: str | None = None


@dataclass
class FetchResult:
    items: list[RawItem]
    etag: str | None = None
    last_modified: str | None = None
    not_modified: bool = False
    # Values the adapter discovered and wants cached in the source config (e.g. a resolved channel id).
    config_updates: dict[str, Any] = field(default_factory=dict)
    # Avatar of the account being fetched; used as a followed person's photo if they have none.
    profile_image: str | None = None


class SourceAdapter(ABC):
    """A plugin that knows how to fetch one kind of source (RSS, arXiv, YouTube, …)."""

    type_id: ClassVar[str]
    display_name: ClassVar[str]
    description: ClassVar[str] = ""
    config_fields: ClassVar[list[ConfigField]] = []
    # Look up og:image for items without an image (for magazine cards).
    enrich_images: ClassVar[bool] = True

    def validate(self, config: dict[str, Any]) -> dict[str, Any]:
        """Return a normalized config containing only known keys, or raise ValueError."""
        out: dict[str, Any] = {}
        for f in self.config_fields:
            value = config.get(f.key)
            if isinstance(value, str):
                value = value.strip()
            if value in (None, ""):
                if f.required:
                    raise ValueError(f"{f.label} is required")
                if f.default is not None:
                    out[f.key] = f.default
                continue
            if f.type == "bool":
                value = value is True or str(value).strip().lower() in _TRUTHY
            elif f.type == "int":
                try:
                    value = int(value)
                except (TypeError, ValueError):
                    raise ValueError(f"{f.label} must be a whole number") from None
            elif f.type == "url":
                value = str(value)
                if not value.lower().startswith(("http://", "https://")):
                    raise ValueError(f"{f.label} must start with http:// or https://")
            else:
                value = str(value)
            out[f.key] = value
        return out

    @abstractmethod
    def default_name(self, config: dict[str, Any]) -> str: ...

    @abstractmethod
    def fetch(self, config: dict[str, Any], ctx: FetchContext) -> FetchResult: ...
