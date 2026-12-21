import type { Card, Side } from "../cardMedia";
import type { Language } from "../api";

export type SetOverview = {
  id: string; kind: string; title: string; description: string; revision: number; pinned: number;
  trashed_at: string | null; archived_at: string | null; folders: string[]; tags: string[];
  default_language?: Language | null;
  card_count: number; first_card_id: string | null; fragment_count: number; actions: string[];
};
export type Segment = { text: string; hit: boolean };
export type Filter = "starred" | "errors" | "due" | "new" | "has_image" | "has_audio" | "without_written";
export type SearchCriteria = {
  q: string; side: "both" | Side; match: "loose" | "literal";
  filters: Partial<Record<Filter, boolean>>; sort: "original" | "name" | "errors"; direction: Side;
};
export type CardRow = {
  id: string; number: number; position: number; result_position: number;
  front: Segment[]; back: Segment[]; starred: boolean; has_image: boolean; has_audio: boolean;
  reasons: Filter[]; error_count: number; due_state: "ready" | "later" | null;
};
export type PageTarget = { page?: number; anchor_id?: string; anchor_number?: number; edge?: "first" | "last" };
export type RowsResult = {
  revision: number; view_token: string; total: number; matched: number; page: number; page_count: number;
  items: CardRow[]; facets: Record<string, number>;
  anchor_status: "found" | "outside_filter" | "unavailable" | null;
  nearest_id: string | null;
  refresh_after_ms: number | null;
};
export type CardResult = { revision: number; card: Card & { revision: number; knowledge_revision: number; starred: number } };
export type SelectionResult = { ids: string[]; total: number; next_offset: number | null; view_token: string };
export type Availability = { revision: number; unavailable: string[] };
export type SelectedRows = Availability & { items: CardRow[] };
