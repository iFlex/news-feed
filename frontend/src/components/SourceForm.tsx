import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import { priorityLabel, SECRET_MASK, splitKeywords } from "../lib";
import type { Category, ConfigField, Source, SourcePreset, SourceType } from "../types";

interface RuleDraft {
  category_id: number;
  include: string;
  exclude: string;
}

interface Props {
  source?: Source;
  /** Prefill for a new source (from the catalog or feed discovery). */
  preset?: SourcePreset;
  types: SourceType[];
  categories: Category[];
  onDone: () => void;
}

const toStringMap = (config: Record<string, unknown> | undefined): Record<string, string> =>
  Object.fromEntries(Object.entries(config ?? {}).map(([k, v]) => [k, v == null ? "" : String(v)]));

export function SourceForm({ source, preset, types, categories, onDone }: Props) {
  const qc = useQueryClient();
  const [type, setType] = useState(source?.type ?? preset?.type ?? types[0]?.type_id ?? "rss");
  const [name, setName] = useState(source?.name ?? preset?.name ?? "");
  const [config, setConfig] = useState<Record<string, string>>(() => toStringMap(source?.config ?? preset?.config));
  const [refreshMinutes, setRefreshMinutes] = useState(source?.refresh_minutes ?? preset?.refresh_minutes ?? 30);
  const [priority, setPriority] = useState(source?.priority ?? 5);
  const [paywalled, setPaywalled] = useState(source?.paywalled ?? preset?.paywalled ?? false);
  const [newCategory, setNewCategory] = useState("");
  const [offeredCategories, setOfferedCategories] = useState<string[]>(preset?.new_categories ?? []);
  const [rules, setRules] = useState<RuleDraft[]>(() =>
    source
      ? source.rules.map((r) => ({
          category_id: r.category_id,
          include: r.include_keywords.join(", "),
          exclude: r.exclude_keywords.join(", "),
        }))
      : (preset?.category_ids ?? []).map((id) => ({ category_id: id, include: "", exclude: "" })),
  );

  const typeDef = types.find((t) => t.type_id === type);

  const save = useMutation({
    mutationFn: () => {
      const cfg: Record<string, unknown> = {};
      for (const field of typeDef?.config_fields ?? []) {
        const raw = (config[field.key] ?? "").trim();
        if (field.type === "bool") {
          cfg[field.key] = raw === "true";
          continue;
        }
        if (raw === "") continue; // an emptied secret is removed; an untouched one is sent masked and kept
        cfg[field.key] = field.type === "int" ? Number(raw) : raw;
      }
      const body = {
        name: name.trim() || null,
        config: cfg,
        refresh_minutes: refreshMinutes,
        priority,
        paywalled,
        rules: rules.map((r) => ({
          category_id: r.category_id,
          include_keywords: splitKeywords(r.include),
          exclude_keywords: splitKeywords(r.exclude),
        })),
      };
      return source ? api.updateSource(source.id, body) : api.createSource({ ...body, type, enabled: true });
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["sources"] });
      qc.invalidateQueries({ queryKey: ["categories"] });
      qc.invalidateQueries({ queryKey: ["items"] });
      qc.invalidateQueries({ queryKey: ["catalog"] });
      onDone();
    },
  });

  const ruleFor = (id: number) => rules.find((r) => r.category_id === id);
  const toggleCategory = (id: number, on: boolean) =>
    setRules((rs) => (on ? [...rs, { category_id: id, include: "", exclude: "" }] : rs.filter((r) => r.category_id !== id)));
  const patchRule = (id: number, patch: Partial<RuleDraft>) =>
    setRules((rs) => rs.map((r) => (r.category_id === id ? { ...r, ...patch } : r)));

  const createCategory = useMutation({
    mutationFn: (categoryName: string) => api.createCategory({ name: categoryName }),
    onSuccess: (created) => {
      qc.invalidateQueries({ queryKey: ["categories"] });
      toggleCategory(created.id, true);
      setNewCategory("");
      setOfferedCategories((names) => names.filter((n) => n.toLowerCase() !== created.name.toLowerCase()));
    },
  });

  const basicFields = typeDef?.config_fields.filter((f) => !f.advanced) ?? [];
  const advancedFields = typeDef?.config_fields.filter((f) => f.advanced) ?? [];
  const hasAdvancedValues = advancedFields.some((f) => (config[f.key] ?? "") !== "");

  const renderField = (field: ConfigField) =>
    field.type === "bool" ? (
      <label className="check" key={field.key}>
        <input
          type="checkbox"
          checked={(config[field.key] ?? String(field.default ?? false)) === "true"}
          onChange={(e) => setConfig((c) => ({ ...c, [field.key]: String(e.target.checked) }))}
        />
        {field.label}
      </label>
    ) : (
      <div className="field" key={field.key}>
        <label htmlFor={`cfg-${field.key}`}>
          {field.label}
          {field.required && <span className="required"> *</span>}
        </label>
        {field.type === "secret" && field.key.includes("header") ? (
          <textarea
            id={`cfg-${field.key}`}
            className="input secret-input"
            rows={2}
            value={config[field.key] === SECRET_MASK ? "" : (config[field.key] ?? "")}
            placeholder={config[field.key] === SECRET_MASK ? "Saved (hidden). Type to replace." : field.placeholder}
            spellCheck={false}
            autoComplete="off"
            onChange={(e) => setConfig((c) => ({ ...c, [field.key]: e.target.value || (source?.config[field.key] === SECRET_MASK ? SECRET_MASK : "") }))}
          />
        ) : (
          <input
            id={`cfg-${field.key}`}
            className="input"
            type={field.type === "int" ? "number" : field.type === "url" ? "url" : field.type === "secret" ? "password" : "text"}
            value={config[field.key] ?? ""}
            placeholder={field.placeholder || (field.default != null ? String(field.default) : "")}
            required={field.required}
            autoComplete={field.type === "secret" ? "new-password" : undefined}
            onChange={(e) => setConfig((c) => ({ ...c, [field.key]: e.target.value }))}
          />
        )}
        {field.help && <p className="help">{field.help}</p>}
      </div>
    );

  return (
    <form
      className="source-form"
      onSubmit={(e) => {
        e.preventDefault();
        save.mutate();
      }}
    >
      <h3>{source ? `Edit “${source.name}”` : preset ? `Add “${preset.name}”` : "Add a source"}</h3>

      <div className="field">
        <label htmlFor="source-type">Type</label>
        <select
          id="source-type"
          className="input"
          value={type}
          disabled={!!source || !!preset}
          onChange={(e) => {
            setType(e.target.value);
            setConfig({});
          }}
        >
          {types.map((t) => (
            <option key={t.type_id} value={t.type_id}>
              {t.display_name}
            </option>
          ))}
        </select>
        {typeDef?.description && <p className="help">{typeDef.description}</p>}
      </div>

      {basicFields.map(renderField)}

      {advancedFields.length > 0 && (
        <details className="advanced" open={hasAdvancedValues}>
          <summary>Login / advanced (for subscriber-only feeds)</summary>
          {advancedFields.map(renderField)}
        </details>
      )}

      <label className="check">
        <input type="checkbox" checked={paywalled} onChange={(e) => setPaywalled(e.target.checked)} />
        Requires a subscription
        <span className="muted small"> · articles get a 🔒 badge and open in your browser, where you're logged in</span>
      </label>

      <div className="field-row">
        <div className="field grow">
          <label htmlFor="source-name">Display name</label>
          <input
            id="source-name"
            className="input"
            value={name}
            placeholder="Leave empty to derive from the source"
            onChange={(e) => setName(e.target.value)}
          />
        </div>
        <div className="field">
          <label htmlFor="source-refresh">Check every (min)</label>
          <input
            id="source-refresh"
            className="input"
            type="number"
            min={5}
            max={1440}
            value={refreshMinutes}
            onChange={(e) => setRefreshMinutes(Number(e.target.value) || 30)}
          />
        </div>
      </div>

      <div className="field">
        <label htmlFor="source-priority">
          Priority: {priority}/10 <span className="muted">· {priorityLabel(priority)}</span>
        </label>
        <input
          id="source-priority"
          type="range"
          min={1}
          max={10}
          value={priority}
          onChange={(e) => setPriority(Number(e.target.value))}
        />
        <p className="help">Higher-priority sources rank higher when the feed is set to Top. Interests can still override it.</p>
      </div>

      <fieldset className="field">
        <legend>Categories</legend>
        <p className="help">
          Pick which categories this source feeds. Keywords are optional and comma-separated. They're matched against
          the title and excerpt, so one broad feed can be split across several categories.
        </p>
        {offeredCategories.length > 0 && (
          <p className="suggested-categories">
            Suggested:{" "}
            {offeredCategories.map((n) => (
              <button
                type="button"
                key={n}
                className="btn small"
                disabled={createCategory.isPending}
                onClick={() => createCategory.mutate(n)}
              >
                + Create “{n}”
              </button>
            ))}
          </p>
        )}
        <div className="rules">
          {categories.map((c) => {
            const rule = ruleFor(c.id);
            return (
              <div key={c.id} className={"rule" + (rule ? " on" : "")}>
                <label className="check">
                  <input type="checkbox" checked={!!rule} onChange={(e) => toggleCategory(c.id, e.target.checked)} />
                  <span className="dot" style={{ background: c.color }} />
                  {c.icon} {c.name}
                </label>
                {rule && (
                  <div className="rule-keywords">
                    <input
                      className="input"
                      placeholder="Only if it mentions… (optional)"
                      value={rule.include}
                      onChange={(e) => patchRule(c.id, { include: e.target.value })}
                    />
                    <input
                      className="input"
                      placeholder="Skip if it mentions… (optional)"
                      value={rule.exclude}
                      onChange={(e) => patchRule(c.id, { exclude: e.target.value })}
                    />
                  </div>
                )}
              </div>
            );
          })}
        </div>
        <div className="row-form new-category">
          <input
            className="input grow"
            placeholder="New category…"
            value={newCategory}
            onChange={(e) => setNewCategory(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                e.preventDefault();
                if (newCategory.trim()) createCategory.mutate(newCategory.trim());
              }
            }}
            aria-label="New category name"
          />
          <button
            type="button"
            className="btn small"
            disabled={!newCategory.trim() || createCategory.isPending}
            onClick={() => createCategory.mutate(newCategory.trim())}
          >
            + Add category
          </button>
        </div>
        {createCategory.isError && <p className="error small">{createCategory.error.message}</p>}
      </fieldset>

      {save.isError && <p className="error">{save.error.message}</p>}
      <div className="form-actions">
        <button type="button" className="btn ghost" onClick={onDone}>
          Cancel
        </button>
        <button className="btn primary" disabled={save.isPending}>
          {save.isPending ? "Saving…" : source ? "Save changes" : "Add source"}
        </button>
      </div>
    </form>
  );
}
