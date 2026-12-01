"""Followed stories: topics you track over time, such as "Lyme disease vaccine".

A story collects articles two ways:
  • every new article from any of your sources is checked against the story's rule;
  • the story runs its own searches (news, clinical trials, papers, EU law, GitHub releases), so
    updates arrive even when none of your regular sources cover it.

Rule: an article matches when it mentions ALL "must" terms, at least one "any" term (if any are
given), and none of the "exclude" terms (title + excerpt; spaces and hyphens interchangeable).

Milestones are updates that change the story: a clinical trial changing status or posting results,
or words like approved, phase 3 results, recall, rejected.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import delete, insert, select, text
from sqlalchemy.orm import Session

from app.adapters import get_adapter
from app.ingestion.routing import _pattern, item_text, rule_matches
from app.models import Source, StoryLink, TrackedStory
from app.util import clean_keywords, utcnow

# ── Matching ──────────────────────────────────────────────────────────────────


def _has(term: str, text_cf: str) -> bool:
    return bool(_pattern(term.strip().casefold()).search(text_cf))


def story_matches(must: list[str], any_terms: list[str], exclude: list[str], text: str) -> bool:
    if not must and not any_terms:
        return False
    text_cf = text.casefold()
    if not all(_has(t, text_cf) for t in must if t.strip()):
        return False
    if any_terms and not rule_matches(any_terms, [], text):
        return False
    return not (exclude and any(_has(t, text_cf) for t in exclude if t.strip()))


# Headline words that signal the story moved (checked in titles only: research abstracts mention
# "approval" or "efficacy" all the time without anything having happened).
_MILESTONE_WORDS = [
    "approved", "approval", "approves", "authorized", "authorised", "authorization", "licensed",
    "phase 3", "phase III", "topline", "results", "recall", "recalled", "rejected", "rejects", "halted",
    "suspended", "terminated", "fails", "failed", "misses", "breakthrough designation", "fast track",
    "adopted", "enters into force", "signed into law", "launches", "released",
]
_TRIAL_STATUS_RE = re.compile(r"^Trial status: ([^·]+)")


def milestone_reason(source_type: str, title: str, excerpt: str) -> str | None:
    if source_type == "clinical_trials":
        match = _TRIAL_STATUS_RE.match(excerpt or "")
        status = match.group(1).strip() if match else "updated"
        return f"Trial {status.lower()}" + (" · results posted" if "results posted" in (excerpt or "") else "")
    if source_type == "eurlex":
        return "New EU act"
    if source_type in ("pubmed", "papers_search", "papers", "arxiv"):
        return None  # a new paper is an update, not a milestone (unless it's a trial result, above)
    for word in _MILESTONE_WORDS:
        if rule_matches([word], [], title):
            return f"Headline: “{word}”"
    return None


@dataclass
class _Rule:
    id: int
    must: list[str]
    any_terms: list[str]
    exclude: list[str]


class StoryMatcher:
    """Links freshly stored items to the active followed stories (used during ingestion)."""

    def __init__(self, rules: list[_Rule]) -> None:
        self.rules = rules

    @classmethod
    def load(cls, db: Session) -> StoryMatcher:
        stories = db.scalars(select(TrackedStory).where(TrackedStory.status == "active"))
        return cls([_Rule(s.id, s.must_terms or [], s.any_terms or [], s.exclude_terms or []) for s in stories])

    def links(self, item_id: int, source_type: str, title: str, excerpt: str) -> list[dict[str, Any]]:
        if not self.rules:
            return []
        text = item_text(title, excerpt or "")
        rows = []
        for rule in self.rules:
            if story_matches(rule.must, rule.any_terms, rule.exclude, text):
                rows.append({"tracked_story_id": rule.id, "item_id": item_id,
                             "milestone": milestone_reason(source_type, title, excerpt), "added_at": utcnow()})
        return rows


def relink_story(db: Session, story: TrackedStory) -> int:
    """Re-match every stored article to this story (after it's created or its rule changes).

    Articles marked "not relevant" stay hidden. Returns the number of linked articles.
    """
    hidden = set(db.scalars(select(StoryLink.item_id).where(StoryLink.tracked_story_id == story.id, StoryLink.hidden.is_(True))))
    db.execute(delete(StoryLink).where(StoryLink.tracked_story_id == story.id, StoryLink.hidden.is_(False)))
    must, any_terms, exclude = story.must_terms or [], story.any_terms or [], story.exclude_terms or []
    if not must and not any_terms:
        return 0
    # Narrow candidates with the search index, then apply the exact rule in Python.
    values = []
    for item_id, title, excerpt, source_type in _candidate_rows(db, must, any_terms):
        if item_id in hidden or not story_matches(must, any_terms, exclude, item_text(title, excerpt or "")):
            continue
        values.append({"tracked_story_id": story.id, "item_id": item_id,
                       "milestone": milestone_reason(source_type, title, excerpt or ""), "added_at": utcnow()})
    if values:
        db.execute(insert(StoryLink), values)
    return len(values)


def _candidate_rows(db: Session, must: list[str], any_terms: list[str]):  # type: ignore[no-untyped-def]
    """Items that mention the first must term (or any 'any' term) according to the search index."""
    anchors = must[:1] or any_terms
    clauses = " OR ".join('"' + t.replace('"', "") + '"' for t in anchors if t.strip())
    if not clauses:
        return []
    return db.execute(
        text(
            "SELECT items.id, items.title, items.excerpt, sources.type FROM items_fts "
            "JOIN items ON items.id = items_fts.rowid JOIN sources ON sources.id = items.source_id "
            "WHERE items_fts MATCH :q"
        ),
        {"q": clauses},
    ).all()


# ── Searches a story runs itself ──────────────────────────────────────────────


@dataclass(frozen=True)
class SearchKind:
    kind: str
    label: str
    icon: str
    adapter: str
    field_label: str
    placeholder: str
    refresh_minutes: int

    def config(self, query: str) -> dict[str, Any]:
        q = query.strip()
        if self.kind == "news":
            return {"query": q}
        if self.kind in ("trials", "pubmed"):
            return {"term": q}
        if self.kind == "papers":
            return {"query": q}
        if self.kind == "eurlex":
            return {"act_types": "regulation, directive, decision, proposal", "keywords": q, "days": 3650}
        if self.kind == "eu_initiatives":
            return {"text": q}
        if self.kind == "github_releases":
            repo = re.sub(r"^https?://github\.com/", "", q).strip("/")
            repo = "/".join(repo.split("/")[:2])
            if repo.count("/") != 1:
                raise ValueError("Enter a GitHub repository as owner/name, e.g. kubernetes/kubernetes")
            return {"url": f"https://github.com/{repo}/releases.atom"}
        raise ValueError(f"Unknown search kind '{self.kind}'")


SEARCH_KINDS: dict[str, SearchKind] = {
    k.kind: k
    for k in [
        SearchKind("news", "News", "📰", "news_search", "News search", '"Lyme disease" vaccine', 360),
        SearchKind("trials", "Clinical trials", "🧪", "clinical_trials", "Trial search", "Lyme disease vaccine", 1440),
        SearchKind("pubmed", "PubMed papers", "🩺", "pubmed", "PubMed search", "Lyme disease vaccine", 1440),
        SearchKind("papers", "Research papers (any field)", "🎓", "papers_search", "Paper search", "Lyme disease vaccine", 1440),
        SearchKind("eurlex", "EU law (EUR-Lex)", "⚖️", "eurlex", "Words in the act's title", "digital identity", 1440),
        SearchKind("eu_initiatives", "EU initiatives", "🏛️", "eu_initiatives", "Initiative search", "digital identity", 1440),
        SearchKind("github_releases", "GitHub releases", "📦", "rss", "Repository (owner/name)", "kubernetes/kubernetes", 360),
    ]
}


def default_query(kind: str, must: list[str], any_terms: list[str]) -> str:
    """A sensible starting query for a search, built from the story's terms."""
    def q(t: str) -> str:
        return f'"{t}"' if " " in t and kind == "news" else t

    words = [q(t) for t in must] or [q(t) for t in any_terms[:1]]
    if kind == "pubmed" and len(words) > 1:
        return " AND ".join(words)
    return " ".join(words)


def add_search(db: Session, story: TrackedStory, kind: str, query: str) -> Source:
    spec = SEARCH_KINDS.get(kind)
    if spec is None:
        raise ValueError(f"Unknown search kind '{kind}'")
    if not query.strip():
        raise ValueError(f"{spec.label}: enter a search")
    config = get_adapter(spec.adapter).validate(spec.config(query))
    source = Source(
        type=spec.adapter,
        name=f"{story.name} · {spec.label}"[:200],
        config=config,
        refresh_minutes=spec.refresh_minutes,
        tracked_story_id=story.id,
        search_kind=kind,
        enabled=story.status == "active",
    )
    db.add(source)
    db.flush()
    return source


def story_query_of(source: Source) -> str:
    """The editable query of one of a story's searches."""
    cfg = source.config or {}
    if source.search_kind == "github_releases":
        return re.sub(r"^https://github\.com/|/releases\.atom$", "", cfg.get("url", ""))
    if source.search_kind == "eurlex":
        return cfg.get("keywords", "")
    for key in ("query", "term", "text"):
        if cfg.get(key):
            return cfg[key]
    return ""


def clean_terms(terms: Iterable[str] | None) -> list[str]:
    return clean_keywords(list(terms or []))


def mark_viewed(story: TrackedStory) -> None:
    story.last_viewed_at = utcnow()

