import type { CSSProperties } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import type { Category } from "../types";
import { ItemGrid } from "./ItemGrid";

interface Props {
  category: Category;
  focused: boolean;
  unreadOnly: boolean;
  sort: "top" | "latest";
  onToggle: () => void;
  onFocus: () => void;
}

export function CategorySection({ category, focused, unreadOnly, sort, onToggle, onFocus }: Props) {
  const qc = useQueryClient();
  const expanded = focused || !category.collapsed;

  const markAllRead = useMutation({
    mutationFn: () => api.markRead({ category_id: category.id }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["items"] });
      qc.invalidateQueries({ queryKey: ["categories"] });
    },
  });

  return (
    <section className={"category" + (expanded ? " expanded" : "")} style={{ "--cat": category.color } as CSSProperties}>
      <header className="category-header">
        <button className="category-toggle" onClick={onToggle} disabled={focused} aria-expanded={expanded}>
          {!focused && <span className={"chevron" + (expanded ? " open" : "")}>›</span>}
          {category.icon && <span className="category-icon">{category.icon}</span>}
          <span className="category-name">{category.name}</span>
          {category.unread_count > 0 && <span className="badge">{category.unread_count}</span>}
        </button>
        <div className="category-actions">
          {category.unread_count > 0 && (
            <button className="btn ghost small" onClick={() => markAllRead.mutate()} disabled={markAllRead.isPending}>
              Mark all read
            </button>
          )}
          {!focused && (
            <button className="btn ghost small" onClick={onFocus} title="Show only this category">
              Focus
            </button>
          )}
        </div>
      </header>
      {expanded && (
        <div className="category-body">
          <ItemGrid
            query={{ category_id: category.id, unread_only: unreadOnly, sort }}
            pageSize={focused ? 30 : 6}
            accent={category.color}
            emptyText={unreadOnly ? "All caught up." : "No items yet — sources may still be fetching."}
          />
        </div>
      )}
    </section>
  );
}
