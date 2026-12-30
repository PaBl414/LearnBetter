import type { Envelope, Settings } from "../api";
import type { Side } from "../cardMedia";
import type { Translate } from "../i18n";
import type { Crop } from "./geometry";
import type { CanvasRegion } from "./RegionCanvas";

export type Mode = "name" | "locate" | "description";
export type Frame = "crop" | "full";
export type RecallProps = { t: Translate; settings: Settings; offline: boolean };
export type Setup = { card_id: string; side: Side; mode: Mode; frame: Frame; diacritics: boolean; count: number | null;
  selection: "all" | "difficult"; region_ids: string[] | null };
export type Preview = { active_session: string | null; eligible_count: number; selected_count: number; material_id: string;
  reason_counts: Record<string, number>; regions: { id: string; number: number; needs_work: boolean; reasons: string[]; warnings: string[] }[];
  requested_count: number | null; token: string };
export type Outcome = { correct: boolean; helped: boolean; selected: string | null };
export type RecallSession = {
  id: string; revision: number; status: "active" | "finished" | "stale";
  phase: "question" | "feedback" | "retry" | "finished" | "stale"; leading: boolean; step: number; retry: boolean; total: number;
  mode: Mode; side: Side; card_id: string; material_id?: string; frame_option: Frame; diacritics: boolean;
  image?: string; frame?: Crop | null; geometry?: (CanvasRegion & { number: number })[];
  totals: { first_total: number; first_hits: number; retry_total: number; retry_hits: number; needs_work: number };
  question?: { number: number | null; active: string | null; prompt: string | null; choices: string[];
    help_used: boolean; can_hint: boolean; hint?: string };
  feedback?: Outcome & { correct_id: string; label: string };
  results?: { id: string; number: number; label: string; definition: string; first: Outcome; retry: Outcome | null; streak: number }[];
};
export type Action = "answer" | "hint" | "next" | "finish" | "takeover";
export type Payload = Envelope & { step?: number; text?: string; forgot?: true; choice?: string };

export const modes: Mode[] = ["name", "locate", "description"];
export const modeLabel = (mode: Mode, t: Translate) => ({
  name: t("Zasłoń i nazwij", "Cover and name"), locate: t("Wskaż na obrazie", "Locate on the image"),
  description: t("Opis → nazwa", "Description → name"),
})[mode];

export function setupLink(card: string, side: Side, spec?: Partial<Pick<Setup, "mode" | "frame" | "region_ids" | "diacritics">>) {
  const values = new URLSearchParams({ card, side });
  if (spec?.mode) values.set("mode", spec.mode);
  if (spec?.frame) values.set("frame", spec.frame);
  if (spec?.diacritics === false) values.set("diacritics", "0");
  if (spec?.region_ids?.length) values.set("regions", spec.region_ids.join(","));
  return "/image-recall?" + values;
}
