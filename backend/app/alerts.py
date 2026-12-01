"""Alerts: decide which new articles deserve a notification, and deliver them.

Triggers
  • per person: Person.notify_level "by" (things they publish) or "all" (also coverage about them)
  • keyword rules: AlertRule keywords, optionally limited to a category and/or a minimum rank score

Guards against floods
  • no alerts for a source's first fetch (its backlog) or for articles older than 48 hours
  • at most one notification per article
  • a batch of many alerts is bundled into one push and one Discord message

Channels: the in-app inbox (always), Discord webhook (if set), web push (subscribed devices).
"""

from __future__ import annotations

import logging
from collections import defaultdict
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app import push
from app.ingestion.routing import item_text, rule_matches
from app.models import (
    AlertRule,
    AppSetting,
    Item,
    ItemPerson,
    Notification,
    Person,
    PushSubscription,
    StoryLink,
    TrackedStory,
    item_categories,
)
from app.util import utcnow

log = logging.getLogger(__name__)

MAX_AGE = timedelta(hours=48)
BUNDLE_THRESHOLD = 3  # more alerts than this in one batch → one summary push
DISCORD_EMBEDS_PER_MESSAGE = 10
DISCORD_SETTING = "discord_webhook_url"


# ── Settings ──────────────────────────────────────────────────────────────────


def get_setting(db: Session, key: str, default: Any = None) -> Any:
    row = db.get(AppSetting, key)
    return row.value if row is not None else default


def set_setting(db: Session, key: str, value: Any) -> None:
    row = db.get(AppSetting, key)
    if value in (None, ""):
        if row is not None:
            db.delete(row)
        return
    if row is None:
        db.add(AppSetting(key=key, value=value))
    else:
        row.value = value


# ── Matching ──────────────────────────────────────────────────────────────────


def find_alerts(db: Session, items: list[Item]) -> list[tuple[Item, str]]:
    """Which of these (new) items should alert, and why."""
    if not items:
        return []
    now = utcnow()
    # Copies of a story that's already in the feed never alert twice.
    fresh = [i for i in items if i.duplicate_of is None and (i.published_at is None or now - i.published_at <= MAX_AGE)]
    if not fresh:
        return []
    ids = [i.id for i in fresh]

    people = {
        pid: (name, level)
        for pid, name, level, muted in db.execute(select(Person.id, Person.name, Person.notify_level, Person.muted))
        if level in ("by", "all") and not muted
    }
    links: dict[int, list[tuple[int, str]]] = defaultdict(list)
    if people:
        for item_id, person_id, relation in db.execute(
            select(ItemPerson.item_id, ItemPerson.person_id, ItemPerson.relation).where(ItemPerson.item_id.in_(ids))
        ):
            links[item_id].append((person_id, relation))

    # Followed stories: "all" alerts on every update, "milestones" only on milestones.
    story_reasons: dict[int, str] = {}
    for item_id, name, level, milestone in db.execute(
        select(StoryLink.item_id, TrackedStory.name, TrackedStory.alert_level, StoryLink.milestone)
        .join(TrackedStory, TrackedStory.id == StoryLink.tracked_story_id)
        .where(StoryLink.item_id.in_(ids), StoryLink.hidden.is_(False), TrackedStory.status == "active")
    ):
        if level == "all" or (level == "milestones" and milestone):
            reason = f"Milestone · {name}" if milestone else f"Story update · {name}"
            if item_id not in story_reasons or milestone:
                story_reasons[item_id] = reason

    rules = list(db.scalars(select(AlertRule).where(AlertRule.enabled.is_(True))))
    categories: dict[int, set[int]] = defaultdict(set)
    if any(r.category_id for r in rules):
        for item_id, category_id in db.execute(
            select(item_categories.c.item_id, item_categories.c.category_id).where(item_categories.c.item_id.in_(ids))
        ):
            categories[item_id].add(category_id)

    out: list[tuple[Item, str]] = []
    for item in fresh:
        reason = story_reasons.get(item.id)
        for person_id, relation in links.get(item.id, []) if reason is None else []:
            if person_id in people:
                name, level = people[person_id]
                if relation == "by":
                    reason = f"New from {name}"
                elif level == "all":
                    reason = f"{name} in the news"
                if reason:
                    break
        if reason is None:
            text = item_text(item.title, item.excerpt or "")
            for rule in rules:
                if not rule.keywords or not rule_matches(rule.keywords, [], text):
                    continue
                if rule.category_id is not None and rule.category_id not in categories.get(item.id, set()):
                    continue
                if rule.min_score is not None and (item.score or 0) < rule.min_score:
                    continue
                reason = f"Alert: {rule.name}"
                break
        if reason:
            out.append((item, reason))
    return out


