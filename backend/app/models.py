from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Table,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base
from app.util import utcnow

item_categories = Table(
    "item_categories",
    Base.metadata,
    Column("item_id", ForeignKey("items.id", ondelete="CASCADE"), primary_key=True),
    Column("category_id", ForeignKey("categories.id", ondelete="CASCADE"), primary_key=True, index=True),
)


class Category(Base):
    __tablename__ = "categories"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    color: Mapped[str] = mapped_column(String(20), default="#6366f1")
    icon: Mapped[str] = mapped_column(String(16), default="")
    position: Mapped[int] = mapped_column(Integer, default=0)
    collapsed: Mapped[bool] = mapped_column(Boolean, default=False)
    # Areas used only for people (hidden from the News feed). Phase 2/3.
    people_only: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    rules: Mapped[list[CategoryRule]] = relationship(back_populates="category", cascade="all, delete-orphan")


class Person(Base):
    """A followed human (author, researcher, journalist)."""

    __tablename__ = "people"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    bio: Mapped[str] = mapped_column(Text, default="")
    photo_url: Mapped[str | None] = mapped_column(Text)
    notes: Mapped[str] = mapped_column(Text, default="")
    # Muted people stay followed but are hidden from the combined People feed.
    muted: Mapped[bool] = mapped_column(Boolean, default=False)
    notify_level: Mapped[str] = mapped_column(String(20), default="off")  # off | by | all (phase 4)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    identities: Mapped[list[Identity]] = relationship(
        back_populates="person", cascade="all, delete-orphan", order_by="Identity.id"
    )


class Identity(Base):
    """Somewhere a person publishes (or is covered).

    Either owns a Source (blog, YouTube, Bluesky, news search, …) whose items all belong to the
    person, or carries an `author_name` that matches item authors across *all* sources (bylines).
    """

    __tablename__ = "identities"

    id: Mapped[int] = mapped_column(primary_key=True)
    person_id: Mapped[int] = mapped_column(ForeignKey("people.id", ondelete="CASCADE"), index=True)
    platform: Mapped[str] = mapped_column(String(30))
    relation: Mapped[str] = mapped_column(String(10), default="by")  # by | about
    # The raw values entered in the UI for this platform (kept for editing).
    values: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    source_id: Mapped[int | None] = mapped_column(ForeignKey("sources.id", ondelete="CASCADE"), unique=True)
    author_name: Mapped[str | None] = mapped_column(String(300))
    # Per-identity filters to tune out chatty accounts.
    include_keywords: Mapped[list[str]] = mapped_column(JSON, default=list)
    exclude_keywords: Mapped[list[str]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    person: Mapped[Person] = relationship(back_populates="identities")
    source: Mapped[Source | None] = relationship(cascade="all, delete-orphan", single_parent=True)


class PersonArea(Base):
    """A person's area of interest (reuses categories). Phase 3."""

    __tablename__ = "person_areas"

    person_id: Mapped[int] = mapped_column(ForeignKey("people.id", ondelete="CASCADE"), primary_key=True)
    category_id: Mapped[int] = mapped_column(ForeignKey("categories.id", ondelete="CASCADE"), primary_key=True)
    origin: Mapped[str] = mapped_column(String(20), default="manual")  # manual | derived


class Source(Base):
    __tablename__ = "sources"

    id: Mapped[int] = mapped_column(primary_key=True)
    type: Mapped[str] = mapped_column(String(50))
    name: Mapped[str] = mapped_column(String(200))
    config: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    refresh_minutes: Mapped[int] = mapped_column(Integer, default=30)
    # 1–10; 5 is neutral. Boosts or demotes this source's articles in "Top" ordering.
    priority: Mapped[int] = mapped_column(Integer, default=5)
    # Needs a subscription to read in full (articles get a 🔒 badge; you read them logged in, in your browser).
    paywalled: Mapped[bool] = mapped_column(Boolean, default=False)

    # Set when the source is a followed person's identity (phase 2).
    person_id: Mapped[int | None] = mapped_column(ForeignKey("people.id", ondelete="CASCADE"))
    # Set when the source is one of a followed story's own searches (news, trials, papers…).
    tracked_story_id: Mapped[int | None] = mapped_column(ForeignKey("tracked_stories.id", ondelete="CASCADE"))
    search_kind: Mapped[str | None] = mapped_column(String(30))
    relation: Mapped[str] = mapped_column(String(10), default="by")  # by | about

    etag: Mapped[str | None] = mapped_column(String(500))
    last_modified: Mapped[str | None] = mapped_column(String(200))
    last_fetched_at: Mapped[datetime | None] = mapped_column(DateTime)
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime)
    last_error: Mapped[str | None] = mapped_column(Text)
    error_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    rules: Mapped[list[CategoryRule]] = relationship(back_populates="source", cascade="all, delete-orphan")


