import base64
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import Select, and_, literal_column, or_, select, text, update
from sqlalchemy.orm import Session, aliased, selectinload

from app.db import get_db
from app.dedup import sync_read_state
from app.search import STORY_MATCHES_SQL, fts_query, highlights
from app.ingestion.routing import item_text
from app.models import Item, ItemAuthor, ItemPerson, Person, Summary, item_categories
from app.ranking import Scorer, apply_feedback, rescore_recent
from app.schemas import (
    AlsoRef,
    AuthorRef,
    CategoryRef,
    ItemOut,
    ItemPage,
    ItemUpdate,
    MarkReadRequest,
    PersonRef,
    Relation,
    ScoreReason,
    SourceRef,
    SummaryOut,
)
from app.summarization import SummaryUnavailable, get_summarizer
from app.util import utcnow

router = APIRouter(prefix="/items", tags=["items"])


def _source_ref(source) -> SourceRef:  # type: ignore[no-untyped-def]
    return SourceRef(id=source.id, name=source.name, type=source.type, paywalled=bool(source.paywalled))


def item_out(item: Item, scorer: Scorer | None = None, match: tuple[str, str] | None = None) -> ItemOut:
    copies = item.duplicates if "duplicates" in item.__dict__ else []
    reasons: list[ScoreReason] = []
    if scorer is not None:
        breakdown = scorer.score(item.source.priority, item_text(item.title, item.excerpt or ""), 1 + len(copies))
        reasons = [ScoreReason(label=label, points=points) for label, points in breakdown.reasons]
    return ItemOut(
        id=item.id,
        title=item.title,
        url=item.url,
        excerpt=item.excerpt or "",
        image_url=item.image_url,
        published_at=item.published_at,
        fetched_at=item.fetched_at,
        sort_at=item.sort_at,
        is_read=item.is_read,
        is_bookmarked=item.is_bookmarked,
        source=_source_ref(item.source),
        authors=[
            AuthorRef(id=link.author.id, name=link.author.name, relation=link.relation, person_id=link.author.person_id)
            for link in item.author_links
        ],
        categories=[CategoryRef(id=c.id, name=c.name, color=c.color, icon=c.icon) for c in item.categories],
        people=[
            PersonRef(id=link.person.id, name=link.person.name, photo_url=link.person.photo_url, relation=link.relation)
            for link in item.people_links
        ],
        summary=item.summary.text if item.summary else None,
        score=item.score or 0.0,
        feedback=item.feedback or 0,
        score_reasons=reasons,
        also=[AlsoRef(id=c.id, title=c.title, url=c.url, source=_source_ref(c.source)) for c in copies],
        match_title=match[0] if match else None,
        match_snippet=match[1] if match else None,
    )


def story_filter(item_ids):  # type: ignore[no-untyped-def]
    """Stories (primary items) that contain any of these items, either as the primary or as a copy.

    E.g. a story whose primary is filed under Tech but which Hacker News also carries shows up in
    every category any of its copies is filed under.
    """
    copy = aliased(Item)
    return or_(
        Item.id.in_(item_ids),
        Item.id.in_(select(copy.duplicate_of).where(copy.id.in_(item_ids), copy.duplicate_of.is_not(None))),
    )


def people_filter(person_id: int | None, people: bool, relation: str | None):  # type: ignore[no-untyped-def]
    """Restrict to stories linked to one person, or to any non-muted followed person."""
    if person_id is None and not people:
        return None
    sub = select(ItemPerson.item_id)
    if person_id is not None:
        sub = sub.where(ItemPerson.person_id == person_id)
    else:
        sub = sub.join(Person, Person.id == ItemPerson.person_id).where(Person.muted.is_(False))
    if relation:
        sub = sub.where(ItemPerson.relation == relation)
    return story_filter(sub)


Sort = Literal["latest", "top", "relevance"]


def _sort_column(sort: Sort):  # type: ignore[no-untyped-def]
    # "top": rank_at = sort_at shifted by the article's score (see app/ranking.py).
    return Item.rank_at if sort == "top" else Item.sort_at


