import feedparser
import pytest

from app.adapters.base import RawItem
from app.adapters.bluesky import BlueskyAdapter, normalize_handle, parse_author_feed
from app.adapters.news import parse_news_feed
from app.adapters.youtube import YouTubeAdapter, channel_id_from_input, channel_page_url, extract_channel_id
from app.db import SessionLocal
from app.ingestion.fetcher import store_items
from app.models import Source
from app.people.platforms import get_platform, mastodon_feed_url
from app.util import utcnow

CHANNEL_ID = "UC" + "a" * 22


# ── Adapters & platforms ──────────────────────────────────────────────────────


def test_youtube_helpers():
    assert channel_id_from_input(CHANNEL_ID) == CHANNEL_ID
    assert channel_id_from_input(f"https://www.youtube.com/channel/{CHANNEL_ID}/videos") == CHANNEL_ID
    assert channel_id_from_input("@veritasium") is None
    assert channel_page_url("veritasium") == "https://www.youtube.com/@veritasium"
    assert channel_page_url("@veritasium") == "https://www.youtube.com/@veritasium"
    html = f'<html><link rel="canonical" href="https://www.youtube.com/channel/{CHANNEL_ID}"></html>'
    assert extract_channel_id(html) == CHANNEL_ID
    assert YouTubeAdapter().validate({"channel": CHANNEL_ID}) == {"channel": CHANNEL_ID, "channel_id": CHANNEL_ID}
    assert "channel_id" not in YouTubeAdapter().validate({"channel": "@veritasium"})


def test_bluesky_parse():
    assert normalize_handle("@jay.bsky.team") == "jay.bsky.team"
    assert normalize_handle("https://bsky.app/profile/jay.bsky.team/post/1") == "jay.bsky.team"
    assert BlueskyAdapter().validate({"handle": "@a.bsky.social"}) == {
        "handle": "a.bsky.social",
        "include_replies": False,
        "include_reposts": False,
    }
    data = {
        "feed": [
            {
                "post": {
                    "uri": "at://did:plc:abc/app.bsky.feed.post/3kxyz",
                    "author": {"handle": "rachel.bsky.social", "displayName": "Rachel Barr", "avatar": "https://img/a.jpg"},
                    "record": {"text": "New video on memory!\nLink below", "createdAt": "2024-11-10T12:00:00.000Z"},
                    "embed": {"$type": "app.bsky.embed.external#view", "external": {"thumb": "https://img/t.jpg"}},
                }
            },
            {
                "post": {
                    "uri": "at://did:plc:other/app.bsky.feed.post/1",
                    "author": {"handle": "other.bsky.social"},
                    "record": {"text": "reposted"},
                },
                "reason": {"$type": "app.bsky.feed.defs#reasonRepost"},
            },
        ]
    }
    items, avatar = parse_author_feed(data)
    assert avatar == "https://img/a.jpg"
    assert len(items) == 1
    item = items[0]
    assert item.url == "https://bsky.app/profile/rachel.bsky.social/post/3kxyz"
    assert item.title == "New video on memory!"
    assert item.authors == ["Rachel Barr"]
    assert item.image_url == "https://img/t.jpg"
    assert item.published_at is not None and item.published_at.hour == 12
    assert len(parse_author_feed(data, include_reposts=True)[0]) == 2


