"""Article ranking for the "Top" feed order.

An article's score (in points) is the sum of:
  • source priority   (priority − 5) × 0.5         → −2 … +2.5
  • interests          weights of matched interests  → capped to ±6
  • learned            word weights from your 👍/👎    → capped to ±2

"Top" ordering sorts by rank_at = sort_at + score × HOURS_PER_POINT, so each point is worth a few
hours of freshness: a strong interest outranks a slightly newer but boring story, while old
articles still fade out. Interests can outweigh source priority by design ("Netflix ships a new
Hadoop version" beats "Netflix acquires Warner Bros" even from the same source).
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, aliased

from app.ingestion.routing import item_text, rule_matches
from app.models import Interest, Item, Source, TermStat
from app.util import utcnow

HOURS_PER_POINT = 6.0
NEUTRAL_PRIORITY = 5
PRIORITY_POINTS = 0.5
INTEREST_CAP = 6.0
LEARNED_CAP = 2.0
LEARNED_SCALE = 0.5
COVERAGE_POINTS = 0.5  # per extra source carrying the same story
COVERAGE_CAP = 1.5
MIN_FEEDBACK_TO_LEARN = 5
MIN_TERM_SIGHTINGS = 2
RESCORE_DAYS = 30  # bulk re-scoring only touches recent articles; older ones keep their last score

_WORD_RE = re.compile(r"[a-z0-9][a-z0-9+#]*")
STOPWORDS = frozenset(
    """
    the and for are but not you all any can had her was one our out day get has him his how man new now
    old see two way who boy did its let put say she too use that with have this will your from they know
    want been good much some time very when come here just like long make many more only over such take
    than them well were what into year also back after first even most these other could would should
    their there which about while where those through being because again under before between both each
    few here off own same then once during against above below down further why says said said can't
    don't it's won't via per amp quot new news today week report says will just get gets got
    """.split()
)


def tokenize(text: str) -> set[str]:
    return {w for w in _WORD_RE.findall(text.casefold()) if len(w) >= 3 and w not in STOPWORDS and not w.isdigit()}


def clamp(value: float, limit: float) -> float:
    return max(-limit, min(limit, value))


@dataclass
class Score:
    total: float
    reasons: list[tuple[str, float]] = field(default_factory=list)


@dataclass
class Scorer:
    interests: list[Interest]
    term_weights: dict[str, float]

    @classmethod
    def load(cls, db: Session) -> Scorer:
        interests = [i for i in db.scalars(select(Interest)) if i.weight and i.keywords]
        return cls(interests, learned_term_weights(db))

    @property
    def learning_active(self) -> bool:
        return bool(self.term_weights)

    def score(self, priority: int | None, text: str, coverage: int = 1) -> Score:
        """`coverage`: how many of your sources carry this story (see app/dedup.py)."""
        reasons: list[tuple[str, float]] = []
        priority = priority or NEUTRAL_PRIORITY

        source_points = (priority - NEUTRAL_PRIORITY) * PRIORITY_POINTS
        if source_points:
            reasons.append((f"Source priority {priority}/10", source_points))

        interest_points = 0.0
        for interest in self.interests:
            if rule_matches(interest.keywords, [], text):
                interest_points += interest.weight
                reasons.append((f"Interest: {interest.name}", float(interest.weight)))
        interest_points = clamp(interest_points, INTEREST_CAP)

        learned_points = 0.0
        if self.term_weights:
            raw = sum(self.term_weights.get(t, 0.0) for t in tokenize(text))
            learned_points = round(clamp(raw * LEARNED_SCALE, LEARNED_CAP), 2)
            if abs(learned_points) >= 0.1:
                reasons.append(("Learned from your 👍/👎", learned_points))

        coverage_points = min(COVERAGE_POINTS * max(coverage - 1, 0), COVERAGE_CAP)
        if coverage_points:
            reasons.append((f"Covered by {coverage} sources", coverage_points))

        return Score(round(source_points + interest_points + learned_points + coverage_points, 2), reasons)


def rank_at(sort_at: datetime, score: float) -> datetime:
    return sort_at + timedelta(hours=score * HOURS_PER_POINT)


# ── Learning from 👍/👎 ────────────────────────────────────────────────────────


def feedback_counts(db: Session) -> tuple[int, int]:
    pos = db.scalar(select(func.count()).select_from(Item).where(Item.feedback > 0)) or 0
    neg = db.scalar(select(func.count()).select_from(Item).where(Item.feedback < 0)) or 0
    return pos, neg


def learned_term_weights(db: Session) -> dict[str, float]:
    """Naive-Bayes style log-odds per word: positive = appears more in 👍 articles."""
    pos_docs, neg_docs = feedback_counts(db)
    if pos_docs + neg_docs < MIN_FEEDBACK_TO_LEARN:
        return {}
    weights: dict[str, float] = {}
    for stat in db.scalars(select(TermStat).where(TermStat.pos + TermStat.neg >= MIN_TERM_SIGHTINGS)):
        weight = math.log((stat.pos + 1) / (pos_docs + 2)) - math.log((stat.neg + 1) / (neg_docs + 2))
        if abs(weight) >= 0.2:
            weights[stat.term] = weight
    return weights


def apply_feedback(db: Session, item: Item, new_value: int) -> None:
    """Update word statistics for an item's change of rating (caller commits and rescores)."""
    old_value = item.feedback or 0
    if old_value == new_value:
        return
    terms = tokenize(item_text(item.title, item.excerpt or ""))
    stats = {s.term: s for s in db.scalars(select(TermStat).where(TermStat.term.in_(terms)))} if terms else {}
    for term in terms:
        stat = stats.get(term)
        if stat is None:
            stat = TermStat(term=term[:100], pos=0, neg=0)
            db.add(stat)
            stats[term] = stat
        if old_value > 0:
            stat.pos = max(0, stat.pos - 1)
        elif old_value < 0:
            stat.neg = max(0, stat.neg - 1)
        if new_value > 0:
            stat.pos += 1
        elif new_value < 0:
            stat.neg += 1
    item.feedback = new_value