def create_notifications(db: Session, items: list[Item]) -> list[Notification]:
    """Create inbox entries for alert-worthy items. Caller commits."""
    matches = find_alerts(db, items)
    if not matches:
        return []
    already = set(db.scalars(select(Notification.item_id).where(Notification.item_id.in_([i.id for i, _ in matches]))))
    created = [Notification(item_id=item.id, reason=reason[:200]) for item, reason in matches if item.id not in already]
    db.add_all(created)
    db.flush()
    return created


# ── Delivery ──────────────────────────────────────────────────────────────────


@dataclass
class Delivery:
    discord: str = "not configured"  # ok | not configured | error message
    push_sent: int = 0
    push_failed: int = 0


def _discord_embed(n: Notification) -> dict[str, Any]:
    item = n.item
    embed: dict[str, Any] = {
        "title": item.title[:256],
        "url": item.url,
        "description": f"**{n.reason}** · {item.source.name}\n{(item.excerpt or '')[:300]}"[:2000],
    }
    if item.image_url:
        embed["thumbnail"] = {"url": item.image_url}
    return embed


def send_discord(client: httpx.Client, webhook: str, notes: list[Notification]) -> None:
    for start in range(0, len(notes), DISCORD_EMBEDS_PER_MESSAGE):
        batch = notes[start : start + DISCORD_EMBEDS_PER_MESSAGE]
        resp = client.post(webhook, json={"username": "Newsfeed", "embeds": [_discord_embed(n) for n in batch]})
        resp.raise_for_status()


def push_payload(notes: list[Notification]) -> dict[str, Any]:
    if len(notes) > BUNDLE_THRESHOLD:
        titles = "; ".join(n.item.title for n in notes[:3])
        return {"title": f"{len(notes)} new alerts", "body": f"{titles}…", "url": "/alerts", "tag": "newsfeed-bundle"}
    n = notes[0] if len(notes) == 1 else None
    if n is not None:
        return {"title": n.reason, "body": n.item.title, "url": n.item.url, "tag": f"item-{n.item_id}",
                "icon": "/icon-192.png"}
    return {"title": f"{len(notes)} new alerts", "body": "; ".join(x.item.title for x in notes), "url": "/alerts",
            "tag": "newsfeed-bundle"}


def send_push(db: Session, payload: dict[str, Any]) -> tuple[int, int]:
    sent = failed = 0
    for sub in list(db.scalars(select(PushSubscription))):
        try:
            push.send(sub.endpoint, sub.p256dh, sub.auth, payload)
            sent += 1
        except push.SubscriptionGone:
            db.delete(sub)
        except Exception as exc:  # noqa: BLE001 — one bad device must not stop the others
            failed += 1
            log.warning("push to %s… failed: %s", sub.endpoint[:40], exc)
    return sent, failed


def dispatch(db: Session, notification_ids: list[int], client: httpx.Client) -> Delivery:
    """Send these notifications to Discord and push devices. Caller commits."""
    notes = list(
        db.scalars(
            select(Notification)
            .where(Notification.id.in_(notification_ids))
            .options(selectinload(Notification.item).selectinload(Item.source))
            .order_by(Notification.id)
        )
    )
    result = Delivery()
    if not notes:
        return result
    webhook = get_setting(db, DISCORD_SETTING)
    if webhook:
        try:
            send_discord(client, webhook, notes)
            result.discord = "ok"
            for n in notes:
                n.channels = [*(n.channels or []), "discord"]
        except Exception as exc:  # noqa: BLE001
            result.discord = f"error: {exc}"[:200]
            log.warning("discord delivery failed: %s", exc)
    result.push_sent, result.push_failed = send_push(db, push_payload(notes))
    if result.push_sent:
        for n in notes:
            n.channels = [*(n.channels or []), "push"]
    return result
