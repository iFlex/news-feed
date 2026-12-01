from datetime import timedelta

from app import dedup
from app.adapters.base import RawItem
from app.db import SessionLocal
from app.ingestion.fetcher import store_items
from app.models import Item, Source
from app.search import HIGHLIGHT_END, HIGHLIGHT_START, fts_query
from app.util import utcnow


def _source(client, url, priority=5, rules=None):
    return client.post(
        "/api/sources", json={"type": "rss", "config": {"url": url}, "priority": priority, "rules": rules or []}
    ).json()


def _store(source_id, raw):
    with SessionLocal() as db:
        items = store_items(db, db.get(Source, source_id), raw, utcnow())
        db.commit()
        return [i.id for i in items]


def _items(client, **params):
    return client.get("/api/items", params=params).json()["items"]


# ── Unit ──────────────────────────────────────────────────────────────────────


def test_title_similarity():
    t = dedup.title_tokens
    assert t("Kubernetes 1.32 released with sidecar containers") == {"kubernetes", "1.32", "released", "sidecar", "containers"}
    assert dedup.same_story(t("Kubernetes 1.32 released with sidecar containers"), t("Kubernetes 1.32 released: sidecar containers GA"))
    assert not dedup.same_story(t("Kubernetes 1.32 released"), t("Kubernetes 1.33 released"))  # different versions
    assert not dedup.same_story(t("Security updates for Monday"), t("Security updates for Tuesday"))
    assert not dedup.same_story(t("Apple"), t("Apple"))  # too little to go on


def test_fts_query_builder():
    assert fts_query("kube operators") == '"kube"* AND "operator"*'
    assert fts_query("Deployments") == '"Deploy"*'
    assert fts_query('"zero day" chrome -android') == '"zero day" AND "chrome"* NOT "android"'
    assert fts_query('evil" OR NEAR(') == '"evil"* AND "OR"* AND "NEAR"*'  # syntax is neutralized
    assert fts_query("  ...  ") is None


# ── Merging ───────────────────────────────────────────────────────────────────


def test_same_url_and_similar_titles_merge(client):
    tech = client.post("/api/categories", json={"name": "Tech"}).json()["id"]
    infra = client.post("/api/categories", json={"name": "Infra"}).json()["id"]
    blog = _source(client, "https://blog.example.com/feed", priority=8, rules=[{"category_id": infra}])
    hn = _source(client, "https://hn.example.com/feed", priority=4, rules=[{"category_id": tech}])
    news = _source(client, "https://news.example.com/feed", rules=[{"category_id": tech}])

    # HN first, then the blog post itself (higher priority), then a news write-up with a similar headline.
    _store(hn["id"], [RawItem(guid="h1", url="https://blog.example.com/post?utm_source=hn", title="How we scaled Kafka to 10 trillion messages")])
    _store(blog["id"], [RawItem(guid="b1", url="https://blog.example.com/post", title="How we scaled Kafka to 10 trillion messages a day")])
    _store(news["id"], [
        RawItem(guid="n1", url="https://news.example.com/a", title="Company scaled Kafka to 10 trillion messages a day"),
        RawItem(guid="n2", url="https://news.example.com/b", title="Something else entirely happened today"),
    ])

    stories = _items(client)
    assert [s["title"] for s in stories].count("How we scaled Kafka to 10 trillion messages a day") == 1
    kafka = next(s for s in stories if "Kafka" in s["title"])
    assert kafka["source"]["name"] == "blog.example.com"  # the first-hand, higher-priority copy leads
    assert {a["source"]["name"] for a in kafka["also"]} == {"hn.example.com", "news.example.com"}
    assert any(r["label"] == "Covered by 3 sources" for r in kafka["score_reasons"])
    assert len(stories) == 2

    # The story shows in every category any copy is filed under, counted once.
    assert [s["id"] for s in _items(client, category_id=tech)] == [s["id"] for s in stories]
    assert [s["title"] for s in _items(client, category_id=infra)] == [kafka["title"]]
    counts = {c["name"]: c for c in client.get("/api/categories").json()}
    assert counts["Tech"]["total_count"] == 2 and counts["Infra"]["total_count"] == 1

    # Reading the story reads every copy; the source view still lists raw items.
    client.patch(f"/api/items/{kafka['id']}", json={"is_read": True})
    counts = {c["name"]: c for c in client.get("/api/categories").json()}
    assert counts["Tech"]["unread_count"] == 1 and counts["Infra"]["unread_count"] == 0
    hn_items = _items(client, source_id=hn["id"])
    assert len(hn_items) == 1 and hn_items[0]["is_read"] is True

    # Category "mark all read" covers stories whose copies are filed there.
    client.post("/api/items/mark-read", json={"category_id": tech})
    assert all(i["is_read"] for i in _items(client, category_id=tech))

    # Deleting the leading source promotes a remaining copy.
    client.delete(f"/api/sources/{blog['id']}")
    titles = [s["title"] for s in _items(client)]
    assert "How we scaled Kafka to 10 trillion messages" in titles or "Company scaled Kafka to 10 trillion messages a day" in titles


