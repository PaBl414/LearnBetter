import { api } from "../api";
import type { Availability, RowsResult, SearchCriteria, SelectionResult } from "./types";

export const pageSize = 40;

export function updateSelection(previous: string[], ids: string[], add: boolean) {
  const changed = new Set(ids);
  return add ? [...new Set([...previous, ...ids])] : previous.filter(id => !changed.has(id));
}

export async function resultIds(path: string, criteria: SearchCriteria, result: RowsResult,
                                signal: AbortSignal, from?: string, to?: string) {
  const ids: string[] = [];
  let offset = 0;
  while (true) {
    const part = await api<SelectionResult>(path + "/selection", {
      ...criteria, revision: result.revision, view_token: result.view_token, from_id: from, to_id: to, offset,
    }, undefined, signal);
    if (part.view_token !== result.view_token || (part.next_offset ?? part.total) !== offset + part.ids.length ||
        (part.next_offset !== null && part.next_offset <= offset)) throw new Error("Selection changed");
    ids.push(...part.ids);
    if (part.next_offset === null) return ids;
    offset = part.next_offset;
  }
}

export async function unavailableIds(path: string, ids: string[], revision: number, signal: AbortSignal) {
  const unavailable: string[] = [];
  for (let offset = 0; offset < ids.length; offset += 100) {
    const part = await api<Availability>(path + "/selection-availability", {
      revision, ids: ids.slice(offset, offset + 100),
    }, undefined, signal);
    if (part.revision !== revision) throw new Error("Selection changed");
    unavailable.push(...part.unavailable);
  }
  return unavailable;
}
