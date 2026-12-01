import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api";
import { ItemGrid } from "../components/ItemGrid";

export default function SearchPage() {
  const [params, setParams] = useSearchParams();
  const q = params.get("q") ?? "";
  const sort = params.get("sort") === "latest" ? "latest" : "relevance";
  const categoryParam = params.get("category");
  const unreadOnly = params.get("unread") === "1";
  const [draft, setDraft] = useState(q);
  const categories = useQuery({ queryKey: ["categories"], queryFn: api.categories });

  useEffect(() => setDraft(q), [q]);

  const update = (changes: Record<string, string | null>) => {
    const next = new URLSearchParams(params);
    for (const [key, value] of Object.entries(changes)) {
      if (value) next.set(key, value);
      else next.delete(key);
    }
    setParams(next, { replace: true });
  };

  return (
    <div>
      <div className="toolbar">
        <div>
          <p className="eyebrow">Search everything you've collected</p>
          <h1 className="page-title">{q ? `“${q}”` : "Search"}</h1>
        </div>
      </div>
      <form
        className="search-form"
        onSubmit={(e) => {
          e.preventDefault();
          update({ q: draft.trim() || null });
        }}
      >
        <input
          className="input grow"
          type="search"
          autoFocus
          placeholder='Words, "an exact phrase", or -exclude'
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          aria-label="Search"
        />
        <button className="btn primary">Search</button>
      </form>
      <div className="filter-bar">
        <div className="segmented" role="group" aria-label="Order">
          <button className={sort === "relevance" ? "active" : ""} onClick={() => update({ sort: null })}>
            Best match
          </button>
          <button className={sort === "latest" ? "active" : ""} onClick={() => update({ sort: "latest" })}>
            Newest
          </button>
        </div>
        <select
          className="input"
          value={categoryParam ?? ""}
          onChange={(e) => update({ category: e.target.value || null })}
          aria-label="Category"
        >
          <option value="">All categories</option>
          {(categories.data ?? []).map((c) => (
            <option key={c.id} value={c.id}>
              {c.icon} {c.name}
            </option>
          ))}
        </select>
        <label className="switch">
          <input type="checkbox" checked={unreadOnly} onChange={(e) => update({ unread: e.target.checked ? "1" : null })} />
          <span>Unread only</span>
        </label>
      </div>

      {q ? (
        <ItemGrid
          query={{
            q,
            sort,
            category_id: categoryParam ? Number(categoryParam) : undefined,
            unread_only: unreadOnly,
          }}
          emptyText="No matches. Try fewer or shorter words; word endings are matched loosely."
        />
      ) : (
        <p className="muted">
          Search titles and summaries of every article you've collected. Word endings are matched loosely
          (“deploy” finds deploying and deployments), “quotes” match an exact phrase, and -word excludes a word.
        </p>
      )}
    </div>
  );
}
