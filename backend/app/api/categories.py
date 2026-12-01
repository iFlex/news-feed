from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import case, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased

from app.db import get_db
from app.models import Category, Item, item_categories
from app.schemas import CategoryCreate, CategoryOrder, CategoryOut, CategoryUpdate

router = APIRouter(prefix="/categories", tags=["categories"])


def _stats(db: Session) -> dict[int, tuple[int, int]]:
    """(stories, unread stories) per category: a story counts once even if several copies are filed there."""
    story = aliased(Item)
    story_id = func.coalesce(Item.duplicate_of, Item.id)
    rows = db.execute(
        select(
            item_categories.c.category_id,
            func.count(func.distinct(story_id)),
            func.count(func.distinct(case((story.is_read.is_(False), story.id)))),
        )
        .select_from(item_categories)
        .join(Item, Item.id == item_categories.c.item_id)
        .join(story, story.id == story_id)
        .group_by(item_categories.c.category_id)
    ).all()
    return {cid: (int(total), int(unread)) for cid, total, unread in rows}


def _out(cat: Category, stats: dict[int, tuple[int, int]]) -> CategoryOut:
    out = CategoryOut.model_validate(cat)
    out.total_count, out.unread_count = stats.get(cat.id, (0, 0))
    return out


def _get(db: Session, category_id: int) -> Category:
    cat = db.get(Category, category_id)
    if cat is None:
        raise HTTPException(404, "Category not found")
    return cat


def _commit_unique(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "A category with that name already exists") from None


@router.get("", response_model=list[CategoryOut])
def list_categories(db: Session = Depends(get_db)) -> list[CategoryOut]:
    stats = _stats(db)
    cats = db.scalars(select(Category).order_by(Category.position, Category.id)).all()
    return [_out(c, stats) for c in cats]


@router.post("", response_model=CategoryOut, status_code=201)
def create_category(body: CategoryCreate, db: Session = Depends(get_db)) -> CategoryOut:
    max_pos = db.scalar(select(func.max(Category.position)))
    cat = Category(
        name=body.name.strip(),
        color=body.color,
        icon=body.icon.strip(),
        people_only=body.people_only,
        position=(max_pos + 1) if max_pos is not None else 0,
    )
    db.add(cat)
    _commit_unique(db)
    return _out(cat, {})


@router.put("/order", response_model=list[CategoryOut])
def reorder_categories(body: CategoryOrder, db: Session = Depends(get_db)) -> list[CategoryOut]:
    cats = {c.id: c for c in db.scalars(select(Category))}
    ordered = [cid for cid in body.ids if cid in cats]
    ordered += sorted((cid for cid in cats if cid not in set(ordered)), key=lambda cid: cats[cid].position)
    for pos, cid in enumerate(ordered):
        cats[cid].position = pos
    db.commit()
    return list_categories(db)


@router.patch("/{category_id}", response_model=CategoryOut)
def update_category(category_id: int, body: CategoryUpdate, db: Session = Depends(get_db)) -> CategoryOut:
    cat = _get(db, category_id)
    data = body.model_dump(exclude_unset=True, exclude_none=True)
    if "name" in data:
        data["name"] = data["name"].strip()
    for key, value in data.items():
        setattr(cat, key, value)
    _commit_unique(db)
    return _out(cat, _stats(db))


@router.delete("/{category_id}", status_code=204)
def delete_category(category_id: int, db: Session = Depends(get_db)) -> Response:
    db.delete(_get(db, category_id))
    db.commit()
    return Response(status_code=204)
