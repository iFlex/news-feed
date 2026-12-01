from datetime import timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.api.items import _with_loads, item_out, story_filter
from app.api.sources import queue_fetch
from app.dedup import repair_orphans, title_tokens
from app.db import get_db
from app.models import Item, Source, StoryLink, TrackedStory
from app.ranking import Scorer
from app.schemas import ItemOut, UtcDatetime
from app.tracked import SEARCH_KINDS, add_search, clean_terms, default_query, relink_story, story_query_of
from app.util import utcnow

router = APIRouter(prefix="/tracked-stories", tags=["followed stories"])

AlertLevel = Literal["off", "milestones", "all"]
QUIET_AFTER = timedelta(days=90)


# ── Schemas ───────────────────────────────────────────────────────────────────


class SearchIn(BaseModel):
    kind: str
    query: str = ""


class StoryIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = ""
    must_terms: list[str] = []
    any_terms: list[str] = []
    exclude_terms: list[str] = []
    alert_level: AlertLevel = "all"
    searches: list[SearchIn] = []


class StoryUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=200)
    description: str | None = None
    must_terms: list[str] | None = None
    any_terms: list[str] | None = None
    exclude_terms: list[str] | None = None
    alert_level: AlertLevel | None = None
    status: Literal["active", "closed"] | None = None


class SearchOut(BaseModel):
    source_id: int
    kind: str
    label: str
    icon: str
    query: str
    item_count: int
    last_success_at: UtcDatetime | None
    last_error: str | None


class StoryOut(BaseModel):
    id: int
    name: str
    description: str
    must_terms: list[str]
    any_terms: list[str]
    exclude_terms: list[str]
    status: str
    alert_level: str
    quiet: bool  # no updates for 3 months
    update_count: int
    new_count: int  # since you last opened it
    milestone_count: int
    last_update_at: UtcDatetime | None
    created_at: UtcDatetime
    searches: list[SearchOut]


class TimelineEntry(BaseModel):
    item: ItemOut
    milestone: str | None
    added_at: UtcDatetime
    is_new: bool


class TimelinePage(BaseModel):
    entries: list[TimelineEntry]
    next_offset: int | None


class SearchKindOut(BaseModel):
    kind: str
    label: str
    icon: str
    field_label: str
    placeholder: str


class StorySuggestion(BaseModel):
    name: str
    must_terms: list[str]
    any_terms: list[str]


# ── Helpers ───────────────────────────────────────────────────────────────────


def _get(db: Session, story_id: int) -> TrackedStory:
    story = db.get(TrackedStory, story_id)
    if story is None:
        raise HTTPException(404, "Story not found")
    return story


def _story_out(db: Session, story: TrackedStory) -> StoryOut:
    # Count per merged story (coalesce copies into their primary) so duplicates don't inflate numbers.
    rows = db.execute(
        select(func.coalesce(Item.duplicate_of, Item.id), StoryLink.added_at, StoryLink.milestone, Item.sort_at)
        .join(Item, Item.id == StoryLink.item_id)
        .where(StoryLink.tracked_story_id == story.id, StoryLink.hidden.is_(False))
    ).all()
    unique: dict[int, tuple] = {}
    for story_item, added_at, milestone, sort_at in rows:
        prev = unique.get(story_item)
        if prev is None or (milestone and not prev[1]):
            unique[story_item] = (added_at, milestone, sort_at)
    last_update = max((v[2] for v in unique.values()), default=None)
    seen = story.last_viewed_at
    searches = []
    counts = dict(db.execute(select(Item.source_id, func.count()).group_by(Item.source_id)).all())
    for src in db.scalars(select(Source).where(Source.tracked_story_id == story.id).order_by(Source.id)):
        spec = SEARCH_KINDS.get(src.search_kind or "")
        searches.append(
            SearchOut(
                source_id=src.id,
                kind=src.search_kind or "",
                label=spec.label if spec else src.type,
                icon=spec.icon if spec else "•",
                query=story_query_of(src),
                item_count=counts.get(src.id, 0),
                last_success_at=src.last_success_at,
                last_error=src.last_error,
            )
        )
    return StoryOut(
        id=story.id,
        name=story.name,
        description=story.description or "",
        must_terms=story.must_terms or [],
        any_terms=story.any_terms or [],
        exclude_terms=story.exclude_terms or [],
        status=story.status,
        alert_level=story.alert_level,
        quiet=story.status == "active" and (last_update is None or utcnow() - last_update > QUIET_AFTER)
        and utcnow() - story.created_at > timedelta(days=7),
        update_count=len(unique),
        new_count=sum(1 for v in unique.values() if seen is None or v[0] > seen),
        milestone_count=sum(1 for v in unique.values() if v[1]),
        last_update_at=last_update,
        created_at=story.created_at,
        searches=searches,
    )


