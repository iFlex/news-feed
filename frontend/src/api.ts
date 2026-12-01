import type { InfiniteData, QueryClient } from "@tanstack/react-query";
import type {
  AlertRule,
  AlertRuleInput,
  AuthStatus,
  AuthorDetail,
  ChannelSettings,
  NotificationEntry,
  Catalog,
  Category,
  CategoryInput,
  IdentityInput,
  Interest,
  InterestInput,
  Item,
  ItemPage,
  ItemQuery,
  Learning,
  PeopleMap,
  Person,
  PersonInput,
  Platform,
  Source,
  SourceCandidate,
  SourceInput,
  SourceType,
  StorySearchKind,
  Suggestions,
  TimelineEntry,
  TrackedStory,
  TrackedStoryInput,
  Summary,
} from "./types";

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`/api${path}`, {
    ...init,
    credentials: "same-origin",
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
  });
  if (res.status === 401 && !path.startsWith("/auth/")) {
    // Session expired or logged out elsewhere: let the app show the login screen.
    window.dispatchEvent(new Event("newsfeed:unauthorized"));
  }
  if (!res.ok) {
    let message = res.statusText || `Request failed (${res.status})`;
    try {
      const body = await res.json();
      if (typeof body.detail === "string") message = body.detail;
      else if (Array.isArray(body.detail)) message = body.detail.map((d: { msg?: string }) => d.msg).join("; ");
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(res.status, message);
  }
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

const json = (method: string, body: unknown): RequestInit => ({ method, body: JSON.stringify(body) });

export const api = {
  categories: () => request<Category[]>("/categories"),
  createCategory: (body: Partial<CategoryInput> & { name: string }) =>
    request<Category>("/categories", json("POST", body)),
  updateCategory: (id: number, body: Partial<CategoryInput>) =>
    request<Category>(`/categories/${id}`, json("PATCH", body)),
  deleteCategory: (id: number) => request<void>(`/categories/${id}`, { method: "DELETE" }),
  reorderCategories: (ids: number[]) => request<Category[]>("/categories/order", json("PUT", { ids })),

  sourceTypes: () => request<SourceType[]>("/source-types"),
  sources: () => request<Source[]>("/sources"),
  createSource: (body: SourceInput) => request<Source>("/sources", json("POST", body)),
  updateSource: (id: number, body: Partial<Omit<SourceInput, "type">>) =>
    request<Source>(`/sources/${id}`, json("PATCH", body)),
  deleteSource: (id: number) => request<void>(`/sources/${id}`, { method: "DELETE" }),
  refreshSource: (id: number) => request<{ queued: boolean }>(`/sources/${id}/refresh`, { method: "POST" }),
  /** Find addable feeds behind a website, feed, YouTube channel, Bluesky profile or arXiv link. */
  discover: (url: string) => request<{ candidates: SourceCandidate[] }>("/sources/discover", json("POST", { url })),
  catalog: () => request<Catalog>("/catalog"),
  addPack: (id: string) =>
    request<{ category_id: number; created_sources: number; updated_sources: number }>(`/catalog/packs/${id}/add`, {
      method: "POST",
    }),

  items: (query: ItemQuery & { cursor?: string; limit?: number }) => {
    const params = new URLSearchParams();
    for (const [key, value] of Object.entries(query)) {
      if (value === undefined || value === null || value === false || value === "") continue;
      params.set(key, String(value));
    }
    return request<ItemPage>(`/items?${params.toString()}`);
  },
  updateItem: (id: number, body: { is_read?: boolean; is_bookmarked?: boolean; feedback?: -1 | 0 | 1 }) =>
    request<Item>(`/items/${id}`, json("PATCH", body)),
  markRead: (body: {
    category_id?: number;
    source_id?: number;
    author_id?: number;
    person_id?: number;
    people?: boolean;
    item_ids?: number[];
  }) =>
    request<{ updated: number }>("/items/mark-read", json("POST", body)),
  summarize: (id: number) => request<Summary>(`/items/${id}/summary`, { method: "POST" }),

  author: (id: number) => request<AuthorDetail>(`/authors/${id}`),

  platforms: () => request<Platform[]>("/identity-platforms"),
  people: () => request<Person[]>("/people"),
  person: (id: number) => request<Person>(`/people/${id}`),
  createPerson: (body: Partial<PersonInput> & { name: string; identities?: IdentityInput[] }) =>
    request<Person>("/people", json("POST", body)),
  updatePerson: (id: number, body: Partial<PersonInput>) => request<Person>(`/people/${id}`, json("PATCH", body)),
  deletePerson: (id: number) => request<void>(`/people/${id}`, { method: "DELETE" }),
  addIdentity: (personId: number, body: IdentityInput) =>
    request<Person>(`/people/${personId}/identities`, json("POST", body)),
  updateIdentity: (id: number, body: Partial<Omit<IdentityInput, "platform">>) =>
    request<Person>(`/identities/${id}`, json("PATCH", body)),
  deleteIdentity: (id: number) => request<Person>(`/identities/${id}`, { method: "DELETE" }),

  peopleMap: () => request<PeopleMap>("/people-map"),

  trackedStories: () => request<TrackedStory[]>("/tracked-stories"),
  trackedStory: (id: number) => request<TrackedStory>(`/tracked-stories/${id}`),
  createTrackedStory: (body: TrackedStoryInput) => request<TrackedStory>("/tracked-stories", json("POST", body)),
  updateTrackedStory: (id: number, body: Partial<Omit<TrackedStoryInput, "searches">> & { status?: "active" | "closed" }) =>
    request<TrackedStory>(`/tracked-stories/${id}`, json("PATCH", body)),
  deleteTrackedStory: (id: number) => request<void>(`/tracked-stories/${id}`, { method: "DELETE" }),
  addStorySearch: (id: number, kind: string, query: string) =>
    request<TrackedStory>(`/tracked-stories/${id}/searches`, json("POST", { kind, query })),
  removeStorySearch: (id: number, sourceId: number) =>
    request<TrackedStory>(`/tracked-stories/${id}/searches/${sourceId}`, { method: "DELETE" }),
  storyTimeline: (id: number, offset = 0) =>
    request<{ entries: TimelineEntry[]; next_offset: number | null }>(`/tracked-stories/${id}/timeline?offset=${offset}`),
  markStorySeen: (id: number) => request<TrackedStory>(`/tracked-stories/${id}/seen`, { method: "POST" }),
  hideStoryEntry: (id: number, itemId: number) =>
    request<TrackedStory>(`/tracked-stories/${id}/hide/${itemId}`, { method: "POST" }),
  storySearchKinds: () => request<StorySearchKind[]>("/tracked-stories/search-kinds"),
  suggestStory: (itemId: number) =>
    request<{ name: string; must_terms: string[]; any_terms: string[] }>(`/tracked-stories/suggest?item_id=${itemId}`),

  authStatus: () => request<AuthStatus>("/auth/status"),
  login: (password: string, remember: boolean) => request<AuthStatus>("/auth/login", json("POST", { password, remember })),
  logout: () => request<AuthStatus>("/auth/logout", { method: "POST" }),

  alertRules: () => request<AlertRule[]>("/alerts/rules"),
  createAlertRule: (body: AlertRuleInput) => request<AlertRule>("/alerts/rules", json("POST", body)),
  updateAlertRule: (id: number, body: Record<string, unknown>) => request<AlertRule>(`/alerts/rules/${id}`, json("PATCH", body)),
  deleteAlertRule: (id: number) => request<void>(`/alerts/rules/${id}`, { method: "DELETE" }),
  notifications: (limit = 50) =>
    request<{ notifications: NotificationEntry[]; unread_count: number }>(`/notifications?limit=${limit}`),
  unreadAlerts: () => request<{ unread: number }>("/notifications/unread-count"),
  readAllAlerts: () => request<{ updated: number }>("/notifications/read-all", { method: "POST" }),
  readAlert: (id: number) => request<{ ok: boolean }>(`/notifications/${id}/read`, { method: "POST" }),
  channelSettings: () => request<ChannelSettings>("/notifications/settings"),
  saveChannelSettings: (body: { discord_webhook?: string | null }) =>
    request<ChannelSettings>("/notifications/settings", json("PUT", body)),
  subscribePush: (sub: PushSubscriptionJSON) => request<ChannelSettings>("/push/subscribe", json("POST", sub)),
  unsubscribePush: (sub: PushSubscriptionJSON) => request<ChannelSettings>("/push/unsubscribe", json("POST", sub)),
  testAlert: () => request<{ discord: string; push_sent: number; push_failed: number }>("/notifications/test", { method: "POST" }),
  suggestions: (personId: number, hint = "") =>
    request<Suggestions>(`/people/${personId}/suggestions?${new URLSearchParams(hint ? { hint } : {}).toString()}`),

  interests: () => request<Interest[]>("/interests"),
  createInterest: (body: InterestInput) => request<Interest>("/interests", json("POST", body)),
  updateInterest: (id: number, body: Partial<InterestInput>) => request<Interest>(`/interests/${id}`, json("PATCH", body)),
  deleteInterest: (id: number) => request<void>(`/interests/${id}`, { method: "DELETE" }),
  addStarterInterests: () => request<Interest[]>("/interests/starter", { method: "POST" }),
  learning: () => request<Learning>("/learning"),
  resetLearning: () => request<Learning>("/learning", { method: "DELETE" }),
  /** Add an area by hand ("manual") or hide a derived one ("hidden"). */
  setArea: (personId: number, categoryId: number, origin: "manual" | "hidden") =>
    request<Person>(`/people/${personId}/areas/${categoryId}`, json("PUT", { origin })),
  /** Remove a manual area or restore a hidden one. */
  clearArea: (personId: number, categoryId: number) =>
    request<Person>(`/people/${personId}/areas/${categoryId}`, { method: "DELETE" }),
};

/** Patch one item in every cached item list without refetching (keeps cards in place). */
export function patchItemInCache(qc: QueryClient, id: number, patch: Partial<Item>): void {
  qc.setQueriesData<InfiniteData<ItemPage>>({ queryKey: ["items"] }, (data) =>
    data
      ? {
          ...data,
          pages: data.pages.map((page) => ({
            ...page,
            items: page.items.map((item) => (item.id === id ? { ...item, ...patch } : item)),
          })),
        }
      : data,
  );
}
