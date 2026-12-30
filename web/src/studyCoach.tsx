import { Icon } from "./navigation";
import { Status, RefreshIndicator } from "./pageStatus";
import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate } from "react-router-dom";
import { api, canRetryCommand, envelope, hasFeature, refreshInterval, useConnectionHealth, type Settings } from "./api";
import { pairLink, type PairSummary } from "./contrast/types";
import type { Translate } from "./i18n";
import { learnPath } from "./goals";
import CapacityStart from "./capacity/CapacityStart";
import type { Block } from "./capacity/api";

type Agenda = { refresh_after_ms?:number; today: string; timezone: string; due: number; has_cards: boolean;
  goal: (Parameters<typeof learnPath>[0] & { title: string; today_planned: number; today_completed: number; today_minutes: number }) | null;
  pending: Resume | null; resumable: Resume[]; contrast_due?: number;
  capacity?: { revision: number; resumable_id: string | null; missed_day: boolean; block: Block | null;
    unplaced: number; goals: Record<string, string> } };
type Resume = { lesson_kind?:string; id: string; mode: string; at: string; deadline_ms: number | null; scope_title?: string | null };
const resumePath = (pending: Resume) => (pending.mode === "flashcards" ? "/flashcards/" : pending.mode === "exam" ? "/exam/"
    : pending.mode === "questions" ? "/exercise/" : "/learn/") + pending.id;
type Attempt = { source: string; day: string; given: unknown; model: string };
type Mistake = { id: string; material_id: string; front: string; version: number; direction: "front" | "back";
  current: boolean; sources: string[]; latest: Attempt; recent_errors: Attempt[]; recovery?: number; status?: string };
type ConfusionPair = { set_id: string; direction: Mistake["direction"]; count: number;
  cards: { id: string; revision: number; label: string }[] };
type Evidence = { refresh_after_ms?:number; items: Mistake[]; difficult: Mistake[]; confusion_pairs?: ConfusionPair[];
  contrast_pairs?: PairSummary[]; total: number; page: number; directions: Mistake["direction"][] };
type UndoPoint = { id: string; kind: string; created_at: string; with_cards: number };

