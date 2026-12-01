"""Initial categories and sources, loaded once into an empty database."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import func, select

from app.adapters import get_adapter
from app.config import settings
from app.db import SessionLocal
from app.models import Category, CategoryRule, Source

log = logging.getLogger(__name__)
SEED_FILE = Path(__file__).with_name("seed.yaml")


def _rule(spec: str | dict[str, Any], categories: dict[str, Category]) -> CategoryRule:
    if isinstance(spec, str):
        spec = {"name": spec}
    return CategoryRule(
        category=categories[spec["name"]],
        include_keywords=list(spec.get("include", [])),
        exclude_keywords=list(spec.get("exclude", [])),
    )


def seed_if_empty(path: Path = SEED_FILE) -> bool:
    with SessionLocal() as db:
        if db.scalar(select(func.count(Category.id))):
            return False
        data = yaml.safe_load(path.read_text(encoding="utf-8"))

        categories: dict[str, Category] = {}
        for pos, spec in enumerate(data.get("categories", [])):
            cat = Category(name=spec["name"], color=spec.get("color", "#6366f1"), icon=spec.get("icon", ""), position=pos)
            db.add(cat)
            categories[cat.name] = cat

        for spec in data.get("sources", []):
            adapter = get_adapter(spec["type"])
            config = adapter.validate(spec.get("config", {}))
            src = Source(
                type=spec["type"],
                name=spec.get("name") or adapter.default_name(config),
                config=config,
                refresh_minutes=spec.get("refresh_minutes", settings.default_refresh_minutes),
            )
            src.rules = [_rule(r, categories) for r in spec.get("categories", [])]
            db.add(src)

        db.commit()
        log.info("seeded %d categories and %d sources", len(categories), len(data.get("sources", [])))
        return True
