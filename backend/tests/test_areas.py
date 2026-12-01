from app.adapters.base import RawItem
from app.db import SessionLocal
from app.ingestion.fetcher import store_items
from app.models import Source
from app.people.areas import derive_areas
from app.util import utcnow


def test_derive_areas_rules():
    result = derive_areas({1: 8, 2: 1, 3: 1}, {})
    assert [a.category_id for a in result.areas] == [1]  # 2 and 3 are below the 15% share
    assert result.areas[0].origin == "derived" and result.areas[0].share == 0.8

    result = derive_areas({1: 8, 2: 1, 3: 1}, {1: "hidden", 2: "manual", 4: "manual"})
    assert [(a.category_id, a.origin) for a in result.areas] == [(2, "manual"), (4, "manual")]
    assert result.hidden == [1]

    many = derive_areas({1: 100, 2: 12}, {})
    assert {a.category_id for a in many.areas} == {1, 2}  # 12 posts clears the absolute threshold

    assert derive_areas({}, {}).areas == []


def _store(source_id, raw):
    with SessionLocal() as db:
        store_items(db, db.get(Source, source_id), raw, utcnow())
        db.commit()


def test_areas_and_map(client):
    psych = client.post("/api/categories", json={"name": "Psychology", "color": "#ec4899"}).json()["id"]
    music = client.post("/api/categories", json={"name": "Music", "people_only": True}).json()["id"]
    aviation = client.post("/api/categories", json={"name": "Aviation"}).json()["id"]

    # A platform filed under categories: its posts land there, which derives areas.
    r = client.post(
        "/api/people",
        json={
            "name": "Daniel Levitin",
            "identities": [{"platform": "substack", "values": {"name": "levitin"}, "category_ids": [psych]}],
        },
    )
    assert r.status_code == 201, r.text
    levitin = r.json()
    substack = levitin["identities"][0]
    assert substack["category_ids"] == [psych]
    assert levitin["areas"] == []

    _store(substack["source_id"], [RawItem(guid=f"p{i}", url=f"https://levitin.substack.com/p/{i}", title=f"Post {i}") for i in range(3)])
    levitin = client.get(f"/api/people/{levitin['id']}").json()
    assert [(a["name"], a["origin"], a["count"]) for a in levitin["areas"]] == [("Psychology", "derived", 3)]

    # Posts filed under a category also show up in that category's News feed.
    assert len(client.get("/api/items", params={"category_id": psych}).json()["items"]) == 3

    # Changing the platform's categories re-files existing posts.
    r = client.patch(f"/api/identities/{substack['id']}", json={"category_ids": [psych, music]})
    assert r.status_code == 200, r.text
    assert {a["name"] for a in r.json()["areas"]} == {"Psychology", "Music"}

    # Manual add, hide derived, restore.
    pid = levitin["id"]
    r = client.put(f"/api/people/{pid}/areas/{aviation}", json={"origin": "manual"})
    assert {(a["name"], a["origin"]) for a in r.json()["areas"]} >= {("Aviation", "manual")}
    r = client.put(f"/api/people/{pid}/areas/{music}", json={"origin": "hidden"})
    assert "Music" not in {a["name"] for a in r.json()["areas"]}
    assert r.json()["hidden_area_ids"] == [music]
    r = client.delete(f"/api/people/{pid}/areas/{music}")
    assert "Music" in {a["name"] for a in r.json()["areas"]} and r.json()["hidden_area_ids"] == []
    assert client.put(f"/api/people/{pid}/areas/999", json={"origin": "manual"}).status_code == 404

    # Someone without areas lands in the "No area yet" bubble.
    other = client.post("/api/people", json={"name": "Michael Lewis"}).json()

    m = client.get("/api/people-map").json()
    people = {p["id"]: p for p in m["people"]}
    assert people[pid]["recent_count"] == 3 and people[pid]["unread_count"] == 3
    areas = {a["name"]: a for a in m["areas"]}
    assert set(areas) == {"Psychology", "Music", "Aviation", "No area yet"}
    assert [mem["person_id"] for mem in areas["Psychology"]["members"]] == [pid]
    assert [mem["person_id"] for mem in areas["No area yet"]["members"]] == [other["id"]]
    assert areas["No area yet"]["id"] == 0

    # Deleting a category drops it from areas.
    client.delete(f"/api/categories/{aviation}")
    assert "Aviation" not in {a["name"] for a in client.get(f"/api/people/{pid}").json()["areas"]}