# ── Endpoints ─────────────────────────────────────────────────────────────────


@router.get("/search-kinds", response_model=list[SearchKindOut])
def search_kinds() -> list[SearchKindOut]:
    return [SearchKindOut(kind=k.kind, label=k.label, icon=k.icon, field_label=k.field_label, placeholder=k.placeholder)
            for k in SEARCH_KINDS.values()]


@router.get("/suggest", response_model=StorySuggestion)
def suggest_from_item(item_id: int, db: Session = Depends(get_db)) -> StorySuggestion:
    """Prefill a new story from an article: its headline, plus its most distinctive words."""
    item = db.get(Item, item_id)
    if item is None:
        raise HTTPException(404, "Item not found")
    words = [w for w in title_tokens(item.title) if len(w) >= 4 and not w.replace(".", "").isdigit()]
    # Rarer words in your archive are more specific to this story.
    freq = {}
    for word in words:
        freq[word] = db.execute(
            select(func.count()).select_from(Item).where(Item.title.ilike(f"%{word}%"))
        ).scalar() or 0
    ranked = sorted(words, key=lambda w: (freq[w], -len(w)))
    return StorySuggestion(name=item.title[:200], must_terms=ranked[:2], any_terms=ranked[2:5])


@router.get("", response_model=list[StoryOut])
def list_stories(db: Session = Depends(get_db)) -> list[StoryOut]:
    stories = db.scalars(select(TrackedStory).order_by(TrackedStory.status, TrackedStory.created_at.desc())).all()
    out = [_story_out(db, s) for s in stories]
    # Active stories with news first, then by most recent update.
    out.sort(key=lambda s: (s.status != "active", -s.new_count, -(s.last_update_at.timestamp() if s.last_update_at else 0)))
    return out


@router.post("", response_model=StoryOut, status_code=201)
def create_story(body: StoryIn, request: Request, db: Session = Depends(get_db)) -> StoryOut:
    must, any_terms = clean_terms(body.must_terms), clean_terms(body.any_terms)
    if not must and not any_terms:
        raise HTTPException(422, "Add at least one word the story's articles must mention")
    story = TrackedStory(
        name=body.name.strip(), description=body.description.strip(), must_terms=must, any_terms=any_terms,
        exclude_terms=clean_terms(body.exclude_terms), alert_level=body.alert_level,
    )
    db.add(story)
    db.flush()
    created: list[Source] = []
    try:
        for search in body.searches:
            created.append(add_search(db, story, search.kind, search.query or default_query(search.kind, must, any_terms)))
    except ValueError as exc:
        db.rollback()
        raise HTTPException(422, str(exc)) from None
    relink_story(db, story)  # pick up matching articles you already have
    story.last_viewed_at = None
    db.commit()
    for source in created:
        queue_fetch(request, source.id)
    return _story_out(db, story)


@router.get("/{story_id}", response_model=StoryOut)
def get_story(story_id: int, db: Session = Depends(get_db)) -> StoryOut:
    return _story_out(db, _get(db, story_id))


@router.patch("/{story_id}", response_model=StoryOut)
def update_story(story_id: int, body: StoryUpdate, db: Session = Depends(get_db)) -> StoryOut:
    story = _get(db, story_id)
    rule_changed = False
    if body.name is not None:
        story.name = body.name.strip()
    if body.description is not None:
        story.description = body.description.strip()
    for field in ("must_terms", "any_terms", "exclude_terms"):
        value = getattr(body, field)
        if value is not None:
            setattr(story, field, clean_terms(value))
            rule_changed = True
    if not story.must_terms and not story.any_terms:
        raise HTTPException(422, "Add at least one word the story's articles must mention")
    if body.alert_level is not None:
        story.alert_level = body.alert_level
    if body.status is not None and body.status != story.status:
        story.status = body.status
        for src in db.scalars(select(Source).where(Source.tracked_story_id == story.id)):
            src.enabled = body.status == "active"  # closing a story stops its searches
    if rule_changed:
        db.flush()
        relink_story(db, story)
    db.commit()
    return _story_out(db, story)


