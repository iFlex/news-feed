import { useState } from "react";
import { splitKeywords } from "../lib";
import type { StorySearchKind, TrackedStory, TrackedStoryInput } from "../types";

interface Props {
  story?: TrackedStory;
  initial?: { name: string; must_terms: string[]; any_terms: string[] };
  kinds: StorySearchKind[];
  saving: boolean;
  error: string | null;
  onSave: (body: TrackedStoryInput) => void;
  onCancel?: () => void;
}

const DEFAULT_KINDS = ["news"];

/** Create or edit a followed story: its matching rule, its own searches (new stories) and alerts. */
export function StoryForm({ story, initial, kinds, saving, error, onSave, onCancel }: Props) {
  const [name, setName] = useState(story?.name ?? initial?.name ?? "");
  const [description, setDescription] = useState(story?.description ?? "");
  const [must, setMust] = useState((story?.must_terms ?? initial?.must_terms ?? []).join(", "));
  const [any, setAny] = useState((story?.any_terms ?? initial?.any_terms ?? []).join(", "));
  const [exclude, setExclude] = useState((story?.exclude_terms ?? []).join(", "));
  const [alertLevel, setAlertLevel] = useState<TrackedStoryInput["alert_level"]>(story?.alert_level ?? "all");
  const [chosen, setChosen] = useState<Record<string, string | null>>(() =>
    Object.fromEntries(DEFAULT_KINDS.map((k) => [k, ""])),
  );

  const toggle = (kind: string, on: boolean) =>
    setChosen((c) => {
      const next = { ...c };
      if (on) next[kind] = "";
      else delete next[kind];
      return next;
    });

  return (
    <form
      className="source-form"
      onSubmit={(e) => {
        e.preventDefault();
        onSave({
          name: name.trim(),
          description,
          must_terms: splitKeywords(must),
          any_terms: splitKeywords(any),
          exclude_terms: splitKeywords(exclude),
          alert_level: alertLevel,
          searches: story ? [] : Object.entries(chosen).map(([kind, query]) => ({ kind, query: query ?? "" })),
        });
      }}
    >
      <h3>{story ? "Edit story" : "Follow a story"}</h3>
      <div className="field">
        <label htmlFor="story-name">Name</label>
        <input id="story-name" className="input" required value={name} placeholder="Lyme disease vaccine" onChange={(e) => setName(e.target.value)} />
      </div>
      <div className="field">
        <label htmlFor="story-desc">Notes (optional)</label>
        <input id="story-desc" className="input" value={description} placeholder="Why you're following it" onChange={(e) => setDescription(e.target.value)} />
      </div>

      <fieldset className="field">
        <legend>Which articles belong to it</legend>
        <p className="help">Matched against titles and summaries of every new article. Comma-separated; spaces and hyphens are interchangeable.</p>
        <div className="field">
          <label htmlFor="story-must">Must mention all of</label>
          <input id="story-must" className="input" value={must} placeholder="Lyme" onChange={(e) => setMust(e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor="story-any">…and at least one of (optional)</label>
          <input id="story-any" className="input" value={any} placeholder="vaccine, VLA15, mRNA-1975, Valneva" onChange={(e) => setAny(e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor="story-exclude">…but none of (optional)</label>
          <input id="story-exclude" className="input" value={exclude} placeholder="dog, canine" onChange={(e) => setExclude(e.target.value)} />
        </div>
      </fieldset>

      {!story && (
        <fieldset className="field">
          <legend>Also search for updates in</legend>
          <p className="help">Leave a search empty to build it from the words above. You can add or remove searches later.</p>
          <div className="search-kinds">
            {kinds.map((k) => {
              const on = k.kind in chosen;
              return (
                <div key={k.kind} className={"rule" + (on ? " on" : "")}>
                  <label className="check">
                    <input type="checkbox" checked={on} onChange={(e) => toggle(k.kind, e.target.checked)} />
                    {k.icon} {k.label}
                  </label>
                  {on && (
                    <input
                      className="input"
                      value={chosen[k.kind] ?? ""}
                      placeholder={`${k.field_label}, e.g. ${k.placeholder}`}
                      aria-label={k.field_label}
                      onChange={(e) => setChosen((c) => ({ ...c, [k.kind]: e.target.value }))}
                    />
                  )}
                </div>
              );
            })}
          </div>
        </fieldset>
      )}

      <div className="field">
        <label htmlFor="story-alerts">Alerts</label>
        <select id="story-alerts" className="input" value={alertLevel} onChange={(e) => setAlertLevel(e.target.value as TrackedStoryInput["alert_level"])}>
          <option value="all">Every update</option>
          <option value="milestones">Milestones only (trial status changes, approvals, results…)</option>
          <option value="off">No alerts</option>
        </select>
      </div>

      {error && <p className="error">{error}</p>}
      <div className="form-actions">
        {onCancel && (
          <button type="button" className="btn ghost" onClick={onCancel}>
            Cancel
          </button>
        )}
        <button className="btn primary" disabled={saving || !name.trim() || (!must.trim() && !any.trim())}>
          {saving ? "Saving…" : story ? "Save changes" : "Follow story"}
        </button>
      </div>
    </form>
  );
}
