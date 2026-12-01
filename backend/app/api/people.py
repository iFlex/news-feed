from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import case, delete, func, select
from sqlalchemy.orm import Session, selectinload

from app.api.sources import queue_fetch
from app.db import get_db
from app.models import Category, Identity, Item, ItemPerson, Person, PersonArea, Source
from app.people.areas import PersonAreas, compute_areas
from app.people.platforms import PLATFORMS, get_platform
from app.dedup import repair_orphans
from app.http import make_client
from app.people.service import create_identity, relink_person, update_identity
from app.people.suggest import suggest_platforms
from app.schemas import (
    AreaOut,
    AreaOverride,
    IdentityIn,
    IdentityOut,
    IdentityUpdate,
    MapArea,
    MapMember,
    MapPerson,
    PeopleMapOut,
    PersonCreate,
    PlatformSuggestion,
    ProfileHintOut,
    SuggestionsOut,
    PersonOut,
    PersonUpdate,
    PlatformFieldOut,
    PlatformOut,
)
from app.util import utcnow

router = APIRouter(tags=["people"])

RECENT_DAYS = 30


# ── Serialization ─────────────────────────────────────────────────────────────


@dataclass
class PersonStats:
    total: int = 0
    unread: int = 0
    recent: int = 0
    last: datetime | None = None


@dataclass
class PeopleContext:
    """Everything needed to serialize people, loaded with a handful of grouped queries."""

    stats: dict[int, PersonStats]
    identity_counts: dict[int, int]
    areas: dict[int, PersonAreas]
    categories: dict[int, Category]

    @classmethod
    def load(cls, db: Session, person_ids: list[int] | None = None) -> PeopleContext:
        return cls(
            stats=_person_stats(db, person_ids),
            identity_counts=_identity_counts(db),
            areas=compute_areas(db, person_ids),
            categories={c.id: c for c in db.scalars(select(Category))},
        )


def _person_stats(db: Session, person_ids: list[int] | None) -> dict[int, PersonStats]:
    cutoff = utcnow() - timedelta(days=RECENT_DAYS)
    stmt = (
        select(
            ItemPerson.person_id,
            func.count(Item.id),
            func.coalesce(func.sum(case((Item.is_read.is_(False), 1), else_=0)), 0),
            func.coalesce(func.sum(case((Item.sort_at >= cutoff, 1), else_=0)), 0),
            func.max(Item.sort_at),
        )
        .join(Item, Item.id == ItemPerson.item_id)
        .group_by(ItemPerson.person_id)
    )
    if person_ids is not None:
        stmt = stmt.where(ItemPerson.person_id.in_(person_ids))
    return {
        pid: PersonStats(int(total), int(unread), int(recent), last)
        for pid, total, unread, recent, last in db.execute(stmt)
    }


def _identity_counts(db: Session) -> dict[int, int]:
    rows = db.execute(
        select(ItemPerson.identity_id, func.count(ItemPerson.item_id))
        .where(ItemPerson.identity_id.is_not(None))
        .group_by(ItemPerson.identity_id)
    )
    return {iid: n for iid, n in rows}


def identity_out(identity: Identity, counts: dict[int, int]) -> IdentityOut:
    try:
        platform = get_platform(identity.platform)
        label, icon = platform.label, platform.icon
    except ValueError:
        label, icon = identity.platform, "•"
    source = identity.source
    return IdentityOut(
        id=identity.id,
        platform=identity.platform,
        platform_label=label,
        icon=icon,
        relation=identity.relation,
        values=identity.values or {},
        include_keywords=identity.include_keywords or [],
        exclude_keywords=identity.exclude_keywords or [],
        author_name=identity.author_name,
        source_id=identity.source_id,
        category_ids=[r.category_id for r in source.rules] if source else [],
        item_count=counts.get(identity.id, 0),
        refresh_minutes=source.refresh_minutes if source else None,
        last_success_at=source.last_success_at if source else None,
        last_error=source.last_error if source else None,
        error_count=source.error_count if source else 0,
    )


