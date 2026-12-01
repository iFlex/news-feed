from datetime import datetime

from app.adapters.base import RawItem
from app.db import SessionLocal
from app.ingestion.fetcher import store_items
from app.models import Source
from app.util import utcnow


def _category(client, name, **extra):
    r = client.post("/api/categories", json={"name": name, **extra})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _titles(client, **params):
    return [i["title"] for i in client.get("/api/items", params=params).json()["items"]]


def test_source_types(client):
    types = {t["type_id"]: t for t in client.get("/api/source-types").json()}
    assert {"rss", "arxiv"} <= set(types)
    assert types["rss"]["config_fields"][0]["key"] == "url"


def test_category_crud(client):
    aviation = _category(client, "Aviation", color="#0ea5e9", icon="✈️")
    assert client.post("/api/categories", json={"name": "Aviation"}).status_code == 409

    r = client.patch(f"/api/categories/{aviation}", json={"collapsed": True, "name": "Aviation & Space"})
    assert r.status_code == 200
    assert r.json()["collapsed"] is True and r.json()["name"] == "Aviation & Space"

    drones = _category(client, "Drones")
    r = client.put("/api/categories/order", json={"ids": [drones, aviation]})
    assert [c["name"] for c in r.json()] == ["Drones", "Aviation & Space"]

    assert client.delete(f"/api/categories/{aviation}").status_code == 204
    assert [c["name"] for c in client.get("/api/categories").json()] == ["Drones"]
    assert client.patch("/api/categories/9999", json={"name": "x"}).status_code == 404


def test_source_validation(client):
    assert client.post("/api/sources", json={"type": "nope", "config": {}}).status_code == 400
    assert client.post("/api/sources", json={"type": "rss", "config": {}}).status_code == 422
    r = client.post("/api/sources", json={"type": "rss", "config": {"url": "https://x.com/f"}, "rules": [{"category_id": 42}]})
    assert r.status_code == 400


def test_items_routing_authors_and_state(client):
    gaming = _category(client, "Gaming")
    drones = _category(client, "Drones")
    r = client.post(
        "/api/sources",
        json={
            "type": "rss",
            "config": {"url": "https://www.example.com/feed.xml"},
            "rules": [{"category_id": gaming, "include_keywords": ["xbox"]}, {"category_id": drones}],
        },
    )
    assert r.status_code == 201, r.text
    source = r.json()
    assert source["name"] == "example.com"
    assert source["type_display"] == "RSS / Atom feed"

    raw = [
        RawItem(guid="1", url="https://example.com/a?utm_source=x", title="New Xbox revealed", authors=["Tom Warren"]),
        RawItem(
            guid="2",
            url="https://example.com/b",
            title="DJI drone ban",
            authors=["Sean Hollister", "tom  warren"],
            published_at=datetime(2024, 1, 1),
        ),
    ]
    with SessionLocal() as db:
        src = db.get(Source, source["id"])
        assert len(store_items(db, src, raw, utcnow())) == 2
        assert store_items(db, src, raw, utcnow()) == []  # idempotent
        db.commit()

    assert _titles(client, category_id=gaming) == ["New Xbox revealed"]
    assert _titles(client, category_id=drones) == ["New Xbox revealed", "DJI drone ban"]

    item = client.get("/api/items", params={"category_id": gaming}).json()["items"][0]
    assert item["source"]["name"] == "example.com"
    assert item["published_at"] is None
    assert item["sort_at"].endswith("+00:00")
    tom = item["authors"][0]
    assert tom["name"] == "Tom Warren"
    author = client.get(f"/api/authors/{tom['id']}").json()
    assert author["item_count"] == 2  # "tom  warren" resolves to the same author
    assert _titles(client, author_id=tom["id"]) == ["New Xbox revealed", "DJI drone ban"]

    # Changing rules re-routes existing items.
    r = client.patch(f"/api/sources/{source['id']}", json={"rules": [{"category_id": gaming, "include_keywords": ["drone"]}]})
    assert r.status_code == 200, r.text
    assert _titles(client, category_id=gaming) == ["DJI drone ban"]
    assert _titles(client, category_id=drones) == []

    # Read state and unread counts.
    counts = {c["id"]: c["unread_count"] for c in client.get("/api/categories").json()}
    assert counts[gaming] == 1
    assert client.post("/api/items/mark-read", json={"category_id": gaming}).json() == {"updated": 1}
    counts = {c["id"]: c["unread_count"] for c in client.get("/api/categories").json()}
    assert counts[gaming] == 0
    assert _titles(client, unread_only=True) == ["New Xbox revealed"]

    item_id = item["id"]
    r = client.patch(f"/api/items/{item_id}", json={"is_bookmarked": True})
    assert r.json()["is_bookmarked"] is True
    assert _titles(client, bookmarked=True) == ["New Xbox revealed"]

    # Summaries are reserved: 501 until a Summarizer is configured.
    r = client.post(f"/api/items/{item_id}/summary")
    assert r.status_code == 501

    # Cursor pagination.
    page1 = client.get("/api/items", params={"limit": 1}).json()
    assert page1["next_cursor"]
    page2 = client.get("/api/items", params={"limit": 1, "cursor": page1["next_cursor"]}).json()
    assert page2["items"][0]["id"] != page1["items"][0]["id"]
    assert page2["next_cursor"] is None

    # Search.
    assert _titles(client, q="dji") == ["DJI drone ban"]

    # Deleting the source removes its items.
    assert client.delete(f"/api/sources/{source['id']}").status_code == 204
    assert _titles(client) == []
