export interface Category {
  id: number;
  name: string;
  color: string;
  icon: string;
  position: number;
  collapsed: boolean;
  people_only: boolean;
  unread_count: number;
  total_count: number;
}

export interface CategoryInput {
  name: string;
  color: string;
  icon: string;
  collapsed: boolean;
  people_only: boolean;
}

export interface Rule {
  category_id: number;
  include_keywords: string[];
  exclude_keywords: string[];
}

export interface Source {
  id: number;
  type: string;
  type_display: string;
  name: string;
  config: Record<string, unknown>;
  enabled: boolean;
  refresh_minutes: number;
  priority: number;
  paywalled: boolean;
  last_fetched_at: string | null;
  last_success_at: string | null;
  last_error: string | null;
  error_count: number;
  created_at: string;
  rules: Rule[];
  item_count: number;
}

export interface SourceInput {
  type: string;
  name: string | null;
  config: Record<string, unknown>;
  enabled: boolean;
  refresh_minutes: number;
  priority?: number;
  paywalled?: boolean;
  rules: Rule[];
}

export interface ConfigField {
  key: string;
  label: string;
  type: "string" | "url" | "int" | "text" | "bool" | "secret";
  required: boolean;
  default: unknown;
  help: string;
  placeholder: string;
  advanced: boolean;
}

export interface SourceType {
  type_id: string;
  display_name: string;
  description: string;
  config_fields: ConfigField[];
}

export interface SourceRef {
  id: number;
  name: string;
  type: string;
  paywalled: boolean;
}

export interface AuthorRef {
  id: number;
  name: string;
  relation: string;
  person_id: number | null;
}

export interface CategoryRef {
  id: number;
  name: string;
  color: string;
  icon: string;
}

export interface Item {
  id: number;
  title: string;
  url: string;
  excerpt: string;
  image_url: string | null;
  published_at: string | null;
  fetched_at: string;
  sort_at: string;
  is_read: boolean;
  is_bookmarked: boolean;
  source: SourceRef;
  authors: AuthorRef[];
  categories: CategoryRef[];
  people: PersonRef[];
  summary: string | null;
  score: number;
  feedback: -1 | 0 | 1;
  score_reasons: { label: string; points: number }[];
  /** Other sources carrying the same story. */
  also: { id: number; title: string; url: string; source: SourceRef }[];
  /** Search results: matched words wrapped in \u0002…\u0003. */
  match_title: string | null;
  match_snippet: string | null;
}

export interface ItemPage {
  items: Item[];
  next_cursor: string | null;
}

export interface ItemQuery {
  category_id?: number;
  source_id?: number;
  author_id?: number;
  person_id?: number;
  people?: boolean;
  relation?: Relation;
  unread_only?: boolean;
  bookmarked?: boolean;
  q?: string;
  sort?: "latest" | "top" | "relevance";
}

export interface Summary {
  item_id: number;
  model: string;
  text: string;
  created_at: string;
}

export interface AuthorDetail {
  id: number;
  name: string;
  item_count: number;
  sources: SourceRef[];
  person_id: number | null;
  person_name: string | null;
}

// ── People ────────────────────────────────────────────────────────────────

export type Relation = "by" | "about";

export interface PersonRef {
  id: number;
  name: string;
  photo_url: string | null;
  relation: Relation;
}

export interface PlatformField {
  key: string;
  label: string;
  placeholder: string;
  help: string;
  required: boolean;
  prefill: "name" | "quoted_name" | null;
}

export interface Platform {
  id: string;
  label: string;
  icon: string;
  description: string;
  relation: Relation;
  creates_source: boolean;
  fields: PlatformField[];
}

export interface Identity {
  id: number;
  platform: string;
  platform_label: string;
  icon: string;
  relation: Relation;
  values: Record<string, string>;
  include_keywords: string[];
  exclude_keywords: string[];
  author_name: string | null;
  source_id: number | null;
  category_ids: number[];
  item_count: number;
  refresh_minutes: number | null;
  last_success_at: string | null;
  last_error: string | null;
  error_count: number;
}

export interface IdentityInput {
  platform: string;
  values: Record<string, string>;
  relation?: Relation; // defaults to the platform's usual relation
  include_keywords: string[];
  exclude_keywords: string[];
  refresh_minutes?: number;
  category_ids?: number[];
}

export interface Person {
  id: number;
  name: string;
  bio: string;
  photo_url: string | null;
  notes: string;
  muted: boolean;
  notify_level: "off" | "by" | "all";
  created_at: string;
  identities: Identity[];
  item_count: number;
  unread_count: number;
  recent_count: number;
  last_item_at: string | null;
  areas: Area[];
  hidden_area_ids: number[];
}

