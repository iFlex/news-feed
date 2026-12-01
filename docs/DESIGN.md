# Newsfeed — Design

A self-hosted, single-user "one stop shop" for news, organized by configurable categories, with
first-class tracking of **people** (authors, researchers, journalists) to get closer to first-hand
sources, and a ranking that reflects what you actually care about.

## 1. Decisions

| Area | Decision |
|---|---|
| Hosting | Linux home server, Docker Compose; exposed via **Cloudflare Tunnel** |
| Auth | **Cloudflare Access** in front + simple single-user app login (before first deploy) |
| Client | Responsive web app / PWA (desktop + phone), no native app |
| Stack | **Python 3.12 + FastAPI + SQLAlchemy + SQLite**; **React + Vite + TypeScript** |
| X / Instagram / TikTok | **Not supported**: open sources only |
| Ranking | **Top / Latest** toggle. Top = source priority + interests + learned 👍/👎, blended with freshness |
| Interests | Weighted keyword groups (−3 avoid … +3 must see) plus word weights learned from 👍/👎 |
| Source priority | 1–10 slider per source (5 = neutral) |
| Areas (People Map) | **Reuse categories**; derived from where a person's posts land + manual add/hide |
| Bubble map | Person duplicated in every area bubble, hover highlights all copies |
| "About" items | Ingest both *by* and *about/featuring* items, tagged, with a toggle |
| Filtering | Everything by default; per-identity keyword filters and mute to tune out chatty people |
| Subscriptions | Mark sources paywalled (🔒); private feeds via Basic auth or custom headers (secrets masked); read in your logged-in browser |
| Alerts | In-app inbox (🔔), PWA push, Discord webhook; **keyword alerts** (optional category / min score) and **per-person** levels (posts by them / everything) |
| Login | Single-user password (scrypt, set via CLI or env), signed 30-day session cookie, progressive lockout; Cloudflare Access in front |
| Reading | Always link to the original (no in-app reader) |
| Retention | Keep everything forever |
| AI summaries | On demand only, cached; pluggable `Summarizer`, provider decided later |
| UI | Spacious, magazine-style cards, dark + light |

## 2. Requirements

### Functional
- **F1 Categories**: create / rename / recolor / reorder / delete; collapsible; focus mode; "People only" categories hidden from News.
- **F2 Source types**: adapters in code (see §4).
- **F3 Sources**: configured instances of a type, added from the UI via a form generated from the adapter's config schema, from the **catalog**, from a **pack**, or by pasting a website (feed discovery).
- **F4 Routing**: source → category is many-to-many with optional include/exclude keywords (spaces and hyphens interchangeable).
- **F5 Attribution**: every card shows source, authors, followed people (★) and "about" people; link to original; 🔒 for subscription sources.
- **F6 People**: a Person has many Identities (platforms). Adding an identity auto-creates its Source, or matches a byline across all sources.
- **F7 Discovery for people**: "Find their platforms" suggests books, papers, Bluesky, official website/YouTube/Mastodon (Wikidata), byline and news search, with a hint to disambiguate namesakes.
- **F8 People Feed / profiles / People Map** (bubble map by area).
- **F9 Ranking**: Top/Latest; interests map; 👍/👎 learning; per-card "why this rank".
- **F10 Summaries**: "Summarize" button per item; generated on demand, stored forever (stub today).
- **F11 State**: read / unread, bookmarks, search.
- **F12 Alerts**: keyword rules and per-person levels → inbox, push, Discord; no alerts for a source's first fetch or articles older than 48 h; one alert per article; big batches bundled.
- **F13 Login**: everything under `/api` requires a session once a password is set.
- **F14 Stories**: the same story from several sources is one card ("also in …"), read once, alerted once, ranked a bit higher for wider coverage.
- **F16 Followed stories**: topics tracked over time (e.g. a vaccine in trials) with their own searches, a timeline, milestones and alerts.
- **F15 Search**: full-text search over everything collected, best match or newest, with highlighted matches.

### Non-functional
- Polite fetching: per-source interval, ETag / If-Modified-Since, exponential backoff on errors, rate-limit spacing for GitHub, retries for slow APIs, visible source health.
- A broken source never breaks the feed; a failing suggestion provider never breaks the others.
- Low resource use (mini PC / Raspberry Pi class box).
- Data is kept forever: new columns are added to existing databases automatically on startup.

## 3. Architecture

Modular monolith: one Python process (API + background fetcher), one SQLite file, the built
frontend served by the same process in production. Start it with `backend\run.bat` / `run.ps1`
(or `python -m app` inside the virtual environment).

