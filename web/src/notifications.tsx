import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api, envelope, type Notice, type Settings } from "./api";
import type { Translate } from "./i18n";
import { Status } from "./pageStatus";

export function Notifications({ list, t, settings, offline }: {
  list: ReturnType<typeof useNotices>; t: Translate; settings: Settings; offline: boolean;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(false);
  async function mark(items: string[]) {
    setBusy(true);
    setError(false);
    try {
      await api("notifications/read", { ...envelope(settings), ids: items });
      await list.refetch();
    } catch { setError(true); }
    finally { setBusy(false); }
  }
  const unread = list.data?.filter(item => !item.read).map(item => item.id) ?? [];
  const effective = { ...settings.global, ...settings.local };
  return <>
    <div className="title-row"><h1 id="page-title" tabIndex={-1}>{t("Powiadomienia", "Notifications")}</h1>
      {!!unread.length && <button disabled={busy || offline} onClick={() => void mark(unread)}>{t("Oznacz jako przeczytane", "Mark as read")}</button>}</div>
    {error && <p role="alert">{t("Nie udało się zmienić stanu powiadomień.", "Could not update notifications.")}</p>}
    {list.isPending ? <Status t={t} /> : list.isError ? <Status t={t} error retry={() => void list.refetch()} /> :
      list.data?.length ? <ul className="notices">{list.data.map(item => <li className="panel" key={item.id}>
        <strong>{item.kind === "demo_created" ? t("Dodano przykładowy zestaw", "Sample set added") :
          item.kind === "study_reminder" ? t("Zaplanowana nauka", "Scheduled study") : t("Utworzono kopię biblioteki", "Library backup created")}</strong>
        {item.kind === "study_reminder" && <Link to="/progress?tab=plan">{item.title || t("Otwórz plan nauki", "Open study plan")}</Link>}
        <span className="muted">{item.read ? t("Przeczytane", "Read") : t("Nowe", "Unread")}</span>
        {!effective.hide_time && <time dateTime={item.created_at}>{new Date(item.created_at).toLocaleString(effective.language)}</time>}
      </li>)}</ul> : <section className="panel"><p>{t("Brak powiadomień.", "No notifications.")}</p></section>}
  </>;
}

export function useNotices(enabled: boolean) {
  return useQuery({ queryKey: ["notifications"], queryFn: () => api<Notice[]>("notifications"), enabled });
}
