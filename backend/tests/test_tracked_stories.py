from datetime import datetime


from app import alerts
from app.adapters.base import RawItem
from app.adapters.clinical_trials import parse_studies
from app.adapters.pubmed import parse_summaries
from app.db import SessionLocal
from app.ingestion.fetcher import store_items
from app.models import Item, Source
from app.tracked import default_query, milestone_reason, story_matches
from app.util import utcnow


def _source(client, url, rules=None):
    return client.post("/api/sources", json={"type": "rss", "config": {"url": url}, "rules": rules or []}).json()


def _store(source_id, raw):
    with SessionLocal() as db:
        items = store_items(db, db.get(Source, source_id), raw, utcnow())
        db.commit()
        return [i.id for i in items]


# ── Unit ──────────────────────────────────────────────────────────────────────


def test_story_rule():
    must, any_terms, exclude = ["Lyme"], ["vaccine", "VLA15", "mRNA-1975"], ["dog"]
    assert story_matches(must, any_terms, exclude, "Pfizer's Lyme disease vaccine misses late-stage goal")
    assert story_matches(must, any_terms, exclude, "VLA15 phase 3 data for Lyme borreliosis")
    assert story_matches(must, any_terms, exclude, "Moderna mRNA 1975 Lyme trial")  # hyphen/space interchangeable
    assert not story_matches(must, any_terms, exclude, "Lyme disease cases rise in Europe")  # no 'any' term
    assert not story_matches(must, any_terms, exclude, "Lyme vaccine for your dog")  # excluded
    assert not story_matches([], [], [], "anything")


def test_milestones_and_queries():
    assert milestone_reason("rss", "FDA approves first Lyme vaccine", "") == "Headline: “approves”"
    assert milestone_reason("rss", "A quiet week for ticks", "approval was discussed in passing") is None  # headline only
    assert milestone_reason("pubmed", "Phase 3 results of VLA15 approved", "") is None  # papers are updates
    assert milestone_reason("rss", "A gentle explainer about ticks", "") is None
    assert milestone_reason("clinical_trials", "VLA15 study", "Trial status: Completed · results posted · Phase 3") == \
        "Trial completed · results posted"
    assert default_query("news", ["Lyme disease", "vaccine"], []) == '"Lyme disease" vaccine'
    assert default_query("pubmed", ["Lyme disease", "vaccine"], []) == "Lyme disease AND vaccine"
    assert default_query("trials", [], ["VLA15", "x"]) == "VLA15"


def test_trial_and_pubmed_parsing():
    (trial,) = parse_studies([{
        "protocolSection": {
            "identificationModule": {"nctId": "NCT05477524", "briefTitle": "Phase 3 VLA15 efficacy study"},
            "statusModule": {"overallStatus": "COMPLETED", "lastUpdatePostDateStruct": {"date": "2026-10-27"}},
            "designModule": {"phases": ["PHASE3"]},
            "sponsorCollaboratorsModule": {"leadSponsor": {"name": "Pfizer"}},
            "conditionsModule": {"conditions": ["Lyme Disease"]},
            "armsInterventionsModule": {"interventions": [{"name": "VLA15"}]},
        },
        "hasResults": True,
    }])
    assert trial.guid == "nct:NCT05477524:COMPLETED:results"  # a new status or results → a new timeline entry
    assert trial.excerpt.startswith("Trial status: Completed · results posted · Phase 3 · Sponsor: Pfizer")
    assert trial.url == "https://clinicaltrials.gov/study/NCT05477524" and trial.published_at == datetime(2026, 10, 27)

    (paper,) = parse_summaries({"123": {"title": "Booster vaccination with VLA15.", "fulljournalname": "Vaccine",
                                        "pubdate": "2026 Dec", "sortpubdate": "2026/12/01 00:00",
                                        "authors": [{"name": "Smith J"}], "pubtype": ["Journal Article"]}}, ["123"])
    assert paper.title == "Booster vaccination with VLA15" and paper.url.endswith("/123/")
    assert paper.published_at == datetime(2026, 12, 1) and paper.authors == ["Smith J"]


# ── API ───────────────────────────────────────────────────────────────────────


