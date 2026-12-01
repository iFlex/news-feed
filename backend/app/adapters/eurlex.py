"""Newly adopted EU legislation from EUR-Lex, via the EU Publications Office's public SPARQL endpoint."""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any

from app.adapters.base import ConfigField, FetchContext, FetchResult, RawItem, SourceAdapter
from app.adapters.registry import register
from app.util import utcnow

ENDPOINT = "https://publications.europa.eu/webapi/rdf/sparql"
RESOURCE_TYPE = "http://publications.europa.eu/resource/authority/resource-type/"
# Each friendly type covers the base act plus its implementing/delegated variants.
ACT_TYPES: dict[str, list[str]] = {
    "directive": ["DIR", "DIR_IMPL", "DIR_DEL"],
    "regulation": ["REG", "REG_IMPL", "REG_DEL"],
    "decision": ["DEC", "DEC_IMPL", "DEC_DEL"],
    "recommendation": ["RECO_RECO", "RECO_DEC"],
    "proposal": ["PROP_REG", "PROP_DIR", "PROP_DEC"],  # Commission proposals: legislation in the pipeline
}
ACT_LABELS = {
    "DIR": "Directive", "DIR_IMPL": "Implementing directive", "DIR_DEL": "Delegated directive",
    "REG": "Regulation", "REG_IMPL": "Implementing regulation", "REG_DEL": "Delegated regulation",
    "DEC": "Decision", "DEC_IMPL": "Implementing decision", "DEC_DEL": "Delegated decision",
    "RECO_RECO": "Recommendation", "RECO_DEC": "Recommendation",
    "PROP_REG": "Proposal for a regulation", "PROP_DIR": "Proposal for a directive", "PROP_DEC": "Proposal for a decision",
}
_SAFE_KEYWORD_RE = re.compile(r"[^\w\s\-./()]", re.UNICODE)


def parse_list(value: str) -> list[str]:
    return [p.strip() for p in value.split(",") if p.strip()]


def build_query(act_codes: list[str], keywords: list[str], since: datetime, limit: int) -> str:
    types = " ".join(f"<{RESOURCE_TYPE}{code}>" for code in act_codes)
    keyword_filter = ""
    if keywords:
        clauses = " || ".join(
            f'CONTAINS(LCASE(STR(?title)), "{_SAFE_KEYWORD_RE.sub("", k).lower()}")' for k in keywords
        )
        keyword_filter = f"FILTER({clauses})"
    return f"""
PREFIX cdm: <http://publications.europa.eu/ontology/cdm#>
PREFIX xsd: <http://www.w3.org/2001/XMLSchema#>
SELECT DISTINCT ?celex ?date ?type ?title WHERE {{
  VALUES ?type {{ {types} }}
  ?work cdm:work_has_resource-type ?type ;
        cdm:work_date_document ?date ;
        cdm:resource_legal_id_celex ?celex .
  FILTER(?date >= "{since:%Y-%m-%d}"^^xsd:date)
  ?exp cdm:expression_belongs_to_work ?work ;
       cdm:expression_uses_language <http://publications.europa.eu/resource/authority/language/ENG> ;
       cdm:expression_title ?title .
  {keyword_filter}
}} ORDER BY DESC(?date) LIMIT {int(limit)}
"""


def parse_bindings(bindings: list[dict[str, Any]], include_corrigenda: bool = False) -> list[RawItem]:
    items: list[RawItem] = []
    seen: set[str] = set()
    for b in bindings:
        celex = b["celex"]["value"]
        if celex in seen or (not include_corrigenda and "R(" in celex):  # e.g. 32024R1834R(05) = corrigendum
            continue
        seen.add(celex)
        code = b["type"]["value"].rsplit("/", 1)[-1]
        title = re.sub(r"\s+", " ", b["title"]["value"].replace(" ", " ")).strip()
        try:
            date = datetime.fromisoformat(b["date"]["value"][:10])
        except ValueError:
            date = None
        items.append(
            RawItem(
                guid=f"celex:{celex}",
                url=f"https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX:{celex}",
                title=title,
                excerpt=f"{ACT_LABELS.get(code, code)} · CELEX {celex}",
                published_at=date,
                authors=[],
            )
        )
    return items


class EurLexAdapter(SourceAdapter):
    type_id = "eurlex"
    display_name = "EU law (EUR-Lex)"
    description = "Newly adopted EU directives, regulations and decisions, optionally filtered by keywords."
    config_fields = [
        ConfigField(
            key="act_types",
            label="Act types",
            default="directive, regulation",
            help="Comma-separated: directive, regulation, decision, recommendation, proposal. "
            "Includes implementing and delegated acts.",
        ),
        ConfigField(
            key="keywords",
            label="Keywords in the title",
            placeholder="digital identity, eIDAS, trust services",
            help="Optional, comma-separated. Leave empty for all new acts.",
        ),
        ConfigField(key="days", label="Look back (days)", type="int", default=120),
        ConfigField(key="include_corrigenda", label="Include corrigenda", type="bool", default=False),
    ]
    enrich_images = False

    def validate(self, config: dict[str, Any]) -> dict[str, Any]:
        out = super().validate(config)
        unknown = [t for t in parse_list(out.get("act_types", "")) if t.lower() not in ACT_TYPES]
        if unknown:
            raise ValueError(f"Unknown act type(s): {', '.join(unknown)}. Use: {', '.join(ACT_TYPES)}")
        if not parse_list(out.get("act_types", "")):
            raise ValueError("Pick at least one act type")
        out["days"] = max(7, min(int(out.get("days", 120)), 3650))
        return out

    def default_name(self, config: dict[str, Any]) -> str:
        keywords = config.get("keywords")
        return f"EUR-Lex: {keywords}"[:200] if keywords else "EUR-Lex: new legislation"

    def fetch(self, config: dict[str, Any], ctx: FetchContext) -> FetchResult:
        codes = [code for t in parse_list(config["act_types"]) for code in ACT_TYPES[t.lower()]]
        query = build_query(
            codes, parse_list(config.get("keywords") or ""), utcnow() - timedelta(days=config.get("days", 120)), 60
        )
        resp = ctx.client.get(
            ENDPOINT, params={"query": query, "format": "application/sparql-results+json"}, timeout=60.0
        )
        resp.raise_for_status()
        bindings = resp.json().get("results", {}).get("bindings", [])
        return FetchResult(items=parse_bindings(bindings, bool(config.get("include_corrigenda"))))


register(EurLexAdapter())
