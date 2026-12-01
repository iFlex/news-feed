"""Suggest where a person publishes ("Find their platforms").

Queries a few free, key-less services in parallel and returns identities the user can add with
one click. Every provider is best-effort: if one is down or rate-limited, the others still answer.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

import httpx

from app.http import get_with_retry
from app.models import Person
from app.util import normalize_name

log = logging.getLogger(__name__)

# Wikimedia rejects generic browser-like user agents; it asks for a descriptive one.
WIKIMEDIA_UA = "newsfeed/0.1 (self-hosted personal news reader)"


@dataclass
class Suggestion:
    platform: str
    values: dict[str, str]
    label: str
    detail: str = ""
    source: str = ""  # which service suggested it
    image_url: str | None = None
    matches_hint: bool = False  # mentions something from the hint / the person's bio


@dataclass
class ProfileHint:
    bio: str = ""
    photo_url: str | None = None
    source: str = ""


@dataclass
class SuggestResult:
    suggestions: list[Suggestion] = field(default_factory=list)
    profile: ProfileHint | None = None
    notes: list[str] = field(default_factory=list)


def _name_matches(candidate: str, wanted: str) -> bool:
    """'Daniel J. Levitin' matches 'Daniel Levitin': same first and last name."""
    a, b = normalize_name(candidate).replace(".", "").split(), normalize_name(wanted).replace(".", "").split()
    return bool(a and b) and a[0] == b[0] and a[-1] == b[-1]


# ── Providers ─────────────────────────────────────────────────────────────────


def _openalex(client: httpx.Client, name: str) -> tuple[list[Suggestion], ProfileHint | None]:
    resp = client.get("https://api.openalex.org/authors", params={"search": name, "per-page": 5})
    resp.raise_for_status()
    out: list[Suggestion] = []
    authors = sorted(resp.json().get("results", []), key=lambda a: -(a.get("works_count") or 0))
    for author in authors:
        if not _name_matches(author.get("display_name", ""), name) or not author.get("works_count"):
            continue
        institutions = author.get("last_known_institutions") or []
        institution = (institutions[0] or {}).get("display_name", "") if institutions else ""
        detail = " · ".join(p for p in [institution, f"{author['works_count']} works"] if p)
        out.append(
            Suggestion(
                "papers",
                {"author": author["id"].rsplit("/", 1)[-1]},
                f"Research papers by {author['display_name']}",
                detail,
                "OpenAlex",
            )
        )
    return out[:3], None


def _openlibrary(client: httpx.Client, name: str) -> tuple[list[Suggestion], ProfileHint | None]:
    resp = get_with_retry(client, "https://openlibrary.org/search/authors.json", params={"q": name, "limit": 5}, attempts=2)
    resp.raise_for_status()
    docs = [d for d in resp.json().get("docs", []) if _name_matches(d.get("name", ""), name) and d.get("work_count")]
    docs.sort(key=lambda d: -d["work_count"])
    # Common names have several authors, and one author is often split across records
    # ("Daniel J. Levitin", "Daniel Levitin"). Show each record with a known title so the right
    # one(s) can be recognized; each is matched exactly by its id.
    return [
        Suggestion(
            "books",
            {"author": d["key"]},
            f"Books by {d['name']}",
            f"{d['work_count']} works" + (f", e.g. {d['top_work']}" if d.get("top_work") else ""),
            "Open Library",
        )
        for d in docs[:4]
    ], None


def _bluesky(client: httpx.Client, name: str) -> tuple[list[Suggestion], ProfileHint | None]:
    resp = client.get(
        "https://public.api.bsky.app/xrpc/app.bsky.actor.searchActors", params={"q": name, "limit": 10}
    )
    resp.raise_for_status()
    out: list[Suggestion] = []
    for actor in resp.json().get("actors", []):
        if not _name_matches(actor.get("displayName") or "", name):
            continue
        out.append(
            Suggestion(
                "bluesky",
                {"handle": actor["handle"]},
                f"Bluesky @{actor['handle']}",
                (actor.get("description") or "").strip().replace("\n", " ")[:140],
                "Bluesky",
                actor.get("avatar"),
            )
        )
    # No profile hint here: a name search can't tell two people apart, so a photo/bio from it could be
    # someone else's. (Once their real account is added, its avatar fills in the photo automatically.)
    return out[:3], None


def _wikidata_claims(entity: dict[str, Any], prop: str) -> list[Any]:
    return [c["mainsnak"].get("datavalue", {}).get("value") for c in entity.get("claims", {}).get(prop, [])]


def _wikidata(_client: httpx.Client, name: str) -> tuple[list[Suggestion], ProfileHint | None]:
    with httpx.Client(headers={"User-Agent": WIKIMEDIA_UA}, timeout=10.0, follow_redirects=True) as wiki:
        resp = wiki.get(
            "https://www.wikidata.org/w/api.php",
            params={"action": "wbsearchentities", "search": name, "language": "en", "type": "item", "limit": 5, "format": "json"},
        )
        resp.raise_for_status()
        for hit in resp.json().get("search", []):
            entity = wiki.get(f"https://www.wikidata.org/wiki/Special:EntityData/{hit['id']}.json").json()["entities"][hit["id"]]
            humans = [v.get("id") for v in _wikidata_claims(entity, "P31") if isinstance(v, dict)]
            if "Q5" not in humans:
                continue  # not a person
            out: list[Suggestion] = []
            for url in _wikidata_claims(entity, "P856")[:1]:
                out.append(Suggestion("website", {"url": url}, "Official website", url, "Wikidata"))
            for channel in _wikidata_claims(entity, "P2397")[:1]:
                out.append(Suggestion("youtube", {"channel": channel}, "YouTube channel", channel, "Wikidata"))
            for address in _wikidata_claims(entity, "P4033")[:1]:
                out.append(Suggestion("mastodon", {"handle": f"@{address.lstrip('@')}"}, f"Mastodon @{address.lstrip('@')}", "", "Wikidata"))
            for handle in _wikidata_claims(entity, "P12361")[:1]:
                out.append(Suggestion("bluesky", {"handle": handle}, f"Bluesky @{handle}", "", "Wikidata"))
            for openalex_id in _wikidata_claims(entity, "P10283")[:1]:
                out.append(Suggestion("papers", {"author": openalex_id}, "Research papers (verified)", openalex_id, "Wikidata"))
            images = _wikidata_claims(entity, "P18")
            photo = (
                f"https://commons.wikimedia.org/wiki/Special:FilePath/{images[0].replace(' ', '_')}?width=256" if images else None
            )
            description = hit.get("description") or ""
            return out, ProfileHint(bio=description[:1].upper() + description[1:], photo_url=photo, source="Wikidata")
    return [], None


PROVIDERS: dict[str, Callable[[httpx.Client, str], tuple[list[Suggestion], ProfileHint | None]]] = {
    "Wikidata": _wikidata,
    "Open Library": _openlibrary,
    "OpenAlex": _openalex,
    "Bluesky": _bluesky,
}


# ── Orchestration ─────────────────────────────────────────────────────────────


def _identity_key(platform: str, values: dict[str, Any]) -> tuple[str, str]:
    main = next(iter(values.values()), "") if values else ""
    return platform, str(main).strip().lower().lstrip("@")


def _hint_terms(text: str) -> set[str]:
    from app.ranking import tokenize  # local import keeps this module light

    return tokenize(text)


def suggest_platforms(person: Person, client: httpx.Client, hint: str = "") -> SuggestResult:
    """`hint` (e.g. "The Big Short", "neuroscientist") plus the person's bio help pick the right person."""
    name = person.name
    terms = _hint_terms(f"{hint} {person.bio or ''}") - _hint_terms(name)
    result = SuggestResult()
    with ThreadPoolExecutor(max_workers=len(PROVIDERS)) as pool:
        futures = {label: pool.submit(fn, client, name) for label, fn in PROVIDERS.items()}
        answers: dict[str, tuple[list[Suggestion], ProfileHint | None]] = {}
        for label, future in futures.items():
            try:
                answers[label] = future.result(timeout=70)
            except Exception as exc:  # noqa: BLE001 — best effort per provider
                log.info("suggestion provider %s failed: %s", label, exc)
                result.notes.append(f"{label} couldn't be reached right now.")

    for label in PROVIDERS:  # stable order; Wikidata (most authoritative) first
        suggestions, profile = answers.get(label, ([], None))
        if terms:
            for sug in suggestions:
                sug.matches_hint = bool(terms & _hint_terms(f"{sug.label} {sug.detail}"))
            suggestions.sort(key=lambda sug: not sug.matches_hint)  # stable: keeps provider order otherwise
        result.suggestions.extend(suggestions)
        if profile and result.profile is None:
            result.profile = profile

    # Generic options that always make sense for a writer.
    result.suggestions.append(Suggestion("author", {"name": name}, "Byline in your sources", f"Articles credited to “{name}”", "Newsfeed"))
    result.suggestions.append(Suggestion("news", {"query": f'"{name}"'}, "In the news", "Interviews, coverage and appearances", "Newsfeed"))

    # Drop what they already have, and duplicates (e.g. Wikidata + Bluesky search finding the same handle).
    existing = {_identity_key(i.platform, i.values or {}) for i in person.identities}
    # Byline and news searches default to the person's name, so one of each is enough.
    have_platforms = {i.platform for i in person.identities} & {"author", "news"}
    seen: set[tuple[str, str]] = set()
    unique: list[Suggestion] = []
    for s in result.suggestions:
        key = _identity_key(s.platform, s.values)
        if key in existing or key in seen or s.platform in have_platforms:
            continue
        seen.add(key)
        unique.append(s)
    result.suggestions = unique
    return result
