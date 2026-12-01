"""New biomedical papers from PubMed (NCBI E-utilities, free, no key)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from app.adapters.base import ConfigField, FetchContext, FetchResult, RawItem, SourceAdapter
from app.adapters.registry import register

ESEARCH = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi"
ESUMMARY = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi"


def _date(summary: dict[str, Any]) -> datetime | None:
    value = summary.get("sortpubdate") or ""  # "2026/12/01 00:00"
    try:
        return datetime.strptime(value[:10], "%Y/%m/%d")
    except ValueError:
        return None


def parse_summaries(result: dict[str, Any], ids: list[str]) -> list[RawItem]:
    items: list[RawItem] = []
    for pmid in ids:
        s = result.get(pmid) or {}
        title = (s.get("title") or "").strip().rstrip(".")
        if not title:
            continue
        journal = s.get("fulljournalname") or s.get("source") or ""
        kinds = [t for t in s.get("pubtype") or [] if t not in ("Journal Article",)]
        excerpt = " · ".join(x for x in [journal, s.get("pubdate", ""), ", ".join(kinds[:2])] if x)
        items.append(
            RawItem(
                guid=f"pmid:{pmid}",
                url=f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
                title=title,
                excerpt=excerpt,
                published_at=_date(s),
                authors=[a["name"] for a in s.get("authors") or [] if a.get("name")][:6],
            )
        )
    return items


class PubMedAdapter(SourceAdapter):
    type_id = "pubmed"
    display_name = "PubMed papers"
    description = "New biomedical and life-science papers matching a search."
    config_fields = [
        ConfigField(key="term", label="Search", required=True, placeholder="Lyme disease vaccine",
                    help="PubMed syntax works, e.g. lyme[tiab] AND vaccine[tiab]."),
        ConfigField(key="max_results", label="Papers per fetch", type="int", default=20),
    ]
    enrich_images = False

    def validate(self, config: dict[str, Any]) -> dict[str, Any]:
        out = super().validate(config)
        out["max_results"] = max(5, min(int(out.get("max_results", 20)), 100))
        return out

    def default_name(self, config: dict[str, Any]) -> str:
        return f"PubMed: {config['term']}"[:200]

    def fetch(self, config: dict[str, Any], ctx: FetchContext) -> FetchResult:
        resp = ctx.client.get(ESEARCH, params={"db": "pubmed", "term": config["term"], "sort": "pub_date",
                                               "retmax": config.get("max_results", 20), "retmode": "json"})
        resp.raise_for_status()
        ids = resp.json().get("esearchresult", {}).get("idlist", [])
        if not ids:
            return FetchResult(items=[])
        resp = ctx.client.get(ESUMMARY, params={"db": "pubmed", "id": ",".join(ids), "retmode": "json"})
        resp.raise_for_status()
        return FetchResult(items=parse_summaries(resp.json().get("result", {}), ids))


register(PubMedAdapter())
