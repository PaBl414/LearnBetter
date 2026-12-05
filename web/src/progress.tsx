import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import { api, envelope, type Settings } from "./api";
import { DirectionSelect, StudyGoals, type Direction, type SetItem } from "./goals";
import type { Translate } from "./i18n";

type Status = "new" | "learning" | "known";
type Gap = "new" | "independent" | "written" | "recognition" | "done";
type Item = { id: string; set_id: string; set: string; term: string; state: Status; directions: Partial<Record<"front" | "back", Gap>>;
  starred: boolean; attempts: number; errors: number };
type Event = { at: string; day: string; prompt: string; direction: "front" | "back" | "legacy";
  mode: string; correct: boolean; helped: boolean; current: boolean; session: string };
type Report = { cards: Item[]; counts: Partial<Record<Status, number>>; current_streak: number; best_streak: number;
  history: Event[]; today: string; timezone: string; activity_seconds: number; day_streak: number;
  calendar: { day: string; attempts: number; seconds: number }[];
  achievements: Record<"first_attempt" | "first_mastery" | "three_days" | "ten_mastered", boolean> };
type ResetKind = "round" | "path" | "fsrs" | "history";
type Reset = { kind: ResetKind; filters: { set_id: string | null }; session: string | null };
type ResetPreview = { kind: ResetKind; cards: number; affected: number; token: string };
type Learning = { id: string; mode: "learn" | "write" | "dictation"; round: number; phase: string };

const states = ["new", "learning", "known"] as const;
const statusName = (status: Status, t: Translate) =>
  ({ new: t("Nierozpoczęte", "New"), learning: t("W nauce", "Learning"), known: t("Opanowane", "Mastered") })[status];
const gapName = (gap: Gap, t: Translate) => ({ new: t("Brak ocenionej próby", "No scored attempt"),
  independent: t("Brakuje samodzielnych poprawnych prób", "Needs independent correct answers"),
  written: t("Brakuje poprawnej próby pisemnej", "Needs a correct written answer"),
  recognition: t("Opanowano rozpoznawanie", "Recognition mastered"), done: t("Opanowane", "Mastered") })[gap];
const directionName = (direction: string, t: Translate) => direction === "front" ? t("Pojęcie", "Term") :
  direction === "back" ? t("Definicja", "Definition") : t("Starsza próba", "Legacy attempt");
const modeName = (mode: string, t: Translate) => ({ learn: t("Ucz się", "Learn"), write: t("Pisanie", "Writing"),
  dictation: t("Dyktando", "Dictation"), exam: t("Test", "Test"), questions: t("Ćwiczenia", "Exercises") })[mode] ?? mode;
const resetName = (kind: ResetKind, t: Translate) => ({ round: t("Runda nauki", "Learning round"), path: t("Ścieżka nauki", "Learning path"),
  fsrs: t("Terminy FSRS", "FSRS schedule"), history: t("Historia wyników", "Result history") })[kind];

function Calendar({ report, t }: { report: Report; t: Translate }) {
  const first = report.calendar[0]?.day;
  const pad = first ? (new Date(first + "T12:00:00Z").getUTCDay() + 6) % 7 : 0;
  return <section className="panel study-calendar">
    <h2>{t("Kalendarz aktywności", "Activity calendar")}</h2>
    <p>{t("Ostatnie 90 dni", "Last 90 days")} · {report.timezone}</p>
    <ol aria-label={t("Liczba ocenionych prób według dni", "Scored attempts per day")}>
      {Array.from({ length: pad }, (_, index) => <li aria-hidden="true" key={"pad-" + index} />)}
      {report.calendar.map(day => {
        const label = day.day + " · " + day.attempts + " " + t("prób", "attempts") + ", " + Math.floor(day.seconds / 60) + " min";
        const level = day.attempts >= 10 ? 3 : day.attempts >= 4 ? 2 : day.attempts || day.seconds ? 1 : 0;
        return <li key={day.day} data-level={level} data-today={day.day === report.today || undefined}
          aria-label={label} title={label}>{day.attempts || "·"}</li>;
      })}
    </ol>
    <p>{t("Seria dni", "Day streak")} · {report.day_streak} · {t("Łączny aktywny czas nauki", "Total active study time")} · {
      Math.floor(report.activity_seconds / 60)} min</p>
  </section>;
}