def test_duplicates_do_not_alert_and_backfill(client):
    a = _source(client, "https://a.example.com/feed")
    b = _source(client, "https://b.example.com/feed")
    client.post("/api/alerts/rules", json={"name": "Raft", "keywords": ["Raft"]})
    [first] = _store(a["id"], [RawItem(guid="1", url="https://x.example.com/raft", title="New Raft implementation released in Rust")])
    [second] = _store(b["id"], [RawItem(guid="2", url="https://x.example.com/raft", title="New Raft implementation released in Rust")])
    from app import alerts

    with SessionLocal() as db:
        assert db.get(Item, second).duplicate_of == first
        matched = alerts.find_alerts(db, [db.get(Item, first), db.get(Item, second)])
        assert [i.id for i, _ in matched] == [first]

        # Backfill merges stories stored before merging existed.
        db.get(Item, second).duplicate_of = None
        db.commit()
        assert dedup.backfill(db) == 1
        db.commit()
        assert db.get(Item, second).duplicate_of == first


def test_shared_homepage_links_do_not_merge(client):
    # Feeds like kernel.org releases link every item to the same page; that's not one story.
    kernel = _source(client, "https://kernel.example.org/feed")
    other = _source(client, "https://other.example.org/feed")
    _store(kernel["id"], [
        RawItem(guid="1", url="https://www.kernel.org/", title="next-20261113: linux-next"),
        RawItem(guid="2", url="https://www.kernel.org/", title="7.4-rc3: mainline"),
    ])
    _store(other["id"], [RawItem(guid="3", url="https://www.kernel.org/", title="Something unrelated about kernels")])
    assert len(_items(client)) == 3
    # Same URL within one source isn't a merge either (a feed re-publishing under a new guid).
    _store(other["id"], [RawItem(guid="4", url="https://other.example.org/post", title="A post"),
                         RawItem(guid="5", url="https://other.example.org/post", title="A post (updated)")])
    assert len(_items(client)) == 5


def test_old_and_differently_dated_papers_merge(client):
    # Two indexes list the same paper months ago, one with its online date and one with its print date.
    pubmed = _source(client, "https://pubmed.example.com/feed")
    openalex = _source(client, "https://openalex.example.com/feed")
    _store(openalex["id"], [RawItem(guid="o1", url="https://doi.org/10.1/abc", title="Booster vaccination with an investigational Lyme disease vaccine in children",
                                    published_at=utcnow() - timedelta(days=80))])
    _store(pubmed["id"], [RawItem(guid="p1", url="https://pubmed.ncbi.nlm.nih.gov/1/", title="Booster vaccination with an investigational Lyme disease vaccine in children",
                                  published_at=utcnow() - timedelta(days=15))])
    assert len(_items(client)) == 1
    # Same-day copies of an old paper merge even though they're far older than "now".
    _store(openalex["id"], [RawItem(guid="o2", url="https://doi.org/10.1/x", title="Rapid motility arrest of the Lyme disease spirochete",
                                    published_at=utcnow() - timedelta(days=40))])
    _store(pubmed["id"], [RawItem(guid="p2", url="https://pubmed.ncbi.nlm.nih.gov/2/", title="Rapid Motility Arrest of the Lyme Disease Spirochete",
                                  published_at=utcnow() - timedelta(days=40))])
    assert len(_items(client)) == 2