```
React SPA ──REST/JSON──▶ FastAPI
                           ├── api/            HTTP routers (categories, sources, catalog, items, people,
                           │                   interests, authors, meta)
                           ├── adapters/       SourceAdapter plugins (see §4)
                           ├── ingestion/      scheduler → fetcher → store → route → link people → score → enrich
                           ├── people/         platforms (presets), service (identities, linking),
                           │                   areas (People Map), suggest ("Find their platforms")
                           ├── catalog/        catalog.yaml: verified sources, groups and packs
                           ├── discovery.py    website/link → feed candidates
                           ├── ranking.py      scoring, learning from 👍/👎, re-scoring
                           ├── summarization/  Summarizer interface (NullSummarizer for now)
                           └── models / db     SQLAlchemy on SQLite (WAL) + automatic column upgrades
```

### Ingestion pipeline
1. **Scheduler**: a background thread ticks every 60 s, finds due sources (`last_fetched_at + refresh_minutes × backoff`) and submits them to a thread pool.
2. **Adapter.fetch** returns normalized `RawItem`s plus HTTP cache validators, optional `config_updates` (e.g. a resolved YouTube channel id or OpenAlex author id) and an optional `profile_image`.
3. **Store**: insert new items (unique per source + guid), resolve authors, compute `sort_at` (never in the future).
4. **Route** to categories via the source's rules; **link to people** (`PeopleMatcher`); **score** (`Scorer`).
5. **Enrich**: fetch `og:image` for items without an image (capped per run).

### Adapter interface
```python
class SourceAdapter:
    type_id: str
    display_name: str
    description: str
    config_fields: list[ConfigField]   # drives the UI form; types: string/url/int/text/bool/secret; `advanced` flag
    enrich_images: bool
    def validate(self, config) -> dict      # normalize or raise ValueError
    def default_name(self, config) -> str
    def fetch(self, config, ctx) -> FetchResult
```
Adding a *source* = UI only. Adding a *source type* = one adapter module, registered in `adapters/__init__.py`.

### Ranking (`app/ranking.py`)
`score = (priority − 5) × 0.5  +  Σ matched interest weights (capped ±6)  +  learned (capped ±2)`.
"Top" sorts by `rank_at = sort_at + score × 6 h`, a plain index scan: each point is worth ~6 hours of
freshness, so a strong interest beats a slightly newer boring story, and interests can outweigh
source priority. Learned weights are naive-Bayes log-odds of words in 👍 vs 👎 articles (active
after 5 ratings). Recent articles (30 days) are re-scored when interests, priorities or ratings
change; older ones keep their score. Cards expose the reasons ("Interest: Data infrastructure +2").