function ResetControls({ settings, scope, offline, t }: { settings: Settings; scope: string; offline: boolean; t: Translate }) {
  const query = useQueryClient();
  const [kind, setKind] = useState<ResetKind>("path");
  const [session, setSession] = useState("");
  const [preview, setPreview] = useState<ResetPreview>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const recent = useQuery({ queryKey: ["study", "learning", "recent"], queryFn: () => api<Learning[]>("learning"),
    enabled: kind === "round" });
  const data: Reset = { kind, filters: { set_id: kind === "round" ? null : scope || null }, session: kind === "round" ? session : null };
  const descriptions = {
    round: t("Zaczyna bieżącą rundę od pierwszego pytania.", "Restarts the current round at the first question."),
    path: t("Otwiera nową ścieżkę opanowania w tym zakresie. Dotychczasowe wyniki pozostają w historii.",
      "Starts a fresh mastery path for this scope. Existing scores stay in history."),
    fsrs: t("Zeruje harmonogram powtórek dla wybranego zakresu.", "Clears the review schedule for this scope."),
    history: t("Czyści historię wyników na pulpicie postępów w tym zakresie.", "Clears the result timeline for this scope."),
  };
  async function inspect() {
    setBusy(true); setNotice("");
    try { setPreview(await api<ResetPreview>("progress/reset/preview", data)); }
    catch { setNotice(t("Nie można przygotować resetu dla tego zakresu.", "Could not prepare reset for this scope.")); }
    finally { setBusy(false); }
  }
  async function apply() {
    if (!preview || !window.confirm(t("Potwierdzić reset po utworzeniu kopii?", "Confirm reset after creating a recovery backup?"))) return;
    setBusy(true); setNotice("");
    try {
      const result = await api<{ backup: string }>("progress/reset", { ...envelope(settings), reset: data, token: preview.token });
      setNotice(t("Zapisano punkt przywracania", "Recovery point saved") + " · " + result.backup);
      setPreview(undefined);
      await query.invalidateQueries({ queryKey: ["study"] });
    } catch { setNotice(t("Reset się nie udał. Przygotuj ponownie podgląd.", "Reset failed. Prepare a new preview.")); setPreview(undefined); }
    finally { setBusy(false); }
  }
  return <details className="panel catalog-form">
    <summary>{t("Reset danych nauki", "Reset study data")}</summary>
    <label>{t("Co zresetować", "Reset target")}<select value={kind} onChange={event => {
      setKind(event.target.value as ResetKind); setPreview(undefined); setNotice("");
    }}>
      {(["round", "path", "fsrs", "history"] as const).map(item => <option key={item} value={item}>{resetName(item, t)}</option>)}
    </select></label>
    {kind === "round" && <label>{t("Sesja", "Session")}<select value={session} onChange={event => {
      setSession(event.target.value); setPreview(undefined); setNotice("");
    }}><option value="">{t("Wybierz rundę", "Choose a round")}</option>
      {recent.data?.filter(item => item.phase !== "complete").map(item => <option key={item.id} value={item.id}>
        {modeName(item.mode, t)} · {t("runda", "round")} {item.round}</option>)}</select></label>}
    <p>{descriptions[kind]}</p>
    <div className="form-actions"><button disabled={busy || offline || (kind === "round" && !session)} onClick={() => void inspect()}>
      {t("Sprawdź zakres resetu", "Preview reset scope")}</button>
      {preview && <button className="danger" disabled={busy || offline} onClick={() => void apply()}>{t("Utwórz kopię i zresetuj", "Back up and reset")}</button>}</div>
    {preview && <p role="status">{t("Karty w zakresie", "Cards in scope")} · {preview.cards} · {t("Pozycje do resetu", "Items affected")} · {preview.affected}</p>}
    {notice && <p role="status">{notice}</p>}
  </details>;
}

