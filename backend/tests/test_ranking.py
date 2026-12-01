from datetime import timedelta
from types import SimpleNamespace

from sqlalchemy import inspect, text

from app.adapters.base import RawItem
from app.db import SessionLocal, _upgrade_existing_tables, engine
from app.ingestion.fetcher import store_items
from app.models import Source
from app.ranking import Scorer, tokenize
from app.util import utcnow


def _interest(name, weight, keywords):
    return SimpleNamespace(name=name, weight=weight, keywords=keywords)


def test_scorer_netflix_example():
    scorer = Scorer(
        interests=[_interest("Data infrastructure", 2, ["Hadoop"]), _interest("Corporate deals", -2, ["acquired"])],
        term_weights={},
    )
    hadoop = scorer.score(5, "Netflix has implemented a new version of Hadoop")
    deal = scorer.score(9, "Warner Bros was acquired by Netflix")  # even from a higher-priority source
    assert hadoop.total == 2.0 and hadoop.reasons == [("Interest: Data infrastructure", 2.0)]
    assert deal.total == 0.0  # +2 priority, −2 boring interest
    assert hadoop.total > deal.total
    assert scorer.score(1, "anything").total == -2.0
    assert scorer.score(10, "anything").total == 2.5


def test_tokenize_skips_noise():
    assert tokenize("The new Kafka 3.0 release is HERE!") == {"kafka", "release"}


def _store(source_id, raw):
    with SessionLocal() as db:
        store_items(db, db.get(Source, source_id), raw, utcnow())
        db.commit()


def _titles(client, **params):
    return [i["title"] for i in client.get("/api/items", params=params).json()["items"]]


def test_top_ordering_interests_priority_and_feedback(client):
    src = client.post("/api/sources", json={"type": "rss", "config": {"url": "https://netflix.example.com/feed"}}).json()
    low = client.post(
        "/api/sources", json={"type": "rss", "config": {"url": "https://low.example.com/feed"}, "priority": 2}
    ).json()
    assert src["priority"] == 5 and low["priority"] == 2

    now = utcnow()
    _store(src["id"], [
        RawItem(guid="h", url="https://n/h", title="Netflix has implemented a new version of Hadoop", published_at=now - timedelta(hours=3)),
        RawItem(guid="w", url="https://n/w", title="Warner Bros was acquired by Netflix", published_at=now - timedelta(minutes=5)),
    ])
    _store(low["id"], [RawItem(guid="l", url="https://l/1", title="Something from a low-priority source", published_at=now)])

    # Without interests: Latest is chronological; Top demotes the low-priority source.
    assert _titles(client)[0] == "Something from a low-priority source"
    assert _titles(client, sort="top")[-1] == "Something from a low-priority source"

    # Interests re-rank existing articles.
    r = client.post("/api/interests", json={"name": "Data infrastructure", "keywords": ["Hadoop"], "weight": 2})
    assert r.status_code == 201 and r.json()["match_count"] == 1
    client.post("/api/interests", json={"name": "Corporate deals", "keywords": ["acquired"], "weight": -2})
    top = client.get("/api/items", params={"sort": "top"}).json()["items"]
    assert top[0]["title"] == "Netflix has implemented a new version of Hadoop"
    assert top[0]["score"] == 2.0
    assert top[0]["score_reasons"] == [{"label": "Interest: Data infrastructure", "points": 2.0}]
    assert _titles(client)[1] == "Warner Bros was acquired by Netflix"  # Latest unaffected

    # Raising a source's priority re-ranks its articles.
    client.patch(f"/api/sources/{low['id']}", json={"priority": 10})
    assert _titles(client, sort="top")[0] == "Something from a low-priority source"

    # Top pagination keeps working with the shifted rank times.
    page1 = client.get("/api/items", params={"sort": "top", "limit": 2}).json()
    page2 = client.get("/api/items", params={"sort": "top", "limit": 2, "cursor": page1["next_cursor"]}).json()
    assert len(page1["items"]) == 2 and len(page2["items"]) == 1
    assert {i["id"] for i in page1["items"]}.isdisjoint({i["id"] for i in page2["items"]})

    # Starter interests are added without duplicating names.
    names = [i["name"] for i in client.post("/api/interests/starter").json()]
    assert "Shopping deals" in names
    assert names.count("Data infrastructure") == 1  # already existed, so not added twice


def test_learning_from_feedback(client):
    src = client.post("/api/sources", json={"type": "rss", "config": {"url": "https://mix.example.com/feed"}}).json()
    titles = [
        "Kafka streams internals explained", "Scaling Kafka consumers", "Kafka tiered storage deep dive",
        "Celebrity spotted at premiere", "Celebrity couple announces split", "Kafka exactly-once semantics",
    ]
    _store(src["id"], [RawItem(guid=str(i), url=f"https://m/{i}", title=t) for i, t in enumerate(titles)])
    items = {i["title"]: i["id"] for i in client.get("/api/items", params={"limit": 50}).json()["items"]}

    assert client.get("/api/learning").json()["needed"] == 5
    for t in titles[:3]:
        assert client.patch(f"/api/items/{items[t]}", json={"feedback": 1}).json()["feedback"] == 1
    for t in titles[3:5]:
        client.patch(f"/api/items/{items[t]}", json={"feedback": -1})

    learning = client.get("/api/learning").json()
    assert learning["active"] and learning["liked"] == 3 and learning["disliked"] == 2
    assert "kafka" in [t["term"] for t in learning["top_liked"]]
    assert "celebrity" in [t["term"] for t in learning["top_disliked"]]

    unrated = next(i for i in client.get("/api/items", params={"sort": "top"}).json()["items"] if i["title"] == titles[5])
    assert any(r["label"].startswith("Learned") and r["points"] > 0 for r in unrated["score_reasons"])

    # Clearing a rating and resetting learning both work.
    assert client.patch(f"/api/items/{items[titles[0]]}", json={"feedback": 0}).json()["feedback"] == 0
    reset = client.delete("/api/learning").json()
    assert not reset["active"] and reset["liked"] == 0 and reset["disliked"] == 0


def test_schema_upgrade_adds_missing_columns(client):
    with engine.begin() as conn:
        conn.execute(text("DROP INDEX ix_items_rank"))
        conn.execute(text("ALTER TABLE sources DROP COLUMN priority"))
    assert "priority" not in {c["name"] for c in inspect(engine).get_columns("sources")}

    _upgrade_existing_tables()

    insp = inspect(engine)
    assert "priority" in {c["name"] for c in insp.get_columns("sources")}
    assert "ix_items_rank" in {i["name"] for i in insp.get_indexes("items")}
    with engine.begin() as conn:
        # A raw insert that doesn't mention `priority`, like rows written before the column existed.
        conn.execute(text("INSERT INTO sources (type, name, config, enabled, refresh_minutes, relation, error_count, created_at, paywalled) "
                          "VALUES ('rss', 'old row', '{}', 1, 30, 'by', 0, '2024-01-01', 0)"))
        assert conn.execute(text("SELECT priority FROM sources WHERE name = 'old row'")).scalar() == 5