# ── Bulk (re)scoring ──────────────────────────────────────────────────────────


def _rescore_rows(db: Session, rows: Iterable[tuple[int, str, str, datetime, int, int]], scorer: Scorer) -> int:
    updates = []
    for item_id, title, excerpt, sort_at, priority, copies in rows:
        score = scorer.score(priority, item_text(title, excerpt or ""), 1 + (copies or 0)).total
        updates.append({"id": item_id, "score": score, "rank_at": rank_at(sort_at, score)})
    if updates:
        db.execute(update(Item), updates)
    return len(updates)


def _rows_query():  # type: ignore[no-untyped-def]
    copy = aliased(Item)
    copies = select(func.count()).select_from(copy).where(copy.duplicate_of == Item.id).scalar_subquery()
    return select(Item.id, Item.title, Item.excerpt, Item.sort_at, Source.priority, copies).join(
        Source, Source.id == Item.source_id
    )


def rescore_items(db: Session, item_ids: Iterable[int]) -> int:
    """Re-score specific items (e.g. stories that just gained another source)."""
    ids = list(set(item_ids))
    if not ids:
        return 0
    return _rescore_rows(db, db.execute(_rows_query().where(Item.id.in_(ids))).all(), Scorer.load(db))


def rescore_recent(db: Session, source_id: int | None = None, days: int = RESCORE_DAYS) -> int:
    """Recompute scores for recent articles after interests, priorities or ratings change."""
    stmt = _rows_query().where(Item.sort_at >= utcnow() - timedelta(days=days))
    if source_id is not None:
        stmt = stmt.where(Item.source_id == source_id)
    return _rescore_rows(db, db.execute(stmt).all(), Scorer.load(db))


def backfill_unscored(db: Session) -> int:
    """Score articles that predate ranking (rank_at is NULL), e.g. right after an upgrade."""
    rows = db.execute(_rows_query().where(Item.rank_at.is_(None))).all()
    return _rescore_rows(db, rows, Scorer.load(db))
