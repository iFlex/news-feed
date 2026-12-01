import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import type { Category, CategoryInput } from "../types";

export function CategoryManager() {
  const qc = useQueryClient();
  const [name, setName] = useState("");
  const [color, setColor] = useState("#6366f1");
  const [icon, setIcon] = useState("");

  const categories = useQuery({ queryKey: ["categories"], queryFn: api.categories });
  const list = categories.data ?? [];
  const invalidate = () => qc.invalidateQueries({ queryKey: ["categories"] });

  const create = useMutation({
    mutationFn: api.createCategory,
    onSuccess: () => {
      invalidate();
      setName("");
      setIcon("");
    },
  });
  const reorder = useMutation({ mutationFn: api.reorderCategories, onSuccess: invalidate });

  const move = (index: number, delta: -1 | 1) => {
    const ids = list.map((c) => c.id);
    const target = index + delta;
    if (target < 0 || target >= ids.length) return;
    [ids[index], ids[target]] = [ids[target], ids[index]];
    reorder.mutate(ids);
  };

  return (
    <div className="panel">
      <form
        className="row-form"
        onSubmit={(e) => {
          e.preventDefault();
          if (name.trim()) create.mutate({ name: name.trim(), color, icon: icon.trim() });
        }}
      >
        <input type="color" className="color-input" value={color} onChange={(e) => setColor(e.target.value)} aria-label="Color" />
        <input className="input icon-input" placeholder="🙂" value={icon} onChange={(e) => setIcon(e.target.value)} aria-label="Icon (emoji)" />
        <input className="input grow" placeholder="New category name" value={name} onChange={(e) => setName(e.target.value)} />
        <button className="btn primary" disabled={!name.trim() || create.isPending}>
          Add category
        </button>
      </form>
      {create.isError && <p className="error">{create.error.message}</p>}

      {categories.isPending && <p className="muted">Loading…</p>}
      <ul className="list">
        {list.map((c, i) => (
          <CategoryRow key={c.id} category={c} first={i === 0} last={i === list.length - 1} onMove={(d) => move(i, d)} />
        ))}
      </ul>
    </div>
  );
}

interface RowProps {
  category: Category;
  first: boolean;
  last: boolean;
  onMove: (delta: -1 | 1) => void;
}

function CategoryRow({ category, first, last, onMove }: RowProps) {
  const qc = useQueryClient();
  const [name, setName] = useState(category.name);
  const [icon, setIcon] = useState(category.icon);
  const [color, setColor] = useState(category.color);

  useEffect(() => {
    setName(category.name);
    setIcon(category.icon);
    setColor(category.color);
  }, [category.name, category.icon, category.color]);

  const update = useMutation({
    mutationFn: (patch: Partial<CategoryInput>) => api.updateCategory(category.id, patch),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["categories"] }),
    onError: () => setName(category.name),
  });
  const remove = useMutation({
    mutationFn: () => api.deleteCategory(category.id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["categories"] });
      qc.invalidateQueries({ queryKey: ["sources"] });
    },
  });

  const commit = () => {
    const patch: Partial<CategoryInput> = {};
    const trimmed = name.trim();
    if (trimmed && trimmed !== category.name) patch.name = trimmed;
    else if (!trimmed) setName(category.name);
    if (icon.trim() !== category.icon) patch.icon = icon.trim();
    if (color !== category.color) patch.color = color;
    if (Object.keys(patch).length > 0) update.mutate(patch);
  };

  return (
    <li className="list-row">
      <input
        type="color"
        className="color-input"
        value={color}
        onChange={(e) => setColor(e.target.value)}
        onBlur={commit}
        aria-label="Color"
      />
      <input className="input icon-input" value={icon} onChange={(e) => setIcon(e.target.value)} onBlur={commit} aria-label="Icon" />
      <input
        className="input grow"
        value={name}
        onChange={(e) => setName(e.target.value)}
        onBlur={commit}
        onKeyDown={(e) => {
          if (e.key === "Enter") e.currentTarget.blur();
        }}
        aria-label="Name"
      />
      <label className="check small nowrap" title="Hide from the News feed and use only as a People area">
        <input
          type="checkbox"
          checked={category.people_only}
          onChange={(e) => update.mutate({ people_only: e.target.checked })}
        />
        People only
      </label>
      <span className="muted small nowrap">{category.total_count} items</span>
      <div className="row-actions">
        <button className="icon-btn" disabled={first} onClick={() => onMove(-1)} title="Move up">
          ↑
        </button>
        <button className="icon-btn" disabled={last} onClick={() => onMove(1)} title="Move down">
          ↓
        </button>
        <button
          className="btn danger small"
          disabled={remove.isPending}
          onClick={() => {
            if (window.confirm(`Delete "${category.name}"? Its items stay, but are no longer filed under it.`)) remove.mutate();
          }}
        >
          Delete
        </button>
      </div>
      {update.isError && <p className="error small full">{update.error.message}</p>}
    </li>
  );
}
