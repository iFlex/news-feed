import { Link, useNavigate, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import type { IdentityInput } from "../types";
import { ItemGrid } from "../components/ItemGrid";

const bylineIdentity = (name: string): IdentityInput => ({
  platform: "author",
  values: { name },
  relation: "by",
  include_keywords: [],
  exclude_keywords: [],
});

export default function AuthorPage() {
  const { id } = useParams();
  const authorId = Number(id);
  const qc = useQueryClient();
  const navigate = useNavigate();

  const author = useQuery({
    queryKey: ["author", authorId],
    queryFn: () => api.author(authorId),
    enabled: Number.isFinite(authorId),
  });
  const people = useQuery({ queryKey: ["people"], queryFn: api.people });

  const afterFollow = (personId: number, setup: boolean) => {
    qc.invalidateQueries({ queryKey: ["people"] });
    qc.invalidateQueries({ queryKey: ["items"] });
    qc.invalidateQueries({ queryKey: ["author", authorId] });
    navigate(`/person/${personId}${setup ? "?setup=1" : ""}`);
  };

  // Follow as a new person, matched by this byline; then offer to add their other platforms.
  const follow = useMutation({
    mutationFn: (name: string) => api.createPerson({ name, identities: [bylineIdentity(name)] }),
    onSuccess: (person) => afterFollow(person.id, true),
  });
  // Or attach this byline to someone already followed (e.g. a different spelling of their name).
  const attach = useMutation({
    mutationFn: ({ personId, name }: { personId: number; name: string }) =>
      api.addIdentity(personId, bylineIdentity(name)),
    onSuccess: (person) => afterFollow(person.id, false),
  });

  const a = author.data;

  return (
    <div>
      <div className="toolbar">
        <div>
          <p className="eyebrow">Author</p>
          <h1 className="page-title">{a?.name ?? "…"}</h1>
          {a && (
            <p className="muted">
              {a.item_count} {a.item_count === 1 ? "item" : "items"} · via {a.sources.map((s) => s.name).join(", ")}
            </p>
          )}
        </div>
        {a && (
          <div className="toolbar-actions">
            {a.person_id ? (
              <Link className="btn" to={`/person/${a.person_id}`}>
                ★ Following {a.person_name}
              </Link>
            ) : (
              <>
                <button className="btn primary" onClick={() => follow.mutate(a.name)} disabled={follow.isPending}>
                  + Follow
                </button>
                {(people.data?.length ?? 0) > 0 && (
                  <select
                    className="input"
                    value=""
                    aria-label="Add this byline to someone you follow"
                    onChange={(e) => {
                      if (e.target.value) attach.mutate({ personId: Number(e.target.value), name: a.name });
                    }}
                  >
                    <option value="">or add to…</option>
                    {people.data?.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name}
                      </option>
                    ))}
                  </select>
                )}
              </>
            )}
          </div>
        )}
      </div>
      {author.isError && <p className="error">{author.error.message}</p>}
      {(follow.isError || attach.isError) && <p className="error">{(follow.error ?? attach.error)?.message}</p>}
      {Number.isFinite(authorId) && <ItemGrid query={{ author_id: authorId }} />}
    </div>
  );
}