### Subscriptions
Sources can be flagged `paywalled` (🔒 on cards; articles open in the browser where you're logged in).
RSS supports HTTP Basic auth and custom headers (cookies / tokens) for private subscriber feeds.
`secret` config fields are never returned by the API (masked as `••••••••`); sending the mask back
keeps the stored value. Secrets are stored in the local SQLite file (single-user, self-hosted).

### Catalog and packs (`app/catalog/catalog.yaml`)
~195 verified sources in topic groups, each with suggested categories, a paywall flag and an
optional refresh interval. **Packs** add a whole set in one click: the pack's category is created
if needed, existing sources are filed under it too (no duplicates, existing articles re-routed),
and broad feeds can be narrowed with `include` keywords. Packs: *AI & LLMs*, *Career: infrastructure & SRE*,
*Open source discovery*, *EU digital policy & digital identity*. Keep it healthy with
`scripts/check_catalog.py` (fetches every entry live).

### Login (`app/auth.py`)
Password set with `python -m app set-password` (scrypt hash in `data/auth.json`) or `NEWSFEED_PASSWORD`.
Without one, login is disabled (local use) and a warning is logged. Sessions are an HMAC-signed,
expiring cookie (HttpOnly, SameSite=Lax, Secure behind HTTPS / `X-Forwarded-Proto`). A middleware
guards every `/api` route except health and login; the web app's static files stay public and show
the login screen. After 5 wrong passwords, attempts are delayed exponentially (max 15 min).

### Alerts (`app/alerts.py`, `app/push.py`)
After each fetch, new items are checked against per-person levels (`notify_level`: off / by / all)
and enabled `AlertRule`s (keywords, optional category, optional minimum score). Matches become
`Notification`s (one per item) shown in the in-app inbox, then are delivered to Discord (webhook,
up to 10 embeds per message) and web push (VAPID keys generated once in the data folder; expired
subscriptions are removed). More than 3 alerts at once are bundled into one push. A source's first
fetch and items older than 48 h never alert. The frontend is an installable PWA (manifest, icons,
service worker that shows notifications and opens the article or the inbox on tap).

### Story merging (`app/dedup.py`)
Same story = same canonical URL from a *different* source (homepage-only links ignored), or nearly
identical headlines (normalized word sets: Jaccard ≥ 0.6 and ≥ 3 shared words; versions like "1.32"
kept whole) from different sources within 72 h. Conservative on purpose: a missed merge shows two
cards, a wrong one would hide a story. Copies point at the primary via `Item.duplicate_of`; the
primary is the most first-hand copy (a followed person's own platform, then higher source priority,
then first seen). Feeds and counts work per story: a story appears in every category / person feed
any of its copies belongs to; reading it reads every copy; copies never alert; coverage adds
+0.5 per extra source (max +1.5) to the ranking. Source and author pages still list raw items.
Merges happen at ingest; existing articles are (re-)merged on startup when `DEDUP_VERSION` changes.
Deleting a source promotes its stories' remaining copies.

### Search (`app/search.py`)
SQLite FTS5 index `items_fts` over title + excerpt (external content, kept in sync by triggers,
built on first start). Queries are sanitized: words are ANDed and prefix-matched after stripping a
common suffix ("deployments" → `deploy*`), "phrases" match exactly, `-word` excludes. Ranking uses
bm25 with titles weighted 10×; matches are mapped to their story. Results carry highlighted title
and snippet (marked with control characters, rendered as `<mark>` without HTML injection).

### Followed stories (`app/tracked.py`, `api/tracked.py`)
A `TrackedStory` has a rule (all *must* terms, at least one *any* term if given, no *exclude*
terms) and its own searches: sources owned by the story (`Source.tracked_story_id`, hidden from the
Sources list) of kind news, clinical trials (ClinicalTrials.gov; one item per trial status / results
change), PubMed, research papers (OpenAlex title+abstract search), EUR-Lex, EU initiatives or GitHub
releases. At ingest, every new article from any source is checked against active stories
(`StoryMatcher`) and linked (`StoryLink`); creating a story or editing its rule re-matches the archive
via the search index. Milestones: trial status changes, new EU acts, and headline words such as
*approved*, *phase 3*, *results*, *recall*, *rejected* (headlines only; new papers are updates, not
milestones). The timeline is per merged story, with "new since last opened" and "not relevant"
(hidden for good, also after rule edits). Alerts per story: every update (default), milestones
only, or off; a search's first fetch (its backlog) never alerts. Closing a story disables its searches.

### Summaries (reserved)
`POST /api/items/{id}/summary` returns the cached `Summary` or calls `get_summarizer().summarize(item)`.
Today the `NullSummarizer` raises → HTTP 501. A real implementation will fetch the article text on
demand (we link out, so text isn't stored) and call an LLM.

## 4. Source types

| Type | What | Notes |
|---|---|---|
| `rss` | Any RSS/Atom feed | Basic auth + custom headers for subscriber feeds |
| `arxiv` | arXiv papers by category / query | guid stable across versions |
| `youtube` | Channel uploads | resolves @handles once |
| `bluesky` | Account posts (public API) | fills a followed person's photo |
| `news_search` | Google News search | "about" coverage; publisher in excerpt |
| `books` | New books by an author (Open Library) | editions de-duplicated; this year's books dated "first seen"; retries |
| `papers` | Research papers by an author (OpenAlex) | resolves author id; abstracts; skips peer-review reports |
| `eurlex` | Newly adopted EU acts (EUR-Lex via Publications Office SPARQL) | directive/regulation/decision incl. implementing & delegated; proposals; title keywords |
| `eu_initiatives` | Commission initiatives ("Have Your Say") | search / topic; one item per stage |
| `clinical_trials` | ClinicalTrials.gov trials matching a search | one item per status / results change |
| `pubmed` | New PubMed papers matching a search | NCBI E-utilities |
| `papers_search` | Papers on a topic in any field (OpenAlex) | title + abstract search |
| `github` | Rising new repositories (GitHub search) | created within N days, ≥ M stars, keywords/language/topics; dated "first seen"; request spacing; optional token |

People platforms (`app/people/platforms.py`) are presets over these: byline, website (feed
discovered from a homepage), author page at a publication, Substack, YouTube, podcast, Bluesky,
Mastodon, books, research papers, arXiv, Reddit, Hacker News, news search, other feed.

## 5. Data model

```
Category(id, name, color, icon, position, collapsed, people_only)
Source(id, type, name, config JSON, enabled, refresh_minutes, priority, paywalled,
       person_id?, relation[by|about], etag, last_modified,
       last_fetched_at, last_success_at, last_error, error_count)
CategoryRule(category_id, source_id, include_keywords[], exclude_keywords[])
Item(id, source_id, guid, url, canonical_url, title, excerpt, image_url,
     published_at, fetched_at, sort_at, score, rank_at, feedback, is_read, read_at, is_bookmarked,
     duplicate_of?)                                          -- copy of another item's story
items_fts(title, excerpt)                                    -- FTS5 search index (rowid = item id)
Author(id, name, normalized, person_id?)
ItemAuthor(item_id, author_id, position, relation)
item_categories(item_id, category_id)
Summary(item_id, model, text, created_at)
Person(id, name, bio, photo_url, notes, muted, notify_level)
Identity(id, person_id, platform, relation, values JSON, source_id?, author_name?,
         include_keywords[], exclude_keywords[])
ItemPerson(item_id, person_id, relation, identity_id?)
PersonArea(person_id, category_id, origin[manual|hidden])   -- overrides on derived areas
Interest(id, name, keywords[], weight −3…+3)
TermStat(term, pos, neg)                                     -- learned from 👍/👎
AlertRule(id, name, keywords[], category_id?, min_score?, enabled)
Notification(id, item_id unique, reason, created_at, is_read, channels[])
PushSubscription(id, endpoint, p256dh, auth, user_agent)
AppSetting(key, value JSON)                                  -- e.g. Discord webhook
TrackedStory(id, name, description, must_terms[], any_terms[], exclude_terms[],
             status[active|closed], alert_level[off|milestones|all], last_viewed_at)
StoryLink(tracked_story_id, item_id, added_at, milestone?, hidden)
```
An Identity either **owns a Source** (all its items belong to the person) or carries an
**author_name** matched against item authors in every source (bylines). Items are linked to people
at ingest and re-linked when a person's identities or filters change. Areas are derived from the
categories of a person's "by" items (top category, ≥ 15 % share, or ≥ 10 posts) plus overrides.

## 6. Phases

1. **News feed MVP** *(done)*: categories, RSS + arXiv, scheduler, source health, magazine feed with collapse / focus, author pages, read/bookmark, summary button (stub).
2. **People** *(done)*: people and identities, People Feed, profiles, by/about, per-identity filters, mute; YouTube, Bluesky, news search; follow from author pages.
3. **People Map** *(done)*: bubble map by area, derived areas with manual add / hide, "file under categories", People-only categories.
4. **Sources & ranking** *(done)*: Sources tab grouped by category, priority slider, catalog, add-by-website; interests map, 👍/👎 learning, Top/Latest, ranking reasons; automatic schema upgrades.
5. **Authors, subscriptions, EU** *(done)*: books (Open Library), papers (OpenAlex), author pages, "Find their platforms" with hints; paywalled sources, private-feed login, masked secrets; EUR-Lex and EU initiatives; EU Digital Identity Wallet sources.
6. **Career & open source** *(done)*: catalog packs; *Career: infrastructure & SRE* (Linux, CS research, software engineering, Kubernetes/Kafka/storage, IaC, observability, SRE, incidents, incident management, protocols, cloud cost); GitHub rising-repository discovery; career starter interests.
7. **Alerts, login & deploy** *(done)*: single-user login, alert rules + per-person alerts, in-app inbox, Discord, web push, installable PWA, Docker + Cloudflare Tunnel/Access deployment guide (README).
8. **Stories & search** *(done)*: cross-source story merging with "also in" links, per-story reading/counting/alerts, coverage bonus; FTS5 full-text search with relevance ranking, highlights and a search page.
8a. **Followed stories** *(done)*: Stories tab, story rules and own searches (news, trials, PubMed, papers, EU law, GitHub releases), timelines with milestones, "follow this story" from any card, per-story alerts. Story merging also matches identical long titles within a year and compares items around their own dates.
9. **AI**: real Summarizer, "story so far" summaries for followed stories, optional plain-English interest rules scored by an LLM.

## 7. Operational notes
- Set a password (`set-password`) and put Cloudflare Access in front before exposing the server.
- Back up the `data/` folder: database, `auth.json` (login), `vapid_private.pem` (push keys; losing it
  means re-enabling push on every device).
- Schema changes so far are additive and applied automatically on startup. Introduce real migrations
  (Alembic) before the first destructive change (rename / type change / drop).
- Consider encrypting stored secrets (subscription cookies, tokens, Discord webhook) at rest.
