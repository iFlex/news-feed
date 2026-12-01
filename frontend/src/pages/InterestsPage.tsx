import { useState, type DragEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import { splitKeywords } from "../lib";
import type { Interest, InterestInput, Learning } from "../types";

const LEVELS: { weight: number; label: string; hint: string }[] = [
  { weight: -3, label: "Avoid", hint: "Pushed far down" },
  { weight: -2, label: "Boring", hint: "Ranked lower" },
  { weight: -1, label: "Meh", hint: "Slightly lower" },
  { weight: 0, label: "Neutral", hint: "Tracked, no effect" },
  { weight: 1, label: "Like", hint: "Slightly higher" },
  { weight: 2, label: "Love", hint: "Ranked higher" },
  { weight: 3, label: "Must see", hint: "Near the top" },
];

export default function InterestsPage() {
  const qc = useQueryClient();
  const interests = useQuery({ queryKey: ["interests"], queryFn: api.interests });
  const learning = useQuery({ queryKey: ["learning"], queryFn: api.learning });
  const [dragging, setDragging] = useState<number | null>(null);

  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["interests"] });
    qc.invalidateQueries({ queryKey: ["items"] });
  };
  const create = useMutation({ mutationFn: api.createInterest, onSuccess: refresh });
  const update = useMutation({
    mutationFn: ({ id, body }: { id: number; body: Partial<InterestInput> }) => api.updateInterest(id, body),
    onMutate: ({ id, body }) => {
      qc.setQueryData<Interest[]>(["interests"], (old) => old?.map((i) => (i.id === id ? { ...i, ...body } : i)));
    },
    onSettled: refresh,
  });
  const remove = useMutation({ mutationFn: api.deleteInterest, onSuccess: refresh });
  const starter = useMutation({ mutationFn: api.addStarterInterests, onSuccess: refresh });

  const list = interests.data ?? [];
  const move = (interest: Interest, weight: number) => {
    if (weight !== interest.weight && weight >= -3 && weight <= 3) update.mutate({ id: interest.id, body: { weight } });
  };
  const onDrop = (e: DragEvent, weight: number) => {
    e.preventDefault();
    const interest = list.find((i) => i.id === dragging);
    if (interest) move(interest, weight);
    setDragging(null);
  };

  return (
    <div>
      <div className="toolbar">
        <div>
          <p className="eyebrow">What matters to you</p>
          <h1 className="page-title">Interests</h1>
        </div>
      </div>
      <p className="muted interests-intro">
        Interests describe <em>kinds</em> of stories by their keywords. In the <strong>Top</strong> order they push
        articles up or down on top of each source's priority, so “Netflix ships a new Hadoop version” can beat
        “Warner Bros acquired by Netflix” from the same source. Drag an interest between levels, or use the arrows.
      </p>

      <AddInterestForm onAdd={(body) => create.mutate(body)} pending={create.isPending} />
      {create.isError && <p className="error small">{create.error.message}</p>}

      {interests.isSuccess && list.length === 0 && (
        <div className="empty">
          <p>No interests yet.</p>
          <p className="muted small">
            Start with a suggested set (engineering deep-dives, data infrastructure, security research… and corporate
            deals and shopping deals as boring), then adjust it.
          </p>
          <button className="btn primary" onClick={() => starter.mutate()} disabled={starter.isPending}>
            Add starter interests
          </button>
        </div>
      )}

      {list.length > 0 && (
        <div className="interest-map">
          {LEVELS.map((level) => (
            <div
              key={level.weight}
              className={`interest-level w${level.weight}` + (dragging !== null ? " drop-target" : "")}
              onDragOver={(e) => e.preventDefault()}
              onDrop={(e) => onDrop(e, level.weight)}
            >
              <div className="interest-level-head">
                <strong>{level.label}</strong>
                <span className="muted small">{level.hint}</span>
              </div>
              {list
                .filter((i) => i.weight === level.weight)
                .map((interest) => (
                  <InterestCard
                    key={interest.id}
                    interest={interest}
                    onDragStart={() => setDragging(interest.id)}
                    onDragEnd={() => setDragging(null)}
                    onMove={(delta) => move(interest, interest.weight + delta)}
                    onSave={(body) => update.mutate({ id: interest.id, body })}
                    onDelete={() => remove.mutate(interest.id)}
                  />
                ))}
            </div>
          ))}
        </div>
      )}
      {list.length > 0 && (
        <p className="muted small">
          <button className="link-btn" onClick={() => starter.mutate()} disabled={starter.isPending}>
            Add any missing starter interests
          </button>
        </p>
      )}

      {learning.data && <LearningPanel learning={learning.data} />}
    </div>
  );
}

function AddInterestForm({ onAdd, pending }: { onAdd: (body: InterestInput) => void; pending: boolean }) {
  const [name, setName] = useState("");
  const [keywords, setKeywords] = useState("");
  const [weight, setWeight] = useState(2);
  return (
    <form
      className="add-interest"
      onSubmit={(e) => {
        e.preventDefault();
        if (!name.trim() || !keywords.trim()) return;
        onAdd({ name: name.trim(), keywords: splitKeywords(keywords), weight });
        setName("");
        setKeywords("");
      }}
    >
      <input className="input" placeholder="Interest, e.g. Data infrastructure" value={name} onChange={(e) => setName(e.target.value)} aria-label="Interest name" />
      <input
        className="input grow"
        placeholder="Keywords, comma-separated: Hadoop, Spark, Kafka, data pipeline"
        value={keywords}
        onChange={(e) => setKeywords(e.target.value)}
        aria-label="Keywords"
      />
      <select className="input" value={weight} onChange={(e) => setWeight(Number(e.target.value))} aria-label="Level">
        {[...LEVELS].reverse().map((l) => (
          <option key={l.weight} value={l.weight}>
            {l.label}
          </option>
        ))}
      </select>
      <button className="btn primary" disabled={pending || !name.trim() || !keywords.trim()}>
        Add interest
      </button>
    </form>
  );
}