def _encode_cursor(item: Item, sort: Sort) -> str:
    key = (item.rank_at or item.sort_at) if sort == "top" else item.sort_at
    return base64.urlsafe_b64encode(f"{key.isoformat()}|{item.id}".encode()).decode()


def _decode_cursor(cursor: str) -> tuple[datetime, int]:
    try:
        ts, item_id = base64.urlsafe_b64decode(cursor.encode()).decode().split("|")
        return datetime.fromisoformat(ts), int(item_id)
    except (ValueError, UnicodeDecodeError):
        raise HTTPException(400, "Invalid cursor") from None


def _with_loads(stmt: Select[tuple[Item]]) -> Select[tuple[Item]]:
    return stmt.options(
        selectinload(Item.source),
        selectinload(Item.duplicates).selectinload(Item.source),
        selectinload(Item.author_links).joinedload(ItemAuthor.author),
        selectinload(Item.categories),
        selectinload(Item.people_links).joinedload(ItemPerson.person),
        selectinload(Item.summary),
    )


def _get(db: Session, item_id: int) -> Item:
    item = db.scalar(_with_loads(select(Item).where(Item.id == item_id)))
    if item is None:
        raise HTTPException(404, "Item not found")
    return item


@router.get("", response_model=ItemPage)
def list_items(
    category_id: int | None = None,
    source_id: int | None = None,
    author_id: int | None = None,
    person_id: int | None = None,
    people: bool = False,
    relation: Relation | None = None,
    unread_only: bool = False,
    bookmarked: bool = False,
    q: str | None = None,
    sort: Sort = "latest",
    cursor: str | None = None,
    limit: int = Query(30, ge=1, le=100),
    db: Session = Depends(get_db),
) -> ItemPage:
    # Source and author pages list every item as published; everything else is one card per story.
    raw = source_id is not None or author_id is not None
    stmt = select(Item)
    if not raw:
        stmt = stmt.where(Item.duplicate_of.is_(None))
    if (people_clause := people_filter(person_id, people, relation)) is not None:
        stmt = stmt.where(people_clause)
    if category_id is not None:
        stmt = stmt.where(
            story_filter(select(item_categories.c.item_id).where(item_categories.c.category_id == category_id))
        )
    if source_id is not None:
        stmt = stmt.where(Item.source_id == source_id)
    if author_id is not None:
        stmt = stmt.where(Item.id.in_(select(ItemAuthor.item_id).where(ItemAuthor.author_id == author_id)))
    if unread_only:
        stmt = stmt.where(Item.is_read.is_(False))
    if bookmarked:
        stmt = stmt.where(Item.is_bookmarked.is_(True))

    match_query = fts_query(q) if q and q.strip() else None
    if q and q.strip() and match_query is None:
        return ItemPage(items=[], next_cursor=None)  # only punctuation typed
    matches = None
    if match_query:
        matches = text(STORY_MATCHES_SQL).bindparams(q=match_query).columns(
            literal_column("story_id"), literal_column("rank")
        ).subquery("matches")
        if raw:
            stmt = stmt.where(Item.id.in_(select(literal_column("rowid")).select_from(text("items_fts")).where(
                text("items_fts MATCH :q2").bindparams(q2=match_query))))
        else:
            stmt = stmt.join(matches, matches.c.story_id == Item.id)

    if sort == "relevance" and matches is not None and not raw:
        offset = _decode_offset(cursor)
        stmt = _with_loads(stmt.order_by(matches.c.rank, Item.sort_at.desc()).offset(offset).limit(limit + 1))
        rows = list(db.scalars(stmt).unique())
        next_cursor = _encode_offset(offset + limit) if len(rows) > limit else None
    else:
        column = _sort_column("latest" if sort == "relevance" else sort)
        if cursor:
            ts, cid = _decode_cursor(cursor)
            stmt = stmt.where(or_(column < ts, and_(column == ts, Item.id < cid)))
        stmt = _with_loads(stmt.order_by(column.desc(), Item.id.desc()).limit(limit + 1))
        rows = list(db.scalars(stmt).unique())
        next_cursor = _encode_cursor(rows[limit - 1], sort if sort != "relevance" else "latest") if len(rows) > limit else None

    rows = rows[:limit]
    marks = highlights(db, match_query, [i.id for i in rows]) if match_query else {}
    scorer = Scorer.load(db)
    return ItemPage(items=[item_out(i, scorer, marks.get(i.id)) for i in rows], next_cursor=next_cursor)