class CategoryRule(Base):
    """Routes items of a source into a category, optionally filtered by keywords."""

    __tablename__ = "category_rules"
    __table_args__ = (UniqueConstraint("category_id", "source_id", name="uq_rule_category_source"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    category_id: Mapped[int] = mapped_column(ForeignKey("categories.id", ondelete="CASCADE"))
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id", ondelete="CASCADE"), index=True)
    include_keywords: Mapped[list[str]] = mapped_column(JSON, default=list)
    exclude_keywords: Mapped[list[str]] = mapped_column(JSON, default=list)

    category: Mapped[Category] = relationship(back_populates="rules")
    source: Mapped[Source] = relationship(back_populates="rules")


class Author(Base):
    __tablename__ = "authors"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(300))
    normalized: Mapped[str] = mapped_column(String(300), unique=True)
    person_id: Mapped[int | None] = mapped_column(ForeignKey("people.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ItemAuthor(Base):
    __tablename__ = "item_authors"

    item_id: Mapped[int] = mapped_column(ForeignKey("items.id", ondelete="CASCADE"), primary_key=True)
    author_id: Mapped[int] = mapped_column(
        ForeignKey("authors.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    position: Mapped[int] = mapped_column(Integer, default=0)
    relation: Mapped[str] = mapped_column(String(10), default="by")

    author: Mapped[Author] = relationship(lazy="joined")


class ItemPerson(Base):
    """Links an item to a followed person: published *by* them or *about* them."""

    __tablename__ = "item_people"

    item_id: Mapped[int] = mapped_column(ForeignKey("items.id", ondelete="CASCADE"), primary_key=True)
    person_id: Mapped[int] = mapped_column(ForeignKey("people.id", ondelete="CASCADE"), primary_key=True, index=True)
    relation: Mapped[str] = mapped_column(String(10), default="by")
    identity_id: Mapped[int | None] = mapped_column(ForeignKey("identities.id", ondelete="SET NULL"), index=True)

    person: Mapped[Person] = relationship(lazy="joined")


class Item(Base):
    __tablename__ = "items"
    __table_args__ = (
        UniqueConstraint("source_id", "guid", name="uq_item_source_guid"),
        Index("ix_items_sort", "sort_at", "id"),
        Index("ix_items_rank", "rank_at", "id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id", ondelete="CASCADE"), index=True)
    guid: Mapped[str] = mapped_column(String(1000))
    url: Mapped[str] = mapped_column(Text)
    canonical_url: Mapped[str] = mapped_column(Text, index=True)
    title: Mapped[str] = mapped_column(Text)
    excerpt: Mapped[str] = mapped_column(Text, default="")
    image_url: Mapped[str | None] = mapped_column(Text)
    published_at: Mapped[datetime | None] = mapped_column(DateTime)
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    sort_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    read_at: Mapped[datetime | None] = mapped_column(DateTime)
    is_bookmarked: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    # Ranking (see app/ranking.py): score in points; rank_at = sort_at shifted by the score,
    # so "Top" ordering is a plain index scan that still favors fresh articles.
    score: Mapped[float] = mapped_column(Float, default=0.0)
    rank_at: Mapped[datetime | None] = mapped_column(DateTime)
    feedback: Mapped[int] = mapped_column(Integer, default=0)  # 1 = more like this, -1 = less, 0 = none
    # Same story as another item (the primary, shown in feeds). See app/dedup.py.
    duplicate_of: Mapped[int | None] = mapped_column(ForeignKey("items.id", ondelete="SET NULL"), index=True)

    source: Mapped[Source] = relationship()
    author_links: Mapped[list[ItemAuthor]] = relationship(
        order_by="ItemAuthor.position", cascade="all, delete-orphan", passive_deletes=True
    )
    categories: Mapped[list[Category]] = relationship(secondary=item_categories, order_by="Category.position")
    people_links: Mapped[list[ItemPerson]] = relationship(cascade="all, delete-orphan", passive_deletes=True)
    # Other sources' copies of this story (only on primaries).
    duplicates: Mapped[list[Item]] = relationship(
        "Item", primaryjoin="Item.id == foreign(Item.duplicate_of)", viewonly=True, order_by="Item.sort_at"
    )
    summary: Mapped[Summary | None] = relationship(cascade="all, delete-orphan", passive_deletes=True)


class Interest(Base):
    """A kind of story you care about (or don't), recognized by keywords."""

    __tablename__ = "interests"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    keywords: Mapped[list[str]] = mapped_column(JSON, default=list)
    weight: Mapped[int] = mapped_column(Integer, default=0)  # -3 (avoid) … +3 (must see)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class TermStat(Base):
    """How often a word appeared in articles you rated 👍 (pos) or 👎 (neg)."""

    __tablename__ = "term_stats"

    term: Mapped[str] = mapped_column(String(100), primary_key=True)
    pos: Mapped[int] = mapped_column(Integer, default=0)
    neg: Mapped[int] = mapped_column(Integer, default=0)


class Summary(Base):
    """Cached on-demand AI summary of an item."""

    __tablename__ = "summaries"

    item_id: Mapped[int] = mapped_column(ForeignKey("items.id", ondelete="CASCADE"), primary_key=True)
    model: Mapped[str] = mapped_column(String(100))
    text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class AlertRule(Base):
    """Notify me when a new article matches these keywords (optionally within a category / above a score)."""

    __tablename__ = "alert_rules"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    keywords: Mapped[list[str]] = mapped_column(JSON, default=list)
    category_id: Mapped[int | None] = mapped_column(ForeignKey("categories.id", ondelete="CASCADE"))
    min_score: Mapped[float | None] = mapped_column(Float)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Notification(Base):
    """An alert raised for one article (at most one per article), shown in the in-app inbox."""

    __tablename__ = "notifications"

    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id", ondelete="CASCADE"), unique=True)
    reason: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    channels: Mapped[list[str]] = mapped_column(JSON, default=list)  # where it was delivered

    item: Mapped[Item] = relationship()


class PushSubscription(Base):
    """A browser/phone that agreed to receive push notifications."""

    __tablename__ = "push_subscriptions"

    id: Mapped[int] = mapped_column(primary_key=True)
    endpoint: Mapped[str] = mapped_column(Text, unique=True)
    p256dh: Mapped[str] = mapped_column(String(200))
    auth: Mapped[str] = mapped_column(String(100))
    user_agent: Mapped[str] = mapped_column(String(300), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class AppSetting(Base):
    """Small key/value settings (e.g. the Discord webhook)."""

    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[Any] = mapped_column(JSON)


class TrackedStory(Base):
    """A story you follow over time (e.g. "Lyme disease vaccine"), see app/tracked.py."""

    __tablename__ = "tracked_stories"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    # An article belongs to the story when it mentions ALL must terms, at least one of the any terms
    # (when given) and none of the exclude terms.
    must_terms: Mapped[list[str]] = mapped_column(JSON, default=list)
    any_terms: Mapped[list[str]] = mapped_column(JSON, default=list)
    exclude_terms: Mapped[list[str]] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(20), default="active")  # active | closed
    alert_level: Mapped[str] = mapped_column(String(20), default="all")  # off | milestones | all
    last_viewed_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class StoryLink(Base):
    """An article on a followed story's timeline."""

    __tablename__ = "story_links"

    tracked_story_id: Mapped[int] = mapped_column(ForeignKey("tracked_stories.id", ondelete="CASCADE"), primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id", ondelete="CASCADE"), primary_key=True, index=True)
    added_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    milestone: Mapped[str | None] = mapped_column(String(100))  # why it's a milestone, if it is
    hidden: Mapped[bool] = mapped_column(Boolean, default=False)  # marked "not relevant"
