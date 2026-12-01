from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer


def _serialize_utc(value: datetime) -> str:
    # DB datetimes are naive UTC; emit an explicit offset so browsers don't treat them as local time.
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.isoformat()


UtcDatetime = Annotated[datetime, PlainSerializer(_serialize_utc, return_type=str)]


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ── Categories ────────────────────────────────────────────────────────────────


class CategoryCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    color: str = Field("#6366f1", max_length=20)
    icon: str = Field("", max_length=16)
    people_only: bool = False


class CategoryUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=100)
    color: str | None = Field(None, max_length=20)
    icon: str | None = Field(None, max_length=16)
    collapsed: bool | None = None
    people_only: bool | None = None


class CategoryOut(ORMModel):
    id: int
    name: str
    color: str
    icon: str
    position: int
    collapsed: bool
    people_only: bool
    unread_count: int = 0
    total_count: int = 0


class CategoryOrder(BaseModel):
    ids: list[int]


# ── Sources ───────────────────────────────────────────────────────────────────


class RuleIn(BaseModel):
    category_id: int
    include_keywords: list[str] = []
    exclude_keywords: list[str] = []


class RuleOut(ORMModel):
    category_id: int
    include_keywords: list[str]
    exclude_keywords: list[str]


class SourceCreate(BaseModel):
    type: str
    name: str | None = Field(None, max_length=200)
    config: dict[str, Any] = {}
    enabled: bool = True
    refresh_minutes: int = Field(30, ge=5, le=1440)
    priority: int = Field(5, ge=1, le=10)
    paywalled: bool = False
    rules: list[RuleIn] = []


class SourceUpdate(BaseModel):
    name: str | None = Field(None, max_length=200)
    config: dict[str, Any] | None = None
    enabled: bool | None = None
    refresh_minutes: int | None = Field(None, ge=5, le=1440)
    priority: int | None = Field(None, ge=1, le=10)
    paywalled: bool | None = None
    rules: list[RuleIn] | None = None


class SourceOut(ORMModel):
    id: int
    type: str
    type_display: str = ""
    name: str
    config: dict[str, Any]
    enabled: bool
    refresh_minutes: int
    priority: int = 5
    paywalled: bool = False
    last_fetched_at: UtcDatetime | None
    last_success_at: UtcDatetime | None
    last_error: str | None
    error_count: int
    created_at: UtcDatetime
    rules: list[RuleOut]
    item_count: int = 0


class DiscoverRequest(BaseModel):
    url: str = Field(min_length=1, max_length=2000)


class SourceCandidate(BaseModel):
    """A source ready to add (from discovery or the catalog)."""

    type: str
    type_display: str
    name: str
    config: dict[str, Any]
    description: str = ""


class DiscoverOut(BaseModel):
    candidates: list[SourceCandidate]


class CatalogEntryOut(SourceCandidate):
    id: str
    group: str
    categories: list[str]  # suggested category names
    paywalled: bool = False
    refresh_minutes: int | None = None
    added_source_id: int | None = None  # set when you already have this source


class PackOut(BaseModel):
    id: str
    name: str
    description: str
    category_name: str
    category_icon: str
    entry_count: int
    added_count: int  # how many of its sources you already have
    category_exists: bool


class PackAddResult(BaseModel):
    category_id: int
    created_sources: int
    updated_sources: int  # existing sources now also filed under the pack's category


class CatalogOut(BaseModel):
    groups: list[str]
    entries: list[CatalogEntryOut]
    packs: list[PackOut] = []


class ConfigFieldOut(BaseModel):
    key: str
    label: str
    type: str
    required: bool
    default: Any
    help: str
    placeholder: str
    advanced: bool = False


class SourceTypeOut(BaseModel):
    type_id: str
    display_name: str
    description: str
    config_fields: list[ConfigFieldOut]


# ── Items ─────────────────────────────────────────────────────────────────────


class SourceRef(BaseModel):
    id: int
    name: str
    type: str
    paywalled: bool = False


class AuthorRef(BaseModel):
    id: int
    name: str
    relation: str = "by"
    person_id: int | None = None


class PersonRef(BaseModel):
    id: int
    name: str
    photo_url: str | None
    relation: str


class CategoryRef(BaseModel):
    id: int
    name: str
    color: str
    icon: str


class ItemOut(BaseModel):
    id: int
    title: str
    url: str
    excerpt: str
    image_url: str | None
    published_at: UtcDatetime | None
    fetched_at: UtcDatetime
    sort_at: UtcDatetime
    is_read: bool
    is_bookmarked: bool
    source: SourceRef
    authors: list[AuthorRef]
    categories: list[CategoryRef]
    people: list[PersonRef] = []
    summary: str | None = None
    score: float = 0.0
    feedback: int = 0
    score_reasons: list[ScoreReason] = []
    # Other sources carrying the same story (see app/dedup.py).
    also: list[AlsoRef] = []
    # Search results: title / excerpt snippet with matched words wrapped in \u0002…\u0003.
    match_title: str | None = None
    match_snippet: str | None = None


class ScoreReason(BaseModel):
    label: str
    points: float


class AlsoRef(BaseModel):
    id: int
    title: str
    url: str
    source: SourceRef


class ItemPage(BaseModel):
    items: list[ItemOut]
    next_cursor: str | None = None


