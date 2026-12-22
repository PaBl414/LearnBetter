import { sessionNotice } from "../api";
import { randomUUID } from "../uuid";
import type { Side } from "../cardMedia";

export const cardUUID = /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i;

export function readCardIds(raw: string | null, maximum: number) {
  if (raw === null) return { ids: undefined };
  const ids = raw.toLowerCase().split(",");
  if (ids.length > maximum) return { problem: "limit" as const };
  if (ids.some(id => !cardUUID.test(id)) || new Set(ids).size !== ids.length) return { problem: "invalid" as const };
  return { ids };
}

export function batches<T>(items: readonly T[], size: number) {
  const result: T[][] = [];
  for (let offset = 0; offset < items.length; offset += size) result.push(items.slice(offset, offset + size));
  return result;
}

export type BatchMode = "browse" | "review" | "lesson";
export type BatchStatus = "selected" | "opened" | "started" | "finished";
export type ReviewPreview = { count: number; available_now: number; selection_token: string };
export type StudyPlan = {
  id: string; direction: Side; ids: string[]; mode: BatchMode; part: number; states: Record<string, BatchStatus>;
};
type BatchVisit = { plan: StudyPlan; mode: BatchMode; part: number; token?: string; ids: string[] };
const visits = new Map<string, BatchVisit>();
window.addEventListener(sessionNotice, () => visits.clear());

export function saveBatchVisit(plan: StudyPlan, mode: BatchMode, part: number, ids: string[], token?: string) {
  const key = randomUUID();
  visits.set(key, {plan, mode, part, token, ids});
  if (visits.size > 80) visits.delete(visits.keys().next().value!);
  return key;
}

export function getBatchVisit(key: unknown) {
  return typeof key === "string" ? visits.get(key) : undefined;
}

export function markBatch(key: unknown, status: BatchStatus) {
  const visit = getBatchVisit(key);
  if (!visit) return;
  const entry = visit.mode + ":" + visit.part;
  if (visit.plan.states[entry] !== "finished") visit.plan.states[entry] = status;
}
