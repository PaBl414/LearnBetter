import { sessionFetch } from "./api";
import { randomUUID } from "./uuid";
import { useEffect } from "react";

export function useStudyActivity(path: string, enabled: boolean) {
  useEffect(() => {
    const ident = /^\/(?:study|learn|exercise|exam|flashcards|image-recall)\/([a-f0-9-]{36})$/i.exec(path)?.[1];
    if (!enabled || !ident) return;
    let stream = randomUUID();
    let lastInput = -Infinity;
    let lastSend = -Infinity;
    const send = () => {
      const current = performance.now();
      if (document.hidden || current - lastInput > 30_000 || current - lastSend < 14_000) return;
      lastSend = current;
      void sessionFetch("progress/activity", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ session: ident, stream }) }).catch(() => undefined);
    };
    const interact = () => {
      if (document.hidden) return;
      const current = performance.now();
      if (current - lastInput > 30_000) {
        stream = randomUUID();
        lastSend = -Infinity;
      }
      lastInput = current;
      send();
    };
    const hidden = () => {
      if (document.hidden) lastInput = -Infinity;
    };
    for (const event of ["pointerdown", "keydown", "wheel"]) window.addEventListener(event, interact, { passive: true });
    document.addEventListener("visibilitychange", hidden);
    const timer = window.setInterval(send, 5_000);
    return () => {
      for (const event of ["pointerdown", "keydown", "wheel"]) window.removeEventListener(event, interact);
      document.removeEventListener("visibilitychange", hidden);
      window.clearInterval(timer);
    };
  }, [path, enabled]);
}
