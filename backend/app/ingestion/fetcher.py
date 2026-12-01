"""Fetch one source: run its adapter, store new items, resolve authors, route to categories."""

from __future__ import annotations

import logging
import threading
from datetime import datetime

import httpx
from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from app.adapters import get_adapter
from app.adapters.base import FetchContext, RawItem
from app.config import settings
from app.db import SessionLocal
from app import alerts
from app.ingestion.enrich import find_preview_image
from app.ingestion.routing import categories_for, item_text
from app.models import Author, Item, ItemAuthor, ItemPerson, Person, Source, StoryLink, item_categories
from app.people.service import PeopleMatcher
from app.tracked import StoryMatcher
from app.dedup import DedupIndex, attach
from app.ranking import Scorer, rank_at, rescore_items
from app.util import canonicalize_url, normalize_name, utcnow

log = logging.getLogger(__name__)

# SQLite allows a single writer; serialize ingestion writes so concurrent fetches
# don't race on author creation. Network I/O happens outside this lock.
WRITE_LOCK = threading.Lock()


def _get_or_create_author(db: Session, name: str, cache: dict[str, Author], matcher: PeopleMatcher) -> Author:
    key = normalize_name(name)[:300]
    if key in cache:
        return cache[key]
    author = db.scalar(select(Author).where(Author.normalized == key))
    if author is None:
        author = Author(name=name[:300], normalized=key, person_id=matcher.person_for_author(key))
        db.add(author)
        db.flush()
    cache[key] = author
    return author


def store_items(db: Session, source: Source, raw_items: list[RawItem], now: datetime) -> list[Item]:
    """Insert items not yet stored for this source. Caller commits."""
    unique: dict[str, RawItem] = {}
    for raw in raw_items:
        unique.setdefault(raw.guid[:1000], raw)
    if not unique:
        return []

    existing: set[str] = set()
    guids = list(unique)
    for i in range(0, len(guids), 500):
        chunk = guids[i : i + 500]
        existing.update(db.scalars(select(Item.guid).where(Item.source_id == source.id, Item.guid.in_(chunk))))

    rules = list(source.rules)
    matcher = PeopleMatcher.load(db, source.id)
    scorer = Scorer.load(db)
    # Merge against items dated near these items (papers and books can be months old).
    dates = [min(r.published_at, now) if r.published_at else now for r in unique.values()]
    stories = DedupIndex.load(db, min(dates), max(dates))
    followed = StoryMatcher.load(db)
    grown_stories: set[int] = set()
    author_cache: dict[str, Author] = {}
    created: list[Item] = []

    for guid, raw in unique.items():
        if guid in existing:
            continue
        published = raw.published_at
        # Never let a future-dated item pin itself to the top of the feed.
        sort_at = min(published, now) if published else now
        score = scorer.score(source.priority, item_text(raw.title, raw.excerpt)).total
        item = Item(
            source_id=source.id,
            guid=guid,
            url=raw.url,
            canonical_url=canonicalize_url(raw.url),
            title=raw.title[:1000],
            excerpt=raw.excerpt,
            image_url=raw.image_url,
            published_at=published,
            fetched_at=now,
            sort_at=sort_at,
            score=score,
            rank_at=rank_at(sort_at, score),
        )
        db.add(item)
        db.flush()

        seen_authors: set[int] = set()
        for name in raw.authors:
            name = name.strip()
            if not name:
                continue
            author = _get_or_create_author(db, name, author_cache, matcher)
            if author.id in seen_authors:
                continue
            seen_authors.add(author.id)
            db.add(
                ItemAuthor(item_id=item.id, author_id=author.id, position=len(seen_authors), relation=source.relation)
            )

        text = item_text(raw.title, raw.excerpt)
        category_ids = categories_for(rules, text)
        if category_ids:
            db.execute(insert(item_categories), [{"item_id": item.id, "category_id": c} for c in category_ids])
        for link in matcher.links(item.id, text, raw.authors):
            db.add(ItemPerson(**link))
        story_links = followed.links(item.id, source.type, raw.title, raw.excerpt)
        if story_links:
            db.execute(insert(StoryLink), story_links)
        if (primary_id := attach(db, stories, item, source)) is not None:
            grown_stories.add(primary_id)
        created.append(item)

    if grown_stories:
        db.flush()
        rescore_items(db, grown_stories)  # "covered by N sources" bonus
    return created


def fetch_source(source_id: int, client: httpx.Client) -> int:
    """Fetch a source and store new items. Returns the number of new items."""
    with SessionLocal() as db:
        source = db.get(Source, source_id)
        if source is None:
            return 0
        now = utcnow()
        try:
            adapter = get_adapter(source.type)
            result = adapter.fetch(source.config or {}, FetchContext(client, source.etag, source.last_modified))
        except Exception as exc:  # noqa: BLE001 — a broken source must never break the fetcher
            log.warning("fetch failed for source %s (%s): %s", source.id, source.name, exc)
            with WRITE_LOCK:
                source.last_fetched_at = now
                source.last_error = f"{type(exc).__name__}: {exc}"[:1000]
                source.error_count += 1
                db.commit()
            return 0

        first_fetch = source.last_success_at is None  # its backlog shouldn't trigger alerts
        with WRITE_LOCK:
            new_items: list[Item] = []
            if not result.not_modified:
                new_items = store_items(db, source, result.items, now)
                source.etag = result.etag
                source.last_modified = result.last_modified
            if result.config_updates:
                source.config = {**(source.config or {}), **result.config_updates}
            if result.profile_image and source.person_id:
                person = db.get(Person, source.person_id)
                if person is not None and not person.photo_url:
                    person.photo_url = result.profile_image
            source.last_fetched_at = now
            source.last_success_at = now
            source.last_error = None
            source.error_count = 0
            db.commit()

        log.info("fetched source %s (%s): %d new items", source.id, source.name, len(new_items))

        if new_items and not first_fetch:
            _raise_alerts(db, new_items, client)

        if adapter.enrich_images:
            missing = [i for i in new_items if not i.image_url][: settings.max_image_lookups_per_fetch]
            found = {i.id: img for i in missing if (img := find_preview_image(client, i.url))}
            if found:
                with WRITE_LOCK:
                    for item in missing:
                        if item.id in found:
                            item.image_url = found[item.id]
                    db.commit()

        return len(new_items)


def _raise_alerts(db: Session, new_items: list[Item], client: httpx.Client) -> None:
    """Create inbox notifications and deliver them; never lets a failure break fetching."""
    try:
        with WRITE_LOCK:
            created = alerts.create_notifications(db, new_items)
            db.commit()
        if created:
            alerts.dispatch(db, [n.id for n in created], client)
            with WRITE_LOCK:
                db.commit()
    except Exception:  # noqa: BLE001
        log.exception("raising alerts failed")
        db.rollback()
