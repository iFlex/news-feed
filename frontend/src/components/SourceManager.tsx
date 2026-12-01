import { useEffect, useState, type CSSProperties } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import { fullDate, presetFrom, priorityLabel, timeAgo } from "../lib";
import type { Category, Source, SourcePreset } from "../types";
import { AddByUrl } from "./AddByUrl";
import { Modal } from "./Modal";
import { SourceForm } from "./SourceForm";

/** What the add/edit dialog is showing: an existing source, a prefilled new one, or a blank form. */
type Editing = { source?: Source; preset?: SourcePreset } | null;

export function SourceManager() {
  const sources = useQuery({ queryKey: ["sources"], queryFn: api.sources, refetchInterval: 15_000 });
  const categories = useQuery({ queryKey: ["categories"], queryFn: api.categories });
  const types = useQuery({ queryKey: ["source-types"], queryFn: api.sourceTypes, staleTime: Infinity });
  const [editing, setEditing] = useState<Editing>(null);
  const [filter, setFilter] = useState("");

  const [collapsed, setCollapsed] = useState<Set<string>>(loadCollapsed);

  const catById = new Map<number, Category>((categories.data ?? []).map((c): [number, Category] => [c.id, c]));
  const filtering = filter.trim() !== "";
  const list = (sources.data ?? []).filter((s) => s.name.toLowerCase().includes(filter.trim().toLowerCase()));
  const failing = (sources.data ?? []).filter((s) => s.last_error).length;
  const groups = groupByCategory(list, categories.data ?? []);

  const toggleGroup = (key: string) =>
    setCollapsed((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      try {
        window.localStorage.setItem(COLLAPSED_KEY, JSON.stringify([...next]));
      } catch {
        /* storage unavailable */
      }
      return next;
    });

  return (
    <div className="panel">
      <section className="add-source-box">
        <h2 className="section-title">Add a source</h2>
        <AddByUrl onPick={(candidate) => setEditing({ preset: presetFrom(candidate, categories.data ?? []) })} />
        <p className="muted small">
          Or <Link to="/sources/catalog">browse the catalog</Link> of popular sources, or{" "}
          <button className="link-btn" onClick={() => setEditing({})} disabled={!types.data}>
            set one up manually
          </button>
          .
        </p>
      </section>

      <div className="panel-head">
        <input className="input grow" placeholder="Filter your sources…" value={filter} onChange={(e) => setFilter(e.target.value)} />
        <span className="muted small nowrap">
          {sources.data?.length ?? 0} sources{failing > 0 && <span className="error"> · {failing} failing</span>}
        </span>
      </div>

      {editing && types.data && (
        <Modal title={editing.source ? "Edit source" : "Add source"} onClose={() => setEditing(null)}>
          <SourceForm
            source={editing.source}
            preset={editing.preset}
            types={types.data}
            categories={categories.data ?? []}
            onDone={() => setEditing(null)}
          />
        </Modal>
      )}

      {sources.isPending && <p className="muted">Loading…</p>}
      {sources.isError && <p className="error">{sources.error.message}</p>}
      {groups.map((group) => {
        const isCollapsed = !filtering && collapsed.has(group.key);
        const failingHere = group.sources.filter((s) => s.last_error).length;
        return (
          <section key={group.key} className="source-group" style={{ "--cat": group.color } as CSSProperties}>
            <button className="source-group-head" onClick={() => toggleGroup(group.key)} aria-expanded={!isCollapsed}>
              <span className={"chevron" + (isCollapsed ? "" : " open")}>›</span>
              <span className="source-group-name">
                {group.icon} {group.name}
              </span>
              <span className="muted small">
                {group.sources.length} {group.sources.length === 1 ? "source" : "sources"}
                {failingHere > 0 && <span className="error"> · {failingHere} failing</span>}
              </span>
            </button>
            {!isCollapsed && (
              <ul className="list">
                {group.sources.map((s) => (
                  <SourceRow key={s.id} source={s} catById={catById} onEdit={() => setEditing({ source: s })} />
                ))}
              </ul>
            )}
          </section>
        );
      })}
      {sources.isSuccess && list.length === 0 && <p className="muted">No sources match.</p>}
    </div>
  );
}

interface SourceGroup {
  key: string;
  name: string;
  icon: string;
  color: string;
  sources: Source[];
}

/** One group per category (a source feeding two categories shows in both), then uncategorized. */
function groupByCategory(sources: Source[], categories: Category[]): SourceGroup[] {
  const groups: SourceGroup[] = categories.map((c) => ({
    key: `c${c.id}`,
    name: c.name,
    icon: c.icon,
    color: c.color,
    sources: sources.filter((s) => s.rules.some((r) => r.category_id === c.id)),
  }));
  const known = new Set(categories.map((c) => c.id));
  groups.push({
    key: "none",
    name: "Not in any category",
    icon: "",
    color: "#94a3b8",
    sources: sources.filter((s) => !s.rules.some((r) => known.has(r.category_id))),
  });
  return groups
    .filter((g) => g.sources.length > 0)
    .map((g) => ({ ...g, sources: [...g.sources].sort((a, b) => b.priority - a.priority || a.name.localeCompare(b.name)) }));
}

