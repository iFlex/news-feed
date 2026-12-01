"""Clinical trials from ClinicalTrials.gov (free API, no key).

One item per trial *state*: a trial produces a new item when its status changes (recruiting →
completed …) or when results are posted, not on every minor record edit.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from app.adapters.base import ConfigField, FetchContext, FetchResult, RawItem, SourceAdapter
from app.adapters.registry import register
from app.util import truncate

API_URL = "https://clinicaltrials.gov/api/v2/studies"
FIELDS = "NCTId,BriefTitle,OverallStatus,LastUpdatePostDate,Phase,LeadSponsorName,Condition,InterventionName,HasResults"

STATUS_LABELS = {
    "NOT_YET_RECRUITING": "Not yet recruiting",
    "RECRUITING": "Recruiting",
    "ENROLLING_BY_INVITATION": "Enrolling by invitation",
    "ACTIVE_NOT_RECRUITING": "Active, not recruiting",
    "SUSPENDED": "Suspended",
    "TERMINATED": "Terminated",
    "COMPLETED": "Completed",
    "WITHDRAWN": "Withdrawn",
    "UNKNOWN": "Status unknown",
}


def _date(value: str | None) -> datetime | None:
    if not value:
        return None
    for fmt in ("%Y-%m-%d", "%Y-%m"):
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    return None


def parse_studies(studies: list[dict[str, Any]]) -> list[RawItem]:
    items: list[RawItem] = []
    for study in studies:
        p = study.get("protocolSection", {})
        ident = p.get("identificationModule", {})
        status = p.get("statusModule", {})
        nct = ident.get("nctId")
        title = (ident.get("briefTitle") or "").strip()
        if not nct or not title:
            continue
        state = status.get("overallStatus") or "UNKNOWN"
        has_results = bool(study.get("hasResults"))
        phases = ", ".join(ph.replace("PHASE", "Phase ").replace("EARLY_", "Early ") for ph in p.get("designModule", {}).get("phases") or [] if ph != "NA")
        sponsor = p.get("sponsorCollaboratorsModule", {}).get("leadSponsor", {}).get("name", "")
        conditions = ", ".join((p.get("conditionsModule", {}).get("conditions") or [])[:4])
        interventions = ", ".join(i.get("name", "") for i in (p.get("armsInterventionsModule", {}).get("interventions") or [])[:4])
        status_text = STATUS_LABELS.get(state, state.replace("_", " ").capitalize()) + (" · results posted" if has_results else "")
        parts = [f"Trial status: {status_text}", phases, sponsor and f"Sponsor: {sponsor}",
                 conditions and f"Conditions: {conditions}", interventions and f"Interventions: {interventions}"]
        items.append(
            RawItem(
                guid=f"nct:{nct}:{state}:{'results' if has_results else 'no-results'}",
                url=f"https://clinicaltrials.gov/study/{nct}",
                title=title,
                excerpt=truncate(" · ".join(x for x in parts if x)),
                published_at=_date(status.get("lastUpdatePostDateStruct", {}).get("date")),
                authors=[sponsor] if sponsor else [],
            )
        )
    return items


class ClinicalTrialsAdapter(SourceAdapter):
    type_id = "clinical_trials"
    display_name = "Clinical trials (ClinicalTrials.gov)"
    description = "Trials matching a search; a new entry whenever a trial changes status or posts results."
    config_fields = [
        ConfigField(key="term", label="Search", required=True, placeholder="Lyme disease vaccine",
                    help="Condition, intervention, sponsor or trial id (NCT…)."),
        ConfigField(key="max_results", label="Trials per fetch", type="int", default=25),
    ]
    enrich_images = False

    def validate(self, config: dict[str, Any]) -> dict[str, Any]:
        out = super().validate(config)
        out["max_results"] = max(5, min(int(out.get("max_results", 25)), 100))
        return out

    def default_name(self, config: dict[str, Any]) -> str:
        return f"Trials: {config['term']}"[:200]

    def fetch(self, config: dict[str, Any], ctx: FetchContext) -> FetchResult:
        resp = ctx.client.get(
            API_URL,
            params={"query.term": config["term"], "sort": "LastUpdatePostDate:desc",
                    "pageSize": config.get("max_results", 25), "fields": FIELDS},
        )
        resp.raise_for_status()
        return FetchResult(items=parse_studies(resp.json().get("studies", [])))


register(ClinicalTrialsAdapter())