def test_items_older_than_window_do_not_merge(client):
    a = _source(client, "https://a.example.com/feed")
    b = _source(client, "https://b.example.com/feed")
    # Similar (not identical) headlines only merge within 72 hours.
    _store(a["id"], [RawItem(guid="1", url="https://a/1", title="Postgres 18 brings asynchronous IO to everyone",
                            published_at=utcnow() - timedelta(days=10))])
    _store(b["id"], [RawItem(guid="2", url="https://b/2", title="Postgres 18 brings asynchronous IO to all users")])
    assert len(_items(client)) == 2


# ── Search ────────────────────────────────────────────────────────────────────


def test_search(client):
    a = _source(client, "https://a.example.com/feed")
    b = _source(client, "https://b.example.com/feed")
    _store(a["id"], [
        RawItem(guid="1", url="https://a/1", title="Deploying Kubernetes operators safely", excerpt="A guide to rollouts."),
        RawItem(guid="2", url="https://a/2", title="Cooking pasta", excerpt="Nothing about kubernetes deployments here, honestly."),
        RawItem(guid="3", url="https://a/3", title="Zero-day in Chrome patched", excerpt="Update now."),
    ])
    _store(b["id"], [RawItem(guid="4", url="https://b/4", title="Deploying Kubernetes operators safely at scale")])

    # Stemming + prefix: "deploy kube" finds "Deploying Kubernetes"; the duplicate merges into one story.
    hits = _items(client, q="deploy kube", sort="relevance")
    assert [h["title"] for h in hits][0] == "Deploying Kubernetes operators safely"
    assert len(hits) == 2  # the story (title match) ranks above the excerpt-only match
    assert hits[0]["also"] and hits[0]["match_title"] == f"{HIGHLIGHT_START}Deploying{HIGHLIGHT_END} {HIGHLIGHT_START}Kubernetes{HIGHLIGHT_END} operators safely"
    assert HIGHLIGHT_START in hits[1]["match_snippet"]

    assert [h["title"] for h in _items(client, q='"zero day"')] == ["Zero-day in Chrome patched"]
    assert _items(client, q="kubernetes -pasta", sort="relevance")[0]["title"].startswith("Deploying")
    assert all("Cooking" not in h["title"] for h in _items(client, q="kubernetes -pasta"))
    assert _items(client, q="nonexistentword") == []
    assert _items(client, q="...") == []

    # Paging through relevance results.
    page1 = client.get("/api/items", params={"q": "kubernetes", "sort": "relevance", "limit": 1}).json()
    page2 = client.get("/api/items", params={"q": "kubernetes", "sort": "relevance", "limit": 1, "cursor": page1["next_cursor"]}).json()
    assert page1["items"][0]["id"] != page2["items"][0]["id"] and page2["next_cursor"] is None

    # The index follows edits and deletions.
    with SessionLocal() as db:
        item = db.query(Item).filter(Item.title == "Cooking pasta").one()
        item.title = "Cooking pasta with Rust"
        db.commit()
    assert [h["title"] for h in _items(client, q="rust")] == ["Cooking pasta with Rust"]
    client.delete(f"/api/sources/{a['id']}")
    assert [h["title"] for h in _items(client, q="kubernetes")] == ["Deploying Kubernetes operators safely at scale"]
