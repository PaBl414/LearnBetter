import { randomUUID } from "./uuid";
import { useEffect, useState, useSyncExternalStore } from "react";
import type { Card } from "./cardMedia";
import { useQueryClient } from "@tanstack/react-query";
import { expiredSessionKey, failureCode, failureText, saveState } from "../api-errors.mjs";

export type Language = "pl" | "en";
export type Preferences = {
  theme: "system" | "light" | "dark"; language: Language; text_size: number;
  letter_spacing: number; line_spacing: number; reduce_motion: boolean; high_contrast: boolean;
  hide_time: boolean; hide_streak: boolean; study_sounds: boolean; volume: number; front_voice: string; back_voice: string;
  front_speed: number; back_speed: number; letter_shortcuts: boolean;
};
export type Feature = "documents" | "assistant" | "studio" | "rooms" | "offline" | "exercise_takeover" | "card_workshop" | "contrast_practice" | "study_capacity" | "image_recall";
export type Capabilities = {
  version: 1;
  features: Partial<Record<Feature, { available: boolean; reason: string | null }>>;
};
export const hasFeature = (capabilities: Capabilities | undefined, feature: Feature) =>
  capabilities?.version === 1 && capabilities.features[feature]?.available === true;

export type Settings = {
  capabilities?: Capabilities;
  session_context?: string;
  global: Preferences; local: Partial<Preferences>; global_revision: number; local_revision: number;
  role: "study" | "edit"; installation_id: string;
};
export type Material = { id: string; title: string; description: string; card_count: number; kind?: string };
export type SetDetail = Omit<Material, "card_count"> & { cards: Card[]; default_language?: Language | null };
export type Notice = { id: string; kind: "demo_created" | "backup_created" | "study_reminder"; created_at: string; read: number; title?: string };
export type Envelope = { operation_id: string; installation_id: string; base_revision: number };

export class HttpError extends Error {
  readonly code?: string;
  constructor(public readonly status: number, detail?: string, public readonly missingBytes?: number, code?: string) {
    const known = failureCode(status, code);
    super(failureText(known, (pl, en) => document.documentElement.lang === "en" ? en : pl) ?? (detail || String(status)));
    this.code = known ?? code;
  }
}

export function errorMessage(error: unknown, t: (pl: string, en: string) => string, saving = false) {
  if (!(error instanceof HttpError)) return undefined;
  const message = failureText(error.code, t);
  if (!message) return undefined;
  const state = saving ? " " + saveState(error.code, t) : "";
  if (error.missingBytes !== undefined) {
    return message + state + " " + t("Brakujące bajty", "Extra bytes needed") + " · " + error.missingBytes.toLocaleString();
  }
  return message + state;
}

export function canRetryCommand(error: unknown) {
  return !(error instanceof HttpError) || error.status === 0 || error.status === 429 ||
    (error.status >= 500 && error.status !== 507);
}

let sessionContext: string | undefined;
export const sessionNotice = "lernbetter-session-changed";
export let sessionInvalidated = false;
const activeRequests = new Set<AbortController>();
const contextSignal = typeof BroadcastChannel !== "undefined" ? new BroadcastChannel("lernbetter-session") : undefined;
export function notifySessionChanged(){
  contextSignal?.postMessage("verify");
  try { localStorage.setItem(sessionNotice, randomUUID()); } catch {/* Optional cross-tab signal. */}
}
if(contextSignal)contextSignal.onmessage=()=>window.dispatchEvent(new Event("lernbetter-verify-session"));

export function resetSession(replace = false, expired = false) {
  if (sessionInvalidated) return;
  sessionInvalidated = true;
  for(const controller of activeRequests)controller.abort();
  activeRequests.clear();
  document.getElementById("root")?.setAttribute("hidden","");
  window.speechSynthesis?.cancel();
  document.querySelectorAll<HTMLMediaElement>("audio,video").forEach(media=>{media.pause();media.removeAttribute("src");media.load();});
  if (expired) {
    try { sessionStorage.setItem(expiredSessionKey, "1"); } catch { /* Optional login notice. */ }
  }
  window.dispatchEvent(new Event(sessionNotice));
  if(replace)notifySessionChanged();
  if (replace) location.replace("/");
  else location.reload();
}

