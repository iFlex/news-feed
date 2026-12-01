import { useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import { fullDate, timeAgo } from "../lib";
import type { Identity, Person, PersonInput, Relation } from "../types";
import { Avatar } from "../components/Avatar";
import { IdentityForm } from "../components/IdentityForm";
import { PlatformSuggestions } from "../components/PlatformSuggestions";
import { ItemGrid } from "../components/ItemGrid";
import { RelationToggle } from "../components/RelationToggle";

export default function PersonPage() {
  const { id } = useParams();
  const personId = Number(id);
  const [params] = useSearchParams();
  const qc = useQueryClient();
  const navigate = useNavigate();

  const [relation, setRelation] = useState<Relation | undefined>();
  const [editingProfile, setEditingProfile] = useState(false);
  const [adding, setAdding] = useState(false);
  const [editingIdentity, setEditingIdentity] = useState<number | null>(null);

  const person = useQuery({
    queryKey: ["person", personId],
    queryFn: () => api.person(personId),
    enabled: Number.isFinite(personId),
    refetchInterval: 20_000,
  });
  const platforms = useQuery({ queryKey: ["platforms"], queryFn: api.platforms, staleTime: Infinity });
  const categories = useQuery({ queryKey: ["categories"], queryFn: api.categories });

  const onPersonChanged = (updated: Person) => {
    qc.setQueryData(["person", updated.id], updated);
    qc.invalidateQueries({ queryKey: ["people"] }); // includes the People Map
    qc.invalidateQueries({ queryKey: ["items"] });
    qc.invalidateQueries({ queryKey: ["categories"] });
  };

  const update = useMutation({
    mutationFn: (body: Partial<PersonInput>) => api.updatePerson(personId, body),
    onSuccess: (updated) => {
      onPersonChanged(updated);
      setEditingProfile(false);
    },
  });
  const remove = useMutation({
    mutationFn: () => api.deletePerson(personId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["people"] });
      qc.invalidateQueries({ queryKey: ["items"] });
      navigate("/people/directory");
    },
  });
  const area = useMutation({
    mutationFn: ({ categoryId, action }: { categoryId: number; action: "manual" | "hidden" | "clear" }) =>
      action === "clear" ? api.clearArea(personId, categoryId) : api.setArea(personId, categoryId, action),
    onSuccess: onPersonChanged,
  });
  const markAll = useMutation({
    mutationFn: () => api.markRead({ person_id: personId }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["items"] });
      qc.invalidateQueries({ queryKey: ["person", personId] });
      qc.invalidateQueries({ queryKey: ["people"] });
      qc.invalidateQueries({ queryKey: ["categories"] });
    },
  });

  if (person.isPending) return <p className="muted">Loading…</p>;
  if (person.isError) return <p className="error">{person.error.message}</p>;
  const p = person.data;
  const allCategories = categories.data ?? [];
  const areaIds = new Set(p.areas.map((a) => a.category_id));
  const addable = allCategories.filter((c) => !areaIds.has(c.id));
  const categoryName = (id: number) => allCategories.find((c) => c.id === id)?.name ?? `#${id}`;

  return (
    <div>
      <div className="person-header">
        <Avatar name={p.name} url={p.photo_url} size={96} />
        <div className="person-header-body">
          <p className="eyebrow">Following{p.muted && " · muted"}</p>
          <h1 className="page-title">{p.name}</h1>
          {p.bio && <p className="person-bio">{p.bio}</p>}
          <p className="muted small">
            {p.item_count} items · {p.recent_count} in the last 30 days · last post{" "}
            <span title={fullDate(p.last_item_at)}>{timeAgo(p.last_item_at)}</span>
          </p>
          <div className="toolbar-actions">
            <button className="btn small" onClick={() => setEditingProfile((v) => !v)}>
              Edit profile
            </button>
            <label className="alert-level small">
              🔔
              <select
                className="input"
                value={p.notify_level}
                onChange={(e) => update.mutate({ notify_level: e.target.value as "off" | "by" | "all" })}
                aria-label="Alerts for this person"
              >
                <option value="off">No alerts</option>
                <option value="by">Alert me about posts by them</option>
                <option value="all">Alert me about posts by and about them</option>
              </select>
            </label>
            <button
              className="btn ghost small"
              onClick={() => update.mutate({ muted: !p.muted })}
              title="Muted people are hidden from the combined People feed"
            >
              {p.muted ? "Unmute" : "Mute"}
            </button>
            <button
              className="btn danger small"
              disabled={remove.isPending}
              onClick={() => {
                if (window.confirm(`Unfollow ${p.name}? Their platform feeds and items will be removed.`)) remove.mutate();
              }}
            >
              Unfollow
            </button>
          </div>
        </div>
      </div>

      {editingProfile && (
        <ProfileForm
          person={p}
          saving={update.isPending}
          error={update.isError ? update.error.message : null}
          onSave={(body) => update.mutate(body)}
          onCancel={() => setEditingProfile(false)}
        />
      )}

      <section className="person-section">
        <div className="section-head">
          <h2>Areas</h2>
          {addable.length > 0 && (
            <select
              className="input"
              value=""
              aria-label="Add an area"
              disabled={area.isPending}
              onChange={(e) => {
                if (e.target.value) area.mutate({ categoryId: Number(e.target.value), action: "manual" });
              }}
            >
              <option value="">+ Add area…</option>
              {addable.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.icon} {c.name}
                </option>
              ))}
            </select>
          )}
        </div>
        <p className="help">
          Worked out from the categories their posts are filed under, and used to place them on the People Map.
        </p>
        {p.areas.length > 0 ? (
          <div className="chips area-chips">
            {p.areas.map((a) => (
              <span key={a.category_id} className="area-chip" style={{ borderColor: a.color }}>
                {a.icon} {a.name}
                <span className="muted small">
                  {a.origin === "manual" ? "added" : `${Math.round(a.share * 100)}% · ${a.count}`}
                </span>
                <button
                  className="chip-x"
                  aria-label={a.origin === "manual" ? `Remove ${a.name}` : `Hide ${a.name}`}
                  title={a.origin === "manual" ? "Remove" : "Hide this area"}
                  disabled={area.isPending}
                  onClick={() =>
                    area.mutate({ categoryId: a.category_id, action: a.origin === "manual" ? "clear" : "hidden" })
                  }
                >
                  ×
                </button>
              </span>
            ))}
          </div>
        ) : (
          <p className="muted small">
            No areas yet. Edit a platform and choose “File under categories”, or add an area by hand.
          </p>
        )}
        {p.hidden_area_ids.length > 0 && (
          <p className="muted small">
            Hidden:{" "}
            {p.hidden_area_ids.map((id) => (
              <button
                key={id}
                className="link-btn"
                onClick={() => area.mutate({ categoryId: id, action: "clear" })}
                title="Restore"
              >
                {categoryName(id)} ↺
              </button>
            ))}
          </p>
        )}
        {area.isError && <p className="error small">{area.error.message}</p>}
      </section>

      <section className="person-section">
        <div className="section-head">
          <h2>Where they publish</h2>
          {!adding && (
            <button
              className="btn primary small"
              onClick={() => {
                setAdding(true);
                setEditingIdentity(null);
              }}
            >
              + Add platform
            </button>
          )}
        </div>

        {adding && platforms.data && (
          <IdentityForm
            person={p}
            platforms={platforms.data}
            onDone={(updated) => {
              if (updated) onPersonChanged(updated);
              setAdding(false);
            }}
          />
        )}

        <PlatformSuggestions person={p} autoStart={params.get("setup") === "1"} onChanged={onPersonChanged} />

        {p.identities.length === 0 && !adding && (
          <p className="muted">
            No platforms yet. Add their blog, newsletter, YouTube channel, podcast or Bluesky account. A
            <strong> byline</strong> matches articles credited to them in any of your sources.
          </p>
        )}

        <ul className="list">
          {p.identities.map((identity) =>
            editingIdentity === identity.id && platforms.data ? (
              <li key={identity.id} className="list-plain">
                <IdentityForm
                  person={p}
                  identity={identity}
                  platforms={platforms.data}
                  onDone={(updated) => {
                    if (updated) onPersonChanged(updated);
                    setEditingIdentity(null);
                  }}
                />
              </li>
            ) : (
              <IdentityRow
                key={identity.id}
                identity={identity}
                onEdit={() => {
                  setEditingIdentity(identity.id);
                  setAdding(false);
                }}
                onChanged={onPersonChanged}
              />
            ),
          )}
        </ul>
      </section>

      <section className="person-section">
        <div className="section-head">
          <h2>Latest</h2>
          <div className="toolbar-actions">
            <RelationToggle value={relation} onChange={setRelation} />
            {p.unread_count > 0 && (
              <button className="btn ghost small" onClick={() => markAll.mutate()} disabled={markAll.isPending}>
                Mark all read
              </button>
            )}
          </div>
        </div>
        <ItemGrid
          query={{ person_id: personId, relation }}
          emptyText="Nothing yet. New platforms are fetched within a minute or two."
        />
      </section>
    </div>
  );
}