def _encode_offset(offset: int) -> str:
    return base64.urlsafe_b64encode(f"o:{offset}".encode()).decode()


def _decode_offset(cursor: str | None) -> int:
    if not cursor:
        return 0
    try:
        kind, value = base64.urlsafe_b64decode(cursor.encode()).decode().split(":", 1)
        if kind != "o":
            raise ValueError
        return max(0, int(value))
    except (ValueError, UnicodeDecodeError):
        raise HTTPException(400, "Invalid cursor") from None


@router.post("/mark-read")
def mark_read(body: MarkReadRequest, db: Session = Depends(get_db)) -> dict[str, int]:
    stmt = update(Item).where(Item.is_read.is_(False), Item.duplicate_of.is_(None))
    if body.category_id is not None:
        stmt = stmt.where(
            story_filter(select(item_categories.c.item_id).where(item_categories.c.category_id == body.category_id))
        )
    if body.source_id is not None:
        stmt = stmt.where(Item.source_id == body.source_id)
    if body.author_id is not None:
        stmt = stmt.where(Item.id.in_(select(ItemAuthor.item_id).where(ItemAuthor.author_id == body.author_id)))
    if (people_clause := people_filter(body.person_id, body.people, None)) is not None:
        stmt = stmt.where(people_clause)
    if body.item_ids is not None:
        stmt = stmt.where(Item.id.in_(body.item_ids))
    result = db.execute(stmt.values(is_read=True, read_at=utcnow()).execution_options(synchronize_session=False))
    sync_read_state(db)  # copies follow their story
    db.commit()
    return {"updated": result.rowcount or 0}


@router.patch("/{item_id}", response_model=ItemOut)
def update_item(item_id: int, body: ItemUpdate, db: Session = Depends(get_db)) -> ItemOut:
    item = _get(db, item_id)
    if body.is_read is not None:
        item.is_read = body.is_read
        item.read_at = utcnow() if body.is_read else None
        story_id = item.duplicate_of or item.id  # reading any copy reads the whole story
        db.execute(
            update(Item)
            .where(or_(Item.id == story_id, Item.duplicate_of == story_id), Item.id != item.id)
            .values(is_read=item.is_read, read_at=item.read_at)
            .execution_options(synchronize_session=False)
        )
    if body.is_bookmarked is not None:
        item.is_bookmarked = body.is_bookmarked
    if body.feedback is not None and body.feedback != (item.feedback or 0):
        apply_feedback(db, item, body.feedback)
        db.flush()
        rescore_recent(db)  # learned word weights changed, so recent rankings shift
        db.expire(item, ["score", "rank_at"])
    db.commit()
    return item_out(item, Scorer.load(db))


@router.post("/{item_id}/summary", response_model=SummaryOut)
def summarize_item(item_id: int, db: Session = Depends(get_db)) -> SummaryOut:
    """Return the cached summary, or generate one on demand."""
    item = _get(db, item_id)
    if item.summary is None:
        summarizer = get_summarizer()
        try:
            text = summarizer.summarize(item)
        except SummaryUnavailable as exc:
            raise HTTPException(501, str(exc)) from None
        item.summary = Summary(item_id=item.id, model=summarizer.model_name, text=text)
        db.commit()
    s = item.summary
    return SummaryOut(item_id=s.item_id, model=s.model, text=s.text, created_at=s.created_at)
