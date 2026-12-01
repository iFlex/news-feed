import json
from datetime import timedelta
from typing import Any

import httpx
import pytest

from app import alerts, auth, push
from app.adapters.base import SECRET_MASK, FetchResult, RawItem, SourceAdapter
from app.adapters.registry import _REGISTRY, register
from app.db import SessionLocal
from app.ingestion.fetcher import fetch_source, store_items
from app.models import Notification, PushSubscription, Source
from app.util import utcnow

# ── Login ─────────────────────────────────────────────────────────────────────


def test_password_hashing_and_sessions():
    stored = auth.hash_password("correct horse")
    assert stored.startswith("scrypt$") and auth.verify_password("correct horse", stored)
    assert not auth.verify_password("wrong", stored) and not auth.verify_password("x", "garbage")
    token = auth.make_session()
    assert auth.session_valid(token)
    body, sig = token.rsplit(".", 1)
    assert not auth.session_valid(body + "." + sig[:-2] + "xx")  # tampered
    assert not auth.session_valid(auth.make_session(days=-1))  # expired
    assert not auth.session_valid(None)


@pytest.fixture()
def with_password():
    auth.set_password("s3cret-pass")
    auth.throttle.record(True)
    yield
    auth.auth_file().unlink(missing_ok=True)
    auth.load_config(force=True)
    auth.throttle.record(True)


def test_login_flow(client, with_password):
    assert client.get("/api/auth/status").json() == {"enabled": True, "authenticated": False}
    assert client.get("/api/categories").status_code == 401
    assert client.get("/api/health").status_code == 200  # public

    assert client.post("/api/auth/login", json={"password": "nope"}).status_code == 401
    r = client.post("/api/auth/login", json={"password": "s3cret-pass"})
    assert r.status_code == 200 and auth.COOKIE_NAME in r.cookies
    assert client.get("/api/categories").status_code == 200
    assert client.get("/api/auth/status").json()["authenticated"] is True

    client.post("/api/auth/logout")
    client.cookies.clear()
    assert client.get("/api/categories").status_code == 401


def test_login_throttle(client, with_password):
    for _ in range(auth.LoginThrottle.FREE_ATTEMPTS):
        assert client.post("/api/auth/login", json={"password": "bad"}).status_code == 401
    r = client.post("/api/auth/login", json={"password": "s3cret-pass"})  # even the right one waits
    assert r.status_code == 429 and "Retry-After" in r.headers


def test_login_disabled_without_password(client):
    assert client.get("/api/auth/status").json() == {"enabled": False, "authenticated": True}
    assert client.get("/api/categories").status_code == 200


# ── Alerts ────────────────────────────────────────────────────────────────────


def _source(client, url="https://feed.example.com/rss", rules=None):
    return client.post("/api/sources", json={"type": "rss", "config": {"url": url}, "rules": rules or []}).json()


def _store(source_id, raw):
    with SessionLocal() as db:
        items = store_items(db, db.get(Source, source_id), raw, utcnow())
        db.commit()
        return [i.id for i in items]


def test_alert_matching_rules_and_people(client):
    infra = client.post("/api/categories", json={"name": "Infra"}).json()["id"]
    src = _source(client, rules=[{"category_id": infra}])
    other = _source(client, url="https://other.example.com/rss")

    r = client.post("/api/alerts/rules", json={"name": "Kafka", "keywords": ["Kafka"], "category_id": infra})
    assert r.status_code == 201
    assert client.post("/api/alerts/rules", json={"name": "Empty", "keywords": [" "]}).status_code == 422

    person = client.post("/api/people", json={"name": "Jay Kreps", "identities": [{"platform": "author", "values": {}}]}).json()
    client.patch(f"/api/people/{person['id']}", json={"notify_level": "by"})
    assert client.get(f"/api/people/{person['id']}").json()["notify_level"] == "by"

    old = utcnow() - timedelta(days=5)
    ids = _store(src["id"], [
        RawItem(guid="1", url="https://x/1", title="Kafka 5.0 released"),
        RawItem(guid="2", url="https://x/2", title="Kafka retrospective", published_at=old),  # too old
        RawItem(guid="3", url="https://x/3", title="Unrelated news"),
        RawItem(guid="4", url="https://x/4", title="Streams at scale", authors=["Jay Kreps"]),
    ])
    other_ids = _store(other["id"], [RawItem(guid="5", url="https://y/5", title="Kafka outside the category")])

    with SessionLocal() as db:
        from app.models import Item

        items = [db.get(Item, i) for i in ids + other_ids]
        reasons = {i.title: reason for i, reason in alerts.find_alerts(db, items)}
        assert reasons == {"Kafka 5.0 released": "Alert: Kafka", "Streams at scale": "New from Jay Kreps"}
        created = alerts.create_notifications(db, items)
        db.commit()
        assert len(created) == 2
        assert alerts.create_notifications(db, items) == []  # one notification per article

    page = client.get("/api/notifications").json()
    assert page["unread_count"] == 2
    assert {n["reason"] for n in page["notifications"]} == {"Alert: Kafka", "New from Jay Kreps"}
    assert page["notifications"][0]["item"]["source"]["id"] in (src["id"], other["id"])
    client.post(f"/api/notifications/{page['notifications'][0]['id']}/read")
    assert client.get("/api/notifications/unread-count").json() == {"unread": 1}
    client.post("/api/notifications/read-all")
    assert client.get("/api/notifications/unread-count").json() == {"unread": 0}

    rule_id = r.json()["id"]
    upd = client.patch(f"/api/alerts/rules/{rule_id}", json={"clear_category": True, "min_score": 1.5, "enabled": False}).json()
    assert upd["category_id"] is None and upd["min_score"] == 1.5 and upd["enabled"] is False
    assert client.delete(f"/api/alerts/rules/{rule_id}").status_code == 204