function IdentityRow({
  identity,
  onEdit,
  onChanged,
}: {
  identity: Identity;
  onEdit: () => void;
  onChanged: (person: Person) => void;
}) {
  const qc = useQueryClient();
  const remove = useMutation({ mutationFn: () => api.deleteIdentity(identity.id), onSuccess: onChanged });
  const refresh = useMutation({
    mutationFn: () => api.refreshSource(identity.source_id as number),
    onSuccess: () =>
      window.setTimeout(() => {
        qc.invalidateQueries({ queryKey: ["person"] });
        qc.invalidateQueries({ queryKey: ["items"] });
      }, 5000),
  });

  const hasSource = identity.source_id !== null;
  const status = !hasSource ? "ok" : identity.last_error ? "error" : identity.last_success_at ? "ok" : "pending";
  const statusText = !hasSource
    ? "Matches bylines in all sources"
    : identity.last_error
      ? `Failing (${identity.error_count}×)`
      : identity.last_success_at
        ? `Fetched ${timeAgo(identity.last_success_at)}`
        : "Waiting for first fetch";
  const detail = identity.author_name
    ? `Articles credited to “${identity.author_name}”`
    : Object.values(identity.values).join(" · ");
  const filters = [
    identity.include_keywords.length ? `only: ${identity.include_keywords.join(", ")}` : "",
    identity.exclude_keywords.length ? `skip: ${identity.exclude_keywords.join(", ")}` : "",
  ]
    .filter(Boolean)
    .join(" · ");

  return (
    <li className="list-row source-row">
      <span className="identity-icon" aria-hidden="true">
        {identity.icon}
      </span>
      <div className="source-info">
        <div className="source-title">
          <strong>{identity.platform_label}</strong>
          {identity.relation === "about" && <span className="chip">about them</span>}
        </div>
        <div className="muted small clamp">{detail}</div>
        <div className="muted small">
          <span className={`status-dot inline ${status}`} /> {statusText} · {identity.item_count} items
          {identity.refresh_minutes && ` · every ${identity.refresh_minutes} min`}
        </div>
        {identity.last_error && <div className="error small clamp">{identity.last_error}</div>}
        {filters && <div className="muted small">Filters: {filters}</div>}
      </div>
      <div className="row-actions">
        {hasSource && (
          <button className="btn ghost small" onClick={() => refresh.mutate()} disabled={refresh.isPending}>
            {refresh.isSuccess ? "Queued" : "Refresh"}
          </button>
        )}
        <button className="btn small" onClick={onEdit}>
          Edit
        </button>
        <button
          className="btn danger small"
          disabled={remove.isPending}
          onClick={() => {
            if (window.confirm(`Remove ${identity.platform_label}?`)) remove.mutate();
          }}
        >
          Remove
        </button>
      </div>
    </li>
  );
}