function CardProgress({ data, settings, offline, t }: { data: Report; settings: Settings; offline: boolean; t: Translate }) {
  const query = useQueryClient();
  const [text, setText] = useState("");
  const [state, setState] = useState("");
  const [difficult, setDifficult] = useState(false);
  const [starred, setStarred] = useState(false);
  const [limit, setLimit] = useState(50);
  const [selected, setSelected] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(false);
  const visible = data.cards.filter(card => (state === "" || card.state === state) && (!difficult || card.errors > 0) &&
    (!starred || card.starred) && (card.term + " " + card.set).toLocaleLowerCase().includes(text.trim().toLocaleLowerCase()));
  const chosen = selected.filter(id => visible.some(card => card.id === id));
  async function changeStars(star: boolean) {
    setBusy(true); setError(false);
    try {
      for (let index = 0; index < chosen.length; index += 500) {
        await api("progress/stars", { ...envelope(settings), ids: chosen.slice(index, index + 500), starred: star });
      }
      setSelected([]);
    } catch { setError(true); }
    finally {
      await Promise.all([query.invalidateQueries({ queryKey: ["study", "progress"] }), query.invalidateQueries({ queryKey: ["library"] })]);
      setBusy(false);
    }
  }
  return <section className="panel catalog-form">
    <h2>{t("Pojęcia", "Terms")}</h2>
    <div className="form-actions">
      <label>{t("Szukaj pojęcia", "Find term")}<input type="search" value={text} onChange={event => setText(event.target.value)} /></label>
      <label>{t("Stan", "Status")}<select value={state} onChange={event => setState(event.target.value)}>
        <option value="">{t("Dowolny", "Any")}</option>
        {states.map(item => <option key={item} value={item}>{statusName(item, t)}</option>)}</select></label>
      <label><input type="checkbox" checked={difficult} onChange={event => setDifficult(event.target.checked)} /> {t("Tylko trudne", "Difficult only")}</label>
      <label><input type="checkbox" checked={starred} onChange={event => setStarred(event.target.checked)} /> {t("Tylko z gwiazdką", "Starred only")}</label>
    </div>
    {!!chosen.length && <div className="form-actions">
      <button disabled={busy || offline} onClick={() => void changeStars(true)}>{t("Dodaj gwiazdki", "Add stars")} · {chosen.length}</button>
      <button disabled={busy || offline} onClick={() => void changeStars(false)}>{t("Usuń gwiazdki", "Remove stars")} · {chosen.length}</button>
    </div>}
    {error && <p role="alert">{t("Nie udało się zapisać wszystkich gwiazdek.", "Could not save all stars.")}</p>}
    <ul className="study-card-list">{visible.slice(0, limit).map(card => <li key={card.id}>
      <div>
        <label><input type="checkbox" checked={selected.includes(card.id)} onChange={event =>
          setSelected(event.target.checked ? [...selected, card.id] : selected.filter(id => id !== card.id))} /> {card.term}</label>
        {card.starred && <span aria-label={t("Z gwiazdką", "Starred")}> ★</span>}
        <span className="muted"> · <Link to={"/material/" + card.set_id}>{card.set}</Link></span>
      </div>
      <div><strong>{statusName(card.state, t)}</strong> · {t("Błędy w ostatnich próbach", "Errors in recent attempts")} {card.errors}/{card.attempts}</div>
      <small>{Object.entries(card.directions).map(([side, gap]) => directionName(side, t) + " · " + gapName(gap, t)).join(" | ")}</small>
    </li>)}</ul>
    {!visible.length && <p>{t("Brak pojęć dla tych filtrów.", "No terms match these filters.")}</p>}
    {visible.length > limit && <button onClick={() => setLimit(limit + 50)}>{t("Pokaż więcej", "Show more")}</button>}
  </section>;
}

