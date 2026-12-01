from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Author, Item, ItemAuthor, Person, Source
from app.schemas import AuthorOut, SourceRef

router = APIRouter(prefix="/authors", tags=["authors"])


@router.get("/{author_id}", response_model=AuthorOut)
def get_author(author_id: int, db: Session = Depends(get_db)) -> AuthorOut:
    author = db.get(Author, author_id)
    if author is None:
        raise HTTPException(404, "Author not found")
    item_count = db.scalar(select(func.count()).select_from(ItemAuthor).where(ItemAuthor.author_id == author_id)) or 0
    sources = db.execute(
        select(Source.id, Source.name, Source.type)
        .join(Item, Item.source_id == Source.id)
        .join(ItemAuthor, ItemAuthor.item_id == Item.id)
        .where(ItemAuthor.author_id == author_id)
        .distinct()
        .order_by(Source.name)
    ).all()
    person = db.get(Person, author.person_id) if author.person_id else None
    return AuthorOut(
        id=author.id,
        name=author.name,
        item_count=item_count,
        sources=[SourceRef(id=sid, name=name, type=type_) for sid, name, type_ in sources],
        person_id=person.id if person else None,
        person_name=person.name if person else None,
    )
