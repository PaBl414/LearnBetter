import { useCallback, useEffect, useRef, useState, type KeyboardEvent } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api, envelope, type Settings } from "./api";
import { CardAudio, Picture, Rich, type Card } from "./cardMedia";
import type { Translate } from "./i18n";

type Mode = "browse" | "sort" | "review";
type ReviewSettings = { timezone: string; daily_limit: number };
type Home = { settings: ReviewSettings; active: { id: string; mode: Mode } | null; introduced: number };
type Player = {
  id: string; revision: number; active: boolean; mode: Mode; scope: { set_id: string | null; origin: string | null };
  card: (Omit<Card, "front"> & {front?: string}) | null; flipped: boolean; position: number; total: number;
  known: number; learning: number; ratings: number; speed: number; auto: boolean; auto_running: boolean;
  outcome: "known" | "learning" | null; can_undo: boolean; predictions: Record<string, string>; next_due: string | null;
  server_time: string; introduced: number; daily_limit: number; timezone: string;
};

const rootKey = ["study", "flashcards"];
const modeName = (mode: Mode, t: Translate) => ({
  browse: t("Przeglądanie", "Browse"), sort: t("Sortowanie", "Sort"), review: t("Powtórki FSRS", "FSRS reviews"),
})[mode];
const ratings = [[1, "Powtórz", "Again"], [2, "Trudno", "Hard"], [3, "Dobrze", "Good"], [4, "Łatwo", "Easy"]] as const;

export function FlashcardSetup({ settings, t, offline }: { settings: Settings; t: Translate; offline: boolean }) {
  const [params, setParams] = useSearchParams();
  const scope = params.get("set"), origin = params.get("origin");
  const home = useQuery({ queryKey: [...rootKey, "home"], queryFn: () => api<Home>("flashcards") });
  const catalog = useQuery({ queryKey: ["library", "flashcard-scope"], enabled: !origin,
    queryFn: () => api<{ items: { id: string; title: string; kind: string; card_count: number }[] }>("catalog") });
  const navigate = useNavigate();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const profile = home.data;
  async function start(mode: Mode) {
    if (!profile) return;
    if (profile.active && !window.confirm(t("Rozpocząć nową sesję zamiast bieżącej?", "Replace the current session?"))) return;
    setBusy(true); setMessage("");
    try {
      const session = await api<{ id: string }>("flashcards", { ...envelope(settings), scope: {
        mode, set_id: scope, origin, replace: profile.active?.id ?? null,
        seed: crypto.getRandomValues(new Uint32Array(1))[0] % 2147483648,
      } });
      void home.refetch();
      navigate("/flashcards/" + session.id);
    } catch { setMessage(t("Nie udało się rozpocząć. Sprawdź, czy zakres zawiera fiszki.", "Could not start. Check whether the scope contains cards.")); void home.refetch(); }
    finally { setBusy(false); }
  }
  async function preferences(timezone: string, daily_limit: number) {
    setBusy(true); setMessage("");
    try {
      await api("flashcards/settings", { ...envelope(settings), settings: { timezone, daily_limit } });
      await home.refetch();
      setMessage(t("Zapisano ustawienia powtórek.", "Review settings saved."));
    } catch { setMessage(t("Sprawdź strefę IANA, np. Europe/Warsaw.", "Check the IANA timezone, e.g. Europe/Warsaw.")); }
    finally { setBusy(false); }
  }

  return <>
    <h1 id="page-title" tabIndex={-1}>{t("Fiszki i powtórki", "Flashcards and reviews")}</h1>
    {home.isPending ? <p role="status">{t("Ładowanie…", "Loading…")}</p> : home.isError ? <p role="alert">{t("Nie można odczytać sesji.", "Could not load the session.")}</p> : null}
    {profile && <>
      {profile.active && <section className="panel flashcard-resume">
        <h2>{t("Ostatnia sesja", "Latest session")}</h2>
        <Link to={"/flashcards/" + profile.active.id}>{t("Wznów", "Resume")} · {modeName(profile.active.mode, t)}</Link>
      </section>}
      <section className="panel catalog-form">
        {origin ? <p>{t("Zakres ze wspólnej sesji", "Scope from the combined session")}</p> :
          <label>{t("Zakres", "Scope")}<select value={scope ?? ""} onChange={event => {
            const next = new URLSearchParams(params);
            if (event.target.value) next.set("set", event.target.value); else next.delete("set");
            setParams(next);
          }}>
            <option value="">{t("Wszystkie aktywne zestawy", "All active sets")}</option>
            {scope && !catalog.data?.items.some(item => item.id === scope && item.kind === "set" && item.card_count > 0) &&
              <option value={scope}>{t("Wybrany zestaw", "Selected set")}</option>}
            {catalog.data?.items.filter(item => item.kind === "set" && item.card_count > 0).map(item =>
              <option key={item.id} value={item.id}>{item.title}</option>)}
          </select></label>}
        <div className="form-actions">{(["browse", "sort", "review"] as const).map(mode =>
          <button key={mode} className={mode === "review" ? "primary" : undefined} disabled={busy || offline}
            onClick={() => void start(mode)}>{modeName(mode, t)}</button>)}</div>
        <p>{t("Dziś rozpoczęte nowe fiszki", "New cards introduced today")}: {profile.introduced} / {profile.settings.daily_limit} · {profile.settings.timezone}</p>
      </section>
      {settings.role === "edit" && <details className="panel flashcard-resume"><summary>{t("Ustawienia powtórek", "Review settings")}</summary>
        <form className="catalog-form" key={profile.settings.timezone + "/" + profile.settings.daily_limit} onSubmit={event => {
          event.preventDefault();
          const fields = new FormData(event.currentTarget);
          void preferences(String(fields.get("timezone")).trim(), Number(fields.get("daily_limit")));
        }}>
          <label>{t("Strefa czasowa (IANA)", "Timezone (IANA)")}<input name="timezone" maxLength={80} required defaultValue={profile.settings.timezone} /></label>
          <label>{t("Dzienny limit nowych fiszek", "Daily new-card limit")}<input name="daily_limit" type="number" min="0" max="500" required defaultValue={profile.settings.daily_limit} /></label>
          <button disabled={busy || offline}>{t("Zapisz", "Save")}</button>
        </form></details>}
      {message && <p role="status">{message}</p>}
    </>}
  </>;
}

