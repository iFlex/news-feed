from dataclasses import asdict

from fastapi import APIRouter

from app.adapters import all_adapters
from app.schemas import ConfigFieldOut, SourceTypeOut

router = APIRouter(tags=["meta"])


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/source-types", response_model=list[SourceTypeOut])
def source_types() -> list[SourceTypeOut]:
    return [
        SourceTypeOut(
            type_id=a.type_id,
            display_name=a.display_name,
            description=a.description,
            config_fields=[ConfigFieldOut(**asdict(f)) for f in a.config_fields],
        )
        for a in all_adapters()
    ]
