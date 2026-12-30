import { useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { api, canRetryCommand, envelope, errorMessage, HttpError, type Settings } from "../api";
import type { Translate } from "../i18n";
import { capacityKey, capacityPath, type Block, type Profile } from "./api";

export default function CapacityStart({ block, resumable, revision, settings, offline = false, t }: {
  block: Block | null; resumable: string | null; revision: number; settings: Settings; offline?: boolean; t: Translate;
}) {
  const client = useQueryClient();
  const navigate = useNavigate();
  const retry = useRef<{ token: string; command: ReturnType<typeof envelope> } | undefined>(undefined);
  const busy = useRef(false);
  const [loading, setLoading] = useState(false);
  const [message, setMessage] = useState("");
  async function start() {
    if (!block || busy.current) return;
    busy.current = true; setLoading(true); setMessage("");
    const command = retry.current?.token === block.token ? retry.current.command : envelope(settings, revision);
    retry.current = { token: block.token, command };
    try {
      const result = await api<{ id: string }>(capacityPath + "/start", {
        ...command, day: block.day, block_id: block.id, token: block.token,
      });
      retry.current = undefined;
      navigate("/learn/" + result.id);
    } catch (error) {
      if (!canRetryCommand(error)) retry.current = undefined;
      setMessage(errorMessage(error, t) ?? t("Uruchomienie lekcji nie powiodło się.", "Could not start the lesson."));
      if (error instanceof HttpError && error.status === 409) {
        try {
          const updated = await client.fetchQuery({ queryKey: capacityKey, queryFn: () => api<Profile>(capacityPath) });
          const next = updated.projection?.days[0]?.blocks[0]?.question_ids ?? [];
          const previous = block.question_ids;
          const changed = Math.max(next.length, previous.length) - next.filter((id, index) => id === previous[index]).length;
          setMessage(t("Plan się zmienił. Zmienione pozycje", "The plan changed. Changed positions") + " · " + changed);
        } catch { /* The original conflict remains visible. */ }
        void client.invalidateQueries({ queryKey: ["study", "today"] });
        void client.invalidateQueries({ queryKey: ["study", "week"] });
      }
    } finally { busy.current = false; setLoading(false); }
  }
  return <>
    {resumable ? <Link className="primary" to={"/learn/" + resumable}>{t("Wznów lekcję", "Resume lesson")}</Link> :
      block && <button className="primary" disabled={offline || loading} onClick={() => void start()}>
        {loading ? t("Uruchamianie…", "Starting…") : t("Rozpocznij blok", "Start block")}
      </button>}
    {message && <span role="alert">{message}</span>}
  </>;
}
