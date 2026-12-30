import { errorMessage } from "../api";
import type { Card, Side } from "../cardMedia";
import type { Translate } from "../i18n";
import type { AnswerDiffPart } from "../writtenAnswerDiff";

export type Result = { correct: number; at: string };
export type PairStatus = "due" | "practice" | "waiting" | "passed" | "hidden";
export type Reference = { id: string; revision: number };
export type PairSummary = {
  id: string | null; set_id: string; material: string; direction: Side; status: PairStatus;
  origin: "manual" | "suggested"; cards?: (Reference & { label: string })[]; sessions?: number;
  a_to_b?: number; b_to_a?: number; last_error_at?: string | null; reopened?: boolean;
  eligible_at: string | null; session_id: string | null; stale: boolean; result?: Result | null;
};
export type PairList = {
  items: PairSummary[]; recommendation: PairSummary | null; counts: Record<PairStatus, number>;
  page: number; page_count: number; total: number; timezone: string; refresh_after_ms: number;
  confirmed: number; attempted: number; can_choose: boolean;
};
export type ComparisonCard = Card & { prompt: string; answer: string; language?: "pl" | "en" | null };
export type PairDetail = {
  id: string; revision: number; direction: Side; set_id: string; token?: string; locked: boolean;
  cards?: ComparisonCard[]; evidence?: { from_a: boolean; given: string }[]; stale?: boolean;
  eligible_at: string | null; session_id: string | null; timezone: string; due?: boolean;
  refresh_after_ms?: number; origin?: PairSummary["origin"]; result?: Result | null; can_ignore?: boolean;
  material: string; hidden: boolean;
};
export type Preview = { id: string | null; locked: boolean; token: string; cards?: ComparisonCard[] };
export type Grade = { correct: boolean; pending?: boolean; points: number; maximum: number; diff?: AnswerDiffPart[] };
export type Feedback = { grade: Grade; model: string };
export type MemoryNote = { body: string; revision: number };

export const directional = (side: Side, t: Translate) => side === "front" ?
  t("Definicja → pojęcie", "Definition → term") : t("Pojęcie → definicja", "Term → definition");
export const timestamp = (value: string, zone: string, locale: string) =>
  new Intl.DateTimeFormat(locale, { dateStyle: "medium", timeStyle: "short", timeZone: zone }).format(new Date(value));

export function pairLink(pair: PairSummary) {
  if (pair.id) return "/progress/contrast?pair=" + pair.id;
  return "/progress/contrast?" + new URLSearchParams({
    set: pair.set_id, cards: pair.cards?.map(card => card.id).join(",") ?? "",
    revisions: pair.cards?.map(card => card.revision).join(",") ?? "", answer: pair.direction, origin: "suggested",
  });
}

export function contrastError(error: unknown, t: Translate) {
  return errorMessage(error, t) ?? t("Operacja się nie powiodła. Spróbuj ponownie.", "The operation failed. Try again.");
}