function ProfileForm({
  person,
  saving,
  error,
  onSave,
  onCancel,
}: {
  person: Person;
  saving: boolean;
  error: string | null;
  onSave: (body: Partial<PersonInput>) => void;
  onCancel: () => void;
}) {
  const [name, setName] = useState(person.name);
  const [photoUrl, setPhotoUrl] = useState(person.photo_url ?? "");
  const [bio, setBio] = useState(person.bio);
  const [notes, setNotes] = useState(person.notes);

  return (
    <form
      className="source-form"
      onSubmit={(e) => {
        e.preventDefault();
        onSave({ name: name.trim() || person.name, photo_url: photoUrl.trim() || null, bio, notes });
      }}
    >
      <h3>Edit profile</h3>
      <div className="field-row">
        <div className="field grow">
          <label htmlFor="person-name">Name</label>
          <input id="person-name" className="input" value={name} onChange={(e) => setName(e.target.value)} required />
        </div>
        <div className="field grow">
          <label htmlFor="person-photo">Photo URL</label>
          <input
            id="person-photo"
            className="input"
            type="url"
            value={photoUrl}
            placeholder="Filled in automatically from Bluesky"
            onChange={(e) => setPhotoUrl(e.target.value)}
          />
        </div>
      </div>
      <div className="field">
        <label htmlFor="person-bio">Bio</label>
        <textarea
          id="person-bio"
          className="input"
          rows={2}
          value={bio}
          placeholder="Neuroscientist, musician, author of This Is Your Brain on Music"
          onChange={(e) => setBio(e.target.value)}
        />
      </div>
      <div className="field">
        <label htmlFor="person-notes">Private notes</label>
        <textarea
          id="person-notes"
          className="input"
          rows={2}
          value={notes}
          placeholder="Why you follow them"
          onChange={(e) => setNotes(e.target.value)}
        />
      </div>
      {error && <p className="error">{error}</p>}
      <div className="form-actions">
        <button type="button" className="btn ghost" onClick={onCancel}>
          Cancel
        </button>
        <button className="btn primary" disabled={saving}>
          {saving ? "Saving…" : "Save"}
        </button>
      </div>
    </form>
  );
}
