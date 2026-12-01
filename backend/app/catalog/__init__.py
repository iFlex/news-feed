"""Curated source catalog (Sources → Catalog in the UI)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from app.adapters import get_adapter
from app.util import canonicalize_url

CATALOG_FILE = Path(__file__).with_name("catalog.yaml")


@dataclass(frozen=True)
class CatalogEntry:
    id: str
    group: str
    name: str
    type: str
    config: dict[str, Any]
    description: str = ""
    categories: list[str] = field(default_factory=list)
    paywalled: bool = False
    refresh_minutes: int | None = None


@dataclass(frozen=True)
class PackItem:
    entry: CatalogEntry
    include: list[str] = field(default_factory=list)  # narrows a broad feed to the pack's topic


@dataclass(frozen=True)
class Pack:
    id: str
    name: str
    description: str
    category_name: str
    category_color: str
    category_icon: str
    items: list[PackItem]


def source_key(type_id: str, config: dict[str, Any]) -> tuple[str, ...]:
    """Identity of a source, used to tell whether a catalog entry is already added."""
    if type_id == "rss":
        return ("rss", canonicalize_url(str(config.get("url", ""))).lower())
    if type_id == "arxiv":
        return ("arxiv", str(config.get("category") or "").lower(), str(config.get("query") or "").strip().lower())
    if type_id == "youtube":
        return ("youtube", str(config.get("channel") or "").strip().lower())
    if type_id == "bluesky":
        return ("bluesky", str(config.get("handle") or "").lower())
    return (type_id, json.dumps(config, sort_keys=True))


def _slug(text: str) -> str:
    return "".join(ch if ch.isalnum() else "-" for ch in text.lower()).strip("-")


@lru_cache(maxsize=1)
def load_catalog(path: Path = CATALOG_FILE) -> tuple[list[str], list[CatalogEntry]]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    groups = list(data.get("groups", []))
    entries: list[CatalogEntry] = []
    seen: set[str] = set()
    for spec in data.get("entries", []):
        config = get_adapter(spec["type"]).validate(spec.get("config", {}))
        entry_id = _slug(spec["name"])
        if entry_id in seen:
            raise ValueError(f"Duplicate catalog entry: {spec['name']}")
        seen.add(entry_id)
        if spec["group"] not in groups:
            groups.append(spec["group"])
        entries.append(
            CatalogEntry(
                id=entry_id,
                group=spec["group"],
                name=spec["name"],
                type=spec["type"],
                config=config,
                description=spec.get("description", ""),
                categories=list(spec.get("categories", [])),
                paywalled=bool(spec.get("paywalled", False)),
                refresh_minutes=spec.get("refresh_minutes") or (120 if spec["type"] == "github" else None),
            )
        )
    return groups, entries


@lru_cache(maxsize=1)
def load_packs(path: Path = CATALOG_FILE) -> list[Pack]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    by_name = {e.name: e for e in load_catalog(path)[1]}
    packs: list[Pack] = []
    for spec in data.get("packs", []) or []:
        items: list[PackItem] = []
        for item in spec.get("entries", []):
            name, include = (item, []) if isinstance(item, str) else (item["name"], list(item.get("include", [])))
            if name not in by_name:
                raise ValueError(f"Pack '{spec['id']}' refers to unknown catalog entry '{name}'")
            items.append(PackItem(by_name[name], include))
        category = spec["category"]
        packs.append(
            Pack(
                id=spec["id"],
                name=spec["name"],
                description=spec.get("description", ""),
                category_name=category["name"],
                category_color=category.get("color", "#6366f1"),
                category_icon=category.get("icon", ""),
                items=items,
            )
        )
    return packs