const COLLAPSED_KEY = "sources.collapsedGroups";

function loadCollapsed(): Set<string> {
  try {
    return new Set(JSON.parse(window.localStorage.getItem(COLLAPSED_KEY) ?? "[]") as string[]);
  } catch {
    return new Set();
  }
}

/** 1–10 slider that saves shortly after you stop moving it. */
function PrioritySlider({ source }: { source: Source }) {
  const qc = useQueryClient();
  const [value, setValue] = useState(source.priority);
  useEffect(() => setValue(source.priority), [source.priority]);
  const save = useMutation({
    mutationFn: (priority: number) => api.updateSource(source.id, { priority }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["sources"] });
      qc.invalidateQueries({ queryKey: ["items"] });
    },
  });
  useEffect(() => {
    if (value === source.priority) return;
    const timer = window.setTimeout(() => save.mutate(value), 400);
    return () => window.clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [value]);

  return (
    <label className="priority" title="Higher-priority sources rank higher in Top order">
      <span className="priority-label">Priority</span>
      <input
        type="range"
        min={1}
        max={10}
        step={1}
        value={value}
        onChange={(e) => setValue(Number(e.target.value))}
        aria-valuetext={`${value} of 10, ${priorityLabel(value)}`}
      />
      <span className="priority-value">
        {value} <span className="muted">· {priorityLabel(value)}</span>
      </span>
    </label>
  );
}

interface RowProps {
  source: Source;
  catById: Map<number, Category>;
  onEdit: () => void;
}

function SourceRow({ source, catById, onEdit }: RowProps) {
  const qc = useQueryClient();
  const invalidateAll = () => {
    qc.invalidateQueries({ queryKey: ["sources"] });
    qc.invalidateQueries({ queryKey: ["categories"] });
    qc.invalidateQueries({ queryKey: ["items"] });
  };

  const refresh = useMutation({
    mutationFn: () => api.refreshSource(source.id),
    // The fetch runs in the background; check back shortly.
    onSuccess: () => window.setTimeout(invalidateAll, 5000),
  });
  const toggle = useMutation({
    mutationFn: () => api.updateSource(source.id, { enabled: !source.enabled }),
    onSuccess: invalidateAll,
  });
  const remove = useMutation({ mutationFn: () => api.deleteSource(source.id), onSuccess: invalidateAll });

  const status = !source.enabled ? "off" : source.last_error ? "error" : source.last_success_at ? "ok" : "pending";
  const statusText = {
    off: "Disabled",
    error: `Failing (${source.error_count}×)`,
    ok: `Fetched ${timeAgo(source.last_success_at)}`,
    pending: "Waiting for first fetch",
  }[status];

  return (
    <li className="list-row source-row">
      <span className={`status-dot ${status}`} title={statusText} />
      <div className="source-info">
        <div className="source-title">
          <strong>{source.name}</strong>
          {source.paywalled && (
            <span className="paywall-badge" title="Requires a subscription">
              🔒
            </span>
          )}
          <span className="muted small">{source.type_display}</span>
        </div>
        <div className="muted small">
          <span title={fullDate(source.last_fetched_at)}>{statusText}</span> · {source.item_count} items · every{" "}
          {source.refresh_minutes} min
        </div>
        {source.last_error && <div className="error small clamp">{source.last_error}</div>}
        <PrioritySlider source={source} />
        <div className="chips">
          {source.rules.length === 0 && <span className="chip warn">Not in any category</span>}
          {source.rules.map((r) => {
            const c = catById.get(r.category_id);
            if (!c) return null;
            const hint = [
              r.include_keywords.length ? `only: ${r.include_keywords.join(", ")}` : "",
              r.exclude_keywords.length ? `skip: ${r.exclude_keywords.join(", ")}` : "",
            ]
              .filter(Boolean)
              .join(" · ");
            return (
              <span key={r.category_id} className="chip" style={{ borderColor: c.color }} title={hint || undefined}>
                {c.icon} {c.name}
                {hint && " ⚲"}
              </span>
            );
          })}
        </div>
      </div>
      <div className="row-actions">
        <button className="btn ghost small" onClick={() => refresh.mutate()} disabled={refresh.isPending || !source.enabled}>
          {refresh.isSuccess ? "Queued" : "Refresh"}
        </button>
        <button className="btn ghost small" onClick={() => toggle.mutate()} disabled={toggle.isPending}>
          {source.enabled ? "Disable" : "Enable"}
        </button>
        <button className="btn small" onClick={onEdit}>
          Edit
        </button>
        <button
          className="btn danger small"
          disabled={remove.isPending}
          onClick={() => {
            if (window.confirm(`Delete "${source.name}" and all ${source.item_count} of its items?`)) remove.mutate();
          }}
        >
          Delete
        </button>
      </div>
    </li>
  );
}
