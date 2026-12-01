from datetime import datetime

from app.adapters.base import RawItem
from app.adapters.github import GitHubRisingAdapter, build_query, parse_repos
from app.catalog import load_packs
from app.db import SessionLocal
from app.ingestion.fetcher import store_items
from app.models import Source
from app.util import utcnow


def test_github_query_and_parsing():
    adapter = GitHubRisingAdapter()
    cfg = adapter.validate({"query": "emulator", "language": "C++", "topic": "ps5, homebrew", "min_stars": "50", "created_within_days": "30"})
    q = build_query(cfg, now=datetime(2026, 11, 16))
    assert q == "created:>2026-10-17 stars:>=50 emulator language:C++ topic:ps5 topic:homebrew"
    assert adapter.default_name(cfg) == "GitHub rising: emulator"
    assert adapter.validate({})["min_stars"] == 100

    (item,) = parse_repos([{
        "full_name": "boykopovar/AnyPS5", "html_url": "https://github.com/boykopovar/AnyPS5",
        "description": "Tool for automatic PS5 executables porting to Linux and Windows",
        "stargazers_count": 54452, "language": "C++", "topics": ["ps5", "porting"],
        "created_at": "2026-08-03T10:00:00Z", "owner": {"login": "boykopovar"},
    }])
    assert item.guid == "github:boykopovar/anyps5"
    assert item.title == "boykopovar/AnyPS5: Tool for automatic PS5 executables porting to Linux and Windows"
    assert item.excerpt.startswith("★ 54,452 when spotted · created Aug 03 · C++ · ps5, porting.")
    assert item.image_url == "https://opengraph.githubassets.com/1/boykopovar/AnyPS5"
    assert item.published_at is None and item.authors == ["boykopovar"]  # dated by when first spotted


def test_packs_are_valid():
    packs = {p.id: p for p in load_packs()}
    assert {"ai", "career", "open-source", "eu-digital"} <= set(packs)
    assert packs["ai"].category_name == "AI" and len(packs["ai"].items) > 25
    career = packs["career"]
    assert career.category_name == "Career" and len(career.items) > 30
    hn = next(i for i in career.items if i.entry.name == "Hacker News — Front page")
    assert "Kubernetes" in hn.include  # broad feeds are narrowed by keywords


def test_add_pack(client):
    catalog = client.get("/api/catalog").json()
    career = next(p for p in catalog["packs"] if p["id"] == "career")
    assert career["added_count"] == 0 and career["category_exists"] is False

    # You already follow Hacker News (filed elsewhere), with an article about Kubernetes and one that isn't.
    tech = client.post("/api/categories", json={"name": "Tech"}).json()["id"]
    hn = client.post("/api/sources", json={"type": "rss", "config": {"url": "https://hnrss.org/frontpage"},
                                           "rules": [{"category_id": tech}]}).json()
    with SessionLocal() as db:
        store_items(db, db.get(Source, hn["id"]), [
            RawItem(guid="1", url="https://x/1", title="Kubernetes 1.40 released"),
            RawItem(guid="2", url="https://x/2", title="A new café opened"),
        ], utcnow())
        db.commit()

    r = client.post("/api/catalog/packs/career/add")
    assert r.status_code == 200, r.text
    result = r.json()
    assert result["updated_sources"] == 1  # Hacker News: not duplicated, just filed under Career too
    assert result["created_sources"] == career["entry_count"] - 1

    categories = {c["name"]: c for c in client.get("/api/categories").json()}
    assert categories["Career"]["icon"] == "🧭"
    titles = [i["title"] for i in client.get("/api/items", params={"category_id": result["category_id"]}).json()["items"]]
    assert titles == ["Kubernetes 1.40 released"]  # the keyword filter applies to existing articles

    sources = {s["name"]: s for s in client.get("/api/sources").json()}
    assert len([s for s in sources.values() if s["config"].get("url") == "https://hnrss.org/frontpage"]) == 1
    assert sources["GitHub rising — Kubernetes"]["refresh_minutes"] == 120

    # Adding it again changes nothing.
    again = client.post("/api/catalog/packs/career/add").json()
    assert again == {"category_id": result["category_id"], "created_sources": 0, "updated_sources": 0}
    after = next(p for p in client.get("/api/catalog").json()["packs"] if p["id"] == "career")
    assert after["added_count"] == after["entry_count"] and after["category_exists"] is True
    assert client.post("/api/catalog/packs/nope/add").status_code == 404