export function TodayStudy({ t, onCreate, onImport, settings, offline }: {
  t: Translate; onCreate?: () => void; onImport?: () => void; settings: Settings; offline: boolean;
}) {
  const connected=useConnectionHealth();
  const agenda = useQuery({ queryKey: ["study", "today"], queryFn: () => api<Agenda>("progress/today"),
    refetchInterval: query=>refreshInterval(connected,query.state.data,30000),refetchOnWindowFocus:"always" });
  const data = agenda.data;
  const capacity = data?.capacity;
  const exam = data?.pending?.mode === "exam" && data.pending.deadline_ms !== null ? data.pending : null;
  const pending = exam ?? (capacity ? data?.resumable.find(item => item.id === capacity.resumable_id) :
    data?.resumable.find(item => item.lesson_kind === "lesson") ?? data?.pending);
  const others=data?.resumable.filter(i=>i.id!==pending?.id)??[];
  const resume = pending && resumePath(pending);
  const goal=data?.goal;
  const hideTime = settings.local.hide_time ?? settings.global.hide_time;
  const summary = !data ? null : pending ? t("Wróć do rozpoczętej sesji", "Continue your current session")+(pending.scope_title?" · "+pending.scope_title:"") :
    capacity?.block ? (capacity.missed_day ? t("Plan od dzisiaj", "Plan from today") : t("Następny blok", "Next block")) +
      " · " + capacity.block.planned_questions + " " + t("pytań", "questions") +
      (hideTime ? "" : " · " + capacity.block.minutes + " min") + (capacity.block.shared_count ?
        " · " + capacity.block.shared_count + " " + t("wspólnych", "shared") : "") +
      (capacity.block.goal_ids.length ? " · " + capacity.block.goal_ids.map(id => capacity.goals[id]).filter(Boolean).join(", ") : "") :
    capacity && data.has_cards ? t("Plan od dzisiaj", "Plan from today") :
    !data.has_cards ? t("Przykład: stolica Polski → Warszawa", "Example: capital of Poland → Warsaw") :
    data.due>0 ? t("Fiszki do powtórki", "Cards due for review")+" · "+data.due :
    goal ? goal.title+" · "+goal.today_completed+"/"+goal.today_planned+" · "+goal.today_minutes+" min" :
    t("Krótka sesja na dziś", "A short session for today");
  return <>
    <header className="home-hero daily-study" aria-busy={agenda.isFetching}>
      <div className="hero-content">
        <h1 id="page-title" tabIndex={-1}>{t("Dzisiaj", "Today")}</h1>
        <RefreshIndicator t={t} active={agenda.isFetching&&!!data}/>
        {summary&&<p className="hero-summary">{summary}</p>}
        <div className="form-actions hero-actions">
          {!data ? agenda.isError ? <><p role="alert">{t("Nie udało się odczytać planu.", "Could not load the study plan.")}</p>
            <button className="primary" onClick={()=>void agenda.refetch()}>{t("Spróbuj ponownie", "Try again")}</button></> :
            <Status t={t} variant="day"/> :
          pending&&resume ? <Link className="primary" to={resume}>{pending.lesson_kind==="lesson"?t("Wznów lekcję","Resume lesson"):pending.mode==="exam"?t("Wznów test", "Resume exam"):t("Wznów", "Resume")+" · "+sourceLabel(pending.mode,t)}</Link> :
          !data.has_cards ? onImport&&onCreate ? <><button className="primary" onClick={onImport}>{t("Wklej fiszki", "Paste flashcards")}</button><button className="hero-secondary" onClick={onCreate}>{t("Utwórz pusty zestaw", "Create an empty set")}</button></> :
            <p>{t("Poproś właściciela o dodanie fiszek.", "Ask the owner to add flashcards.")}</p> :
          capacity?.block ? <CapacityStart block={capacity.block} resumable={capacity.resumable_id}
            revision={capacity.revision} settings={settings} offline={offline} t={t} /> :
          capacity ? <Link className="primary" to="/progress?tab=plan">{t("Zobacz wspólny plan", "View the shared plan")}</Link> :
          data.due>0 ? <Link className="primary" to="/flashcards?review=1">{t("Powtórki", "Reviews")} ({data.due})</Link> :
          goal ? <Link className="primary" to={learnPath(goal)}>{t("Ucz się według celu", "Study for this goal")}</Link> :
            <Link className="primary" to="/learn?minutes=5">{t("Ucz się 5 minut", "Study for 5 minutes")}</Link>}
          {capacity && <>
            <Link to="/progress?tab=plan&capacity=less">{t("Dzisiaj mam mniej czasu", "I have less time today")}</Link>
            {!!capacity.unplaced && <Link to="/progress?tab=plan#capacity-shortfall">{t("Zobacz, czego może zabraknąć", "See what might not fit")}</Link>}
            {!!data?.due && <Link to="/flashcards?review=1">{t("Powtórki FSRS", "FSRS reviews")} ({data.due})</Link>}
          </>}
          {data?.has_cards&&<Link to="/learn?tab=lesson">{pending?.lesson_kind==="lesson"?t("Ułóż inną","Plan another"):t("Ułóż lekcję","Plan a lesson")}</Link>}
          {!!data?.contrast_due&&<Link to="/progress/contrast?tab=due">{t("Sprawdź mylone pojęcia","Check confused concepts")} ({data.contrast_due})</Link>}
          <Link to="/library" className="hero-link">{t("Biblioteka", "Library")}<Icon name="arrow"/></Link>
        </div>
      </div>
      <div className="hero-art" aria-hidden="true"><div className="hero-sheet hero-sheet-back"/><div className="hero-sheet hero-sheet-middle"/>
        <div className="hero-sheet hero-sheet-front"><Icon name="cards"/><i/><i/></div></div>
    </header>
    {!!others.length && <details className="panel recent-sessions"><summary>{t("Pozostałe sesje", "Other sessions")}</summary>
      <ul>{others.slice(0,3).map(item=><li key={item.id}><Link to={resumePath(item)}>{sourceLabel(item.lesson_kind==="check"?"lesson-check":item.lesson_kind==="lesson"?"lesson":item.mode,t)}{item.scope_title&&" · "+item.scope_title} · {new Date(item.at).toLocaleString()}</Link></li>)}</ul>
      <Link to="/progress?tab=history">{t("Historia", "History")}</Link>
    </details>}
  </>;
}

