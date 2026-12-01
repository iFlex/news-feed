import { Link, useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import { useStoredBool } from "../lib";
import type { Relation } from "../types";
import { Avatar } from "../components/Avatar";
import { ItemGrid } from "../components/ItemGrid";
import { PeopleNav } from "../components/PeopleNav";
import { RelationToggle } from "../components/RelationToggle";

export default function PeopleFeedPage() {
  const qc = useQueryClient();
  const [params, setParams] = useSearchParams();
  const personParam = params.get("person");
  const personId = personParam ? Number(personParam) : undefined;
  const relationParam = params.get("relation");
  const relation: Relation | undefined = relationParam === "by" || relationParam === "about" ? relationParam : undefined;
  const [unreadOnly, setUnreadOnly] = useStoredBool("people.unreadOnly", false);

  const people = useQuery({ queryKey: ["people"], queryFn: api.people, refetchInterval: 60_000 });
  const markAll = useMutation({
    mutationFn: () => api.markRead(personId !== undefined ? { person_id: personId } : { people: true }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["items"] });
      qc.invalidateQueries({ queryKey: ["people"] });
      qc.invalidateQueries({ queryKey: ["categories"] });
    },
  });

  const setParam = (key: string, value?: string) => {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    setParams(next);
  };

  const all = people.data ?? [];
  const active = all.filter((p) => !p.muted);
  const selected = all.find((p) => p.id === personId);
  const unread = selected ? selected.unread_count : active.reduce((sum, p) => sum + p.unread_count, 0);

  return (
    <div>
      <div className="toolbar">
        <div>
          <p className="eyebrow">{unread} unread</p>
          <h1 className="page-title">{selected ? selected.name : "From people you follow"}</h1>
        </div>
      </div>
      <PeopleNav />

      {people.isPending && <p className="muted">Loading…</p>}
      {people.isError && <p className="error">{people.error.message}</p>}

      {people.isSuccess && all.length === 0 ? (
        <div className="empty">
          <p>You're not following anyone yet.</p>
          <p className="muted small">
            Add authors, researchers and journalists, plus where they publish. Or click any author on a news card
            and press Follow.
          </p>
          <Link className="btn primary" to="/people/directory">
            Follow someone
          </Link>
        </div>
      ) : (
        people.isSuccess && (
          <>
            <div className="avatar-strip" role="tablist" aria-label="Filter by person">
              <button
                role="tab"
                aria-selected={personId === undefined}
                className={"avatar-pill" + (personId === undefined ? " active" : "")}
                onClick={() => setParam("person")}
              >
                <span className="avatar avatar-all">All</span>
                <span className="avatar-name">Everyone</span>
              </button>
              {active.map((p) => (
                <button
                  key={p.id}
                  role="tab"
                  aria-selected={p.id === personId}
                  className={"avatar-pill" + (p.id === personId ? " active" : "")}
                  onClick={() => setParam("person", String(p.id))}
                  title={p.name}
                >
                  <span className="avatar-wrap">
                    <Avatar name={p.name} url={p.photo_url} size={48} />
                    {p.unread_count > 0 && <span className="dot-badge" aria-label={`${p.unread_count} unread`} />}
                  </span>
                  <span className="avatar-name">{p.name.split(" ")[0]}</span>
                </button>
              ))}
            </div>

            <div className="filter-bar">
              <RelationToggle value={relation} onChange={(r) => setParam("relation", r)} />
              <label className="switch">
                <input type="checkbox" checked={unreadOnly} onChange={(e) => setUnreadOnly(e.target.checked)} />
                <span>Unread only</span>
              </label>
              <span className="spacer" />
              {selected && (
                <Link to={`/person/${selected.id}`} className="btn ghost small">
                  Profile →
                </Link>
              )}
              {unread > 0 && (
                <button className="btn ghost small" onClick={() => markAll.mutate()} disabled={markAll.isPending}>
                  Mark all read
                </button>
              )}
            </div>

            <ItemGrid
              query={
                personId !== undefined
                  ? { person_id: personId, relation, unread_only: unreadOnly }
                  : { people: true, relation, unread_only: unreadOnly }
              }
              emptyText={
                unreadOnly ? "All caught up." : "Nothing yet. New platforms are fetched within a minute or two."
              }
            />
          </>
        )
      )}
    </div>
  );
}
