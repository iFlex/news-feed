"""Full-text search helpers (SQLite FTS5 index `items_fts`, see db.setup_search_index)."""

from __future__ import annotations

import re

from sqlalchemy import text
from sqlalchemy.orm import Session

_PHRASE_RE = re.compile(r'"([^"]+)"')
_TERM_RE = re.compile(r"[\w][\w+#.\-]*", re.UNICODE)
_NEGATED_RE = re.compile(r"(?:^|\s)-([\w][\w+#.\-]*)", re.UNICODE)

# Markers around matched words in titles/snippets; the frontend turns them into <mark>.
HIGHLIGHT_START = "\u0002"
HIGHLIGHT_END = "\u0003"


def _quote(term: str) -> str:
    return '"' + term.replace('"', "") + '"'


_SUFFIXES = ("ments", "ment", "ings", "ing", "ers", "er", "ies", "es", "ed", "s", "ly")


def stem_prefix(term: str) -> str:
    """Strip one common English suffix so a prefix search covers the word's variants:
    deployments → deploy (matches deploy, deploying, deployed), kubernetes → kubernet."""
    lower = term.lower()
    if len(lower) > 5 and lower.isalpha():
        for suffix in _SUFFIXES:
            if lower.endswith(suffix) and len(lower) - len(suffix) >= 4:
                return term[: len(term) - len(suffix)]
    return term


def fts_query(user_query: str) -> str | None:
    """Turn what someone types into a safe FTS5 query.

    • words are ANDed and prefix-matched (with a light suffix strip): kube → kubernetes,
      deployments → deploy*
    • "quoted phrases" match exactly
    • -word excludes a word
    Everything is quoted, so FTS5 syntax characters in the input can't break the query.
    """
    phrases = [p.strip() for p in _PHRASE_RE.findall(user_query) if p.strip()]
    rest = _PHRASE_RE.sub(" ", user_query)
    negated = _NEGATED_RE.findall(rest)
    rest = _NEGATED_RE.sub(" ", rest)
    terms = [t.strip(".-") for t in _TERM_RE.findall(rest) if t.strip(".-")]
    positives = [_quote(p) for p in phrases] + [_quote(stem_prefix(t)) + "*" for t in terms]
    if not positives:
        return None
    query = " AND ".join(positives)
    for word in negated:
        query += f" NOT {_quote(word)}"
    return query


# Story ids (primary item ids) whose primary or any copy matches, with the best bm25 rank.
# Title matches weigh 10× more than excerpt matches.
# bm25() only works directly in an FTS query, so rank in a materialized CTE first, then group.
STORY_MATCHES_SQL = """
WITH hits AS MATERIALIZED (
    SELECT rowid AS item_id, bm25(items_fts, 10.0, 1.0) AS rank FROM items_fts WHERE items_fts MATCH :q
)
SELECT coalesce(items.duplicate_of, items.id) AS story_id, min(hits.rank) AS rank
FROM hits JOIN items ON items.id = hits.item_id
GROUP BY story_id
"""


def highlights(db: Session, query: str, item_ids: list[int]) -> dict[int, tuple[str, str]]:
    """{item_id: (title with marks, excerpt snippet with marks)} for items that matched directly."""
    if not item_ids:
        return {}
    rows = db.execute(
        text(
            "SELECT rowid, highlight(items_fts, 0, :s, :e), snippet(items_fts, 1, :s, :e, '…', 24) "
            "FROM items_fts WHERE items_fts MATCH :q AND rowid IN (SELECT value FROM json_each(:ids))"
        ),
        {"q": query, "s": HIGHLIGHT_START, "e": HIGHLIGHT_END, "ids": "[" + ",".join(map(str, item_ids)) + "]"},
    )
    return {row[0]: (row[1], row[2]) for row in rows}
