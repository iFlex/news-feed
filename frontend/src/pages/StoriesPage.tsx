import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api";
import { fullDate, timeAgo } from "../lib";
import type { TrackedStory } from "../types";

export default function StoriesPage() {
  const stories = useQuery({ queryKey: ["tracked"], queryFn: api.trackedStories, refetchInterval: 60_000 });
  const list = stories.data ?? [];
  const active = list.filter((s) => s.status === "active");
  const closed = list.filter((s) => s.status === "closed");

  return (
    <div>
      <div className="toolbar">
        <div>
          <p className="eyebrow">Followed over time</p>
          <h1 className="page-title">Stories</h1>
        </div>
        <div className="toolbar-actions">
          <Link className="btn primary" to="/stories/new">
            + Follow a story
          </Link>
        </div>
      </div>
      <p className="muted stories-intro">
        A story collects every update on one topic, such as a vaccine in trials or a law in progress. It
        matches new articles from all your sources and runs its own searches, so updates arrive even when
        your regular sources don't cover it.
      </p>

      {stories.isPending && <p className="muted">Loading…</p>}
      {stories.isSuccess && list.length === 0 && (
        <div className="empty">
          <p>You're not following any stories yet.</p>
          <p className="muted small">
            Start one here, or press 🧵 on any article card to follow the story it's part of.
          </p>
          <Link className="btn primary" to="/stories/new">
            Follow a story
          </Link>
        </div>
      )}

      <div className="story-grid">
        {active.map((s) => (
          <StoryCard key={s.id} story={s} />
        ))}
      </div>
      {closed.length > 0 && (
        <>
          <h2 className="section-title closed-title">Closed</h2>
          <div className="story-grid">
            {closed.map((s) => (
              <StoryCard key={s.id} story={s} />
            ))}
          </div>
        </>
      )}
    </div>
  );
}

function StoryCard({ story }: { story: TrackedStory }) {
  return (
    <Link to={`/stories/${story.id}`} className={"story-card" + (story.status === "closed" ? " is-closed" : "")}>
      <div className="story-card-head">
        <strong>{story.name}</strong>
        {story.new_count > 0 && <span className="badge new-badge">{story.new_count} new</span>}
      </div>
      <div className="interest-keywords">
        {story.must_terms.map((t) => (
          <span key={t} className="kw must">
            {t}
          </span>
        ))}
        {story.any_terms.slice(0, 4).map((t) => (
          <span key={t} className="kw">
            {t}
          </span>
        ))}
      </div>
      <div className="muted small">
        {story.update_count} updates · {story.milestone_count} milestones
        {story.last_update_at && (
          <>
            {" "}
            · last <span title={fullDate(story.last_update_at)}>{timeAgo(story.last_update_at)}</span>
          </>
        )}
      </div>
      <div className="story-card-foot">
        <span className="platform-icons">
          {story.searches.map((s) => (
            <span key={s.source_id} className={"platform-icon" + (s.last_error ? " failing" : "")} title={`${s.label}: ${s.query}`}>
              {s.icon}
            </span>
          ))}
        </span>
        <span className="muted small">
          {story.status === "closed" ? "closed" : story.quiet ? "quiet for 3+ months" : story.alert_level === "off" ? "no alerts" : "🔔"}
        </span>
      </div>
    </Link>
  );
}