export async function sessionFetch(path: string, init?: RequestInit): Promise<Response> {
  if (sessionInvalidated) throw new HttpError(401);
  const headers = new Headers(init?.headers);
  if (sessionContext) headers.set("X-LernBetter-Context", sessionContext);
  let response: Response;
  const controller=new AbortController();activeRequests.add(controller);
  const abort=()=>controller.abort();
  if(init?.signal?.aborted)abort();else init?.signal?.addEventListener("abort",abort,{once:true});
  try { response = await fetch("/api/v1/" + path, { ...init, headers, signal:controller.signal, cache:"no-store" }); }
  catch (error) {
    if (init?.signal?.aborted || !(error instanceof TypeError)) throw error;
    throw new HttpError(0);
  } finally {activeRequests.delete(controller);init?.signal?.removeEventListener("abort",abort);}
  if (response.status === 401) resetSession(false, true);
  if (sessionInvalidated) throw new HttpError(401);
  return response;
}

export async function api<T>(path: string, data?: object, extraHeaders?: Record<string, string>, signal?: AbortSignal): Promise<T> {
  const response = await sessionFetch(path, data === undefined ? { headers: extraHeaders, signal } : {
    method: "POST", headers: { ...extraHeaders, "Content-Type": "application/json" }, body: JSON.stringify(data), signal,
  });
  signal?.throwIfAborted();
  const result = await response.json().catch(error => {
    if (response.ok) throw error;
    return {};
  });
  signal?.throwIfAborted();
  if (sessionInvalidated) throw new HttpError(401);
  if (!response.ok) throw new HttpError(response.status, typeof result.detail === "string" ? result.detail : undefined,
    result.code === "account_quota" && typeof result.missing_bytes === "number" ? result.missing_bytes : undefined,
    typeof result.code === "string" ? result.code : undefined);
  if (path === "preferences" && result.session_context) {
    if (sessionContext && sessionContext !== result.session_context) {
      resetSession(false, true);
      throw new HttpError(401);
    }
    sessionContext = result.session_context;
  }
  return result;
}

export function envelope(settings: Settings, base_revision = 0): Envelope {
  return { operation_id: randomUUID(), installation_id: settings.installation_id, base_revision };
}

let healthy=false;
const connectionListeners=new Set<()=>void>();
function health(value:boolean) {
  if(healthy===value)return;
  healthy=value;connectionListeners.forEach(listener=>listener());
}
export function useConnectionHealth() {
  return useSyncExternalStore(listener=>{connectionListeners.add(listener);return()=>connectionListeners.delete(listener);},()=>healthy);
}
export function refreshInterval(connected:boolean,data:{refresh_after_ms?:number}|undefined,fallback:number) {
  return connected ? data?.refresh_after_ms ? Math.max(1000,data.refresh_after_ms) : false : fallback;
}

export function useConnection() {
  const client = useQueryClient();
  const [state, setState] = useState<"connecting" | "online" | "offline">("connecting");
  const [addressChange, setAddressChange] = useState<string>();

  useEffect(() => {
    let stop = false;
    let socket: WebSocket;
    let retry: ReturnType<typeof setTimeout>;
    let delay = 400;
    const refresh = (topics: string[]) => {
      if(topics.includes("all")){void client.invalidateQueries();return;}
      const keys=new Map<string,string[]>();
      const add=(...key:string[])=>keys.set(key.join("/"),key);
      for(const topic of topics){
        add(topic);
        if(["study","progress","library","documents","preferences"].includes(topic)){
          add("study","today");add("study","mistakes");add("study","progress");add("study","goals");add("study","contrast");
          add("study","capacity");add("study","week");
        }
        if(topic==="study"||topic==="progress"){
          add("library","catalog");add("library","recent");add("library","games");
          add("library","set-rows");add("library","set-card");
        }
        if(topic==="preferences")add("library","set-rows");
        if(topic==="library"){add("account-storage");add("account-attachments");add("study","image-recall");}
      }
      for(const key of keys.values())void client.invalidateQueries({queryKey:key});
    };
    function connect() {
      if (stop) return;
      socket = new WebSocket("/api/v1/connection" + (sessionContext ? "?context=" + sessionContext : ""));
      socket.onopen = () => {
        setState("online");health(true);
        delay = 400;
        refresh(["all"]);
      };
      socket.onmessage = ({ data }) => {
        const event = JSON.parse(data) as { topics: string[]; address_change?: string };
        if (event.address_change?.startsWith("http://")) setAddressChange(event.address_change);
        refresh(event.topics);
      };
      socket.onclose = ({ code }) => {
        if (stop) return;
        setState("offline");health(false);
        if (code === 1008) { resetSession(false, true); return; }
        retry = setTimeout(connect, delay);
        delay = Math.min(delay * 2, 4000);
      };
    }
    connect();
    return () => { stop = true; health(false); clearTimeout(retry); socket?.close(); };
  }, [client]);

  return { state, addressChange };
}
