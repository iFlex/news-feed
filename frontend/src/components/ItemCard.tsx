import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api, patchItemInCache } from "../api";
import { fullDate, timeAgo } from "../lib";
import { Highlight } from "./Highlight";
import type { Item } from "../types";

interface Props {
  item: Item;
  accent?: string;
}

export function ItemCard({ item, accent }: Props) {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [imageFailed, setImageFailed] = useState(false);
  const [summaryNote, setSummaryNote] = useState<string | null>(null);
  const [showWhy, setShowWhy] = useState(false);
  const color = accent ?? item.categories[0]?.color ?? "#6366f1";

  const update = useMutation({
    mutationFn: (patch: { is_read?: boolean; is_bookmarked?: boolean; feedback?: -1 | 0 | 1 }) =>
      api.updateItem(item.id, patch),
    onMutate: (patch) => patchItemInCache(qc, item.id, patch),
    onSuccess: (updated) => patchItemInCache(qc, item.id, updated),
    onSettled: (_data, _error, patch) => {
      if (patch.is_read !== undefined) qc.invalidateQueries({ queryKey: ["categories"] });
      if (patch.feedback !== undefined) qc.invalidateQueries({ queryKey: ["learning"] });
    },
  });

  const summarize = useMutation({
    mutationFn: () => api.summarize(item.id),
    onSuccess: (summary) => {
      setSummaryNote(null);
      patchItemInCache(qc, item.id, { summary: summary.text });
    },
    onError: (error: Error) => setSummaryNote(error.message),
  });

  const markOpened = () => {
    if (!item.is_read) update.mutate({ is_read: true });
  };

  const date = item.published_at ?? item.fetched_at;
  const rate = (value: -1 | 1) => update.mutate({ feedback: item.feedback === value ? 0 : value });
  const rank = item.score >= 1 ? "up" : item.score <= -1 ? "down" : null;
  // Followed people: show "by" people not already shown as an author chip, and "about" people separately.
  // An author whose name matches a followed "by" person is shown as that person (one ★ chip, not two).
  const byPeople = item.people.filter((p) => p.relation === "by");
  const sameName = (a: string, b: string) => a.trim().toLowerCase() === b.trim().toLowerCase();
  const authors = item.authors.map((a) => ({
    ...a,
    person_id: a.person_id ?? byPeople.find((p) => sameName(p.name, a.name))?.id ?? null,
  }));
  const authorPeople = new Set(authors.map((a) => a.person_id));
  const extraBy = byPeople.filter((p) => !authorPeople.has(p.id));
  const about = item.people.filter((p) => p.relation === "about");
  const linkProps = {
    href: item.url,
    target: "_blank",
    rel: "noopener noreferrer",
    onClick: markOpened,
    onAuxClick: markOpened,
  };

  return (
    <article className={"card" + (item.is_read ? " is-read" : "")}>
      <a {...linkProps} className="card-media" tabIndex={-1} aria-hidden="true">
        {item.image_url && !imageFailed ? (
          <img
            src={item.image_url}
            alt=""
            loading="lazy"
            referrerPolicy="no-referrer"
            onError={() => setImageFailed(true)}
          />
        ) : (
          <div
            className="card-placeholder"
            style={{ background: `linear-gradient(135deg, ${color}, color-mix(in srgb, ${color} 45%, #000))` }}
          >
            <span>{item.source.name.slice(0, 1).toUpperCase()}</span>
          </div>
        )}
      </a>

      <div className="card-body">
        <div className="card-meta">
          <span className="source-badge" style={{ borderColor: color }} title={`Source: ${item.source.name}`}>
            {item.source.name}
          </span>
          {item.source.paywalled && (
            <span className="paywall-badge" title="Subscription source: opens in your browser, where you're logged in">
              🔒
            </span>
          )}
          <span className="spacer" />
          <time dateTime={date} title={fullDate(date)}>
            {timeAgo(date)}
          </time>
        </div>

        {(rank || showWhy) && item.score_reasons.length > 0 && (
          <button
            type="button"
            className={`rank-chip ${rank ?? ""}`}
            onClick={() => setShowWhy((v) => !v)}
            aria-expanded={showWhy}
            title="Why is this ranked here?"
          >
            {rank === "up" ? "▲ Top pick" : rank === "down" ? "▼ Low interest" : "Ranking"} · {item.score > 0 ? "+" : ""}
            {item.score}
          </button>
        )}
        {showWhy && item.score_reasons.length > 0 && (
          <ul className="rank-reasons">
            {item.score_reasons.map((r) => (
              <li key={r.label}>
                <span>{r.label}</span>
                <span className={r.points > 0 ? "pos" : "neg"}>
                  {r.points > 0 ? "+" : ""}
                  {r.points}
                </span>
              </li>
            ))}
          </ul>
        )}

        <h3 className="card-title">
          <a {...linkProps}>{item.match_title ? <Highlight text={item.match_title} /> : item.title}</a>
        </h3>

        {(authors.length > 0 || extraBy.length > 0) && (
          <div className="authors" aria-label="Authors">
            <span className="authors-label">by</span>
            {authors.map((a) =>
              a.person_id ? (
                <Link key={a.id} to={`/person/${a.person_id}`} className="author-chip followed" title="You follow them">
                  ★ {a.name}
                </Link>
              ) : (
                <Link key={a.id} to={`/authors/${a.id}`} className="author-chip">
                  {a.name}
                </Link>
              ),
            )}
            {extraBy.map((p) => (
              <Link key={`p${p.id}`} to={`/person/${p.id}`} className="author-chip followed" title="You follow them">
                ★ {p.name}
              </Link>
            ))}
          </div>
        )}
        {about.length > 0 && (
          <div className="authors" aria-label="About">
            <span className="authors-label">about</span>
            {about.map((p) => (
              <Link key={p.id} to={`/person/${p.id}`} className="author-chip about">
                {p.name}
              </Link>
            ))}
          </div>
        )}

        {item.match_snippet && !item.summary ? (
          <p className="card-excerpt">
            <Highlight text={item.match_snippet} />
          </p>
        ) : (
          item.excerpt && !item.summary && <p className="card-excerpt">{item.excerpt}</p>
        )}

        {item.also.length > 0 && (
          <div className="also" aria-label="Also covered by">
            <span className="authors-label">also in</span>
            {item.also.map((copy) => (
              <a
                key={copy.id}
                href={copy.url}
                target="_blank"
                rel="noopener noreferrer"
                className="also-chip"
                title={copy.title}
                onClick={markOpened}
              >
                {copy.source.name}
                {copy.source.paywalled && " 🔒"}
              </a>
            ))}
          </div>
        )}

        {item.summary && (
          <div className="summary">
            <span className="summary-label">AI summary</span>
            <p>{item.summary}</p>
          </div>
        )}
        {summaryNote && <p className="note">{summaryNote}</p>}

        <div className="card-actions">
          {!item.summary && (
            <button
              className="btn ghost small"
              onClick={() => summarize.mutate()}
              disabled={summarize.isPending}
              title="Generate an AI summary (on demand)"
            >
              {summarize.isPending ? "Summarizing…" : "✦ Summarize"}
            </button>
          )}
          <span className="spacer" />
          <button
            className={"icon-btn thumb" + (item.feedback === 1 ? " on" : "")}
            onClick={() => rate(1)}
            title="More like this"
            aria-pressed={item.feedback === 1}
          >
            👍
          </button>
          <button
            className={"icon-btn thumb" + (item.feedback === -1 ? " on" : "")}
            onClick={() => rate(-1)}
            title="Less like this"
            aria-pressed={item.feedback === -1}
          >
            👎
          </button>
          <button
            className="icon-btn"
            onClick={() => navigate(`/stories/new?from_item=${item.id}`)}
            title="Follow this story over time"
            aria-label="Follow this story over time"
          >
            🧵
          </button>
          <button
            className={"icon-btn" + (item.is_bookmarked ? " active" : "")}
            onClick={() => update.mutate({ is_bookmarked: !item.is_bookmarked })}
            title={item.is_bookmarked ? "Remove bookmark" : "Bookmark"}
            aria-pressed={item.is_bookmarked}
          >
            {item.is_bookmarked ? "★" : "☆"}
          </button>
          <button
            className="icon-btn"
            onClick={() => update.mutate({ is_read: !item.is_read })}
            title={item.is_read ? "Mark unread" : "Mark read"}
          >
            {item.is_read ? "◌" : "●"}
          </button>
          <a {...linkProps} className="btn small" title="Open the original">
            Open ↗
          </a>
        </div>
      </div>
    </article>
  );
}