const sourceLabel = (name: string, t: Translate) => ({
  lesson:t("Lekcja","Lesson"), "lesson-check":t("Sprawdzenie po lekcji","Post-lesson check"),
  learn: t("Nauka", "Learn"), write: t("Pisanie", "Writing"), dictation: t("Dyktando", "Dictation"),
  flashcards: t("Fiszki", "Flashcards"),
  questions: t("Ćwiczenia", "Exercises"), exam: t("Test", "Test"), fsrs: t("Powtórki FSRS", "FSRS reviews"),
  blocks: t("Klocki", "Blocks"), gems: t("Klejnoty", "Gems"), orbit: t("Orbity", "Orbits"), offline: t("Offline", "Offline"),
} as Record<string, string>)[name] ?? name;

const answer = (value: unknown) => typeof value === "string" ? value : value == null ? "" : JSON.stringify(value);
const practicePath = (ids: string[], side: Mistake["direction"]) =>
  "/flashcards?answer=" + side + "&cards=" + encodeURIComponent([...new Set(ids)].slice(0, 100).join(","));

export function MistakesPanel({ t, settings, offline, scope = "", difficulties = false }: {
  t: Translate; settings: Settings; offline: boolean; scope?: string; difficulties?: boolean;
}) {
  const connected=useConnectionHealth();
  const [page, setPage] = useState(1);
  const [status, setStatus] = useState("open");
  const listing = difficulties ? "difficult" : "errors";
  const params = new URLSearchParams({list: listing, status, page: String(page), page_size: "25"});
  if (scope) params.set("set_id", scope);
  const query = useQuery({ queryKey: ["study", "mistakes", scope, listing, status, page], queryFn: () =>
    api<Evidence>("progress/mistakes?" + params), refetchInterval: query=>refreshInterval(connected,query.state.data,60000),refetchOnWindowFocus:"always" });
  useEffect(() => { setPage(1); }, [scope, status]);
  useEffect(() => { if (query.data && query.data.page !== page) setPage(query.data.page); }, [query.data, page]);
  const store = useQueryClient();
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const items = query.data?.items ?? [];
  const navigate = useNavigate();
  const attempt = useRef<{ key: string; command: ReturnType<typeof envelope> }>(undefined);
  const starting = useRef(false);
  async function practice(pair: Omit<ConfusionPair, "count">) {
    if (starting.current || offline) return;
    starting.current = true;
    setBusy(true);
    setNotice("");
    const payload = { set_id: pair.set_id, direction: pair.direction,
      cards: pair.cards.map(({ id, revision }) => ({ id, revision })) };
    const key = JSON.stringify(payload);
    const command = attempt.current?.key === key ? attempt.current.command : envelope(settings);
    attempt.current = { key, command };
    try {
      const session = await api<{ id: string }>("exercises/confusion", { ...command, ...payload });
      attempt.current = undefined;
      navigate("/exercise/" + session.id);
    } catch (error) {
      if (!canRetryCommand(error)) {
        attempt.current = undefined;
        void query.refetch();
      }
      setNotice(t("Nie udało się rozpocząć ćwiczenia tej pary.", "Could not start practice for this pair."));
    } finally {
      starting.current = false;
      setBusy(false);
    }
  }
  async function practiceAll(direction: Mistake["direction"]) {
    if (starting.current || offline) return;
    starting.current = true; setBusy(true); setNotice("");
    const payload = {set_id: scope || null, listing, status, direction};
    const key = JSON.stringify(payload);
    const command = attempt.current?.key === key ? attempt.current.command : envelope(settings);
    attempt.current = {key, command};
    try {
      const result = await api<{origin:string;direction:string}>("progress/mistakes/practice",{...command,...payload});
      attempt.current = undefined;
      navigate("/flashcards?" + new URLSearchParams({origin:result.origin,answer:result.direction,mistakes:"1"}));
    } catch (error) {
      if (!canRetryCommand(error)) attempt.current = undefined;
      setNotice(t("Nie udało się przygotować powtórki.","Could not prepare review."));
    } finally { starting.current = false; setBusy(false); }
  }
  if (difficulties && !items.length && !query.isPending) return null;
  return <section className="panel">
    <h2>{difficulties ? t("Fiszki sprawiające trudność", "Cards causing difficulty") : t("Błędy do powtórzenia", "Mistakes to revisit")}</h2>
    {!difficulties && <label>{t("Zakres błędów","Mistake status")} <select value={status} onChange={event => setStatus(event.target.value)}>
      <option value="open">{t("Do poprawy","To correct")}</option><option value="fixed">{t("Poprawione","Corrected")}</option><option value="history">{t("Historia","History")}</option>
    </select></label>}
    {!difficulties && hasFeature(settings.capabilities,"contrast_practice") && <section>
      <h3><Link to={"/progress/contrast"+(scope?"?set="+scope:"")}>{t("Mylone pojęcia", "Confused concepts")}</Link></h3>
      {!!query.data?.contrast_pairs?.length && <ul>{query.data.contrast_pairs.map(pair =>
        <li key={pairLink(pair)}><Link to={pairLink(pair)}>{pair.cards?.map(card => card.label).join(" / ") ?? pair.material}</Link>
          {!!pair.sessions && <> · {pair.sessions} {t("niezależne sesje z pomyłką", "independent sessions with mix-ups")}</>}
          {pair.cards && <div className="form-actions"><button disabled={busy || offline} onClick={() =>
            void practice({ set_id: pair.set_id, direction: pair.direction, cards: pair.cards! })}>{t("Szybkie ćwiczenie wyboru", "Quick multiple-choice practice")}</button></div>}
        </li>)}</ul>}
    </section>}
    {!difficulties && !!query.data?.confusion_pairs?.length && <section>
      <h3>{t("Mylone pojęcia", "Confused concepts")}</h3>
      <ul>{query.data.confusion_pairs.map(pair => <li key={pair.direction + pair.cards.map(card => card.id).join("/")}>
        <p>{pair.cards.map(card => card.label).join(" / ")} · {pair.count} {t("pomyłek", "mix-ups")}</p>
        <button disabled={busy || offline} onClick={() => void practice(pair)}>{t("Przećwicz tę parę", "Practice this pair")}</button>
      </li>)}</ul>
    </section>}
    {query.isPending && <p role="status">{t("Ładowanie…", "Loading…")}</p>}
    {query.isError && <p role="alert">{t("Nie udało się odczytać błędów.", "Could not load mistakes.")}</p>}
    {query.isSuccess && !items.length && <p>{t("Brak błędów w tym zakresie.", "No mistakes in this scope.")}</p>}
    {notice && <p role="status">{notice}</p>}
    <div className="form-actions">{(["front", "back"] as const).map(side => {
      if (!query.data?.directions?.includes(side)) return null;
      return <button key={side} disabled={busy || offline} onClick={() => void practiceAll(side)}>{t("Powtórz te fiszki", "Review these cards")} · {
        side === "front" ? t("odpowiedź z przodu", "answer on front") : t("odpowiedź z tyłu", "answer on back")}</button>;
    })}</div>
    <ul className="study-card-list">{items.map(item => <li key={item.id + "/" + item.direction + "/" + item.version}>
      <strong>{item.front}</strong> · {item.direction === "front" ? t("Odpowiedź z przodu", "Answer on front") : t("Odpowiedź z tyłu", "Answer on back")}
      <p>{item.sources.map(source => sourceLabel(source, t)).join(", ")} · {item.latest.day}</p>
      {item.current && <p>{t("Poprawa","Recovery")} · {item.recovery ?? 0}/2</p>}
      {!item.current && <p>{t("Błąd dotyczy starszej treści. Powtórz aktualną wersję.", "The mistake is from older content. Review the current version.")}</p>}
      {answer(item.latest.given) && <p>{t("Ostatnia odpowiedź", "Last answer")} · {answer(item.latest.given)}</p>}
      {item.latest.model && <p>{t("Wzorzec", "Model answer")} · {item.latest.model}</p>}
      {difficulties && <ul>{item.recent_errors.map((entry, index) => <li key={index}>
        {entry.day} · {sourceLabel(entry.source, t)}{answer(entry.given) && " · " + answer(entry.given)}
      </li>)}</ul>}
      <div className="form-actions">
        <Link to={practicePath([item.id], item.direction)}>{t("Powtórz fiszkę", "Review card")}</Link>
        {settings.role === "edit" && <Link to={"/edit/" + item.material_id + "#card-" + item.id + "-" + item.direction}>
          {t("Uprość lub dodaj wskazówkę", "Simplify or add a hint")}</Link>}
        {difficulties && <button disabled={offline || busy} onClick={async () => {
          setBusy(true); setNotice("");
          try {
            await api("progress/snooze", { ...envelope(settings), card: item.id, direction: item.direction, version: item.version });
            await store.invalidateQueries({ queryKey: ["study", "mistakes"] });
            setNotice(t("Odroczono na tydzień.", "Snoozed for one week."));
          } catch { setNotice(t("Nie udało się odroczyć.", "Could not snooze.")); }
          finally { setBusy(false); }
        }}>{t("Odłóż na tydzień", "Snooze for a week")}</button>}
      </div>
    </li>)}</ul>
    {!!query.data?.total && <div className="form-actions">
      <button disabled={page<=1} onClick={()=>setPage(value=>value-1)}>{t("Poprzednia","Previous")}</button>
      <span>{(query.data.page-1)*25+1}–{Math.min(query.data.page*25,query.data.total)} / {query.data.total}</span>
      <button disabled={page*25>=query.data.total} onClick={()=>setPage(value=>value+1)}>{t("Następna","Next")}</button>
    </div>}
  </section>;
}