def test_news_parse():
    rss = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>x</title>
    <item><title>Michael Lewis on his new book - The Guardian</title>
    <link>https://news.google.com/rss/articles/abc</link><guid>abc</guid>
    <source url="https://www.theguardian.com">The Guardian</source>
    <description>&lt;a href="x"&gt;Michael Lewis on his new book&lt;/a&gt;</description></item>
    </channel></rss>"""
    assert feedparser.parse(rss).entries  # sanity
    (item,) = parse_news_feed(rss)
    assert item.title == "Michael Lewis on his new book"
    assert item.excerpt == "via The Guardian"
    assert item.authors == []


def test_platform_builders():
    assert get_platform("substack").build({"name": "levitin"}, "X").config == {"url": "https://levitin.substack.com/feed"}
    assert get_platform("substack").build({"name": "https://www.example.com/p/1"}, "X").config == {
        "url": "https://www.example.com/feed"
    }
    assert mastodon_feed_url("@user@mastodon.social") == "https://mastodon.social/@user.rss"
    assert mastodon_feed_url("https://hachyderm.io/@user/") == "https://hachyderm.io/@user.rss"
    with pytest.raises(ValueError):
        mastodon_feed_url("user")
    news = get_platform("news").build({}, "Michael Lewis")
    assert news.adapter_type == "news_search" and news.config["query"] == '"Michael Lewis"'
    author = get_platform("author").build({}, "Daniel Levitin")
    assert author.adapter_type is None and author.author_name == "Daniel Levitin"
    with pytest.raises(ValueError):
        get_platform("youtube").build({}, "X")
    with pytest.raises(ValueError):
        get_platform("nope")


# ── API ───────────────────────────────────────────────────────────────────────


def _store(source_id, raw):
    with SessionLocal() as db:
        src = db.get(Source, source_id)
        created = store_items(db, src, raw, utcnow())
        db.commit()
        return created


def _titles(client, **params):
    return [i["title"] for i in client.get("/api/items", params=params).json()["items"]]


def test_people_flow(client):
    platforms = {p["id"]: p for p in client.get("/api/identity-platforms").json()}
    assert {"author", "youtube", "bluesky", "news", "substack"} <= set(platforms)
    assert platforms["news"]["relation"] == "about"
    assert platforms["author"]["creates_source"] is False

    # A regular news source with a byline by the person.
    cat = client.post("/api/categories", json={"name": "Science"}).json()["id"]
    news_src = client.post(
        "/api/sources",
        json={"type": "rss", "config": {"url": "https://paper.example.com/rss"}, "rules": [{"category_id": cat}]},
    ).json()
    _store(news_src["id"], [RawItem(guid="n1", url="https://paper.example.com/1", title="Old byline piece", authors=["Michael Lewis"])])

    r = client.post(
        "/api/people",
        json={
            "name": "Michael Lewis",
            "identities": [
                {"platform": "author", "values": {}},
                {"platform": "substack", "values": {"name": "michaellewis"}},
                {"platform": "news", "values": {}},
            ],
        },
    )
    assert r.status_code == 201, r.text
    person = r.json()
    ident = {i["platform"]: i for i in person["identities"]}
    assert ident["author"]["author_name"] == "Michael Lewis"
    assert ident["news"]["relation"] == "about"
    assert ident["substack"]["source_id"] is not None

    # Existing bylines are linked retroactively.
    assert _titles(client, person_id=person["id"]) == ["Old byline piece"]
    assert person["item_count"] == 1

    # Person-owned sources don't clutter Settings → Sources.
    assert [s["name"] for s in client.get("/api/sources").json()] == ["paper.example.com"]

    # New items from the person's own sources are linked at ingest.
    _store(ident["substack"]["source_id"], [
        RawItem(guid="s1", url="https://michaellewis.substack.com/p/a", title="On going infinite", authors=["Michael Lewis"]),
        RawItem(guid="s2", url="https://michaellewis.substack.com/p/b", title="Podcast housekeeping"),
    ])
    _store(ident["news"]["source_id"], [RawItem(guid="g1", url="https://news.google.com/x", title="Interview with Michael Lewis")])
    _store(news_src["id"], [RawItem(guid="n2", url="https://paper.example.com/2", title="New byline piece", authors=["michael lewis"])])

    assert set(_titles(client, person_id=person["id"])) == {
        "Old byline piece", "On going infinite", "Podcast housekeeping", "Interview with Michael Lewis", "New byline piece",
    }
    assert set(_titles(client, people=True, relation="about")) == {"Interview with Michael Lewis"}
    assert "Interview with Michael Lewis" not in _titles(client, people=True, relation="by")

    item = next(i for i in client.get("/api/items", params={"person_id": person["id"]}).json()["items"] if i["title"] == "New byline piece")
    assert item["people"][0]["name"] == "Michael Lewis" and item["people"][0]["relation"] == "by"
    assert item["authors"][0]["person_id"] == person["id"]
    author = client.get(f"/api/authors/{item['authors'][0]['id']}").json()
    assert author["person_id"] == person["id"]

    # Filters tune out chatty identities, and re-apply to existing items.
    r = client.patch(f"/api/identities/{ident['substack']['id']}", json={"exclude_keywords": ["housekeeping"]})
    assert r.status_code == 200, r.text
    assert "Podcast housekeeping" not in _titles(client, person_id=person["id"])

    # Muting hides them from the combined feed but not from their profile.
    client.patch(f"/api/people/{person['id']}", json={"muted": True})
    assert _titles(client, people=True) == []
    assert _titles(client, person_id=person["id"])

    # Renaming keeps auto-generated source names in sync.
    r = client.patch(f"/api/people/{person['id']}", json={"name": "Mike Lewis", "muted": False})
    assert r.json()["name"] == "Mike Lewis"

    # Removing the byline identity unlinks byline items.
    r = client.delete(f"/api/identities/{ident['author']['id']}")
    assert r.status_code == 200
    assert "Old byline piece" not in _titles(client, person_id=person["id"])

    # Invalid identity input is rejected.
    assert client.post(f"/api/people/{person['id']}/identities", json={"platform": "youtube", "values": {}}).status_code == 422
    assert client.post(f"/api/people/{person['id']}/identities", json={"platform": "nope"}).status_code == 422

    # Deleting the person removes their sources and items, but not other sources' items.
    assert client.delete(f"/api/people/{person['id']}").status_code == 204
    assert client.get("/api/people").json() == []
    assert set(_titles(client)) == {"Old byline piece", "New byline piece"}
