from datetime import datetime

import pytest

from app.adapters.base import SECRET_MASK, RawItem
from app.adapters.eu_initiatives import parse_initiatives
from app.adapters.eurlex import EurLexAdapter, build_query, parse_bindings
from app.adapters.openalex import OpenAlexAdapter, abstract_from_index, parse_works
from app.adapters.openlibrary import parse_books
from app.adapters.rss import parse_header_lines
from app.db import SessionLocal
from app.ingestion.fetcher import store_items
from app.models import Source
from app.people import service, suggest
from app.people.platforms import Built
from app.util import utcnow

# ── Books, papers ─────────────────────────────────────────────────────────────


def test_parse_books_dedupes_editions_and_dates_recent_books_as_new():
    docs = [
        {"key": "/works/OL1W", "title": "Music As Medicine", "first_publish_year": 2026, "author_name": ["Daniel Levitin"], "cover_i": 42},
        {"key": "/works/OL2W", "title": "Successful Aging", "first_publish_year": 2020, "author_name": ["Daniel J. Levitin"]},
        {"key": "/works/OL3W", "title": "Successful aging: A Neuroscientist Explores", "first_publish_year": 2020},
        {"key": "/works/OL4W", "title": "No year"},
    ]
    items = parse_books(docs, now=datetime(2026, 11, 1))
    assert [i.title for i in items] == ["Music As Medicine", "Successful Aging"]
    assert items[0].published_at is None  # this year's book: shows up as new when first seen
    assert items[0].image_url == "https://covers.openlibrary.org/b/id/42-L.jpg"
    assert items[1].published_at == datetime(2020, 1, 1)
    assert items[1].url == "https://openlibrary.org/works/OL2W"


def test_openalex_parsing():
    assert abstract_from_index({"brain": [1], "The": [0], "sings": [2]}) == "The brain sings"
    works = [
        {"id": "https://openalex.org/W1", "display_name": "Neural underpinnings of music", "type": "article",
         "publication_date": "2026-01-01", "doi": "https://doi.org/10.1/x",
         "primary_location": {"source": {"display_name": "Eur J Neurosci"}},
         "authorships": [{"author": {"display_name": "Daniel J. Levitin"}}],
         "abstract_inverted_index": {"We": [0], "study": [1], "music": [2]}},
        {"id": "https://openalex.org/W2", "display_name": "Author response for \"Neural underpinnings\"", "type": "peer-review"},
    ]
    (item,) = parse_works(works)
    assert item.url == "https://doi.org/10.1/x" and item.authors == ["Daniel J. Levitin"]
    assert item.excerpt == "Eur J Neurosci · article. We study music"
    assert OpenAlexAdapter().validate({"author": "https://openalex.org/A5009064022"})["author_id"] == "A5009064022"
    assert "author_id" not in OpenAlexAdapter().validate({"author": "Daniel Levitin"})


# ── EU ────────────────────────────────────────────────────────────────────────


def test_eurlex_query_and_parsing():
    adapter = EurLexAdapter()
    cfg = adapter.validate({"act_types": "regulation, proposal", "keywords": 'digital identity, "eIDAS"'})
    assert cfg["days"] == 120
    with pytest.raises(ValueError):
        adapter.validate({"act_types": "treaty"})
    q = build_query(["REG", "REG_IMPL"], ["digital identity", 'e"IDAS'], datetime(2026, 1, 1), 10)
    assert "resource-type/REG_IMPL>" in q and '"2026-01-01"^^xsd:date' in q
    assert 'CONTAINS(LCASE(STR(?title)), "digital identity")' in q and '"eidas"' in q  # quotes stripped
    bindings = [
        {"celex": {"value": "32024R1183"}, "date": {"value": "2024-04-11"},
         "type": {"value": "http://publications.europa.eu/resource/authority/resource-type/REG"},
         "title": {"value": "Regulation (EU) 2024/1183 amending Regulation (EU) No 910/2014"}},
        {"celex": {"value": "32024R1834R(05)"}, "date": {"value": "2026-10-29"},
         "type": {"value": "http://publications.europa.eu/resource/authority/resource-type/REG"},
         "title": {"value": "Corrigendum"}},
    ]
    (item,) = parse_bindings(bindings)
    assert item.title == "Regulation (EU) 2024/1183 amending Regulation (EU) No 910/2014"
    assert item.url.endswith("CELEX:32024R1183") and item.excerpt == "Regulation · CELEX 32024R1183"
    assert len(parse_bindings(bindings, include_corrigenda=True)) == 2


def test_eu_initiatives_parsing():
    content = [{
        "id": 18953.0, "shortTitle": "Onboarding of users to the European Digital Identity Wallets",
        "foreseenActType": "REG_IMPL", "topics": [{"code": "DIGITAL", "label": "Digital economy"}],
        "currentStatuses": [{"frontEndStage": "PLANNING_WORKFLOW", "receivingFeedbackStatus": "OPEN",
                             "feedbackStartDate": "2026/11/13 12:17:31", "feedbackEndDate": "2027/01/08 23:59:59",
                             "isCurrent": True}],
    }]
    (item,) = parse_initiatives(content)
    assert item.guid == "hys:18953:PLANNING_WORKFLOW"  # a later stage becomes a new item
    assert item.url == "https://ec.europa.eu/info/law/better-regulation/have-your-say/initiatives/18953_en"
    assert item.excerpt == "Call for evidence · feedback open until 2027-01-08 · Implementing regulation · Digital economy"
    assert item.published_at == datetime(2026, 11, 13, 12, 17, 31)


# ── Subscriptions ─────────────────────────────────────────────────────────────


