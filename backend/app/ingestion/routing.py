"""Decides which categories an item belongs to, based on its source's category rules."""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from functools import lru_cache
from typing import Protocol

from sqlalchemy import delete, insert, select
from sqlalchemy.orm import Session

from app.models import CategoryRule, Item, item_categories


class RuleLike(Protocol):
    category_id: int
    include_keywords: list[str]
    exclude_keywords: list[str]


@lru_cache(maxsize=4096)
def _pattern(keyword: str) -> re.Pattern[str]:
    # Whole-word-ish match that also works for keywords like "C++" or "Switch 2".
    # Spaces and hyphens are interchangeable: "open source" matches "open-source" and "open  source",
    # and "zero-day" matches "zero day" or "zeroday".
    body = (
        re.escape(keyword)
        .replace(r"\ ", "\0SPACE\0")
        .replace(r"\-", "\0HYPHEN\0")
        .replace("\0SPACE\0", r"[\s\-]+")
        .replace("\0HYPHEN\0", r"[\s\-]?")
    )
    return re.compile(r"(?<!\w)" + body + r"(?!\w)")


def _clean(keywords: Sequence[str] | None) -> list[str]:
    return [k.strip().casefold() for k in keywords or [] if k and k.strip()]


def rule_matches(include: Sequence[str] | None, exclude: Sequence[str] | None, text: str) -> bool:
    haystack = text.casefold()
    inc = _clean(include)
    if inc and not any(_pattern(k).search(haystack) for k in inc):
        return False
    return not any(_pattern(k).search(haystack) for k in _clean(exclude))


def categories_for(rules: Iterable[RuleLike], text: str) -> set[int]:
    return {r.category_id for r in rules if rule_matches(r.include_keywords, r.exclude_keywords, text)}


def item_text(title: str, excerpt: str) -> str:
    return f"{title}\n{excerpt}"


def reroute_source(db: Session, source_id: int) -> None:
    """Recompute category membership for every item of a source (after its rules change)."""
    rules = list(db.scalars(select(CategoryRule).where(CategoryRule.source_id == source_id)))
    db.execute(
        delete(item_categories).where(
            item_categories.c.item_id.in_(select(Item.id).where(Item.source_id == source_id))
        )
    )
    if not rules:
        return
    rows: list[dict[str, int]] = []
    for item_id, title, excerpt in db.execute(
        select(Item.id, Item.title, Item.excerpt).where(Item.source_id == source_id)
    ):
        for category_id in categories_for(rules, item_text(title, excerpt or "")):
            rows.append({"item_id": item_id, "category_id": category_id})
    if rows:
        db.execute(insert(item_categories), rows)
