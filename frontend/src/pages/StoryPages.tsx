import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import { fullDate, timeAgo } from "../lib";
import { StoryForm } from "../components/StoryForm";
import type { TimelineEntry, TrackedStory } from "../types";

/** /stories/new: follow a new story, optionally pre-filled from an article (?from_item=). */
export function NewStoryPage() {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const fromItem = params.get("from_item");
  const kinds = useQuery({ queryKey: ["story-kinds"], queryFn: api.storySearchKinds, staleTime: Infinity });
  const suggestion = useQuery({
    queryKey: ["story-suggest", fromItem],
    queryFn: () => api.suggestStory(Number(fromItem)),
    enabled: !!fromItem,
  });
  const create = useMutation({
    mutationFn: api.createTrackedStory,
    onSuccess: (story) => {
      qc.invalidateQueries({ queryKey: ["tracked"] });
      navigate(`/stories/${story.id}`);
    },
  });

  const ready = kinds.isSuccess && (!fromItem || suggestion.isSuccess || suggestion.isError);
  return (
    <div className="narrow-page">
      <div className="toolbar">
        <div>
          <p className="eyebrow">
            <Link to="/stories">Stories</Link> / new
          </p>
          <h1 className="page-title">Follow a story</h1>
        </div>
      </div>
      {fromItem && suggestion.isSuccess && (
        <p className="muted small">Pre-filled from the article's headline. Trim the words to what the story is really about.</p>
      )}
      {ready && (
        <StoryForm
          key={suggestion.data?.name ?? "blank"}
          initial={suggestion.data}
          kinds={kinds.data ?? []}
          saving={create.isPending}
          error={create.isError ? create.error.message : null}
          onSave={(body) => create.mutate(body)}
          onCancel={() => navigate(-1)}
        />
      )}
    </div>
  );
}

