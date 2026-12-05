import { randomUUID } from "./uuid";
import { useEffect, useState } from "react";
import type { Card } from "./cardMedia";
import { useQueryClient } from "@tanstack/react-query";

export type Language = "pl" | "en";
export type Preferences = {
  theme: "system" | "light" | "dark"; language: Language; text_size: number;
  letter_spacing: number; line_spacing: number; reduce_motion: boolean; high_contrast: boolean;
  hide_time: boolean; hide_streak: boolean; volume: number; front_voice: string; back_voice: string;
  front_speed: number; back_speed: number; letter_shortcuts: boolean;
};
export type Settings = {
  global: Preferences; local: Partial<Preferences>; global_revision: number; local_revision: number;
  role: "study" | "edit"; installation_id: string;
};
export type Material = { id: string; title: string; description: string; card_count: number; kind?: string };
export type SetDetail = Omit<Material, "card_count"> & { cards: Card[]; default_language?: Language | null };
export type Notice = { id: string; kind: "demo_created" | "backup_created" | "study_reminder"; created_at: string; read: number; title?: string };
export type Envelope = { operation_id: string; installation_id: string; base_revision: number };

export class HttpError extends Error {
  constructor(public readonly status: number, detail?: string) { super(detail || String(status)); }
}

export async function api<T>(path: string, data?: object): Promise<T> {
  const response = await fetch("/api/v1/" + path, data === undefined ? undefined : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data),
  });
  if (!response.ok) {
    if (response.status === 401) location.reload();
    const body: { detail?: unknown } = await response.json().catch(() => ({}));
    throw new HttpError(response.status, typeof body.detail === "string" ? body.detail : undefined);
  }
  return response.json();
}

export function envelope(settings: Settings, base_revision = 0): Envelope {
  return { operation_id: randomUUID(), installation_id: settings.installation_id, base_revision };
}

export function useConnection() {
  const client = useQueryClient();
  const [state, setState] = useState<"connecting" | "online" | "offline">("connecting");

  useEffect(() => {
    let stop = false;
    let socket: WebSocket;
    let retry: ReturnType<typeof setTimeout>;
    let delay = 400;
    const refresh = (topics: string[]) => {
      for (const topic of topics) {
        void client.invalidateQueries(topic === "all" ? undefined : { queryKey: [topic] });
      }
    };
    function connect() {
      if (stop) return;
      socket = new WebSocket("/api/v1/connection");
      socket.onopen = () => {
        setState("online");
        delay = 400;
        refresh(["all"]);
      };
      socket.onmessage = ({ data }) => refresh(JSON.parse(data).topics);
      socket.onclose = ({ code }) => {
        if (stop) return;
        setState("offline");
        if (code === 1008) { location.reload(); return; }
        retry = setTimeout(connect, delay);
        delay = Math.min(delay * 2, 4000);
      };
    }
    connect();
    return () => { stop = true; clearTimeout(retry); socket?.close(); };
  }, [client]);

  return state;
}