export interface PersonInput {
  name: string;
  bio: string;
  photo_url: string | null;
  notes: string;
  muted: boolean;
  notify_level: "off" | "by" | "all";
}

export interface Area {
  category_id: number;
  name: string;
  color: string;
  icon: string;
  origin: "derived" | "manual";
  count: number;
  share: number;
}

export interface MapPerson {
  id: number;
  name: string;
  photo_url: string | null;
  muted: boolean;
  recent_count: number;
  unread_count: number;
}

export interface MapArea {
  id: number;
  name: string;
  color: string;
  icon: string;
  members: { person_id: number; origin: string; share: number }[];
}

export interface PeopleMap {
  people: MapPerson[];
  areas: MapArea[];
}

// ── Source catalog & discovery ────────────────────────────────────────────

/** Prefill for the "add source" form. */
export interface SourcePreset {
  type: string;
  name: string;
  config: Record<string, unknown>;
  category_ids?: number[];
  /** Suggested categories you don't have yet (offered as one-click "create"). */
  new_categories?: string[];
  paywalled?: boolean;
  refresh_minutes?: number;
}

export interface SourceCandidate {
  type: string;
  type_display: string;
  name: string;
  config: Record<string, unknown>;
  description: string;
}

export interface CatalogEntry extends SourceCandidate {
  id: string;
  group: string;
  categories: string[];
  paywalled: boolean;
  refresh_minutes: number | null;
  added_source_id: number | null;
}

export interface CatalogPack {
  id: string;
  name: string;
  description: string;
  category_name: string;
  category_icon: string;
  entry_count: number;
  added_count: number;
  category_exists: boolean;
}

export interface Catalog {
  groups: string[];
  entries: CatalogEntry[];
  packs: CatalogPack[];
}

// ── Interests & learning ──────────────────────────────────────────────────

export interface Interest {
  id: number;
  name: string;
  keywords: string[];
  weight: number; // -3 (avoid) … +3 (must see)
  match_count: number;
  examples: string[];
}

export interface InterestInput {
  name: string;
  keywords: string[];
  weight: number;
}

export interface Learning {
  liked: number;
  disliked: number;
  active: boolean;
  needed: number;
  top_liked: { term: string; weight: number }[];
  top_disliked: { term: string; weight: number }[];
}

// ── "Find their platforms" ───────────────────────────────────────────────

export interface PlatformSuggestion {
  platform: string;
  platform_label: string;
  icon: string;
  values: Record<string, string>;
  label: string;
  detail: string;
  source: string;
  image_url: string | null;
  matches_hint: boolean;
}

export interface Suggestions {
  suggestions: PlatformSuggestion[];
  profile: { bio: string; photo_url: string | null; source: string } | null;
  notes: string[];
}

// ── Login & alerts ───────────────────────────────────────────────────────

export interface AuthStatus {
  enabled: boolean;
  authenticated: boolean;
}

export interface AlertRule {
  id: number;
  name: string;
  keywords: string[];
  category_id: number | null;
  min_score: number | null;
  enabled: boolean;
}

export interface AlertRuleInput {
  name: string;
  keywords: string[];
  category_id: number | null;
  min_score: number | null;
  enabled?: boolean;
}

export interface NotificationEntry {
  id: number;
  reason: string;
  created_at: string;
  is_read: boolean;
  channels: string[];
  item: Item;
}

export interface ChannelSettings {
  discord_webhook: string;
  push_public_key: string;
  push_devices: number;
}

// ── Followed stories ─────────────────────────────────────────────────────

export interface StorySearch {
  source_id: number;
  kind: string;
  label: string;
  icon: string;
  query: string;
  item_count: number;
  last_success_at: string | null;
  last_error: string | null;
}

export interface TrackedStory {
  id: number;
  name: string;
  description: string;
  must_terms: string[];
  any_terms: string[];
  exclude_terms: string[];
  status: "active" | "closed";
  alert_level: "off" | "milestones" | "all";
  quiet: boolean;
  update_count: number;
  new_count: number;
  milestone_count: number;
  last_update_at: string | null;
  created_at: string;
  searches: StorySearch[];
}

export interface TrackedStoryInput {
  name: string;
  description: string;
  must_terms: string[];
  any_terms: string[];
  exclude_terms: string[];
  alert_level: "off" | "milestones" | "all";
  searches: { kind: string; query: string }[];
}

export interface TimelineEntry {
  item: Item;
  milestone: string | null;
  added_at: string;
  is_new: boolean;
}

export interface StorySearchKind {
  kind: string;
  label: string;
  icon: string;
  field_label: string;
  placeholder: string;
}
