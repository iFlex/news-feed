import { Link, useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import { useStoredBool } from "../lib";
import type { Category } from "../types";
import { CategorySection } from "../components/CategorySection";

export default function FeedPage() {
  const qc = useQueryClient();
  const [params, setParams] = useSearchParams();
  const focusParam = params.get("focus");
  const focusId = focusParam ? Number(focusParam) : null;
  const [unreadOnly, setUnreadOnly] = useStoredBool("feed.unreadOnly", false);
  const [sortTop, setSortTop] = useStoredBool("feed.sortTop", true);

  const categories = useQuery({ queryKey: ["categories"], queryFn: api.categories, refetchInterval: 60_000 });

  const setCollapsed = useMutation({
    mutationFn: ({ id, collapsed }: { id: number; collapsed: boolean }) => api.updateCategory(id, { collapsed }),
    onMutate: async ({ id, collapsed }) => {
      await qc.cancelQueries({ queryKey: ["categories"] });
      qc.setQueryData<Category[]>(["categories"], (old) => old?.map((c) => (c.id === id ? { ...c, collapsed } : c)));
    },
    onSettled: () => qc.invalidateQueries({ queryKey: ["categories"] }),
  });

  const visible = (categories.data ?? []).filter((c) => !c.people_only);
  const focused = focusId !== null ? visible.find((c) => c.id === focusId) : undefined;
  const shown = focused ? [focused] : visible;
  const totalUnread = visible.reduce((sum, c) => sum + c.unread_count, 0);

  const setAll = (collapsed: boolean) =>
    visible.filter((c) => c.collapsed !== collapsed).forEach((c) => setCollapsed.mutate({ id: c.id, collapsed }));

  return (
    <div>
      <div className="toolbar">
        <div>
          <p className="eyebrow">{focused ? "Focused category" : `${totalUnread} unread`}</p>
          <h1 className="page-title">{focused ? `${focused.icon} ${focused.name}`.trim() : "Today's news"}</h1>
        </div>
        <div className="toolbar-actions">
          {focused && (
            <button className="btn" onClick={() => setParams({})}>
              ← All categories
            </button>
          )}
          <div className="segmented" role="group" aria-label="Order">
            <button
              className={sortTop ? "active" : ""}
              aria-pressed={sortTop}
              onClick={() => setSortTop(true)}
              title="Ranked by your interests and source priorities, blended with freshness"
            >
              Top
            </button>
            <button className={!sortTop ? "active" : ""} aria-pressed={!sortTop} onClick={() => setSortTop(false)} title="Newest first">
              Latest
            </button>
          </div>
          <label className="switch">
            <input type="checkbox" checked={unreadOnly} onChange={(e) => setUnreadOnly(e.target.checked)} />
            <span>Unread only</span>
          </label>
          {!focused && visible.length > 0 && (
            <>
              <button className="btn ghost" onClick={() => setAll(false)}>
                Expand all
              </button>
              <button className="btn ghost" onClick={() => setAll(true)}>
                Collapse all
              </button>
            </>
          )}
        </div>
      </div>

      {categories.isPending && <p className="muted">Loading…</p>}
      {categories.isError && <p className="error">{categories.error.message}</p>}
      {categories.isSuccess && visible.length === 0 && (
        <div className="empty">
          <p>No categories yet.</p>
          <Link className="btn primary" to="/settings/categories">
            Create a category
          </Link>
        </div>
      )}

      {shown.map((c) => (
        <CategorySection
          key={c.id}
          category={c}
          focused={focused?.id === c.id}
          unreadOnly={unreadOnly}
          sort={sortTop ? "top" : "latest"}
          onToggle={() => setCollapsed.mutate({ id: c.id, collapsed: !c.collapsed })}
          onFocus={() => {
            setParams({ focus: String(c.id) });
            window.scrollTo({ top: 0 });
          }}
        />
      ))}
    </div>
  );
}
