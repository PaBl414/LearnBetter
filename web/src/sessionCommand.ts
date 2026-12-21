import { useRef, useState } from "react";
import { api, canRetryCommand, envelope, type Settings } from "./api";

type Pending = { action: string; values: object; path: string; body: object; revision: number };
export function useSessionCommand() {
  const request = useRef<Pending | undefined>(undefined);
  const [uncertain, setUncertain] = useState<Pending>();
  const lock = useRef(false);
  async function send<T>(settings: Settings, revision: number, path: string, action: string, values: object,
    payload: object) {
    if (lock.current) throw new Error("Command already in flight");
    const previous = request.current;
    if (previous && (previous.path !== path || previous.action !== action ||
      JSON.stringify(previous.values) !== JSON.stringify(values))) throw new Error("Resolve pending command first");
    const pending = previous ?? { action, values, path, revision, body: { ...envelope(settings, revision), ...payload } };
    request.current = pending;
    lock.current = true;
    try {
      const result = await api<T>(pending.path, pending.body);
      request.current = undefined; setUncertain(undefined);
      return { result, replay: Boolean(previous), revision: pending.revision };
    } catch (error) {
      if (canRetryCommand(error)) setUncertain(pending);
      else { request.current = undefined; setUncertain(undefined); }
      throw error;
    } finally { lock.current = false; }
  }
  return { send, uncertain, pending: request };
}
