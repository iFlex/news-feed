"""Merge the same story across sources.

Two items are the same story when they share a canonical URL, or when their titles are nearly
identical (normalized token Jaccard ≥ 0.6 with at least 3 shared words) and they come from different
sources within 72 hours. The threshold is deliberately conservative: a missed merge just shows two
cards; a wrong merge would hide a story.

One item per story is the *primary* (shown in feeds); the others point at it via `duplicate_of`.
The primary is the most first-hand copy: from a followed person's own platform, else from the
highest-priority source, else whichever was seen first.
"""

from __future__ import annotations

import re
from urllib.parse import urlsplit
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session

from app.models import Item, Source
from app.ranking import STOPWORDS

# Bump when the merge rules change: stories are then re-merged from scratch on startup.
DEDUP_VERSION = 3
WINDOW = timedelta(hours=72)
# Identical long titles are the same work even when sources date it differently (a paper's online
# vs print date, a book edition): match them within a year.
EXACT_TITLE_MIN_WORDS = 5
EXACT_TITLE_WINDOW = timedelta(days=365)
MIN_JACCARD = 0.6
MIN_SHARED = 3
_WORD_RE = re.compile(r"[a-z0-9][a-z0-9+#]*(?:\.[0-9]+)*")  # keeps versions whole: "1.32"
# Generic words that make unrelated headlines look alike.
_EXTRA_STOP = frozenset({"update", "updates", "weekly", "daily", "roundup", "review", "first", "look", "video", "watch"})


def title_tokens(title: str) -> frozenset[str]:
    """Normalized headline words (numbers kept: '1.32' or '2026' distinguish stories)."""
    words = _WORD_RE.findall(title.casefold().replace("’", "'"))
    return frozenset(w for w in words if len(w) >= 2 and w not in STOPWORDS and w not in _EXTRA_STOP)


def same_story(a: frozenset[str], b: frozenset[str]) -> bool:
    if not a or not b:
        return False
    shared = len(a & b)
    if a == b:
        return shared >= 2
    return shared >= MIN_SHARED and shared / len(a | b) >= MIN_JACCARD


def _story_url(url: str) -> bool:
    """URLs that identify one story. Feeds whose items all link to a homepage (e.g. kernel.org
    releases) would otherwise merge unrelated items."""
    if not url:
        return False
    path = urlsplit(url).path
    return path not in ("", "/")


@dataclass
class _Entry:
    id: int
    source_id: int
    url: str
    tokens: frozenset[str]
    rank: tuple[int, int, float]  # (first-hand, priority, -first-seen): higher is the better primary
    sort_at: datetime


@dataclass
class DedupIndex:
    """Recent primaries, searchable by canonical URL and by headline words."""

    by_url: dict[str, int] = field(default_factory=dict)
    by_token: dict[str, set[int]] = field(default_factory=lambda: defaultdict(set))
    entries: dict[int, _Entry] = field(default_factory=dict)

    @classmethod
    def load(cls, db: Session, start: datetime, end: datetime | None = None) -> DedupIndex:
        """Primaries dated within the merge window of [start, end] (the dates of the items to check)."""
        end = end or start
        index = cls()
        rows = db.execute(
            select(Item.id, Item.source_id, Item.canonical_url, Item.title, Item.sort_at, Item.fetched_at,
                   Source.priority, Source.person_id)
            .join(Source, Source.id == Item.source_id)
            .where(Item.duplicate_of.is_(None), Item.sort_at >= start - WINDOW, Item.sort_at <= end + WINDOW)
        )
        for row in rows:
            index.add(row.id, row.source_id, row.canonical_url, row.title, row.sort_at, row.fetched_at,
                      row.priority, row.person_id)
        return index

    def add(self, item_id: int, source_id: int, url: str, title: str, sort_at: datetime, fetched_at: datetime,
            priority: int | None, person_id: int | None) -> None:
        entry = _Entry(
            id=item_id,
            source_id=source_id,
            url=url,
            tokens=title_tokens(title),
            rank=(1 if person_id else 0, priority or 5, -fetched_at.timestamp()),
            sort_at=sort_at,
        )
        self.entries[item_id] = entry
        if _story_url(url):
            self.by_url.setdefault(url, item_id)
        for token in entry.tokens:
            self.by_token[token].add(item_id)

    def remove(self, item_id: int) -> None:
        entry = self.entries.pop(item_id, None)
        if entry is None:
            return
        if self.by_url.get(entry.url) == item_id:
            del self.by_url[entry.url]
        for token in entry.tokens:
            self.by_token[token].discard(item_id)

    def match(self, source_id: int, url: str, title: str, sort_at: datetime) -> int | None:
        """The primary this item duplicates, if any."""
        primary = self.by_url.get(url) if _story_url(url) else None
        if primary is not None and primary in self.entries and self.entries[primary].source_id != source_id:
            return primary
        tokens = title_tokens(title)
        if len(tokens) < 2:
            return None
        counts: dict[int, int] = defaultdict(int)
        for token in tokens:
            for candidate in self.by_token.get(token, ()):
                counts[candidate] += 1
        best: tuple[float, int] | None = None
        for candidate, shared in counts.items():
            entry = self.entries[candidate]
            if entry.source_id == source_id or abs(entry.sort_at - sort_at) > WINDOW:
                continue
            if same_story(tokens, entry.tokens):
                score = shared / len(tokens | entry.tokens)
                if best is None or score > best[0]:
                    best = (score, candidate)
        return best[1] if best else None