interface CardProps {
  interest: Interest;
  onDragStart: () => void;
  onDragEnd: () => void;
  onMove: (delta: -1 | 1) => void;
  onSave: (body: Partial<InterestInput>) => void;
  onDelete: () => void;
}

function InterestCard({ interest, onDragStart, onDragEnd, onMove, onSave, onDelete }: CardProps) {
  const [editing, setEditing] = useState(false);
  const [name, setName] = useState(interest.name);
  const [keywords, setKeywords] = useState(interest.keywords.join(", "));

  if (editing) {
    return (
      <form
        className="interest-card editing"
        onSubmit={(e) => {
          e.preventDefault();
          onSave({ name: name.trim() || interest.name, keywords: splitKeywords(keywords) });
          setEditing(false);
        }}
      >
        <input className="input" value={name} onChange={(e) => setName(e.target.value)} aria-label="Name" />
        <textarea className="input" rows={3} value={keywords} onChange={(e) => setKeywords(e.target.value)} aria-label="Keywords" />
        <div className="interest-card-actions">
          <button type="button" className="btn danger small" onClick={() => window.confirm(`Delete "${interest.name}"?`) && onDelete()}>
            Delete
          </button>
          <span className="spacer" />
          <button type="button" className="btn ghost small" onClick={() => setEditing(false)}>
            Cancel
          </button>
          <button className="btn primary small">Save</button>
        </div>
      </form>
    );
  }

  const shown = interest.keywords.slice(0, 5);
  return (
    <div
      className="interest-card"
      draggable
      onDragStart={(e) => {
        e.dataTransfer.effectAllowed = "move";
        onDragStart();
      }}
      onDragEnd={onDragEnd}
    >
      <div className="interest-card-name">
        <strong>{interest.name}</strong>
        <button className="icon-btn small-icon" onClick={() => setEditing(true)} title="Edit" aria-label={`Edit ${interest.name}`}>
          ✎
        </button>
      </div>
      <div className="interest-keywords">
        {shown.map((k) => (
          <span key={k} className="kw">
            {k}
          </span>
        ))}
        {interest.keywords.length > shown.length && <span className="muted small">+{interest.keywords.length - shown.length}</span>}
      </div>
      <div className="muted small" title={interest.examples.join("\n") || undefined}>
        {interest.match_count} recent {interest.match_count === 1 ? "match" : "matches"}
      </div>
      <div className="interest-card-actions">
        <button className="icon-btn small-icon" onClick={() => onMove(-1)} disabled={interest.weight <= -3} aria-label="Less interesting">
          ◀
        </button>
        <span className="spacer" />
        <button className="icon-btn small-icon" onClick={() => onMove(1)} disabled={interest.weight >= 3} aria-label="More interesting">
          ▶
        </button>
      </div>
    </div>
  );
}

function LearningPanel({ learning }: { learning: Learning }) {
  const qc = useQueryClient();
  const reset = useMutation({
    mutationFn: api.resetLearning,
    onSuccess: (data) => {
      qc.setQueryData(["learning"], data);
      qc.invalidateQueries({ queryKey: ["items"] });
    },
  });
  const maxWeight = Math.max(1, ...learning.top_liked.map((t) => t.weight), ...learning.top_disliked.map((t) => -t.weight));
  const size = (w: number) => `${0.8 + (Math.abs(w) / maxWeight) * 0.9}rem`;

  return (
    <section className="learning">
      <div className="section-head">
        <h2>Learned from your 👍 / 👎</h2>
        {(learning.liked > 0 || learning.disliked > 0) && (
          <button
            className="btn ghost small"
            disabled={reset.isPending}
            onClick={() => window.confirm("Forget all your 👍/👎 ratings?") && reset.mutate()}
          >
            Reset
          </button>
        )}
      </div>
      <p className="muted small">
        {learning.liked} liked · {learning.disliked} disliked.{" "}
        {learning.active
          ? "Words that keep showing up in articles you rate nudge similar articles up or down (at most ±2 points)."
          : `Rate ${learning.needed} more ${learning.needed === 1 ? "article" : "articles"} with 👍 or 👎 on the cards to start learning.`}
      </p>
      {learning.active && (
        <div className="word-clouds">
          <div>
            <h3 className="small">More of</h3>
            <div className="word-cloud">
              {learning.top_liked.map((t) => (
                <span key={t.term} className="word pos" style={{ fontSize: size(t.weight) }} title={`+${t.weight}`}>
                  {t.term}
                </span>
              ))}
              {learning.top_liked.length === 0 && <span className="muted small">Nothing yet</span>}
            </div>
          </div>
          <div>
            <h3 className="small">Less of</h3>
            <div className="word-cloud">
              {learning.top_disliked.map((t) => (
                <span key={t.term} className="word neg" style={{ fontSize: size(t.weight) }} title={`${t.weight}`}>
                  {t.term}
                </span>
              ))}
              {learning.top_disliked.length === 0 && <span className="muted small">Nothing yet</span>}
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
