from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app import alerts, push
from app.adapters.base import SECRET_MASK
from app.api.items import _with_loads, item_out
from app.db import get_db
from app.http import make_client
from app.models import AlertRule, Category, Item, Notification, PushSubscription
from app.ranking import Scorer
from app.schemas import ItemOut, UtcDatetime
from app.util import clean_keywords, utcnow

router = APIRouter(tags=["alerts"])


# ── Schemas ───────────────────────────────────────────────────────────────────


class AlertRuleIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    keywords: list[str] = []
    category_id: int | None = None
    min_score: float | None = None
    enabled: bool = True


class AlertRuleUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=100)
    keywords: list[str] | None = None
    category_id: int | None = None
    clear_category: bool = False
    min_score: float | None = None
    clear_min_score: bool = False
    enabled: bool | None = None


class AlertRuleOut(BaseModel):
    id: int
    name: str
    keywords: list[str]
    category_id: int | None
    min_score: float | None
    enabled: bool


class NotificationOut(BaseModel):
    id: int
    reason: str
    created_at: UtcDatetime
    is_read: bool
    channels: list[str]
    item: ItemOut


class NotificationPage(BaseModel):
    notifications: list[NotificationOut]
    unread_count: int


class ChannelSettings(BaseModel):
    discord_webhook: str  # masked when set
    push_public_key: str
    push_devices: int


class ChannelSettingsIn(BaseModel):
    discord_webhook: str | None = None


class PushSubscribeIn(BaseModel):
    endpoint: str = Field(min_length=10, max_length=2000)
    keys: dict[str, str]


class TestResult(BaseModel):
    discord: str
    push_sent: int
    push_failed: int


def _rule_out(rule: AlertRule) -> AlertRuleOut:
    return AlertRuleOut(
        id=rule.id,
        name=rule.name,
        keywords=rule.keywords or [],
        category_id=rule.category_id,
        min_score=rule.min_score,
        enabled=rule.enabled,
    )


def _get_rule(db: Session, rule_id: int) -> AlertRule:
    rule = db.get(AlertRule, rule_id)
    if rule is None:
        raise HTTPException(404, "Alert rule not found")
    return rule


def _check_category(db: Session, category_id: int | None) -> None:
    if category_id is not None and db.get(Category, category_id) is None:
        raise HTTPException(400, "Unknown category")


# ── Rules ─────────────────────────────────────────────────────────────────────


@router.get("/alerts/rules", response_model=list[AlertRuleOut])
def list_rules(db: Session = Depends(get_db)) -> list[AlertRuleOut]:
    return [_rule_out(r) for r in db.scalars(select(AlertRule).order_by(func.lower(AlertRule.name)))]


@router.post("/alerts/rules", response_model=AlertRuleOut, status_code=201)
def create_rule(body: AlertRuleIn, db: Session = Depends(get_db)) -> AlertRuleOut:
    keywords = clean_keywords(body.keywords)
    if not keywords:
        raise HTTPException(422, "Add at least one keyword")
    _check_category(db, body.category_id)
    rule = AlertRule(name=body.name.strip(), keywords=keywords, category_id=body.category_id,
                     min_score=body.min_score, enabled=body.enabled)
    db.add(rule)
    db.commit()
    return _rule_out(rule)


@router.patch("/alerts/rules/{rule_id}", response_model=AlertRuleOut)
def update_rule(rule_id: int, body: AlertRuleUpdate, db: Session = Depends(get_db)) -> AlertRuleOut:
    rule = _get_rule(db, rule_id)
    if body.name is not None:
        rule.name = body.name.strip()
    if body.keywords is not None:
        keywords = clean_keywords(body.keywords)
        if not keywords:
            raise HTTPException(422, "Add at least one keyword")
        rule.keywords = keywords
    if body.clear_category:
        rule.category_id = None
    elif body.category_id is not None:
        _check_category(db, body.category_id)
        rule.category_id = body.category_id
    if body.clear_min_score:
        rule.min_score = None
    elif body.min_score is not None:
        rule.min_score = body.min_score
    if body.enabled is not None:
        rule.enabled = body.enabled
    db.commit()
    return _rule_out(rule)


@router.delete("/alerts/rules/{rule_id}", status_code=204)
def delete_rule(rule_id: int, db: Session = Depends(get_db)) -> Response:
    db.delete(_get_rule(db, rule_id))
    db.commit()
    return Response(status_code=204)


# ── Inbox ─────────────────────────────────────────────────────────────────────


def _unread(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(Notification).where(Notification.is_read.is_(False))) or 0