export function ResetUndo({ t, settings, offline }: { t: Translate; settings: Settings; offline: boolean }) {
  const query = useQuery({ queryKey: ["study", "progress-undo"], queryFn: () => api<UndoPoint[]>("progress/reset/undo") });
  const store = useQueryClient();
  const [preview, setPreview] = useState<{ id: string; cards: number; token: string }>();
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const labels = { round: t("Runda", "Round"), path: t("Ścieżka nauki", "Learning path"),
    history: t("Historia", "History"), image_recall: t("Wyniki nauki z obrazów", "Image recall results"), fsrs: t("Terminy powtórek", "Review dates") } as Record<string, string>;
  async function perform(task: () => Promise<void>) {
    setBusy(true); setMessage("");
    try { await task(); }
    catch (error) {
      setPreview(undefined);
      setMessage(error instanceof Error && !/^\d+$/.test(error.message) ? error.message :
        t("Nie udało się odczytać punktu.", "Could not open the restore point."));
    } finally { setBusy(false); }
  }
  return <details className="panel">
    <summary>{t("Cofnij reset postępów", "Undo a progress reset")}</summary>
    {message && <p role="status">{message}</p>}
    {query.isSuccess && !query.data.length && <p>{t("Brak punktów do cofnięcia.", "No reset to undo.")}</p>}
    <ul>{query.data?.map(point => <li key={point.id}>
      {labels[point.kind] ?? point.kind} · {new Date(point.created_at).toLocaleString()} · {point.with_cards}
      <button disabled={busy || offline} onClick={() => void perform(async () => {
        setPreview(undefined);
        const info = await api<{ cards: number; token: string }>("progress/reset/undo/" + point.id);
        setPreview({ id: point.id, ...info });
      })}>{t("Sprawdź zakres", "Preview scope")}</button>
    </li>)}</ul>
    {preview && <p>{t("Przywrócone zostaną postępy z zakresu", "Progress will be restored for")} · {preview.cards}
      <button disabled={busy || offline} onClick={() => void perform(async () => {
        await api("progress/reset/undo/" + preview.id, { ...envelope(settings), token: preview.token });
        setPreview(undefined);
        await store.invalidateQueries({ queryKey: ["study"] });
        setMessage(t("Cofnięto reset.", "Reset undone."));
      })}>{t("Potwierdź cofnięcie", "Confirm undo")}</button></p>}
  </details>;
}
