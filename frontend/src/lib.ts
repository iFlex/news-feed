import type { SourcePreset } from "./types";
import { useCallback, useState } from "react";

export function timeAgo(iso: string | null | undefined): string {
  if (!iso) return "never";
  const date = new Date(iso);
  const seconds = (Date.now() - date.getTime()) / 1000;
  if (seconds < 60) return "just now";
  const minutes = seconds / 60;
  if (minutes < 60) return `${Math.floor(minutes)}m ago`;
  const hours = minutes / 60;
  if (hours < 24) return `${Math.floor(hours)}h ago`;
  const days = hours / 24;
  if (days < 7) return `${Math.floor(days)}d ago`;
  return date.toLocaleDateString(undefined, {
    month: "short",
    day: "numeric",
    year: date.getFullYear() === new Date().getFullYear() ? undefined : "numeric",
  });
}

export function fullDate(iso: string | null | undefined): string {
  return iso ? new Date(iso).toLocaleString() : "";
}

/** Boolean preference persisted in localStorage (best-effort; works without storage). */
export function useStoredBool(key: string, initial: boolean): [boolean, (value: boolean) => void] {
  const [value, setValue] = useState<boolean>(() => {
    try {
      const raw = window.localStorage.getItem(key);
      return raw === null ? initial : raw === "true";
    } catch {
      return initial;
    }
  });
  const update = useCallback(
    (next: boolean) => {
      setValue(next);
      try {
        window.localStorage.setItem(key, String(next));
      } catch {
        /* storage unavailable */
      }
    },
    [key],
  );
  return [value, update];
}

export const splitKeywords = (value: string): string[] =>
  value
    .split(",")
    .map((k) => k.trim())
    .filter(Boolean);

const AVATAR_PALETTE = ["#6366f1", "#ec4899", "#14b8a6", "#f59e0b", "#8b5cf6", "#0ea5e9", "#ef4444", "#22c55e"];

/** Stable color for a person's initials avatar. */
export function colorFor(name: string): string {
  let hash = 0;
  for (const ch of name) hash = (hash * 31 + ch.charCodeAt(0)) | 0;
  return AVATAR_PALETTE[Math.abs(hash) % AVATAR_PALETTE.length];
}

export function initials(name: string): string {
  const parts = name.trim().split(/\s+/);
  return ((parts[0]?.[0] ?? "") + (parts.length > 1 ? parts[parts.length - 1][0] : "")).toUpperCase();
}

/** Turn a catalog entry or discovered feed into a form prefill, preselecting matching categories by name. */
export function presetFrom(
  candidate: {
    type: string;
    name: string;
    config: Record<string, unknown>;
    categories?: string[];
    paywalled?: boolean;
    refresh_minutes?: number | null;
  },
  categories: { id: number; name: string }[],
): SourcePreset {
  const wanted = new Set((candidate.categories ?? []).map((n) => n.toLowerCase()));
  const have = new Set(categories.map((c) => c.name.toLowerCase()));
  return {
    type: candidate.type,
    name: candidate.name,
    config: candidate.config,
    category_ids: categories.filter((c) => wanted.has(c.name.toLowerCase())).map((c) => c.id),
    new_categories: (candidate.categories ?? []).filter((n) => !have.has(n.toLowerCase())),
    paywalled: candidate.paywalled ?? false,
    refresh_minutes: candidate.refresh_minutes ?? undefined,
  };
}

const PRIORITY_LABELS: Record<number, string> = {
  1: "Background",
  2: "Low",
  3: "Low",
  4: "Below normal",
  5: "Normal",
  6: "Above normal",
  7: "High",
  8: "High",
  9: "Very high",
  10: "Must read",
};

/** Human label for a 1–10 source priority. */
export function priorityLabel(value: number): string {
  return PRIORITY_LABELS[value] ?? "Normal";
}


/** The server shows saved secrets (passwords, cookies) as this; sending it back keeps the saved value. */
export const SECRET_MASK = "••••••••";
