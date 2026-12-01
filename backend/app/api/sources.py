from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.adapters import get_adapter
from app.adapters.base import SECRET_MASK, SourceAdapter
from app.config import settings
from app.db import get_db
from app.ingestion.routing import reroute_source
from app.dedup import repair_orphans
from app.ranking import rescore_recent
from app.models import Category, CategoryRule, Item, Source
from app.schemas import RuleIn, SourceCreate, SourceOut, SourceUpdate

router = APIRouter(prefix="/sources", tags=["sources"])


def _item_counts(db: Session) -> dict[int, int]:
    return {sid: n for sid, n in db.execute(select(Item.source_id, func.count(Item.id)).group_by(Item.source_id))}


def _secret_keys(type_id: str) -> set[str]:
    try:
        return {f.key for f in get_adapter(type_id).config_fields if f.type == "secret"}
    except KeyError:
        return set()


def mask_config(type_id: str, config: dict[str, Any]) -> dict[str, Any]:
    """Never send stored secrets (passwords, cookies, tokens) back to the browser."""
    secrets = _secret_keys(type_id)
    return {k: (SECRET_MASK if k in secrets and v else v) for k, v in (config or {}).items()}


def merge_secrets(type_id: str, incoming: dict[str, Any], existing: dict[str, Any]) -> dict[str, Any]:
    """A secret sent back as the mask means "unchanged": keep the stored value."""
    merged = dict(incoming)
    for key in _secret_keys(type_id):
        if merged.get(key) == SECRET_MASK:
            merged[key] = (existing or {}).get(key, "")
    return merged


def _out(src: Source, counts: dict[int, int]) -> SourceOut:
    out = SourceOut.model_validate(src)
    out.config = mask_config(src.type, src.config)
    out.item_count = counts.get(src.id, 0)
    try:
        out.type_display = get_adapter(src.type).display_name
    except KeyError:
        out.type_display = f"{src.type} (unknown type)"
    return out


def _get(db: Session, source_id: int) -> Source:
    src = db.get(Source, source_id)
    if src is None:
        raise HTTPException(404, "Source not found")
    return src


def _validate_config(type_id: str, config: dict[str, Any]) -> tuple[SourceAdapter, dict[str, Any]]:
    try:
        adapter = get_adapter(type_id)
    except KeyError:
        raise HTTPException(400, f"Unknown source type '{type_id}'") from None
    try:
        return adapter, adapter.validate(config)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


def _clean_keywords(keywords: list[str]) -> list[str]:
    return list(dict.fromkeys(k.strip() for k in keywords if k.strip()))


def _build_rules(db: Session, rules: list[RuleIn]) -> list[CategoryRule]:
    ids = {r.category_id for r in rules}
    if ids:
        found = set(db.scalars(select(Category.id).where(Category.id.in_(ids))))
        if missing := ids - found:
            raise HTTPException(400, f"Unknown category ids: {sorted(missing)}")
    out: list[CategoryRule] = []
    seen: set[int] = set()
    for r in rules:
        if r.category_id in seen:
            continue
        seen.add(r.category_id)
        out.append(
            CategoryRule(
                category_id=r.category_id,
                include_keywords=_clean_keywords(r.include_keywords),
                exclude_keywords=_clean_keywords(r.exclude_keywords),
            )
        )
    return out


def queue_fetch(request: Request, source_id: int) -> bool:
    if not settings.scheduler_enabled:
        return False
    return request.app.state.scheduler.submit(source_id)


@router.get("", response_model=list[SourceOut])
def list_sources(db: Session = Depends(get_db)) -> list[SourceOut]:
    counts = _item_counts(db)
    # Sources owned by a followed person are managed from their profile instead.
    sources = db.scalars(
        select(Source)
        .where(Source.person_id.is_(None), Source.tracked_story_id.is_(None))
        .options(selectinload(Source.rules))
        .order_by(func.lower(Source.name))
    ).all()
    return [_out(s, counts) for s in sources]


@router.post("", response_model=SourceOut, status_code=201)
def create_source(body: SourceCreate, request: Request, db: Session = Depends(get_db)) -> SourceOut:
    adapter, config = _validate_config(body.type, merge_secrets(body.type, body.config, {}))
    src = Source(
        type=body.type,
        name=(body.name or "").strip() or adapter.default_name(config),
        config=config,
        enabled=body.enabled,
        refresh_minutes=body.refresh_minutes,
        priority=body.priority,
        paywalled=body.paywalled,
    )
    src.rules = _build_rules(db, body.rules)
    db.add(src)
    db.commit()
    db.refresh(src)
    queue_fetch(request, src.id)
    return _out(src, {})


@router.patch("/{source_id}", response_model=SourceOut)
def update_source(source_id: int, body: SourceUpdate, request: Request, db: Session = Depends(get_db)) -> SourceOut:
    src = _get(db, source_id)
    refetch = False
    if body.name is not None and body.name.strip():
        src.name = body.name.strip()
    if body.paywalled is not None:
        src.paywalled = body.paywalled
    if body.config is not None:
        _, config = _validate_config(src.type, merge_secrets(src.type, body.config, src.config))
        if config != src.config:
            src.config = config
            src.etag = None
            src.last_modified = None
            src.error_count = 0
            refetch = True
    if body.enabled is not None:
        refetch = refetch or (body.enabled and not src.enabled)
        src.enabled = body.enabled
    if body.refresh_minutes is not None:
        src.refresh_minutes = body.refresh_minutes
    if body.priority is not None and body.priority != src.priority:
        src.priority = body.priority
        db.flush()
        rescore_recent(db, source_id=src.id)
    if body.rules is not None:
        new_rules = _build_rules(db, body.rules)
        src.rules.clear()
        db.flush()  # delete old rules before inserting (unique category+source)
        src.rules.extend(new_rules)
        db.flush()
        reroute_source(db, src.id)
    db.commit()
    db.refresh(src)
    if refetch and src.enabled:
        queue_fetch(request, src.id)
    return _out(src, _item_counts(db))


@router.delete("/{source_id}", status_code=204)
def delete_source(source_id: int, db: Session = Depends(get_db)) -> Response:
    db.delete(_get(db, source_id))
    db.flush()
    repair_orphans(db)  # other sources' copies of its stories become stories of their own
    db.commit()
    return Response(status_code=204)


@router.post("/{source_id}/refresh")
def refresh_source(source_id: int, request: Request, db: Session = Depends(get_db)) -> dict[str, bool]:
    _get(db, source_id)
    return {"queued": request.app.state.scheduler.submit(source_id)}
