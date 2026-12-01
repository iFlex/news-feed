import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { api } from "../api";
import { splitKeywords } from "../lib";
import type { Identity, Person, Platform, Relation } from "../types";

interface Props {
  person: Person;
  identity?: Identity;
  platforms: Platform[];
  onDone: (updated?: Person) => void;
}

export function IdentityForm({ person, identity, platforms, onDone }: Props) {
  const prefilled = (platform?: Platform): Record<string, string> => {
    const values: Record<string, string> = {};
    for (const field of platform?.fields ?? []) {
      if (field.prefill === "name") values[field.key] = person.name;
      else if (field.prefill === "quoted_name") values[field.key] = `"${person.name}"`;
    }
    return values;
  };

  const [platformId, setPlatformId] = useState(identity?.platform ?? platforms[0]?.id ?? "website");
  const platform = platforms.find((p) => p.id === platformId);
  const [values, setValues] = useState<Record<string, string>>(() =>
    identity ? { ...identity.values } : prefilled(platform),
  );
  const [relation, setRelation] = useState<Relation>(identity?.relation ?? platform?.relation ?? "by");
  const [include, setInclude] = useState(identity?.include_keywords.join(", ") ?? "");
  const [exclude, setExclude] = useState(identity?.exclude_keywords.join(", ") ?? "");
  const [refreshMinutes, setRefreshMinutes] = useState(identity?.refresh_minutes ?? 60);
  const [categoryIds, setCategoryIds] = useState<number[]>(identity?.category_ids ?? []);
  const categories = useQuery({ queryKey: ["categories"], queryFn: api.categories });
  const toggleCategory = (id: number, on: boolean) =>
    setCategoryIds((ids) => (on ? [...ids, id] : ids.filter((c) => c !== id)));

  const choosePlatform = (id: string) => {
    const next = platforms.find((p) => p.id === id);
    setPlatformId(id);
    setValues(prefilled(next));
    setRelation(next?.relation ?? "by");
  };

  const save = useMutation({
    mutationFn: () => {
      const body = {
        values,
        relation,
        include_keywords: splitKeywords(include),
        exclude_keywords: splitKeywords(exclude),
        refresh_minutes: platform?.creates_source ? refreshMinutes : undefined,
        category_ids: platform?.creates_source ? categoryIds : [],
      };
      return identity
        ? api.updateIdentity(identity.id, body)
        : api.addIdentity(person.id, { ...body, platform: platformId });
    },
    onSuccess: (updated) => onDone(updated),
  });

  return (
    <form
      className="source-form"
      onSubmit={(e) => {
        e.preventDefault();
        save.mutate();
      }}
    >
      <h3>{identity ? `Edit ${identity.platform_label}` : `Where does ${person.name} publish?`}</h3>

      {!identity && (
        <div className="platform-picker" role="radiogroup" aria-label="Platform">
          {platforms.map((p) => (
            <button
              type="button"
              key={p.id}
              role="radio"
              aria-checked={p.id === platformId}
              className={"platform-option" + (p.id === platformId ? " active" : "")}
              onClick={() => choosePlatform(p.id)}
            >
              <span className="platform-option-icon">{p.icon}</span>
              {p.label}
            </button>
          ))}
        </div>
      )}
      {platform && <p className="help">{platform.description}</p>}

      {platform?.fields.map((field) => (
        <div className="field" key={field.key}>
          <label htmlFor={`id-${field.key}`}>
            {field.label}
            {field.required && <span className="required"> *</span>}
          </label>
          <input
            id={`id-${field.key}`}
            className="input"
            value={values[field.key] ?? ""}
            placeholder={field.placeholder}
            required={field.required}
            onChange={(e) => setValues((v) => ({ ...v, [field.key]: e.target.value }))}
          />
          {field.help && <p className="help">{field.help}</p>}
        </div>
      ))}

      <div className="field-row">
        <div className="field">
          <label htmlFor="identity-relation">These posts are</label>
          <select
            id="identity-relation"
            className="input"
            value={relation}
            onChange={(e) => setRelation(e.target.value as Relation)}
          >
            <option value="by">By them</option>
            <option value="about">About them</option>
          </select>
        </div>
        {platform?.creates_source && (
          <div className="field">
            <label htmlFor="identity-refresh">Check every (min)</label>
            <input
              id="identity-refresh"
              className="input"
              type="number"
              min={5}
              max={1440}
              value={refreshMinutes}
              onChange={(e) => setRefreshMinutes(Number(e.target.value) || 60)}
            />
          </div>
        )}
      </div>

      <div className="field">
        <label>Filters (optional)</label>
        <p className="help">
          Tune out chatty accounts. Comma-separated words matched against each post's title and text.
        </p>
        <div className="field-row">
          <input
            className="input grow"
            placeholder="Only keep posts that mention…"
            value={include}
            onChange={(e) => setInclude(e.target.value)}
            aria-label="Only keep posts that mention"
          />
          <input
            className="input grow"
            placeholder="Skip posts that mention…"
            value={exclude}
            onChange={(e) => setExclude(e.target.value)}
            aria-label="Skip posts that mention"
          />
        </div>
      </div>

      {platform?.creates_source && (categories.data?.length ?? 0) > 0 && (
        <fieldset className="field">
          <legend>File under categories (optional)</legend>
          <p className="help">
            Puts their posts in these categories, which places them on the People Map. Posts also appear in those
            News categories, unless a category is marked “People only”.
          </p>
          <div className="category-checks">
            {categories.data?.map((c) => (
              <label key={c.id} className="check">
                <input
                  type="checkbox"
                  checked={categoryIds.includes(c.id)}
                  onChange={(e) => toggleCategory(c.id, e.target.checked)}
                />
                <span className="dot" style={{ background: c.color }} />
                {c.icon} {c.name}
                {c.people_only && <span className="muted small"> · people only</span>}
              </label>
            ))}
          </div>
        </fieldset>
      )}

      {save.isError && <p className="error">{save.error.message}</p>}
      <div className="form-actions">
        <button type="button" className="btn ghost" onClick={() => onDone()}>
          Cancel
        </button>
        <button className="btn primary" disabled={save.isPending}>
          {save.isPending ? "Saving…" : identity ? "Save changes" : "Add platform"}
        </button>
      </div>
    </form>
  );
}
