import { useCallback, useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { api, canRetryCommand, envelope, HttpError, type Settings } from "./api";
import type { Given, Question, Result } from "./exercises";
import type { Citation } from "./assistant";

export type ExamStatus = "active" | "paused" | "closed";
export type ExamResult = Result & { solution?: string[] | null; citations?: Citation[]; issue?: { reason: string; excluded: number } };
export type ExamState = {
  id: string; status: ExamStatus; revision: number; lease: number; position: number; can_write: boolean;
  generated?: boolean;
  deadline_ms: number | null; server_ms: number; closed_by: "submit" | "timeout" | null;
  questions: Question[]; answers: Record<string, Given>; marked: Record<string, boolean>; missing: string[];
  late: Record<string, Given>; results: ExamResult[];
  summary: { points: number; maximum: number; percent: number; pending: boolean; wrong: number } | null;
};
type Patch = { answers: Record<string, Given>; marked: Record<string, boolean>; position?: number };
type Buffer = Record<number, Patch>;
type SaveBatch = { lease: number; patch: Patch; command: ReturnType<typeof envelope> };

const blank: Patch = { answers: {}, marked: {} };
const dirty = (patch: Patch) => Boolean(Object.keys(patch.answers).length || Object.keys(patch.marked).length || patch.position !== undefined);
export const examKey = (id: string) => ["study", "exam", id];

export function isUnanswered(question: Question, answer: Given) {
  if (answer === null) return true;
  if (typeof answer === "string") return !answer.trim();
  if (Array.isArray(answer)) return answer.length < (question.fields ?? 1) || answer.some(value => !value.trim());
  return question.type !== "match" || !question.left?.every(choice => Boolean(answer[choice.id]));
}

function readBuffer(key: string): Buffer {
  if (location.protocol === "http:") return {};
  try {
    const saved: Buffer = JSON.parse(localStorage.getItem(key) ?? "{}");
    return Object.fromEntries(Object.entries(saved).filter(([, draft]) => draft?.answers && draft?.marked));
  } catch { return {}; }
}

export function useExamDraft(id: string, settings: Settings, offline: boolean, data?: ExamState) {
  const query = useQueryClient();
  const storageKey = "lernbetter.exam." + settings.installation_id + "." + id;
  const [buffer, setBuffer] = useState(() => readBuffer(storageKey));
  const live = useRef(buffer);
  const request = useRef<Promise<boolean> | null>(null);
  const batch = useRef<SaveBatch | null>(null);
  const [saving, setSaving] = useState(false);
  const [failure, setFailure] = useState<{ error: unknown; retry: boolean }>();
  const [localError, setLocalError] = useState(false);
  const current = data && (buffer[data.lease] ?? blank);
  const pending = current ? dirty(current) : false;

  const keep = useCallback((next: Buffer) => {
    live.current = next;
    setBuffer(next);
    if (location.protocol === "http:") return;
    try {
      if (Object.keys(next).length) localStorage.setItem(storageKey, JSON.stringify(next));
      else localStorage.removeItem(storageKey);
      setLocalError(false);
    } catch { setLocalError(true); }
  }, [storageKey]);

  function edit(lease: number, patch: Partial<Patch>) {
    const current = live.current[lease] ?? blank;
    keep({ ...live.current, [lease]: { ...current, ...patch,
      answers: { ...current.answers, ...patch.answers }, marked: { ...current.marked, ...patch.marked } } });
  }

  const sync = useCallback((): Promise<boolean> => {
    if (request.current) return request.current;
    const key = examKey(id);
    const active = query.getQueryData<ExamState>(key);
    if (offline || !active?.can_write || (active.status !== "active" && active.closed_by !== "timeout")) return Promise.resolve(false);
    const lease = active.lease;
    const patch = live.current[lease];
    if (!patch || !dirty(patch)) return Promise.resolve(true);
    const pendingBatch = batch.current;
    const sending = pendingBatch?.lease === lease ? pendingBatch : {
      lease,
      patch: { answers: Object.fromEntries(Object.entries(patch.answers).slice(0, 8)),
        marked: patch.marked, position: patch.position },
      command: envelope(settings, active.revision),
    };
    batch.current = sending;
    const sent = sending.patch;
    setSaving(true);
    request.current = (async () => {
      try {
        const reply = await api<ExamState>("exams/" + id + "/action", { ...sending.command,
          operation: { action: "save", lease, ...sent } });
        query.setQueryData<ExamState>(key, previous => previous && previous.revision > reply.revision ? previous : reply);
        const remaining = live.current[lease] ?? blank;
        const answers = Object.fromEntries(Object.entries(remaining.answers).filter(([key, value]) => sent.answers[key] !== value));
        const marked = Object.fromEntries(Object.entries(remaining.marked).filter(([key, value]) => sent.marked[key] !== value));
        const rest = { answers, marked, position: remaining.position === sent.position ? undefined : remaining.position };
        if (dirty(rest)) keep({ ...live.current, [lease]: rest });
        else {
          const next = { ...live.current };
          delete next[lease];
          keep(next);
        }
        batch.current = null;
        setFailure(undefined);
        return true;
      } catch (error) {
        // A network failure can happen after commit. Reuse the exact command until it is acknowledged.
        const retry = canRetryCommand(error);
        if (!retry) batch.current = null;
        setFailure({ error, retry });
        if (error instanceof HttpError && error.status === 409) void query.invalidateQueries({ queryKey: key });
        return false;
      } finally {
        request.current = null;
        setSaving(false);
      }
    })();
    return request.current;
  }, [id, keep, offline, query, settings]);

  useEffect(() => {
    if (!pending || saving || offline || failure?.retry === false || !data?.can_write ||
        (data.status !== "active" && data.closed_by !== "timeout")) return;
    const timer = window.setTimeout(() => { void sync(); }, failure ? 3000 : 500);
    return () => window.clearTimeout(timer);
  }, [current, data?.can_write, data?.closed_by, data?.status, failure, offline, pending, saving, sync]);

  async function flush() {
    const initial = query.getQueryData<ExamState>(examKey(id));
    if (!initial) return false;
    while (dirty(live.current[initial.lease] ?? blank)) {
      if (!await sync()) return false;
      if (query.getQueryData<ExamState>(examKey(id))?.lease !== initial.lease) return false;
    }
    return true;
  }

  const old = Object.entries(buffer).filter(([lease]) => !data?.can_write || Number(lease) !== data.lease ||
    (data.status === "closed" && data.closed_by !== "timeout"));
  function discardLocal(lease: number) {
    if (batch.current?.lease === lease) batch.current = null;
    const next = { ...live.current };
    delete next[lease];
    keep(next);
  }
  return { current: current ?? blank, pending, hasDraft: Object.values(buffer).some(dirty),
    saving, failed: !!failure, failure: failure?.error, retrySave: sync, localError, old, edit, flush, discardLocal };
}
