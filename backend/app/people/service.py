"""People logic: creating identities and linking items to followed people."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import delete, insert, select, update
from sqlalchemy.orm import Session

from app.adapters import get_adapter
from app.ingestion.routing import item_text, reroute_source, rule_matches
from app.models import Author, Category, CategoryRule, Identity, Item, ItemAuthor, ItemPerson, Person, Source
from app.people.platforms import Built, get_platform
from app.util import clean_keywords, normalize_name

DEFAULT_PERSON_REFRESH_MINUTES = 60


# ── Linking items to people ───────────────────────────────────────────────────


def _passes(identity: Identity, text: str) -> bool:
    return rule_matches(identity.include_keywords, identity.exclude_keywords, text)


class _LinkCollector:
    """Collects one link per (item, person), preferring 'by' over 'about'."""

    def __init__(self) -> None:
        self.rows: dict[tuple[int, int], dict[str, Any]] = {}

    def add(self, item_id: int, identity: Identity, text: str) -> None:
        if not _passes(identity, text):
            return
        key = (item_id, identity.person_id)
        current = self.rows.get(key)
        if current is None or (current["relation"] != "by" and identity.relation == "by"):
            self.rows[key] = {
                "item_id": item_id,
                "person_id": identity.person_id,
                "relation": identity.relation,
                "identity_id": identity.id,
            }

    def values(self) -> list[dict[str, Any]]:
        return list(self.rows.values())


@dataclass
class PeopleMatcher:
    """Used during ingestion to link freshly stored items to followed people."""

    source_identity: Identity | None = None
    author_identities: dict[str, list[Identity]] = field(default_factory=dict)

    @classmethod
    def load(cls, db: Session, source_id: int) -> PeopleMatcher:
        by_author: dict[str, list[Identity]] = {}
        for identity in db.scalars(select(Identity).where(Identity.author_name.is_not(None))):
            by_author.setdefault(normalize_name(identity.author_name or ""), []).append(identity)
        source_identity = db.scalar(select(Identity).where(Identity.source_id == source_id))
        return cls(source_identity, by_author)

    def person_for_author(self, normalized: str) -> int | None:
        identities = self.author_identities.get(normalized)
        return identities[0].person_id if identities else None

    def links(self, item_id: int, text: str, author_names: Iterable[str]) -> list[dict[str, Any]]:
        collector = _LinkCollector()
        if self.source_identity is not None:
            collector.add(item_id, self.source_identity, text)
        for name in author_names:
            for identity in self.author_identities.get(normalize_name(name), []):
                collector.add(item_id, identity, text)
        return collector.values()


def relink_person(db: Session, person_id: int) -> None:
    """Recompute all item links for a person (after identities or filters change)."""
    db.flush()
    db.execute(delete(ItemPerson).where(ItemPerson.person_id == person_id))
    db.execute(update(Author).where(Author.person_id == person_id).values(person_id=None))

    collector = _LinkCollector()
    for identity in db.scalars(select(Identity).where(Identity.person_id == person_id)):
        if identity.source_id is not None:
            rows = db.execute(select(Item.id, Item.title, Item.excerpt).where(Item.source_id == identity.source_id))
            for item_id, title, excerpt in rows:
                collector.add(item_id, identity, item_text(title, excerpt or ""))
        if identity.author_name:
            normalized = normalize_name(identity.author_name)
            db.execute(update(Author).where(Author.normalized == normalized).values(person_id=person_id))
            rows = db.execute(
                select(Item.id, Item.title, Item.excerpt)
                .join(ItemAuthor, ItemAuthor.item_id == Item.id)
                .join(Author, Author.id == ItemAuthor.author_id)
                .where(Author.normalized == normalized)
            )
            for item_id, title, excerpt in rows:
                collector.add(item_id, identity, item_text(title, excerpt or ""))

    if values := collector.values():
        db.execute(insert(ItemPerson), values)


# ── Identities ────────────────────────────────────────────────────────────────


def _clean_values(values: dict[str, Any]) -> dict[str, str]:
    return {k: str(v).strip() for k, v in values.items() if v is not None and str(v).strip()}


def _resolve_feed(built: Built) -> Built:
    """For page addresses (homepage, author page): find the actual feed behind them."""
    from app.discovery import DiscoveryError, discover  # local import: network helpers
    from app.http import make_client

    try:
        with make_client() as client:
            candidates = discover(client, built.config["url"])
    except DiscoveryError as exc:
        raise ValueError(str(exc)) from None
    best = candidates[0]
    return Built(best.type, dict(best.config))


def _apply_platform(identity: Identity, person: Person, refresh_minutes: int | None, rebuild: bool = True) -> None:
    """(Re)build the identity's source or author match from its platform values.

    With rebuild=False (values unchanged) only cheap settings are synced, so no network lookups happen.
    Raises ValueError for invalid input.
    """
    if not rebuild and identity.source is not None:
        identity.source.relation = identity.relation
        if refresh_minutes:
            identity.source.refresh_minutes = refresh_minutes
        return
    platform = get_platform(identity.platform)
    built = platform.build(identity.values or {}, person.name)
    if built.discover:
        built = _resolve_feed(built)
    if built.adapter_type is None:
        identity.author_name = built.author_name
        identity.source = None  # delete-orphan removes a previous source
        return

    config = get_adapter(built.adapter_type).validate(built.config)
    identity.author_name = None
    source = identity.source
    if source is None or source.type != built.adapter_type:
        identity.source = Source(
            type=built.adapter_type,
            name=f"{person.name} · {platform.label}"[:200],
            config=config,
            person_id=person.id,
            relation=identity.relation,
            refresh_minutes=refresh_minutes or DEFAULT_PERSON_REFRESH_MINUTES,
        )
        return
    if source.config != config:
        source.config = config
        source.etag = None
        source.last_modified = None
        source.error_count = 0
        source.last_error = None
    source.relation = identity.relation
    if refresh_minutes:
        source.refresh_minutes = refresh_minutes


def _set_categories(db: Session, identity: Identity, category_ids: list[int]) -> None:
    """File the identity's posts under categories (via its source's category rules)."""
    source = identity.source
    if source is None:
        return
    wanted = list(dict.fromkeys(category_ids))
    if [r.category_id for r in source.rules] == wanted:
        return
    if wanted:
        found = set(db.scalars(select(Category.id).where(Category.id.in_(wanted))))
        if missing := set(wanted) - found:
            raise ValueError(f"Unknown category ids: {sorted(missing)}")
    source.rules.clear()
    db.flush()
    source.rules.extend(CategoryRule(category_id=c) for c in wanted)
    db.flush()
    reroute_source(db, source.id)


def create_identity(
    db: Session,
    person: Person,
    platform_id: str,
    values: dict[str, Any],
    relation: str | None = None,
    include_keywords: list[str] | None = None,
    exclude_keywords: list[str] | None = None,
    refresh_minutes: int | None = None,
    category_ids: list[int] | None = None,
) -> Identity:
    platform = get_platform(platform_id)
    identity = Identity(
        person_id=person.id,
        platform=platform.id,
        relation=relation or platform.relation,
        values=_clean_values(values),
        include_keywords=clean_keywords(include_keywords),
        exclude_keywords=clean_keywords(exclude_keywords),
    )
    _apply_platform(identity, person, refresh_minutes)
    person.identities.append(identity)
    db.flush()
    if category_ids:
        _set_categories(db, identity, category_ids)
    return identity


def update_identity(
    db: Session,
    identity: Identity,
    values: dict[str, Any] | None = None,
    relation: str | None = None,
    include_keywords: list[str] | None = None,
    exclude_keywords: list[str] | None = None,
    refresh_minutes: int | None = None,
    category_ids: list[int] | None = None,
) -> bool:
    """Apply changes. Returns True when the underlying source changed and should be re-fetched."""
    old_config = dict(identity.source.config) if identity.source else None
    old_source = identity.source
    rebuild = False
    if values is not None and _clean_values(values) != (identity.values or {}):
        identity.values = _clean_values(values)
        rebuild = True
    if relation is not None:
        identity.relation = relation
    if include_keywords is not None:
        identity.include_keywords = clean_keywords(include_keywords)
    if exclude_keywords is not None:
        identity.exclude_keywords = clean_keywords(exclude_keywords)
    _apply_platform(identity, identity.person, refresh_minutes, rebuild=rebuild)
    if category_ids is not None:
        db.flush()
        _set_categories(db, identity, category_ids)
    source = identity.source
    return source is not None and (source is not old_source or source.config != old_config)