def person_out(person: Person, ctx: PeopleContext) -> PersonOut:
    stats = ctx.stats.get(person.id, PersonStats())
    person_areas = ctx.areas.get(person.id, PersonAreas([], []))
    areas = [
        AreaOut(
            category_id=a.category_id,
            name=cat.name,
            color=cat.color,
            icon=cat.icon,
            origin=a.origin,  # type: ignore[arg-type]
            count=a.count,
            share=round(a.share, 3),
        )
        for a in person_areas.areas
        if (cat := ctx.categories.get(a.category_id)) is not None
    ]
    return PersonOut(
        id=person.id,
        name=person.name,
        bio=person.bio or "",
        photo_url=person.photo_url,
        notes=person.notes or "",
        muted=person.muted,
        notify_level=person.notify_level or "off",
        created_at=person.created_at,
        identities=[identity_out(i, ctx.identity_counts) for i in person.identities],
        item_count=stats.total,
        unread_count=stats.unread,
        recent_count=stats.recent,
        last_item_at=stats.last,
        areas=areas,
        hidden_area_ids=person_areas.hidden,
    )


def _with_identities(stmt):  # type: ignore[no-untyped-def]
    return stmt.options(selectinload(Person.identities).selectinload(Identity.source).selectinload(Source.rules))


def _load_person(db: Session, person_id: int) -> Person:
    person = db.scalar(_with_identities(select(Person).where(Person.id == person_id)))
    if person is None:
        raise HTTPException(404, "Person not found")
    return person


def _person_response(db: Session, person_id: int) -> PersonOut:
    db.expire_all()
    return person_out(_load_person(db, person_id), PeopleContext.load(db, [person_id]))


def _queue_identity_sources(request: Request, identities: list[Identity]) -> None:
    for identity in identities:
        if identity.source_id is not None:
            queue_fetch(request, identity.source_id)


# ── Platforms ─────────────────────────────────────────────────────────────────


@router.get("/identity-platforms", response_model=list[PlatformOut])
def list_platforms() -> list[PlatformOut]:
    return [
        PlatformOut(
            id=p.id,
            label=p.label,
            icon=p.icon,
            description=p.description,
            relation=p.relation,
            creates_source=p.creates_source,
            fields=[PlatformFieldOut(**asdict(f)) for f in p.fields],
        )
        for p in PLATFORMS
    ]


# ── People ────────────────────────────────────────────────────────────────────


@router.get("/people", response_model=list[PersonOut])
def list_people(db: Session = Depends(get_db)) -> list[PersonOut]:
    people = db.scalars(_with_identities(select(Person).order_by(func.lower(Person.name)))).all()
    ctx = PeopleContext.load(db)
    return [person_out(p, ctx) for p in people]


@router.get("/people-map", response_model=PeopleMapOut)
def people_map(db: Session = Depends(get_db)) -> PeopleMapOut:
    """People grouped by area, for the bubble map. A person appears in every area they cover."""
    people = db.scalars(select(Person).order_by(func.lower(Person.name))).all()
    stats = _person_stats(db, None)
    areas = compute_areas(db)
    categories = db.scalars(select(Category).order_by(Category.position, Category.id)).all()

    members: dict[int, list[MapMember]] = {c.id: [] for c in categories}
    unassigned: list[MapMember] = []
    for person in people:
        person_areas = [a for a in areas.get(person.id, PersonAreas([], [])).areas if a.category_id in members]
        if not person_areas:
            unassigned.append(MapMember(person_id=person.id, origin="none", share=0.0))
        for area in person_areas:
            members[area.category_id].append(
                MapMember(person_id=person.id, origin=area.origin, share=round(area.share, 3))
            )

    map_areas = [
        MapArea(id=c.id, name=c.name, color=c.color, icon=c.icon, members=members[c.id])
        for c in categories
        if members[c.id]
    ]
    if unassigned:
        map_areas.append(MapArea(id=0, name="No area yet", color="#94a3b8", icon="", members=unassigned))

    return PeopleMapOut(
        people=[
            MapPerson(
                id=p.id,
                name=p.name,
                photo_url=p.photo_url,
                muted=p.muted,
                recent_count=stats.get(p.id, PersonStats()).recent,
                unread_count=stats.get(p.id, PersonStats()).unread,
            )
            for p in people
        ],
        areas=map_areas,
    )