export function FlashcardSession({ settings, t, offline }: { settings: Settings; t: Translate; offline: boolean }) {
  const { id = "" } = useParams();
  const query = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [visible, setVisible] = useState(() => !document.hidden);
  const panel = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const pointer = useRef<{x: number; y: number} | null>(null);
  const swiped = useRef(false);
  const sending = useRef(false);
  const session = useQuery({ queryKey: [...rootKey, id], queryFn: () => api<Player>("flashcards/" + id),
    refetchInterval: result => result.state.data?.mode === "review" && !result.state.data?.card && !offline ? 2000 : false });
  const data = session.data;
  const revision = data?.revision;
  const send = useCallback(async (action: string, values: object = {}) => {
    if (offline || sending.current || revision === undefined) return;
    sending.current = true;
    setBusy(true); setMessage("");
    const key = [...rootKey, id];
    try {
      const result = await api<Player>("flashcards/" + id + "/action", { ...envelope(settings, revision), operation: { action, ...values } });
      query.setQueryData<Player>(key, previous => previous && previous.revision > result.revision ? previous : result);
    } catch {
      setMessage(t("Stan się zmienił lub zapis się nie udał. Odświeżono sesję.", "The session changed or could not be saved. Refreshed the session."));
      await query.invalidateQueries({ queryKey: key });
    } finally { sending.current = false; setBusy(false); }
  }, [id, offline, query, revision, settings, t]);
  const sendLatest = useRef(send);
  sendLatest.current = send;

  useEffect(() => {
    function visibility() {
      setVisible(!document.hidden);
      if (document.hidden) panel.current?.querySelectorAll("audio").forEach(audio => audio.pause());
    }
    document.addEventListener("visibilitychange", visibility);
    return () => document.removeEventListener("visibilitychange", visibility);
  }, []);

  useEffect(() => {
    if (data?.card) button.current?.focus({ preventScroll: true });
  }, [data?.card?.id, data?.flipped]);

  useEffect(() => {
    if (!data?.auto || !data.active || !data.card || !visible || offline) return;
    let timer: number;
    const advance = () => {
      if (document.hidden) return;
      const audio = Array.from(panel.current?.querySelectorAll("audio") ?? []);
      if (audio.some(clip => !clip.paused && !clip.ended) || sending.current) {
        timer = window.setTimeout(advance, 150);
      } else {
        void sendLatest.current(data.flipped ? "next" : "flip");
      }
    };
    timer = window.setTimeout(advance, 1000 * data.speed);
    return () => window.clearTimeout(timer);
  }, [data?.active, data?.auto, data?.card?.id, data?.flipped, data?.revision, data?.speed, visible, offline]);

  if (!data) return <p role={session.isError ? "alert" : "status"}>{session.isError ? t("Brak sesji fiszek.", "Flashcard session unavailable.") : t("Ładowanie…", "Loading…")}</p>;
  const card = data.card;
  const disabled = busy || offline || !data.active;
  const side = data.flipped ? "front" : "back";
  const media = card?.options?.media?.[side];
  const locale = settings.global.language === "pl" ? "pl-PL" : "en-GB";
  const date = (value: string) => new Date(value).toLocaleString(locale, { timeZone: data.timezone, dateStyle: "short", timeStyle: "short" });
  const due = (value: string) => {
    const seconds = Math.max(0, (Date.parse(value) - Date.parse(data.server_time)) / 1000);
    return seconds < 3600 && seconds > 0 ? t("za ", "in ") + Math.ceil(seconds / 60) + " min" : date(value);
  };
  const practice = "/learn?flashcards=" + encodeURIComponent(data.id);

  function keyboard(event: KeyboardEvent) {
    if (!data || disabled || event.repeat || event.altKey || event.ctrlKey || event.metaKey ||
        (event.target instanceof HTMLElement && (event.target.closest("input,textarea,select,audio,[contenteditable=true]")))) return;
    if (data.mode === "review" && card && (data.predictions[event.key])) {
      event.preventDefault(); void send("rate", { rating: Number(event.key) });
    } else if (data.mode === "sort" && card && ["ArrowRight", "ArrowLeft"].includes(event.key)) {
      event.preventDefault(); void send("sort", { outcome: event.key === "ArrowRight" ? "known" : "learning" });
    } else if (data.mode === "browse" && event.key === "ArrowRight" && card) {
      event.preventDefault(); void send("next");
    } else if (data.mode === "browse" && event.key === "ArrowLeft" && data.position > 0) {
      event.preventDefault(); void send("previous");
    }
  }

  return <section onKeyDown={keyboard}>
    <Link to="/flashcards">{t("← Sesje fiszek", "← Flashcard sessions")}</Link>
    <h1 id="page-title" tabIndex={-1}>{modeName(data.mode, t)}</h1>
    {message && <p role="alert">{message}</p>}
    {!data.active && <p role="status">{t("Ta sesja jest zamknięta. Otwórz bieżącą sesję z listy.", "This session is closed. Open the current session from the list.")}</p>}
    {data.mode === "review" ? <p>{t("Oceny w tej sesji", "Ratings in this session")}: {data.ratings} · {t("Nowe dziś", "New today")} {data.introduced}/{data.daily_limit}</p> :
      <p>{card ? Math.min(data.position + 1, data.total) : data.position} / {data.total}
        {data.mode === "sort" && " · " + t("Umiem", "Known") + " " + data.known + " · " + t("Jeszcze się uczę", "Still learning") + " " + data.learning}</p>}
    {card && <div className="flashcards" ref={panel}>
      <p className="muted">{data.flipped ? t("Pojęcie", "Term") : t("Definicja", "Definition")}
        {data.outcome && " · " + t("Samoocena", "Self-assessment") + ": " +
          (data.outcome === "known" ? t("Umiem", "Known") : t("Jeszcze się uczę", "Still learning"))}</p>
      <button ref={button} className="flashcard flashcard-player" data-side={side} disabled={offline || !data.active} aria-disabled={disabled}
        onPointerDown={event => {
          swiped.current = false; pointer.current = { x: event.clientX, y: event.clientY };
          if (!disabled && data.mode === "sort") event.currentTarget.setPointerCapture(event.pointerId);
        }}
        onPointerCancel={() => { pointer.current = null; }}
        onPointerUp={event => {
          const start = pointer.current;
          pointer.current = null;
          if (!start || data.mode !== "sort") return;
          const horizontal = event.clientX - start.x;
          if (Math.abs(horizontal) >= 55 && Math.abs(horizontal) >= 1.4 * Math.abs(event.clientY - start.y)) {
            swiped.current = true;
            void send("sort", { outcome: horizontal > 0 ? "known" : "learning" });
          }
        }}
        onClick={() => { if (!swiped.current) void send("flip"); swiped.current = false; }}
        aria-label={t("Odwróć fiszkę", "Flip the card")}>
        <span aria-live="polite"><span className="card-face" key={card.id + side}><Rich text={card[side] ?? ""} /></span></span>
      </button>
      {media?.image && <Picture key={card.id + side} media={media} t={t} />}
      <CardAudio key={card.id + side} card={{ ...card, front: card.front ?? "" }} side={side} t={t}
        settings={settings} autoplay={data.auto && visible} />
    </div>}
    <div className="form-actions flashcard-actions">
      {data.mode === "browse" && <>
        <button disabled={disabled || data.position === 0} onClick={() => void send("previous")}>{t("Poprzednia", "Previous")}</button>
        <button disabled={disabled || !card} onClick={() => void send("next")}>{t("Następna", "Next")}</button>
        <button disabled={disabled} onClick={() => void send("shuffle")}>{t("Tasuj", "Shuffle")}</button>
        <button disabled={disabled || !card} aria-pressed={data.auto_running} onClick={() => void send("auto", { enabled: !data.auto_running })}>
          {data.auto_running ? t("Zatrzymaj automat", "Stop autoplay") : t("Włącz automat", "Start autoplay")}</button>
        <label>{t("Sekundy na stronę", "Seconds per side")} <select value={data.speed} disabled={disabled}
          onChange={event => void send("speed", { speed: Number(event.target.value) })}>
          {[1, 2, 3, 5, 8, 10, 15, 20, 30].map(speed => <option key={speed}>{speed}</option>)}
        </select></label>
        {!card && <button disabled={disabled} onClick={() => void send("restart")}>{t("Przeglądaj od nowa", "Browse again")}</button>}
      </>}
      {data.mode === "sort" && (card ? <>
        <button disabled={disabled} onClick={() => void send("sort", { outcome: "learning" })}>{t("← Jeszcze się uczę", "← Still learning")}</button>
        <button className="primary" disabled={disabled} onClick={() => void send("sort", { outcome: "known" })}>{t("Umiem →", "Known →")}</button>
      </> : <>
        <strong>{t("Runda zakończona.", "Round finished.")}</strong>
        <button disabled={disabled || data.learning === 0} onClick={() => void send("hard-only")}>{t("Tylko trudne", "Difficult only")}</button>
        <button disabled={disabled} onClick={() => void send("restart")}>{t("Cały zakres", "Full scope")}</button>
        <Link to={practice}>{t("Przejdź do Ucz się", "Go to Learn")}</Link>
      </>)}
      {data.mode === "review" && card && (data.flipped ? Object.keys(data.predictions).length ? ratings.map(([rating, pl, en]) =>
        <button key={rating} className={rating === 3 ? "primary" : undefined} disabled={disabled}
          onClick={() => void send("rate", { rating })}>{rating} · {t(pl, en)} · {due(data.predictions[String(rating)])}</button>)
        : <button disabled={disabled} onClick={() => void send("forecast")}>{t("Odśwież prognozę", "Refresh forecast")}</button>
        : <span>{t("Odsłoń fiszkę, aby wystawić ocenę.", "Reveal the card to rate it.")}</span>)}
      {data.mode === "review" && !card && <>
        <span role="status">{data.next_due ? t("Następny termin ", "Next due ") + date(data.next_due) : t("Brak zaplanowanych powtórek.", "No reviews scheduled.")}</span>
        <button disabled={disabled} onClick={() => void send("browse")}>{t("Przeglądaj bez zmiany terminów", "Browse without rescheduling")}</button>
      </>}
      <button disabled={disabled || !data.can_undo} onClick={() => void send("undo")}>{t("Cofnij", "Undo")}</button>
    </div>
  </section>;
}