def _exact_title_match(db: Session, index: DedupIndex, item: Item) -> int | None:
    """Same long title from another source within a year (outside the normal 72 h window)."""
    tokens = title_tokens(item.title)
    if len(tokens) < EXACT_TITLE_MIN_WORDS:
        return None
    rows = db.execute(
        select(Item.id, Item.source_id, Item.canonical_url, Item.title, Item.sort_at, Item.fetched_at,
               Source.priority, Source.person_id)
        .join(Source, Source.id == Item.source_id)
        .where(
            Item.duplicate_of.is_(None),
            Item.id < item.id,  # only copies stored before this one (keeps backfill order-consistent)
            Item.source_id != item.source_id,
            func.lower(Item.title) == item.title.lower(),
            Item.sort_at >= item.sort_at - EXACT_TITLE_WINDOW,
            Item.sort_at <= item.sort_at + EXACT_TITLE_WINDOW,
        )
        .limit(1)
    ).first()
    if rows is None:
        return None
    if rows.id not in index.entries:
        index.add(rows.id, rows.source_id, rows.canonical_url, rows.title, rows.sort_at, rows.fetched_at,
                  rows.priority, rows.person_id)
    return rows.id


def attach(db: Session, index: DedupIndex, item: Item, source: Source) -> int | None:
    """Merge a freshly stored item into an existing story if it is one. Returns the story's primary id."""
    primary_id = index.match(item.source_id, item.canonical_url, item.title, item.sort_at)
    if primary_id is None:
        primary_id = _exact_title_match(db, index, item)
    rank = (1 if source.person_id else 0, source.priority or 5, -item.fetched_at.timestamp())
    if primary_id is None:
        index.add(item.id, item.source_id, item.canonical_url, item.title, item.sort_at, item.fetched_at,
                  source.priority, source.person_id)
        return None

    current = index.entries[primary_id]
    if rank[:2] > current.rank[:2]:
        # The new copy is more first-hand: it becomes the primary; the old one and its copies follow it.
        old = db.get(Item, primary_id)
        db.execute(update(Item).where(Item.duplicate_of == primary_id).values(duplicate_of=item.id))
        if old is not None:
            old.duplicate_of = item.id
            item.is_read = old.is_read
            item.read_at = old.read_at
        item.duplicate_of = None
        index.remove(primary_id)
        index.add(item.id, item.source_id, item.canonical_url, item.title, item.sort_at, item.fetched_at,
                  source.priority, source.person_id)
        return item.id

    item.duplicate_of = primary_id
    primary = db.get(Item, primary_id)
    if primary is not None:
        item.is_read = primary.is_read  # reading the story once covers every copy
    return primary_id


def sync_read_state(db: Session) -> None:
    """Copies of a story share the primary's read state (after bulk read/unread changes)."""
    db.execute(
        text(
            "UPDATE items SET is_read = (SELECT p.is_read FROM items p WHERE p.id = items.duplicate_of), "
            "read_at = (SELECT p.read_at FROM items p WHERE p.id = items.duplicate_of) "
            "WHERE duplicate_of IS NOT NULL"
        )
    )


def repair_orphans(db: Session) -> int:
    """Promote copies whose primary was deleted (e.g. its source was removed)."""
    result = db.execute(
        text("UPDATE items SET duplicate_of = NULL WHERE duplicate_of IS NOT NULL "
             "AND duplicate_of NOT IN (SELECT id FROM items)")
    )
    return result.rowcount or 0


def remerge_all(db: Session) -> int:
    """Re-merge every story from scratch (after the merge rules change)."""
    db.execute(update(Item).where(Item.duplicate_of.is_not(None)).values(duplicate_of=None))
    db.flush()
    return backfill(db)


def backfill(db: Session) -> int:
    """Merge existing stories once (e.g. after upgrading). Returns how many items became copies."""
    rows = list(
        db.execute(
            select(Item, Source).join(Source, Source.id == Item.source_id)
            .where(Item.duplicate_of.is_(None))
            .order_by(Item.sort_at, Item.id)
        )
    )
    if not rows:
        return 0
    merged = 0
    index = DedupIndex()
    window_start = rows[0][0].sort_at
    for item, source in rows:
        # Keep the index to a sliding window so this stays fast on large archives.
        if item.sort_at - window_start > WINDOW * 2:
            cutoff = item.sort_at - WINDOW
            for stale in [i for i, e in index.entries.items() if e.sort_at < cutoff]:
                index.remove(stale)
            window_start = cutoff
        if attach(db, index, item, source) is not None:
            merged += 1
    db.flush()
    return merged


def coverage_counts(db: Session, primary_ids: list[int]) -> dict[int, int]:
    """Number of sources carrying each story (1 = only the primary)."""
    if not primary_ids:
        return {}
    rows = db.execute(
        select(Item.duplicate_of, func.count()).where(Item.duplicate_of.in_(primary_ids)).group_by(Item.duplicate_of)
    )
    counts = {pid: 1 for pid in primary_ids}
    for pid, n in rows:
        counts[pid] = 1 + int(n)
    return counts

