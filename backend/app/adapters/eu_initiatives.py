"""European Commission initiatives open for feedback ("Have Your Say" / Better Regulation portal)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from app.adapters.base import ConfigField, FetchContext, FetchResult, RawItem, SourceAdapter
from app.adapters.registry import register

API_URL = "https://ec.europa.eu/info/law/better-regulation/brpapi/searchInitiatives"
PAGE_URL = "https://ec.europa.eu/info/law/better-regulation/have-your-say/initiatives/{id}_en"

STAGES = {
    "INIT_PLANNED": "Planned",
    "PLANNING_WORKFLOW": "Call for evidence",
    "OPC_LAUNCHED": "Public consultation",
    "ISC_WORKFLOW": "In preparation",
    "ADOPTION_WORKFLOW": "Draft act",
}
ACT_TYPES = {
    "PROP_REG": "Proposal for a regulation",
    "PROP_DIR": "Proposal for a directive",
    "PROP_DEC": "Proposal for a decision",
    "PROP_RECO": "Proposal for a recommendation",
    "REG": "Regulation",
    "REG_DEL": "Delegated regulation",
    "REG_IMPL": "Implementing regulation",
    "DIR_DEL": "Delegated directive",
    "DIR_IMPL": "Implementing directive",
    "DEC": "Decision",
    "DEC_DEL": "Delegated decision",
    "DEC_IMPL": "Implementing decision",
    "RECO": "Recommendation",
    "RECO_DEC": "Recommendation",
    "ACT": "Legislative act",
    "COMMUNIC": "Communication",
    "JOINT_COMMUNIC": "Joint communication",
    "COMMUNIC_POSIT": "Position paper",
    "REPORT": "Report",
    "SWD": "Staff working document",
    "EVL": "Evaluation",
}


def _stage_label(stage: str) -> str:
    return STAGES.get(stage) or stage.replace("_WORKFLOW", "").replace("_", " ").capitalize()


def _date(value: str | None) -> datetime | None:
    try:
        return datetime.strptime(value, "%Y/%m/%d %H:%M:%S") if value else None
    except ValueError:
        return None


def parse_initiatives(content: list[dict[str, Any]]) -> list[RawItem]:
    """One item per initiative *stage*, so a new consultation round shows up as a new item."""
    items: list[RawItem] = []
    for init in content:
        initiative_id = int(init["id"])
        title = (init.get("shortTitle") or "").strip()
        if not title:
            continue
        statuses = init.get("currentStatuses") or []
        current = next((s for s in statuses if s.get("isCurrent")), statuses[0] if statuses else {})
        stage = current.get("frontEndStage") or "UNKNOWN"
        parts = [_stage_label(stage)]
        if current.get("receivingFeedbackStatus") == "OPEN" and current.get("feedbackEndDate"):
            parts.append(f"feedback open until {current['feedbackEndDate'][:10].replace('/', '-')}")
        elif current.get("receivingFeedbackStatus"):
            parts.append(f"feedback {current['receivingFeedbackStatus'].lower()}")
        act = init.get("foreseenActType")
        if act:
            parts.append(ACT_TYPES.get(act, act.replace("_", " ").capitalize()))
        topics = ", ".join(t.get("label", "") for t in init.get("topics") or [] if t.get("label"))
        if topics:
            parts.append(topics)
        items.append(
            RawItem(
                guid=f"hys:{initiative_id}:{stage}",
                url=PAGE_URL.format(id=initiative_id),
                title=title,
                excerpt=" · ".join(parts),
                published_at=_date(current.get("feedbackStartDate")),
                authors=["European Commission"],
            )
        )
    return items


class EuInitiativesAdapter(SourceAdapter):
    type_id = "eu_initiatives"
    display_name = "EU initiatives (Have Your Say)"
    description = "European Commission initiatives and consultations open for feedback."
    config_fields = [
        ConfigField(
            key="text",
            label="Search",
            placeholder="digital identity",
            help="Optional free-text search, e.g. 'digital identity' or 'artificial intelligence'.",
        ),
        ConfigField(
            key="topic",
            label="Topic code",
            placeholder="DIGITAL",
            help="Optional, e.g. DIGITAL, TRANSPORT, ENVIRONMENT, ENERGY, JUSTICE.",
        ),
        ConfigField(key="max_results", label="Initiatives per fetch", type="int", default=30),
    ]
    enrich_images = False

    def validate(self, config: dict[str, Any]) -> dict[str, Any]:
        out = super().validate(config)
        if out.get("topic"):
            out["topic"] = out["topic"].upper()
        out["max_results"] = max(5, min(int(out.get("max_results", 30)), 100))
        return out

    def default_name(self, config: dict[str, Any]) -> str:
        label = config.get("text") or config.get("topic")
        return f"EU initiatives: {label}"[:200] if label else "EU initiatives"

    def fetch(self, config: dict[str, Any], ctx: FetchContext) -> FetchResult:
        params: dict[str, Any] = {"page": 0, "size": config.get("max_results", 30), "language": "EN"}
        if config.get("text"):
            params["text"] = config["text"]
        if config.get("topic"):
            params["topic"] = config["topic"]
        resp = ctx.client.get(API_URL, params=params)
        resp.raise_for_status()
        content = resp.json().get("initiativeResultDtoPage", {}).get("content", [])
        return FetchResult(items=parse_initiatives(content))


register(EuInitiativesAdapter())