export function ProgressPage({ settings, offline, t }: { settings: Settings; offline: boolean; t: Translate }) {
  const [params, setParams] = useSearchParams();
  const tab = params.get("tab") ?? "overview";
  const [scope, setScope] = useState(params.get("set") ?? "");
  const [direction, setDirection] = useState<Direction>("both");
  const options = new URLSearchParams({ direction });
  if (scope) options.set("set_id", scope);
  const catalog = useQuery({ queryKey: ["library", "progress-catalog"], queryFn: () => api<{ items: SetItem[] }>("catalog") });
  const report = useQuery({ queryKey: ["study", "progress", scope, direction],
    queryFn: () => api<Report>("progress?" + options.toString()), enabled: tab !== "plan", refetchInterval: 30_000 });
  const sets = catalog.data?.items.filter(item => item.kind === "set" && item.card_count > 0) ?? [];
  const data = report.data;
  function show(next: string) {
    const values = new URLSearchParams(params);
    values.set("tab", next);
    setParams(values);
  }
  return <>
    <h1 id="page-title" tabIndex={-1}>{t("Postępy i cele", "Progress and goals")}</h1>
    <nav className="form-actions study-tabs" aria-label={t("Widoki postępów", "Progress views")}>
      {([["overview", t("Postępy", "Progress")], ["plan", t("Plan nauki", "Study plan")],
        ["history", t("Historia", "History")]] as const).map(([value, name]) =>
        <button key={value} aria-pressed={tab === value} onClick={() => show(value)}>{name}</button>)}
    </nav>
    {tab === "plan" ? <StudyGoals settings={settings} t={t} offline={offline} sets={sets} params={params} /> : <>
      <div className="form-actions">
        <label>{t("Zestaw", "Set")}<select value={scope} onChange={event => setScope(event.target.value)}>
          <option value="">{t("Wszystkie aktywne zestawy", "All active sets")}</option>
          {scope && !sets.some(set => set.id === scope) && <option value={scope}>{t("Bieżący zestaw", "Current set")}</option>}
          {sets.map(set => <option key={set.id} value={set.id}>{set.title}</option>)}
        </select></label>
        <DirectionSelect value={direction} change={setDirection} t={t} />
      </div>
      {report.isPending && <p role="status">{t("Ładowanie postępów…", "Loading progress…")}</p>}
      {report.isError && <p role="alert">{t("Nie można odczytać postępów.", "Could not load progress.")}</p>}
      {data && (tab === "history" ? <>
        <Calendar report={data} t={t} />
        <section className="panel">
          <div className="title-row"><h2>{t("Historia wyników", "Result history")}</h2>
            <a href={"/api/v1/progress/history.csv?" + options.toString()}>{t("Eksport CSV", "CSV export")}</a></div>
          <ul className="study-card-list">{data.history.map((item, index) => <li key={item.at + index}>
            <strong>{item.prompt}</strong> · {directionName(item.direction, t)} · {item.correct ? t("Poprawna", "Correct") : t("Błąd", "Incorrect")}
            {item.helped && " · " + t("Z pomocą", "With help")}{!item.current && " · " + t("Starsza wersja karty", "Older card version")}
            <div className="muted">{item.day} · <Link to={(item.mode === "exam" ? "/exam/" :
              item.mode === "questions" ? "/exercise/" : "/learn/") + item.session}>{modeName(item.mode, t)}</Link></div>
          </li>)}</ul>
          {!data.history.length && <p>{t("Brak ocenionych prób w tym zakresie.", "No scored attempts in this scope.")}</p>}
        </section>
      </> : <>
        <ul className="study-totals">{states.map(state => <li className="panel" key={state}>
          <strong>{data.counts[state] ?? 0}</strong> {statusName(state, t)}</li>)}</ul>
        {!(settings.local.hide_streak ?? settings.global.hide_streak) && <p>{t("Bieżąca seria poprawnych odpowiedzi", "Current correct-answer streak")}
          {" · "}{data.current_streak} · {t("Najlepsza", "Best")} {data.best_streak}</p>}
        <CardProgress key={scope + "/" + direction} data={data} settings={settings} offline={offline} t={t} />
        <section className="panel">
          <h2>{t("Osiągnięcia", "Achievements")}</h2>
          <ul>{([
            ["first_attempt", t("Pierwsza oceniona próba", "First scored attempt")],
            ["first_mastery", t("Pierwsze opanowane pojęcie", "First mastered term")],
            ["three_days", t("Trzy dni nauki z rzędu", "Three consecutive study days")],
            ["ten_mastered", t("Dziesięć opanowanych pojęć", "Ten mastered terms")],
          ] as const).map(([id, name]) => <li key={id}>{name} · {data.achievements[id] ? t("Zdobyte", "Earned") : t("Przed Tobą", "Upcoming")}</li>)}</ul>
        </section>
        {settings.role === "edit" && <ResetControls key={scope} settings={settings} scope={scope} offline={offline} t={t} />}
      </>)}
    </>}
  </>;
}
