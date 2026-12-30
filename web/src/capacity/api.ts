import { useQuery } from "@tanstack/react-query";
import { api, refreshInterval, useConnectionHealth } from "../api";

export type Values = { enabled: boolean; minutes: number[]; combined_reminder: boolean };
export type DayChange = { day: string; minutes: number | null };
export type GoalEdit = { goal_id: string; goal_revision: number; deadline: string; minutes: number };
export type GoalRule = { goal_id: string; last_day_allowed: boolean };
export type Changes = { day_changes?: DayChange[]; goal_rule?: GoalRule; goal_edit?: GoalEdit; remaining_minutes?: number };
export type Exception = { day: string; minutes: number; exact_cap_ms: number | null };
export type GoalCalendar = { last_day_allowed: boolean; last_day: string | null; unavailable_reason: string | null };
export type Block = {
  id: string; day: string; token: string; minutes: number; planned_questions: number; shared_count: number;
  goal_ids: string[]; lead: string | null; by_kind: Record<string, number>; repair_count: number;
  estimate_source: "default" | "own" | "mixed"; strengthen_count: number; available_after: string | null;
  question_ids: string[];
  last_chance_goals: string[];
  spare_seconds: number;
};
export type CalendarDay = {
  day: string; cap_ms: number; active_ms: number; reserved_ms: number; planned_ms: number; free_ms: number;
  over_ms: number; deadlines: string[]; blocks: Block[];
};
export type Projection = {
  days: CalendarDay[]; goals: Record<string, { title: string; deadline: string; unplaced: number; work_seconds: number; beyond_horizon: boolean }>;
  unplaced: Record<string, number>; unplaced_seconds: number; excluded: Record<string, number>;
  today: string; timezone: string; resumable_id: string | null; remaining_reviews: number; missed_day: boolean;
  refresh_after_ms: number; expired_goals: { id: string; title: string; deadline: string }[];
};
export type Profile = Values & {
  revision: number; source: "template" | "saved"; today: string; timezone: string;
  exceptions: Exception[]; goals: Record<string, GoalCalendar>; projection: Projection | null;
};
export type Simulation = {
  moved: number; added: number; removed: number; unplaced: number; work_seconds: number;
  first_overloaded_day: string | null; goals: Record<string, { before: number; after: number }>;
};
export type Preview = {
  current: Values & { revision: number; source: "template" | "saved" }; proposed: Values; weekly_minutes: number; token: string;
  day_changes: { day: string; before: number; after: number; override: boolean; exact_cap_ms: number | null }[];
  goal_changes: Record<string, { before: GoalCalendar; after: GoalCalendar }>; simulation: Simulation | null;
  variants?: { day_change?: DayChange; goal_edit?: GoalEdit; gain_seconds: number; simulation: Simulation }[];
};

export const capacityPath = "progress/capacity";
export const capacityKey = ["study", "capacity"];

export function useCapacity(enabled = true) {
  const connected = useConnectionHealth();
  return useQuery({
    queryKey: capacityKey, enabled, queryFn: ({ signal }) => api<Profile>(capacityPath, undefined, undefined, signal),
    refetchOnWindowFocus: "always",
    refetchInterval: query => refreshInterval(connected, query.state.data?.projection ?? undefined, 60000),
  });
}

export function previewCapacity(profile: Values & { revision: number }, changes: Changes) {
  const { enabled, minutes, combined_reminder, revision } = profile;
  const input = { enabled, minutes, combined_reminder, ...changes };
  return api<Preview>(capacityPath + "/preview", { ...input, base_revision: revision });
}