def test_header_lines():
    assert parse_header_lines("Cookie: a=1; b=2\nAuthorization: Bearer xyz\njunk") == {
        "Cookie": "a=1; b=2",
        "Authorization": "Bearer xyz",
    }


def test_secrets_are_masked_and_kept(client):
    r = client.post(
        "/api/sources",
        json={"type": "rss", "paywalled": True,
              "config": {"url": "https://paid.example.com/feed", "username": "me", "password": "hunter2",
                         "extra_headers": "Cookie: session=abc"}},
    )
    assert r.status_code == 201, r.text
    src = r.json()
    assert src["paywalled"] is True
    assert src["config"]["password"] == SECRET_MASK and src["config"]["extra_headers"] == SECRET_MASK
    assert src["config"]["username"] == "me"

    # Sending the mask back keeps the stored secret; a new value replaces it; empty clears it.
    client.patch(f"/api/sources/{src['id']}", json={"config": {**src["config"], "username": "me2"}})
    with SessionLocal() as db:
        stored = db.get(Source, src["id"]).config
        assert stored["password"] == "hunter2" and stored["extra_headers"] == "Cookie: session=abc"
        assert stored["username"] == "me2"
    client.patch(f"/api/sources/{src['id']}", json={"config": {"url": "https://paid.example.com/feed", "password": "new"}})
    with SessionLocal() as db:
        stored = db.get(Source, src["id"]).config
        assert stored["password"] == "new" and "extra_headers" not in stored

    with SessionLocal() as db:
        store_items(db, db.get(Source, src["id"]), [RawItem(guid="1", url="https://paid.example.com/1", title="Paid story")], utcnow())
        db.commit()
    item = client.get("/api/items").json()["items"][0]
    assert item["source"]["paywalled"] is True

    types = {t["type_id"]: t for t in client.get("/api/source-types").json()}
    password = next(f for f in types["rss"]["config_fields"] if f["key"] == "password")
    assert password["type"] == "secret" and password["advanced"] is True


# ── People: page discovery and suggestions ────────────────────────────────────


def test_website_identity_discovers_feed(client, monkeypatch):
    seen = {}

    def fake_resolve(built: Built) -> Built:
        seen["url"] = built.config["url"]
        return Built("rss", {"url": "https://levitin.example.com/feed/"})

    monkeypatch.setattr(service, "_resolve_feed", fake_resolve)
    r = client.post("/api/people", json={"name": "Daniel Levitin", "identities": [
        {"platform": "website", "values": {"url": "https://levitin.example.com"}},
        {"platform": "books", "values": {}},
        {"platform": "papers", "values": {"author": "A5009064022"}},
    ]})
    assert r.status_code == 201, r.text
    assert seen["url"] == "https://levitin.example.com"
    sources = {s.type: s.config for s in SessionLocal().query(Source).filter(Source.person_id == r.json()["id"])}
    assert sources["rss"] == {"url": "https://levitin.example.com/feed/"}
    assert sources["books"] == {"author": "Daniel Levitin"}
    assert sources["papers"]["author_id"] == "A5009064022"

    # Editing only filters must not trigger another lookup.
    seen.clear()
    website = next(i for i in r.json()["identities"] if i["platform"] == "website")
    client.patch(f"/api/identities/{website['id']}", json={"exclude_keywords": ["sale"]})
    assert seen == {}


def test_suggestions(client, monkeypatch):
    person = client.post("/api/people", json={"name": "Daniel Levitin", "identities": [{"platform": "news", "values": {}}]}).json()

    def fake_openalex(_client, name):
        return [
            suggest.Suggestion("papers", {"author": "A2"}, f"Research papers by {name}", "Baylor College of Medicine · 448 works", "OpenAlex"),
            suggest.Suggestion("papers", {"author": "A1"}, f"Research papers by {name}", "McGill University · 165 works", "OpenAlex"),
        ], None

    def fake_bluesky(_client, name):
        return [suggest.Suggestion("bluesky", {"handle": "levitin.bsky.social"}, "Bluesky @levitin.bsky.social", "", "Bluesky")], None

    def broken(_client, _name):
        raise RuntimeError("rate limited")

    monkeypatch.setattr(suggest, "PROVIDERS", {"Wikidata": broken, "OpenAlex": fake_openalex, "Bluesky": fake_bluesky})
    data = client.get(f"/api/people/{person['id']}/suggestions").json()
    platforms = [s["platform"] for s in data["suggestions"]]
    assert platforms == ["papers", "papers", "bluesky", "author"]  # "news" already exists
    assert data["suggestions"][0]["icon"] and data["suggestions"][0]["platform_label"] == "Research papers"
    assert data["profile"] is None  # name-search matches never supply a photo/bio
    assert data["notes"] == ["Wikidata couldn't be reached right now."]

    # A hint ranks the right namesake first and marks it.
    hinted = client.get(f"/api/people/{person['id']}/suggestions", params={"hint": "McGill neuroscientist"}).json()
    assert hinted["suggestions"][0]["values"] == {"author": "A1"} and hinted["suggestions"][0]["matches_hint"] is True
    assert hinted["suggestions"][1]["matches_hint"] is False

    # Once added, a suggestion disappears.
    client.post(f"/api/people/{person['id']}/identities", json={"platform": "bluesky", "values": {"handle": "levitin.bsky.social"}})
    platforms = [s["platform"] for s in client.get(f"/api/people/{person['id']}/suggestions").json()["suggestions"]]
    assert "bluesky" not in platforms


def test_name_matching():
    assert suggest._name_matches("Daniel J. Levitin", "Daniel Levitin")
    assert not suggest._name_matches("Maor Daniel Levitin", "Daniel Levitin")