@router.post("/people", response_model=PersonOut, status_code=201)
def create_person(body: PersonCreate, request: Request, db: Session = Depends(get_db)) -> PersonOut:
    person = Person(
        name=body.name.strip(),
        bio=body.bio.strip(),
        photo_url=(body.photo_url or "").strip() or None,
        notes=body.notes,
    )
    db.add(person)
    db.flush()
    created: list[Identity] = []
    try:
        for spec in body.identities:
            created.append(
                create_identity(
                    db,
                    person,
                    spec.platform,
                    spec.values,
                    relation=spec.relation,
                    include_keywords=spec.include_keywords,
                    exclude_keywords=spec.exclude_keywords,
                    refresh_minutes=spec.refresh_minutes,
                    category_ids=spec.category_ids,
                )
            )
    except ValueError as exc:
        db.rollback()
        raise HTTPException(422, str(exc)) from None
    relink_person(db, person.id)
    db.commit()
    _queue_identity_sources(request, created)
    return _person_response(db, person.id)


@router.get("/people/{person_id}", response_model=PersonOut)
def get_person(person_id: int, db: Session = Depends(get_db)) -> PersonOut:
    return person_out(_load_person(db, person_id), PeopleContext.load(db, [person_id]))


@router.patch("/people/{person_id}", response_model=PersonOut)
def update_person(person_id: int, body: PersonUpdate, db: Session = Depends(get_db)) -> PersonOut:
    person = _load_person(db, person_id)
    data = body.model_dump(exclude_unset=True)
    if data.get("name"):
        new_name = data["name"].strip()
        # Keep auto-generated source names in sync ("Old Name · YouTube" → "New Name · YouTube").
        for identity in person.identities:
            if identity.source and identity.source.name.startswith(f"{person.name} · "):
                identity.source.name = (new_name + identity.source.name[len(person.name) :])[:200]
        person.name = new_name
    if "bio" in data and data["bio"] is not None:
        person.bio = data["bio"].strip()
    if "photo_url" in data:
        person.photo_url = (data["photo_url"] or "").strip() or None
    if "notes" in data and data["notes"] is not None:
        person.notes = data["notes"]
    if data.get("muted") is not None:
        person.muted = data["muted"]
    if data.get("notify_level") is not None:
        person.notify_level = data["notify_level"]
    db.commit()
    return _person_response(db, person.id)


@router.delete("/people/{person_id}", status_code=204)
def delete_person(person_id: int, db: Session = Depends(get_db)) -> Response:
    if db.get(Person, person_id) is None:
        raise HTTPException(404, "Person not found")
    # Bulk deletes; the database cascades to identities, their items and item links.
    db.execute(delete(Source).where(Source.person_id == person_id))
    db.execute(delete(Person).where(Person.id == person_id))
    repair_orphans(db)
    db.commit()
    return Response(status_code=204)


@router.get("/people/{person_id}/suggestions", response_model=SuggestionsOut)
def platform_suggestions(person_id: int, hint: str = "", db: Session = Depends(get_db)) -> SuggestionsOut:
    """'Find their platforms': search Open Library, OpenAlex, Bluesky and Wikidata for this person.

    `hint` (e.g. a book title or profession) ranks matching results first, to tell namesakes apart.
    """
    person = _load_person(db, person_id)
    with make_client() as client:
        result = suggest_platforms(person, client, hint[:200])
    out: list[PlatformSuggestion] = []
    for s in result.suggestions:
        try:
            platform = get_platform(s.platform)
        except ValueError:
            continue
        out.append(
            PlatformSuggestion(
                platform=s.platform,
                platform_label=platform.label,
                icon=platform.icon,
                values=s.values,
                label=s.label,
                detail=s.detail,
                source=s.source,
                image_url=s.image_url,
                matches_hint=s.matches_hint,
            )
        )
    profile = ProfileHintOut(**vars(result.profile)) if result.profile else None
    return SuggestionsOut(suggestions=out, profile=profile, notes=result.notes)