@router.get("/notifications", response_model=NotificationPage)
def list_notifications(limit: int = 50, unread_only: bool = False, db: Session = Depends(get_db)) -> NotificationPage:
    stmt = select(Notification).order_by(Notification.created_at.desc(), Notification.id.desc()).limit(max(1, min(limit, 200)))
    if unread_only:
        stmt = stmt.where(Notification.is_read.is_(False))
    notes = list(db.scalars(stmt))
    items = {i.id: i for i in db.scalars(_with_loads(select(Item).where(Item.id.in_([n.item_id for n in notes]))))}
    scorer = Scorer.load(db)
    return NotificationPage(
        notifications=[
            NotificationOut(id=n.id, reason=n.reason, created_at=n.created_at, is_read=n.is_read,
                            channels=n.channels or [], item=item_out(items[n.item_id], scorer))
            for n in notes
            if n.item_id in items
        ],
        unread_count=_unread(db),
    )


@router.get("/notifications/unread-count")
def unread_count(db: Session = Depends(get_db)) -> dict[str, int]:
    return {"unread": _unread(db)}


@router.post("/notifications/read-all")
def read_all(db: Session = Depends(get_db)) -> dict[str, int]:
    result = db.execute(update(Notification).where(Notification.is_read.is_(False)).values(is_read=True))
    db.commit()
    return {"updated": result.rowcount or 0}


@router.post("/notifications/{notification_id}/read")
def mark_read(notification_id: int, db: Session = Depends(get_db)) -> dict[str, bool]:
    note = db.get(Notification, notification_id)
    if note is None:
        raise HTTPException(404, "Notification not found")
    note.is_read = True
    db.commit()
    return {"ok": True}


# ── Channels ──────────────────────────────────────────────────────────────────


def _channel_settings(db: Session) -> ChannelSettings:
    _, public_key = push.ensure_keys()
    return ChannelSettings(
        discord_webhook=SECRET_MASK if alerts.get_setting(db, alerts.DISCORD_SETTING) else "",
        push_public_key=public_key,
        push_devices=db.scalar(select(func.count()).select_from(PushSubscription)) or 0,
    )


@router.get("/notifications/settings", response_model=ChannelSettings)
def get_channel_settings(db: Session = Depends(get_db)) -> ChannelSettings:
    return _channel_settings(db)


@router.put("/notifications/settings", response_model=ChannelSettings)
def put_channel_settings(body: ChannelSettingsIn, db: Session = Depends(get_db)) -> ChannelSettings:
    if body.discord_webhook is not None and body.discord_webhook != SECRET_MASK:
        url = body.discord_webhook.strip()
        if url and not url.startswith(("https://discord.com/api/webhooks/", "https://discordapp.com/api/webhooks/")):
            raise HTTPException(422, "That doesn't look like a Discord webhook URL (https://discord.com/api/webhooks/…)")
        alerts.set_setting(db, alerts.DISCORD_SETTING, url or None)
        db.commit()
    return _channel_settings(db)


@router.post("/push/subscribe", response_model=ChannelSettings)
def subscribe(body: PushSubscribeIn, request: Request, db: Session = Depends(get_db)) -> ChannelSettings:
    if not body.keys.get("p256dh") or not body.keys.get("auth"):
        raise HTTPException(422, "Missing push subscription keys")
    sub = db.scalar(select(PushSubscription).where(PushSubscription.endpoint == body.endpoint))
    if sub is None:
        sub = PushSubscription(endpoint=body.endpoint)
        db.add(sub)
    sub.p256dh = body.keys["p256dh"]
    sub.auth = body.keys["auth"]
    sub.user_agent = request.headers.get("user-agent", "")[:300]
    db.commit()
    return _channel_settings(db)


@router.post("/push/unsubscribe", response_model=ChannelSettings)
def unsubscribe(body: PushSubscribeIn, db: Session = Depends(get_db)) -> ChannelSettings:
    sub = db.scalar(select(PushSubscription).where(PushSubscription.endpoint == body.endpoint))
    if sub is not None:
        db.delete(sub)
        db.commit()
    return _channel_settings(db)


@router.post("/notifications/test", response_model=TestResult)
def send_test(db: Session = Depends(get_db)) -> TestResult:
    """Send a test alert for the newest article to every configured channel (not added to the inbox)."""
    item = db.scalar(_with_loads(select(Item).order_by(Item.sort_at.desc()).limit(1)))
    if item is None:
        raise HTTPException(400, "No articles yet to send as a test")
    note = Notification(item_id=item.id, reason="Test alert", created_at=utcnow())
    note.item = item
    result = TestResult(discord="not configured", push_sent=0, push_failed=0)
    webhook = alerts.get_setting(db, alerts.DISCORD_SETTING)
    with make_client() as client:
        if webhook:
            try:
                alerts.send_discord(client, webhook, [note])
                result.discord = "ok"
            except Exception as exc:  # noqa: BLE001
                result.discord = f"error: {exc}"[:200]
    result.push_sent, result.push_failed = alerts.send_push(db, alerts.push_payload([note]))
    db.expunge(note)
    db.commit()  # persists removal of expired push subscriptions
    return result

