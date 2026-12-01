"""A person's areas of interest (People Map bubbles).

Areas reuse categories. They are *derived* from the categories of the items a person
published ("by" links), and can be adjusted per person with overrides stored in
`person_areas`: origin "manual" adds an area, origin "hidden" suppresses a derived one.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import ItemPerson, PersonArea, item_categories

# A category becomes a derived area when it's the person's top category, holds at least
# this share of their categorized posts, or at least this many posts.
DERIVED_MIN_SHARE = 0.15
DERIVED_MIN_COUNT = 10


@dataclass
class AreaInfo:
    category_id: int
    origin: str  # derived | manual
    count: int
    share: float


@dataclass
class PersonAreas:
    areas: list[AreaInfo]
    hidden: list[int]


def _category_counts(db: Session, person_ids: Iterable[int] | None) -> dict[int, dict[int, int]]:
    stmt = (
        select(ItemPerson.person_id, item_categories.c.category_id, func.count())
        .join(item_categories, item_categories.c.item_id == ItemPerson.item_id)
        .where(ItemPerson.relation == "by")
        .group_by(ItemPerson.person_id, item_categories.c.category_id)
    )
    if person_ids is not None:
        stmt = stmt.where(ItemPerson.person_id.in_(list(person_ids)))
    out: dict[int, dict[int, int]] = {}
    for person_id, category_id, n in db.execute(stmt):
        out.setdefault(person_id, {})[category_id] = int(n)
    return out


def _overrides(db: Session, person_ids: Iterable[int] | None) -> dict[int, dict[int, str]]:
    stmt = select(PersonArea.person_id, PersonArea.category_id, PersonArea.origin)
    if person_ids is not None:
        stmt = stmt.where(PersonArea.person_id.in_(list(person_ids)))
    out: dict[int, dict[int, str]] = {}
    for person_id, category_id, origin in db.execute(stmt):
        out.setdefault(person_id, {})[category_id] = origin
    return out


def derive_areas(counts: dict[int, int], overrides: dict[int, str]) -> PersonAreas:
    total = sum(counts.values())
    top = max(counts, key=lambda c: (counts[c], -c)) if counts else None
    areas: list[AreaInfo] = []
    for category_id, n in counts.items():
        origin = overrides.get(category_id)
        if origin == "hidden":
            continue
        share = n / total if total else 0.0
        if origin == "manual" or category_id == top or share >= DERIVED_MIN_SHARE or n >= DERIVED_MIN_COUNT:
            areas.append(AreaInfo(category_id, "manual" if origin == "manual" else "derived", n, share))
    for category_id, origin in overrides.items():
        if origin == "manual" and category_id not in counts:
            areas.append(AreaInfo(category_id, "manual", 0, 0.0))
    areas.sort(key=lambda a: (-a.count, a.category_id))
    hidden = sorted(c for c, origin in overrides.items() if origin == "hidden")
    return PersonAreas(areas, hidden)


def compute_areas(db: Session, person_ids: Iterable[int] | None = None) -> dict[int, PersonAreas]:
    ids = list(person_ids) if person_ids is not None else None
    counts = _category_counts(db, ids)
    overrides = _overrides(db, ids)
    return {pid: derive_areas(counts.get(pid, {}), overrides.get(pid, {})) for pid in set(counts) | set(overrides)}