/** /stories/:id: the story's timeline, its searches and settings. */
export function StoryPage() {
  const { id } = useParams();
  const storyId = Number(id);
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [editing, setEditing] = useState(false);
  const [addKind, setAddKind] = useState("");
  const [addQuery, setAddQuery] = useState("");
  const markedSeen = useRef(false);

  const story = useQuery({ queryKey: ["tracked", storyId], queryFn: () => api.trackedStory(storyId), refetchInterval: 60_000 });
  const kinds = useQuery({ queryKey: ["story-kinds"], queryFn: api.storySearchKinds, staleTime: Infinity });
  const timeline = useInfiniteQuery({
    queryKey: ["tracked", storyId, "timeline"],
    queryFn: ({ pageParam }) => api.storyTimeline(storyId, pageParam),
    initialPageParam: 0,
    getNextPageParam: (last) => last.next_offset ?? undefined,
  });

  const changed = (updated: TrackedStory) => {
    qc.setQueryData(["tracked", storyId], updated);
    qc.invalidateQueries({ queryKey: ["tracked"] });
  };
  const seen = useMutation({ mutationFn: () => api.markStorySeen(storyId), onSuccess: (s) => {
    qc.setQueryData(["tracked", storyId], s);
    qc.invalidateQueries({ queryKey: ["tracked"], exact: true });
  } });
  const update = useMutation({
    mutationFn: (body: Parameters<typeof api.updateTrackedStory>[1]) => api.updateTrackedStory(storyId, body),
    onSuccess: (s) => {
      changed(s);
      setEditing(false);
    },
  });
  const remove = useMutation({
    mutationFn: () => api.deleteTrackedStory(storyId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["tracked"] });
      navigate("/stories");
    },
  });
  const hide = useMutation({ mutationFn: (itemId: number) => api.hideStoryEntry(storyId, itemId), onSuccess: changed });
  const addSearch = useMutation({
    mutationFn: () => api.addStorySearch(storyId, addKind, addQuery),
    onSuccess: (s) => {
      changed(s);
      setAddKind("");
      setAddQuery("");
    },
  });
  const removeSearch = useMutation({ mutationFn: (sourceId: number) => api.removeStorySearch(storyId, sourceId), onSuccess: changed });

  // Opening the story marks its updates as seen (after the first page has shown which ones are new).
  useEffect(() => {
    if (timeline.isSuccess && !markedSeen.current) {
      markedSeen.current = true;
      seen.mutate();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [timeline.isSuccess]);

  if (story.isPending) return <p className="muted">Loading…</p>;
  if (story.isError) return <p className="error">{story.error.message}</p>;
  const s = story.data;
  const entries = timeline.data?.pages.flatMap((p) => p.entries) ?? [];
  const usedKinds = new Set(s.searches.map((x) => x.kind));

  return (
    <div>
      <div className="toolbar">
        <div>
          <p className="eyebrow">
            <Link to="/stories">Stories</Link>
            {s.status === "closed" ? " · closed" : s.quiet ? " · quiet for 3+ months" : ""}
          </p>
          <h1 className="page-title">{s.name}</h1>
          {s.description && <p className="muted">{s.description}</p>}
          <p className="muted small">
            {s.update_count} updates · {s.milestone_count} milestones
            {s.last_update_at && ` · last ${timeAgo(s.last_update_at)}`} · alerts:{" "}
            {s.alert_level === "all" ? "every update" : s.alert_level === "milestones" ? "milestones" : "off"}
          </p>
        </div>
        <div className="toolbar-actions">
          <button className="btn small" onClick={() => setEditing((v) => !v)}>
            Edit
          </button>
          <button className="btn ghost small" onClick={() => update.mutate({ status: s.status === "active" ? "closed" : "active" })}>
            {s.status === "active" ? "Close story" : "Reopen"}
          </button>
          <button className="btn danger small" onClick={() => window.confirm(`Stop following "${s.name}" and delete its timeline?`) && remove.mutate()}>
            Delete
          </button>
        </div>
      </div>

      {editing && kinds.data && (
        <StoryForm
          story={s}
          kinds={kinds.data}
          saving={update.isPending}
          error={update.isError ? update.error.message : null}
          onSave={(body) =>
            update.mutate({
              name: body.name,
              description: body.description,
              must_terms: body.must_terms,
              any_terms: body.any_terms,
              exclude_terms: body.exclude_terms,
              alert_level: body.alert_level,
            })
          }
          onCancel={() => setEditing(false)}
        />
      )}

      <div className="story-layout">
        <section className="timeline-col" aria-label="Timeline">
          {timeline.isPending && <p className="muted">Loading…</p>}
          {timeline.isSuccess && entries.length === 0 && (
            <div className="empty">
              <p>No updates yet.</p>
              <p className="muted small">Its searches run within a few minutes; matching articles from your sources appear as they arrive.</p>
            </div>
          )}
          <Timeline entries={entries} storyName={s.name} onHide={(itemId) => hide.mutate(itemId)} />
          {timeline.hasNextPage && (
            <div className="load-more">
              <button className="btn" onClick={() => timeline.fetchNextPage()} disabled={timeline.isFetchingNextPage}>
                {timeline.isFetchingNextPage ? "Loading…" : "Older updates"}
              </button>
            </div>
          )}
        </section>

        <aside className="story-side">
          <h2 className="section-title">Matching</h2>
          <div className="rule-summary">
            <div><span className="muted small">all of</span> {s.must_terms.map((t) => <span key={t} className="kw must">{t}</span>)}</div>
            {s.any_terms.length > 0 && <div><span className="muted small">and one of</span> {s.any_terms.map((t) => <span key={t} className="kw">{t}</span>)}</div>}
            {s.exclude_terms.length > 0 && <div><span className="muted small">but not</span> {s.exclude_terms.map((t) => <span key={t} className="kw excluded">{t}</span>)}</div>}
          </div>

          <h2 className="section-title">Its searches</h2>
          <ul className="list">
            {s.searches.map((x) => (
              <li key={x.source_id} className="list-row search-row">
                <span className="identity-icon" aria-hidden="true">{x.icon}</span>
                <div className="source-info">
                  <strong className="small">{x.label}</strong>
                  <span className="muted small clamp">{x.query}</span>
                  <span className={"small " + (x.last_error ? "error" : "muted")}>
                    {x.last_error ? "Failing" : x.last_success_at ? `${x.item_count} results · checked ${timeAgo(x.last_success_at)}` : "Waiting for first check"}
                  </span>
                </div>
                <button className="icon-btn small-icon" title="Remove this search" aria-label={`Remove ${x.label}`} onClick={() => removeSearch.mutate(x.source_id)}>
                  ×
                </button>
              </li>
            ))}
          </ul>
          <form
            className="add-search"
            onSubmit={(e) => {
              e.preventDefault();
              if (addKind) addSearch.mutate();
            }}
          >
            <select className="input" value={addKind} onChange={(e) => setAddKind(e.target.value)} aria-label="Add a search">
              <option value="">+ Add a search…</option>
              {(kinds.data ?? []).filter((k) => !usedKinds.has(k.kind) || k.kind === "github_releases").map((k) => (
                <option key={k.kind} value={k.kind}>
                  {k.icon} {k.label}
                </option>
              ))}
            </select>
            {addKind && (
              <>
                <input
                  className="input"
                  value={addQuery}
                  placeholder={`Leave empty to use the story's words, e.g. ${kinds.data?.find((k) => k.kind === addKind)?.placeholder ?? ""}`}
                  onChange={(e) => setAddQuery(e.target.value)}
                  aria-label="Search words"
                />
                <button className="btn small primary" disabled={addSearch.isPending}>
                  Add
                </button>
              </>
            )}
          </form>
          {addSearch.isError && <p className="error small">{addSearch.error.message}</p>}
        </aside>
      </div>
    </div>
  );
}

function monthLabel(iso: string): string {
  return new Date(iso).toLocaleDateString(undefined, { month: "long", year: "numeric" });
}

function Timeline({
  entries,
  storyName,
  onHide,
}: {
  entries: TimelineEntry[];
  storyName: string;
  onHide: (itemId: number) => void;
}) {
  // The story's own searches are named "<story> · PubMed papers"; on its own timeline the prefix is noise.
  const sourceLabel = (name: string) => (name.startsWith(`${storyName} · `) ? name.slice(storyName.length + 3) : name);
  let lastMonth = "";
  return (
    <ol className="timeline">
      {entries.map((e) => {
        const date = e.item.published_at ?? e.item.fetched_at;
        const month = monthLabel(date);
        const header = month !== lastMonth ? month : null;
        lastMonth = month;
        return (
          <li key={e.item.id} className={"tl-entry" + (e.milestone ? " milestone" : "")}>
            {header && <div className="tl-month">{header}</div>}
            <div className="tl-row">
              <span className="tl-dot" aria-hidden="true" />
              <div className="tl-body">
                <div className="tl-meta small">
                  <time dateTime={date} title={fullDate(date)}>
                    {new Date(date).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" })}
                  </time>
                  <span className="muted">
                    · {sourceLabel(e.item.source.name)}
                    {e.item.source.paywalled && " 🔒"}
                  </span>
                  {e.milestone && <span className="chip milestone-chip">★ {e.milestone}</span>}
                  {e.is_new && <span className="chip new-chip">new</span>}
                </div>
                <a className="tl-title" href={e.item.url} target="_blank" rel="noopener noreferrer">
                  {e.item.title}
                </a>
                {e.item.excerpt && <p className="tl-excerpt">{e.item.excerpt}</p>}
                {e.item.also.length > 0 && (
                  <div className="also">
                    <span className="authors-label">also in</span>
                    {e.item.also.map((c) => (
                      <a key={c.id} href={c.url} target="_blank" rel="noopener noreferrer" className="also-chip">
                        {sourceLabel(c.source.name)}
                      </a>
                    ))}
                  </div>
                )}
                <button className="btn ghost small tl-hide" onClick={() => onHide(e.item.id)} title="Remove from this story">
                  Not relevant
                </button>
              </div>
            </div>
          </li>
        );
      })}
    </ol>
  );
}