def test_followed_story_flow(client, monkeypatch):
    news = _source(client, "https://health.example.com/feed")
    _store(news["id"], [  # already in your archive before you follow the story
        RawItem(guid="old1", url="https://h/1", title="Lyme vaccine VLA15 enters phase 3"),
        RawItem(guid="old2", url="https://h/2", title="Lyme disease cases rise"),
    ])

    kinds = {k["kind"] for k in client.get("/api/tracked-stories/search-kinds").json()}
    assert {"news", "trials", "pubmed", "papers", "eurlex", "eu_initiatives", "github_releases"} <= kinds

    r = client.post("/api/tracked-stories", json={
        "name": "Lyme disease vaccine", "must_terms": ["Lyme"], "any_terms": ["vaccine", "VLA15"],
        "searches": [{"kind": "trials", "query": ""}, {"kind": "news", "query": '"Lyme disease" vaccine'},
                     {"kind": "github_releases", "query": "https://github.com/kubernetes/kubernetes/releases"}],
    })
    assert r.status_code == 201, r.text
    story = r.json()
    assert story["update_count"] == 1 and story["new_count"] == 1  # matched the existing VLA15 article
    searches = {s["kind"]: s for s in story["searches"]}
    assert searches["trials"]["query"] == "Lyme" and searches["github_releases"]["query"] == "kubernetes/kubernetes"
    # The story's own searches don't show up in Settings → Sources.
    assert [s["name"] for s in client.get("/api/sources").json()] == ["health.example.com"]

    # New articles from any source join the timeline; trial status changes are milestones.
    trials_source = searches["trials"]["source_id"]
    _store(trials_source, [RawItem(guid="nct:1:COMPLETED:results", url="https://clinicaltrials.gov/study/1",
                                   title="VLA15 Lyme efficacy trial",
                                   excerpt="Trial status: Completed · results posted · Phase 3")])
    _store(news["id"], [RawItem(guid="n3", url="https://h/3", title="Lyme vaccine misses its goal in late-stage trial")])

    timeline = client.get(f"/api/tracked-stories/{story['id']}/timeline").json()["entries"]
    titles = [e["item"]["title"] for e in timeline]
    assert set(titles) == {"Lyme vaccine VLA15 enters phase 3", "VLA15 Lyme efficacy trial", "Lyme vaccine misses its goal in late-stage trial"}
    milestones = {e["item"]["title"]: e["milestone"] for e in timeline}
    assert milestones["VLA15 Lyme efficacy trial"] == "Trial completed · results posted"
    assert milestones["Lyme vaccine misses its goal in late-stage trial"] is not None  # "misses"

    # Every update alerts (default level "all"); milestones say so.
    with SessionLocal() as db:
        items = list(db.query(Item).filter(Item.title.in_(titles)))
        reasons = {i.title: r for i, r in alerts.find_alerts(db, items)}
    assert reasons["Lyme vaccine misses its goal in late-stage trial"] == "Milestone · Lyme disease vaccine"
    client.patch(f"/api/tracked-stories/{story['id']}", json={"alert_level": "off"})
    with SessionLocal() as db:
        items = list(db.query(Item).filter(Item.title.in_(titles)))
        assert alerts.find_alerts(db, items) == []
    client.patch(f"/api/tracked-stories/{story['id']}", json={"alert_level": "all"})

    # Opening the story clears "new"; "not relevant" removes an entry for good.
    seen = client.post(f"/api/tracked-stories/{story['id']}/seen").json()
    assert seen["new_count"] == 0 and seen["update_count"] == 3 and seen["milestone_count"] >= 2
    target = next(e for e in timeline if e["item"]["title"] == "Lyme vaccine VLA15 enters phase 3")
    hidden = client.post(f"/api/tracked-stories/{story['id']}/hide/{target['item']['id']}").json()
    assert hidden["update_count"] == 2
    # Changing the rule re-matches, but keeps hidden entries hidden.
    after = client.patch(f"/api/tracked-stories/{story['id']}", json={"any_terms": ["vaccine", "VLA15", "trial"]}).json()
    assert after["update_count"] == 2

    # Closing stops its searches; deleting removes them.
    client.patch(f"/api/tracked-stories/{story['id']}", json={"status": "closed"})
    with SessionLocal() as db:
        assert all(not s.enabled for s in db.query(Source).filter(Source.tracked_story_id == story["id"]))
    assert client.delete(f"/api/tracked-stories/{story['id']}").status_code == 204
    with SessionLocal() as db:
        assert db.query(Source).filter(Source.tracked_story_id == story["id"]).count() == 0
    assert client.get("/api/tracked-stories").json() == []


def test_validation_and_suggest(client):
    assert client.post("/api/tracked-stories", json={"name": "x", "must_terms": [" "]}).status_code == 422
    r = client.post("/api/tracked-stories", json={"name": "x", "must_terms": ["k8s"],
                                                   "searches": [{"kind": "github_releases", "query": "not-a-repo"}]})
    assert r.status_code == 422
    src = _source(client, "https://s.example.com/feed")
    [item_id] = _store(src["id"], [RawItem(guid="1", url="https://s/1", title="Valneva Lyme vaccine VLA15 misses primary endpoint")])
    suggestion = client.get("/api/tracked-stories/suggest", params={"item_id": item_id}).json()
    assert suggestion["name"].startswith("Valneva Lyme vaccine")
    assert len(suggestion["must_terms"]) == 2 and suggestion["any_terms"]