def test_dispatch_to_discord_and_push(client, monkeypatch):
    src = _source(client)
    client.post("/api/alerts/rules", json={"name": "Raft", "keywords": ["Raft"]})
    ids = _store(src["id"], [RawItem(guid=str(i), url=f"https://x/{i}", title=f"Raft paper {i}") for i in range(5)])

    sent_discord: list[dict[str, Any]] = []

    def discord_handler(request: httpx.Request) -> httpx.Response:
        sent_discord.append(json.loads(request.content))
        return httpx.Response(204)

    pushed: list[tuple[str, dict]] = []

    def fake_push(endpoint, p256dh, auth_key, payload):
        if endpoint.endswith("gone"):
            raise push.SubscriptionGone()
        pushed.append((endpoint, payload))

    monkeypatch.setattr(push, "send", fake_push)

    r = client.put("/api/notifications/settings", json={"discord_webhook": "https://evil.example.com/hook"})
    assert r.status_code == 422
    r = client.put("/api/notifications/settings", json={"discord_webhook": "https://discord.com/api/webhooks/1/abc"})
    assert r.json()["discord_webhook"] == SECRET_MASK and r.json()["push_public_key"]
    client.post("/api/push/subscribe", json={"endpoint": "https://push.example.com/ok", "keys": {"p256dh": "k", "auth": "a"}})
    client.post("/api/push/subscribe", json={"endpoint": "https://push.example.com/gone", "keys": {"p256dh": "k", "auth": "a"}})
    assert client.get("/api/notifications/settings").json()["push_devices"] == 2

    with SessionLocal() as db:
        from app.models import Item

        created = alerts.create_notifications(db, [db.get(Item, i) for i in ids])
        db.commit()
        with httpx.Client(transport=httpx.MockTransport(discord_handler)) as fake_client:
            result = alerts.dispatch(db, [n.id for n in created], fake_client)
        db.commit()
    assert result.discord == "ok" and result.push_sent == 1
    assert len(sent_discord) == 1 and len(sent_discord[0]["embeds"]) == 5
    # Five alerts at once → one bundled push, not five.
    assert len(pushed) == 1 and pushed[0][1]["title"] == "5 new alerts" and pushed[0][1]["url"] == "/alerts"
    with SessionLocal() as db:
        assert [s.endpoint for s in db.query(PushSubscription)] == ["https://push.example.com/ok"]  # expired one removed
        assert all("discord" in n.channels and "push" in n.channels for n in db.query(Notification))

    single = alerts.push_payload(created[:1])
    assert single["title"] == "Alert: Raft" and single["url"].startswith("https://x/")


class _FakeAdapter(SourceAdapter):
    type_id = "fake_test"
    display_name = "Fake"
    items: list[RawItem] = []

    def default_name(self, config):
        return "fake"

    def fetch(self, config, ctx):
        return FetchResult(items=list(self.items))


def test_first_fetch_does_not_alert(client):
    register(_FakeAdapter())
    try:
        client.post("/api/alerts/rules", json={"name": "Kafka", "keywords": ["Kafka"]})
        with SessionLocal() as db:
            src = Source(type="fake_test", name="fake", config={})
            db.add(src)
            db.commit()
            source_id = src.id
        _FakeAdapter.items = [RawItem(guid="a", url="https://f/a", title="Kafka backlog article")]
        with httpx.Client() as http:
            fetch_source(source_id, http)  # first fetch: backlog, no alerts
            assert client.get("/api/notifications").json()["unread_count"] == 0
            _FakeAdapter.items.append(RawItem(guid="b", url="https://f/b", title="Fresh Kafka news"))
            fetch_source(source_id, http)
        page = client.get("/api/notifications").json()
        assert [n["item"]["title"] for n in page["notifications"]] == ["Fresh Kafka news"]
    finally:
        _REGISTRY.pop("fake_test", None)
