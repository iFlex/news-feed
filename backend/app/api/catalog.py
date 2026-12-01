from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.adapters import get_adapter
from app.api.sources import queue_fetch
from app.catalog import load_catalog, load_packs, source_key
from app.db import get_db
from app.discovery import DiscoveryError, discover
from app.http import make_client
from app.ingestion.routing import reroute_source
from app.models import Category, CategoryRule, Source
from app.schemas import CatalogEntryOut, CatalogOut, DiscoverOut, DiscoverRequest, PackAddResult, PackOut, SourceCandidate

router = APIRouter(tags=["catalog"])


def _type_display(type_id: str) -> str:
    try:
        return get_adapter(type_id).display_name
    except KeyError:
        return type_id


@router.get("/catalog", response_model=CatalogOut)
def get_catalog(db: Session = Depends(get_db)) -> CatalogOut:
    groups, entries = load_catalog()
    existing = {source_key(t, c or {}): sid for sid, t, c in db.execute(select(Source.id, Source.type, Source.config))}
    category_names = {name.lower() for name in db.scalars(select(Category.name))}
    return CatalogOut(
        groups=groups,
        entries=[
            CatalogEntryOut(
                id=e.id,
                group=e.group,
                type=e.type,
                type_display=_type_display(e.type),
                name=e.name,
                config=e.config,
                description=e.description,
                categories=e.categories,
                paywalled=e.paywalled,
                refresh_minutes=e.refresh_minutes,
                added_source_id=existing.get(source_key(e.type, e.config)),
            )
            for e in entries
        ],
        packs=[
            PackOut(
                id=p.id,
                name=p.name,
                description=p.description,
                category_name=p.category_name,
                category_icon=p.category_icon,
                entry_count=len(p.items),
                added_count=sum(1 for i in p.items if source_key(i.entry.type, i.entry.config) in existing),
                category_exists=p.category_name.lower() in category_names,
            )
            for p in load_packs()
        ],
    )


@router.post("/sources/discover", response_model=DiscoverOut)
def discover_sources(body: DiscoverRequest) -> DiscoverOut:
    """Find addable feeds behind a website, feed URL, YouTube channel, Bluesky profile or arXiv link."""
    try:
        with make_client() as client:
            candidates = discover(client, body.url)
    except DiscoveryError as exc:
        raise HTTPException(422, str(exc)) from None
    return DiscoverOut(
        candidates=[
            SourceCandidate(
                type=c.type, type_display=_type_display(c.type), name=c.name, config=c.config, description=c.description
            )
            for c in candidates
        ]
    )


@router.post("/catalog/packs/{pack_id}/add", response_model=PackAddResult)
def add_pack(pack_id: str, request: Request, db: Session = Depends(get_db)) -> PackAddResult:
    """Add every source in a pack, filed under the pack's category (created if needed).

    Sources you already have aren't duplicated; they're just also filed under the category.
    """
    pack = next((p for p in load_packs() if p.id == pack_id), None)
    if pack is None:
        raise HTTPException(404, "Pack not found")

    category = db.scalar(select(Category).where(func.lower(Category.name) == pack.category_name.lower()))
    if category is None:
        max_pos = db.scalar(select(func.max(Category.position)))
        category = Category(
            name=pack.category_name,
            color=pack.category_color,
            icon=pack.category_icon,
            position=(max_pos + 1) if max_pos is not None else 0,
        )
        db.add(category)
        db.flush()

    existing = {source_key(s.type, s.config or {}): s for s in db.scalars(select(Source).where(Source.person_id.is_(None)))}
    created: list[Source] = []
    updated: list[Source] = []
    for item in pack.items:
        entry = item.entry
        source = existing.get(source_key(entry.type, entry.config))
        if source is None:
            source = Source(
                type=entry.type,
                name=entry.name,
                config=dict(entry.config),
                paywalled=entry.paywalled,
                refresh_minutes=entry.refresh_minutes or 30,
            )
            source.rules = [CategoryRule(category_id=category.id, include_keywords=item.include)]
            db.add(source)
            created.append(source)
        elif not any(r.category_id == category.id for r in source.rules):
            source.rules.append(CategoryRule(category_id=category.id, include_keywords=item.include))
            updated.append(source)
    db.flush()
    for source in updated:
        reroute_source(db, source.id)  # file their existing articles under the category too
    db.commit()
    for source in created:
        queue_fetch(request, source.id)
    return PackAddResult(category_id=category.id, created_sources=len(created), updated_sources=len(updated))
