import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import { timeAgo } from "../lib";
import type { Person } from "../types";
import { Avatar } from "../components/Avatar";
import { PeopleNav } from "../components/PeopleNav";

export default function PeopleDirectoryPage() {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [name, setName] = useState("");
  const [filter, setFilter] = useState("");
  const people = useQuery({ queryKey: ["people"], queryFn: api.people });

  const create = useMutation({
    mutationFn: (personName: string) => api.createPerson({ name: personName }),
    onSuccess: (person) => {
      qc.invalidateQueries({ queryKey: ["people"] });
      navigate(`/person/${person.id}?setup=1`);
    },
  });

  const all = people.data ?? [];
  const list = all.filter((p) => p.name.toLowerCase().includes(filter.trim().toLowerCase()));

  return (
    <div>
      <div className="toolbar">
        <div>
          <p className="eyebrow">{all.length} followed</p>
          <h1 className="page-title">People</h1>
        </div>
      </div>
      <PeopleNav />

      <form
        className="row-form"
        onSubmit={(e) => {
          e.preventDefault();
          if (name.trim()) create.mutate(name.trim());
        }}
      >
        <input
          className="input grow"
          placeholder="Follow someone new, e.g. Daniel Levitin"
          value={name}
          onChange={(e) => setName(e.target.value)}
          aria-label="Name"
        />
        <button className="btn primary" disabled={!name.trim() || create.isPending}>
          + Follow
        </button>
      </form>
      {create.isError && <p className="error">{create.error.message}</p>}

      {all.length > 8 && (
        <input
          className="input filter-input"
          placeholder="Filter people…"
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
        />
      )}

      {people.isPending && <p className="muted">Loading…</p>}
      <div className="people-grid">
        {list.map((p) => (
          <PersonCard key={p.id} person={p} />
        ))}
      </div>
    </div>
  );
}

function PersonCard({ person }: { person: Person }) {
  return (
    <Link to={`/person/${person.id}`} className={"person-card" + (person.muted ? " is-muted" : "")}>
      <Avatar name={person.name} url={person.photo_url} size={56} />
      <div className="person-card-body">
        <div className="person-card-name">
          <span>{person.name}</span>
          {person.unread_count > 0 && <span className="badge">{person.unread_count}</span>}
        </div>
        {person.bio && <p className="person-card-bio">{person.bio}</p>}
        <div className="platform-icons">
          {person.identities.length === 0 && <span className="muted small">No platforms yet</span>}
          {person.identities.map((i) => (
            <span
              key={i.id}
              className={"platform-icon" + (i.last_error ? " failing" : "")}
              title={`${i.platform_label}${i.relation === "about" ? " (about them)" : ""}${i.last_error ? " (failing)" : ""}`}
            >
              {i.icon}
            </span>
          ))}
        </div>
        <div className="muted small">
          {person.recent_count} in 30 days · last {timeAgo(person.last_item_at)}
          {person.muted && " · muted"}
        </div>
      </div>
    </Link>
  );
}