# ── Areas ─────────────────────────────────────────────────────────────────────


@router.put("/people/{person_id}/areas/{category_id}", response_model=PersonOut)
def set_area_override(
    person_id: int, category_id: int, body: AreaOverride, db: Session = Depends(get_db)
) -> PersonOut:
    """Add an area by hand ("manual") or hide a derived one ("hidden")."""
    _load_person(db, person_id)
    if db.get(Category, category_id) is None:
        raise HTTPException(404, "Category not found")
    override = db.get(PersonArea, (person_id, category_id))
    if override is None:
        db.add(PersonArea(person_id=person_id, category_id=category_id, origin=body.origin))
    else:
        override.origin = body.origin
    db.commit()
    return _person_response(db, person_id)


@router.delete("/people/{person_id}/areas/{category_id}", response_model=PersonOut)
def clear_area_override(person_id: int, category_id: int, db: Session = Depends(get_db)) -> PersonOut:
    """Remove a manual area or un-hide a derived one (back to automatic)."""
    _load_person(db, person_id)
    override = db.get(PersonArea, (person_id, category_id))
    if override is not None:
        db.delete(override)
        db.commit()
    return _person_response(db, person_id)


# ── Identities ────────────────────────────────────────────────────────────────


def _get_identity(db: Session, identity_id: int) -> Identity:
    identity = db.get(Identity, identity_id)
    if identity is None:
        raise HTTPException(404, "Identity not found")
    return identity


@router.post("/people/{person_id}/identities", response_model=PersonOut, status_code=201)
def add_identity(person_id: int, body: IdentityIn, request: Request, db: Session = Depends(get_db)) -> PersonOut:
    person = _load_person(db, person_id)
    try:
        identity = create_identity(
            db,
            person,
            body.platform,
            body.values,
            relation=body.relation,
            include_keywords=body.include_keywords,
            exclude_keywords=body.exclude_keywords,
            refresh_minutes=body.refresh_minutes,
            category_ids=body.category_ids,
        )
    except ValueError as exc:
        db.rollback()
        raise HTTPException(422, str(exc)) from None
    relink_person(db, person.id)
    db.commit()
    _queue_identity_sources(request, [identity])
    return _person_response(db, person.id)


@router.patch("/identities/{identity_id}", response_model=PersonOut)
def edit_identity(identity_id: int, body: IdentityUpdate, request: Request, db: Session = Depends(get_db)) -> PersonOut:
    identity = _get_identity(db, identity_id)
    try:
        refetch = update_identity(
            db,
            identity,
            values=body.values,
            relation=body.relation,
            include_keywords=body.include_keywords,
            exclude_keywords=body.exclude_keywords,
            refresh_minutes=body.refresh_minutes,
            category_ids=body.category_ids,
        )
    except ValueError as exc:
        db.rollback()
        raise HTTPException(422, str(exc)) from None
    relink_person(db, identity.person_id)
    db.commit()
    if refetch:
        _queue_identity_sources(request, [identity])
    return _person_response(db, identity.person_id)


@router.delete("/identities/{identity_id}", response_model=PersonOut)
def delete_identity(identity_id: int, db: Session = Depends(get_db)) -> PersonOut:
    identity = _get_identity(db, identity_id)
    person_id = identity.person_id
    db.delete(identity)
    relink_person(db, person_id)
    repair_orphans(db)
    db.commit()
    return _person_response(db, person_id)
