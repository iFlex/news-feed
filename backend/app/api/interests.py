from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.db import get_db
from app.ingestion.routing import item_text, rule_matches
from app.models import Interest, Item, TermStat
from app.ranking import MIN_FEEDBACK_TO_LEARN, RESCORE_DAYS, feedback_counts, learned_term_weights, rescore_recent
from app.schemas import InterestIn, InterestOut, InterestUpdate, LearnedTerm, LearningOut
from app.util import clean_keywords, utcnow

router = APIRouter(tags=["interests"])

# Starter interests tuned to the examples that motivated this feature: engineering internals
# matter, corporate deals and shopping "deals" don't.
STARTER_INTERESTS: list[tuple[str, int, list[str]]] = [
    ("Engineering deep-dives", 2, ["architecture", "internals", "how we built", "how we scaled", "scalability",
                                   "latency", "throughput", "postmortem", "post-mortem", "migration", "rewrite",
                                   "open source", "open-sourced", "benchmark"]),
    ("Data infrastructure", 2, ["Hadoop", "Spark", "Kafka", "Flink", "Iceberg", "data pipeline", "data lake",
                                "database", "databases", "Postgres", "PostgreSQL", "query engine", "storage engine"]),
    ("Distributed systems", 2, ["distributed", "consensus", "Raft", "Paxos", "replication", "fault tolerance",
                                "consistency", "Kubernetes"]),
    ("Security research", 2, ["vulnerability", "exploit", "zero-day", "0-day", "CVE", "RCE", "reverse engineering",
                              "malware analysis"]),
    ("Chip & hardware internals", 1, ["microarchitecture", "die shot", "lithography", "transistor", "chiplet",
                                      "cache hierarchy", "TSMC", "EUV"]),
    ("Corporate deals & finance", -2, ["acquisition", "acquire", "acquires", "acquired", "merger", "takeover",
                                       "earnings", "quarterly results", "stock", "shares", "IPO", "valuation",
                                       "investors", "layoffs"]),
    ("Shopping deals", -3, ["Black Friday", "Cyber Monday", "Prime Day", "deal", "deals", "discount", "coupon",
                            "on sale", "% off", "lowest price"]),
    ("Celebrity gossip", -2, ["celebrity", "red carpet", "dating", "divorce", "gossip", "feud"]),
    ("AI models & research", 1, ["LLM", "LLMs", "large language model", "transformer", "fine-tuning", "inference",
                                 "open-weights", "open weights", "RLHF", "reasoning model", "benchmark", "agentic"]),
    # Career: infrastructure & SRE
    ("Incidents & postmortems", 2, ["postmortem", "post-mortem", "outage", "incident report", "root cause",
                                    "RCA", "downtime", "degraded", "SEV1", "incident review"]),
    ("Observability", 1, ["observability", "Prometheus", "Grafana", "OpenTelemetry", "tracing", "alerting",
                          "SLO", "SLI", "error budget"]),
    ("Network protocols", 1, ["QUIC", "HTTP/3", "WebRTC", "TLS", "BGP", "DNS", "TCP", "IPv6", "congestion control"]),
    ("Infrastructure as code", 1, ["Terraform", "OpenTofu", "Pulumi", "Crossplane", "infrastructure as code",
                                   "GitOps", "Argo CD", "Flux"]),
    ("Cloud cost", 1, ["cloud cost", "FinOps", "cost optimization", "egress", "reserved instances",
                       "savings plans", "AWS bill", "spot instances"]),
]


def _recent_texts(db: Session) -> list[tuple[str, str]]:
    cutoff = utcnow() - timedelta(days=RESCORE_DAYS)
    rows = db.execute(
        select(Item.title, Item.excerpt).where(Item.sort_at >= cutoff).order_by(Item.sort_at.desc())
    ).all()
    return [(title, item_text(title, excerpt or "")) for title, excerpt in rows]


def _out(interest: Interest, texts: list[tuple[str, str]]) -> InterestOut:
    keywords = interest.keywords or []
    matches = [title for title, text in texts if keywords and rule_matches(keywords, [], text)]
    return InterestOut(
        id=interest.id,
        name=interest.name,
        keywords=keywords,
        weight=interest.weight,
        match_count=len(matches),
        examples=matches[:3],
    )


def _get(db: Session, interest_id: int) -> Interest:
    interest = db.get(Interest, interest_id)
    if interest is None:
        raise HTTPException(404, "Interest not found")
    return interest


@router.get("/interests", response_model=list[InterestOut])
def list_interests(db: Session = Depends(get_db)) -> list[InterestOut]:
    texts = _recent_texts(db)
    interests = db.scalars(select(Interest).order_by(Interest.weight.desc(), func.lower(Interest.name))).all()
    return [_out(i, texts) for i in interests]


@router.post("/interests", response_model=InterestOut, status_code=201)
def create_interest(body: InterestIn, db: Session = Depends(get_db)) -> InterestOut:
    interest = Interest(name=body.name.strip(), keywords=clean_keywords(body.keywords), weight=body.weight)
    db.add(interest)
    db.flush()
    rescore_recent(db)
    db.commit()
    return _out(interest, _recent_texts(db))


@router.post("/interests/starter", response_model=list[InterestOut])
def add_starter_interests(db: Session = Depends(get_db)) -> list[InterestOut]:
    """Add the starter set (skipping names you already have)."""
    existing = {name.lower() for name in db.scalars(select(Interest.name))}
    for name, weight, keywords in STARTER_INTERESTS:
        if name.lower() not in existing:
            db.add(Interest(name=name, weight=weight, keywords=keywords))
    db.flush()
    rescore_recent(db)
    db.commit()
    return list_interests(db)


@router.patch("/interests/{interest_id}", response_model=InterestOut)
def update_interest(interest_id: int, body: InterestUpdate, db: Session = Depends(get_db)) -> InterestOut:
    interest = _get(db, interest_id)
    if body.name is not None:
        interest.name = body.name.strip()
    if body.keywords is not None:
        interest.keywords = clean_keywords(body.keywords)
    if body.weight is not None:
        interest.weight = body.weight
    db.flush()
    rescore_recent(db)
    db.commit()
    return _out(interest, _recent_texts(db))


@router.delete("/interests/{interest_id}", status_code=204)
def delete_interest(interest_id: int, db: Session = Depends(get_db)) -> Response:
    db.delete(_get(db, interest_id))
    db.flush()
    rescore_recent(db)
    db.commit()
    return Response(status_code=204)


# ── What the app learned from 👍/👎 ────────────────────────────────────────────


@router.get("/learning", response_model=LearningOut)
def get_learning(db: Session = Depends(get_db)) -> LearningOut:
    liked, disliked = feedback_counts(db)
    weights = learned_term_weights(db)
    ranked = sorted(weights.items(), key=lambda kv: kv[1])
    return LearningOut(
        liked=liked,
        disliked=disliked,
        active=bool(weights),
        needed=max(0, MIN_FEEDBACK_TO_LEARN - liked - disliked),
        top_liked=[LearnedTerm(term=t, weight=round(w, 2)) for t, w in reversed(ranked[-25:]) if w > 0],
        top_disliked=[LearnedTerm(term=t, weight=round(w, 2)) for t, w in ranked[:25] if w < 0],
    )


@router.delete("/learning", response_model=LearningOut)
def reset_learning(db: Session = Depends(get_db)) -> LearningOut:
    """Forget all 👍/👎 ratings and what was learned from them."""
    db.execute(delete(TermStat))
    db.execute(update(Item).where(Item.feedback != 0).values(feedback=0))
    db.flush()
    rescore_recent(db)
    db.commit()
    return get_learning(db)