class ItemUpdate(BaseModel):
    is_read: bool | None = None
    is_bookmarked: bool | None = None
    feedback: Literal[-1, 0, 1] | None = None  # 👎 / clear / 👍


# ── Interests & learning ──────────────────────────────────────────────────────


class InterestIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    keywords: list[str] = []
    weight: int = Field(0, ge=-3, le=3)


class InterestUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=100)
    keywords: list[str] | None = None
    weight: int | None = Field(None, ge=-3, le=3)


class InterestOut(BaseModel):
    id: int
    name: str
    keywords: list[str]
    weight: int
    match_count: int = 0  # recent articles this interest matches
    examples: list[str] = []  # a few matching recent titles


class PlatformSuggestion(BaseModel):
    platform: str
    platform_label: str
    icon: str
    values: dict[str, str]
    label: str
    detail: str = ""
    source: str = ""
    image_url: str | None = None
    matches_hint: bool = False


class ProfileHintOut(BaseModel):
    bio: str = ""
    photo_url: str | None = None
    source: str = ""


class SuggestionsOut(BaseModel):
    suggestions: list[PlatformSuggestion]
    profile: ProfileHintOut | None = None
    notes: list[str] = []


class LearnedTerm(BaseModel):
    term: str
    weight: float


class LearningOut(BaseModel):
    liked: int
    disliked: int
    active: bool
    needed: int  # ratings still needed before learning kicks in
    top_liked: list[LearnedTerm]
    top_disliked: list[LearnedTerm]


class MarkReadRequest(BaseModel):
    category_id: int | None = None
    source_id: int | None = None
    author_id: int | None = None
    person_id: int | None = None
    people: bool = False  # all (non-muted) followed people
    item_ids: list[int] | None = None


class SummaryOut(BaseModel):
    item_id: int
    model: str
    text: str
    created_at: UtcDatetime


# ── Authors ───────────────────────────────────────────────────────────────────


class AuthorOut(BaseModel):
    id: int
    name: str
    item_count: int
    sources: list[SourceRef]
    person_id: int | None = None
    person_name: str | None = None


# ── People ────────────────────────────────────────────────────────────────────

Relation = Literal["by", "about"]


class PlatformFieldOut(BaseModel):
    key: str
    label: str
    placeholder: str
    help: str
    required: bool
    prefill: str | None


class PlatformOut(BaseModel):
    id: str
    label: str
    icon: str
    description: str
    relation: str
    creates_source: bool
    fields: list[PlatformFieldOut]


class IdentityIn(BaseModel):
    platform: str
    values: dict[str, Any] = {}
    relation: Relation | None = None
    include_keywords: list[str] = []
    exclude_keywords: list[str] = []
    refresh_minutes: int | None = Field(None, ge=5, le=1440)
    category_ids: list[int] = []  # file this platform's posts under these categories


class IdentityUpdate(BaseModel):
    values: dict[str, Any] | None = None
    relation: Relation | None = None
    include_keywords: list[str] | None = None
    exclude_keywords: list[str] | None = None
    refresh_minutes: int | None = Field(None, ge=5, le=1440)
    category_ids: list[int] | None = None


class IdentityOut(BaseModel):
    id: int
    platform: str
    platform_label: str
    icon: str
    relation: str
    values: dict[str, Any]
    include_keywords: list[str]
    exclude_keywords: list[str]
    author_name: str | None
    source_id: int | None
    category_ids: list[int] = []
    item_count: int = 0
    refresh_minutes: int | None = None
    last_success_at: UtcDatetime | None = None
    last_error: str | None = None
    error_count: int = 0


class PersonCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    bio: str = ""
    photo_url: str | None = None
    notes: str = ""
    identities: list[IdentityIn] = []


class PersonUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=200)
    bio: str | None = None
    photo_url: str | None = None
    notes: str | None = None
    muted: bool | None = None
    notify_level: Literal["off", "by", "all"] | None = None


class PersonOut(BaseModel):
    id: int
    name: str
    bio: str
    photo_url: str | None
    notes: str
    muted: bool
    notify_level: str = "off"
    created_at: UtcDatetime
    identities: list[IdentityOut]
    item_count: int = 0
    unread_count: int = 0
    recent_count: int = 0  # items in the last 30 days
    last_item_at: UtcDatetime | None = None
    areas: list[AreaOut] = []
    hidden_area_ids: list[int] = []


class AreaOut(BaseModel):
    category_id: int
    name: str
    color: str
    icon: str
    origin: Literal["derived", "manual"]
    count: int  # their "by" posts filed under this category
    share: float  # fraction of their categorized posts


class AreaOverride(BaseModel):
    origin: Literal["manual", "hidden"]


class MapPerson(BaseModel):
    id: int
    name: str
    photo_url: str | None
    muted: bool
    recent_count: int
    unread_count: int


class MapMember(BaseModel):
    person_id: int
    origin: str
    share: float


class MapArea(BaseModel):
    id: int  # category id; 0 = people without any area yet
    name: str
    color: str
    icon: str
    members: list[MapMember]


class PeopleMapOut(BaseModel):
    people: list[MapPerson]
    areas: list[MapArea]


# PersonOut references AreaOut, which is defined after it.
PersonOut.model_rebuild()

ItemOut.model_rebuild()