@router.delete("/{story_id}", status_code=204)
def delete_story(story_id: int, db: Session = Depends(get_db)) -> Response:
    _get(db, story_id)
    db.execute(delete(Source).where(Source.tracked_story_id == story_id))
    db.execute(delete(TrackedStory).where(TrackedStory.id == story_id))
    repair_orphans(db)
    db.commit()
    return Response(status_code=204)


@router.post("/{story_id}/searches", response_model=StoryOut, status_code=201)
def add_story_search(story_id: int, body: SearchIn, request: Request, db: Session = Depends(get_db)) -> StoryOut:
    story = _get(db, story_id)
    try:
        source = add_search(db, story, body.kind, body.query or default_query(body.kind, story.must_terms or [], story.any_terms or []))
    except ValueError as exc:
        db.rollback()
        raise HTTPException(422, str(exc)) from None
    db.commit()
    queue_fetch(request, source.id)
    return _story_out(db, story)


@router.delete("/{story_id}/searches/{source_id}", response_model=StoryOut)
def remove_story_search(story_id: int, source_id: int, db: Session = Depends(get_db)) -> StoryOut:
    story = _get(db, story_id)
    source = db.get(Source, source_id)
    if source is None or source.tracked_story_id != story.id:
        raise HTTPException(404, "Search not found")
    db.delete(source)
    db.flush()
    repair_orphans(db)
    db.commit()
    return _story_out(db, story)


@router.get("/{story_id}/timeline", response_model=TimelinePage)
def timeline(story_id: int, offset: int = 0, limit: int = 30, db: Session = Depends(get_db)) -> TimelinePage:
    story = _get(db, story_id)
    limit = max(1, min(limit, 100))
    linked = select(StoryLink.item_id).where(StoryLink.tracked_story_id == story.id, StoryLink.hidden.is_(False))
    stmt = (
        _with_loads(select(Item).where(Item.duplicate_of.is_(None), story_filter(linked)))
        .order_by(Item.sort_at.desc(), Item.id.desc())
        .offset(max(0, offset))
        .limit(limit + 1)
    )
    items = list(db.scalars(stmt).unique())
    ids = [i.id for i in items[:limit]]
    copies = {}
    if ids:
        for cid, pid in db.execute(select(Item.id, Item.duplicate_of).where(Item.duplicate_of.in_(ids))):
            copies[cid] = pid
    meta: dict[int, tuple] = {}
    for item_id, added_at, milestone in db.execute(
        select(StoryLink.item_id, StoryLink.added_at, StoryLink.milestone).where(
            StoryLink.tracked_story_id == story.id, StoryLink.hidden.is_(False),
            StoryLink.item_id.in_(ids + list(copies)),
        )
    ):
        primary = copies.get(item_id, item_id)
        prev = meta.get(primary)
        if prev is None or (milestone and not prev[1]):
            meta[primary] = (added_at, milestone)
    scorer = Scorer.load(db)
    seen = story.last_viewed_at
    entries = []
    for item in items[:limit]:
        added_at, milestone = meta.get(item.id, (item.fetched_at, None))
        entries.append(TimelineEntry(item=item_out(item, scorer), milestone=milestone, added_at=added_at,
                                     is_new=seen is None or added_at > seen))
    return TimelinePage(entries=entries, next_offset=offset + limit if len(items) > limit else None)


@router.post("/{story_id}/seen", response_model=StoryOut)
def mark_seen(story_id: int, db: Session = Depends(get_db)) -> StoryOut:
    story = _get(db, story_id)
    story.last_viewed_at = utcnow()
    db.commit()
    return _story_out(db, story)


@router.post("/{story_id}/hide/{item_id}", response_model=StoryOut)
def hide_entry(story_id: int, item_id: int, db: Session = Depends(get_db)) -> StoryOut:
    """'Not relevant': remove an article (and its copies) from this story's timeline for good."""
    story = _get(db, story_id)
    story_items = [item_id, *db.scalars(select(Item.id).where(Item.duplicate_of == item_id))]
    for iid in story_items:
        link = db.get(StoryLink, (story.id, iid))
        if link is None:
            db.add(StoryLink(tracked_story_id=story.id, item_id=iid, hidden=True))
        else:
            link.hidden = True
    db.commit()
    return _story_out(db, story)
