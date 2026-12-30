import { useConfirm } from "./accessibility";
import { MistakesPanel, ResetUndo } from "./studyCoach";
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import { api, envelope, hasFeature, refreshInterval, useConnectionHealth, type Settings } from "./api";
import { DirectionSelect, StudyGoals, type Direction, type SetItem } from "./goals";
import type { Translate } from "./i18n";

type Status = "new" | "learning" | "known";
type Gap = "new" | "independent" | "written" | "recognition" | "done";
type Item = { id: string; set_id: string; set: string; term: string; state: Status; directions: Partial<Record<"front" | "back", Gap>>;
  starred: boolean; attempts: number; errors: number };
type Event = { at: string; day: string; prompt: string; direction: "front" | "back" | "legacy";
  mode: string; correct: boolean; helped: boolean; current: boolean; session: string };
type Report = { refresh_after_ms?:number; cards: Item[]; counts: Partial<Record<Status, number>>; current_streak: number; best_streak: number;
  history: Event[]; today: string; timezone: string; activity_seconds: number; day_streak: number;
  calendar: { day: string; attempts: number; seconds: number }[];
  achievements: Record<"first_attempt" | "first_mastery" | "three_days" | "ten_mastered", boolean> };
type ResetKind = "round" | "path" | "fsrs" | "history" | "image_recall";
type Reset = { kind: ResetKind; filters: { set_id: string | null }; session: string | null };
type ResetPreview = { kind: ResetKind; cards: number; affected: number; token: string; contrast_checks?: number; regions?: number };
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
const modeName = (mode: string, t: Translate) => ({ lesson:t("Lekcja","Lesson"), "lesson-check":t("Sprawdzenie po lekcji","Post-lesson check"), learn: t("Ucz się", "Learn"), write: t("Pisanie", "Writing"),
  dictation: t("Dyktando", "Dictation"), exam: t("Test", "Test"), questions: t("Ćwiczenia", "Exercises") })[mode] ?? mode;
const resetName = (kind: ResetKind, t: Translate) => ({ round: t("Runda nauki", "Learning round"), path: t("Ścieżka nauki", "Learning path"),
  fsrs: t("Terminy FSRS", "FSRS schedule"), image_recall: t("Wyniki nauki z obrazów", "Image recall results"), history: t("Historia wyników", "Result history") })[kind];

function Calendar({ report, t, settings }: { report: Report; t: Translate; settings:Settings }) {
  const [picked,setPicked]=useState(report.today);
  const items=report.calendar;
  const index=Math.max(0,items.findIndex(day=>day.day===picked));
  const selected=items[index];
  const first=items[0]?.day;
  const pad=first?(new Date(first+"T12:00:00Z").getUTCDay()+6)%7:0;
  const week=Math.floor((index+pad)/7);
  const weeks=Math.ceil((items.length+pad)/7);
  const hideTime=settings.local.hide_time??settings.global.hide_time;
  const hideStreak=settings.local.hide_streak??settings.global.hide_streak;
  const format=(day:string,options:Intl.DateTimeFormatOptions)=>new Date(day+"T12:00:00Z").toLocaleDateString(settings.global.language,{...options,timeZone:"UTC"});
  const label=(day:Report["calendar"][number])=>day.day+" · "+day.attempts+" "+t("prób","attempts")+(hideTime?"":" · "+Math.floor(day.seconds/60)+" min");
  const level=(day:Report["calendar"][number])=>day.attempts>=10?3:day.attempts>=4?2:day.attempts||(!hideTime&&day.seconds)?1:0;
  const weekdays=Array.from({length:7},(_,i)=>format("2026-01-"+String(5+i).padStart(2,"0"),{weekday:"short"}));
  function select(index:number,focus=false){
    const day=items[Math.max(0,Math.min(items.length-1,index))];if(!day)return;
    setPicked(day.day);
    if(focus)requestAnimationFrame(()=>document.getElementById("calendar-day-"+day.day)?.focus());
  }
  return <section className="panel study-calendar">
    <h2>{t("Kalendarz aktywności", "Activity calendar")}</h2>
    <p>{t("Ostatnie 90 dni", "Last 90 days")} · {report.timezone}</p>
    <div className="calendar-desktop">
      <div className="calendar-months" style={{gridTemplateColumns:"repeat("+Math.max(1,weeks)+",minmax(0,1fr))"}}>
        {Array.from({length:weeks},(_,i)=>{const days=items.slice(Math.max(0,i*7-pad),Math.max(0,(i+1)*7-pad));const month=days.find(day=>day.day.endsWith("-01"))??(i===0?days[0]:undefined);return <span key={i}>{month?format(month.day,{month:"short"}):""}</span>;})}
      </div>
      <div className="calendar-grid-wrap">
        <div className="calendar-weekdays" aria-hidden="true">{weekdays.map(day=><span key={day}>{day}</span>)}</div>
        <ol aria-label={t("Liczba ocenionych prób według dni", "Scored attempts per day")}>
          {Array.from({length:pad},(_,i)=><li aria-hidden="true" key={"pad-"+i}/>)}
          {items.map((day,i)=><li key={day.day} data-level={level(day)} data-today={day.day===report.today||undefined} data-selected={i===index||undefined}>
            <button type="button" id={"calendar-day-"+day.day} tabIndex={i===index?0:-1} aria-pressed={i===index} aria-label={label(day)} title={label(day)}
              onClick={()=>select(i)} onKeyDown={event=>{const step=({ArrowUp:-1,ArrowDown:1,ArrowLeft:-7,ArrowRight:7} as Record<string,number>)[event.key];if(step!==undefined){event.preventDefault();select(i+step,true);}}}>{day.attempts||"·"}</button>
          </li>)}
        </ol>
      </div>
    </div>
    <div className="calendar-mobile">
      <div className="form-actions"><button disabled={week===0} onClick={()=>select(index-7)}>{t("Poprzedni tydzień","Previous week")}</button><button disabled={week>=weeks-1} onClick={()=>select(index+7)}>{t("Następny tydzień","Next week")}</button></div>
      {weekdays.map((weekday,i)=>{const j=week*7+i-pad,day=items[j];return day?<button key={i} data-level={level(day)} data-selected={j===index||undefined} data-today={day.day===report.today||undefined} aria-pressed={j===index} onClick={()=>select(j)}><span>{format(day.day,{weekday:"short",day:"numeric",month:"short"})}</span><strong>{day.attempts} {t("prób","attempts")}</strong></button>:<div key={i} className="muted">{weekday} · —</div>;})}
    </div>
    <div className="calendar-legend"><span data-level="0">0</span><span data-level="1">{t("1–3 lub aktywność","1–3 or activity")}</span><span data-level="2">4–9</span><span data-level="3">10+</span><span>{t("Próby dziennie","Attempts per day")}</span></div>
    {selected&&<p className="calendar-details" role="status"><strong>{format(selected.day,{dateStyle:"full"})}</strong> · {selected.attempts} {t("prób","attempts")}{!hideTime&&" · "+Math.floor(selected.seconds/60)+" min"}</p>}
    {!hideStreak&&<p>{t("Seria dni","Day streak")} · {report.day_streak}</p>}{!hideTime&&<p>{t("Łączny aktywny czas nauki","Total active study time")} · {Math.floor(report.activity_seconds/60)} min</p>}
  </section>;
}

function ResetControls({ settings, scope, offline, t }: { settings: Settings; scope: string; offline: boolean; t: Translate }) {
  const confirm=useConfirm();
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
    image_recall: t("Czyści wyniki poszczególnych obszarów obrazów z wybranego zakresu.", "Clears region results for the selected images."),
    history: t("Czyści historię wyników na pulpicie postępów w tym zakresie.", "Clears the result timeline for this scope."),
  };
  async function inspect() {
    setBusy(true); setNotice("");
    try { setPreview(await api<ResetPreview>("progress/reset/preview", data)); }
    catch { setNotice(t("Nie można przygotować resetu dla tego zakresu.", "Could not prepare reset for this scope.")); }
    finally { setBusy(false); }
  }
  async function apply() {
    if (!preview || !await confirm.ask({title:t("Potwierdź reset","Confirm reset"),consequence:descriptions[kind]+" "+preview.affected+" "+t("pozycji. Powstanie kopia odzyskiwania.","items. A recovery backup will be created.")+(preview.contrast_checks ? " "+t("Reset przerwie sprawdzenia par i zachowa wskazówki. Robocze odpowiedzi zostaną usunięte także po cofnięciu resetu.","Reset interrupts pair checks and keeps memory notes. Draft answers remain discarded after undo.") : ""),accept:t("Utwórz kopię i zresetuj","Back up and reset"),cancel:t("Anuluj","Cancel")})) return;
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
    <summary>{t("Reset danych nauki", "Reset study data")}</summary>{confirm.dialog}
    <label>{t("Co zresetować", "Reset target")}<select value={kind} onChange={event => {
      setKind(event.target.value as ResetKind); setPreview(undefined); setNotice("");
    }}>
      {(["round", "path", "fsrs", "history", "image_recall"] as const)
        .filter(item => item !== "image_recall" || hasFeature(settings.capabilities, item)).map(item => <option key={item} value={item}>{resetName(item, t)}</option>)}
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
    {preview?.regions !== undefined && <p>{t("Obszary obrazu z wynikami", "Image regions with results")} · {preview.regions}</p>}
    {!!preview?.contrast_checks&&<p>{t("Sprawdzenia par do przerwania","Pair checks to interrupt")} · {preview.contrast_checks}</p>}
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
  const [historyCard,setHistoryCard]=useState<string>();const [historyPage,setHistoryPage]=useState(1);
  const history=useQuery({queryKey:["study","card-history",historyCard,historyPage],enabled:!!historyCard,queryFn:()=>api<{page:number;total:number;material:string;items:{at:string;direction:string;source:string;correct:boolean;current:boolean;helped:boolean;corrected:boolean;answer:unknown;model:string}[]}>("progress/cards/"+historyCard+"/history?page="+historyPage)});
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
      <button id={"history-"+card.id} aria-expanded={historyCard===card.id} onClick={()=>{setHistoryCard(historyCard===card.id?undefined:card.id);setHistoryPage(1);}}>{t("Historia fiszki","Card history")}</button>
      {historyCard===card.id&&<section className="panel"><h3>{t("Historia fiszki","Card history")}</h3>
        {history.isPending&&<p role="status">{t("Ładowanie","Loading")}</p>}{history.isError&&<button onClick={()=>void history.refetch()}>{t("Ponów","Retry")}</button>}
        {history.data&&<><p>{history.data.total} {t("prób","attempts")}</p>{history.data.items.map((item,index)=><details key={item.at+index}><summary>{new Date(item.at).toLocaleString()} · {directionName(item.direction,t)} · {modeName(item.source,t)} · {item.correct?t("Poprawna","Correct"):t("Błędna","Incorrect")} {!item.current&&t(" · Poprzednia wersja"," · Previous revision")} {item.helped&&t(" · Pomoc"," · Help")} {item.corrected&&t(" · Korekta"," · Corrected")}</summary><p>{t("Odpowiedź","Answer")}: {typeof item.answer==="string"?item.answer:JSON.stringify(item.answer)}</p><p>{t("Wzorzec","Model")}: {item.model}</p></details>)}
        <div className="form-actions"><button disabled={history.data.page===1} onClick={()=>setHistoryPage(history.data!.page-1)}>←</button><span>{history.data.page} / {Math.max(1,Math.ceil(history.data.total/20))}</span><button disabled={history.data.page*20>=history.data.total} onClick={()=>setHistoryPage(history.data!.page+1)}>→</button>{settings.role==="edit"&&<Link to={"/edit/"+history.data.material+"#card-"+card.id}>{t("Edytuj fiszkę","Edit card")}</Link>}</div></>}
        <button onClick={()=>{setHistoryCard(undefined);requestAnimationFrame(()=>document.getElementById("history-"+card.id)?.focus());}}>{t("Zamknij","Close")}</button></section>}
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
  const connected=useConnectionHealth();
  const report = useQuery({ queryKey: ["study", "progress", scope, direction],
    queryFn: () => api<Report>("progress?" + options.toString()), enabled: tab !== "plan" && tab !== "mistakes", refetchInterval: query=>refreshInterval(connected,query.state.data,30000),refetchOnWindowFocus:"always" });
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
        ["history", t("Historia", "History")], ["mistakes", t("Błędy", "Mistakes")]] as const).map(([value, name]) =>
        <button key={value} aria-pressed={tab === value} onClick={() => show(value)}>{name}</button>)}
    </nav>
    {tab === "plan" ? <StudyGoals settings={settings} t={t} offline={offline} sets={sets} params={params} /> : <>
      <div className="form-actions">
        <label>{t("Zestaw", "Set")}<select value={scope} onChange={event => setScope(event.target.value)}>
          <option value="">{t("Wszystkie aktywne zestawy", "All active sets")}</option>
          {scope && !sets.some(set => set.id === scope) && <option value={scope}>{t("Bieżący zestaw", "Current set")}</option>}
          {sets.map(set => <option key={set.id} value={set.id}>{set.title}</option>)}
        </select></label>
        {tab !== "mistakes" && <DirectionSelect value={direction} change={setDirection} t={t} />}
      </div>
      {tab === "mistakes" && <MistakesPanel settings={settings} scope={scope} offline={offline} t={t} />}
      {tab !== "mistakes" && report.isPending && <p role="status">{t("Ładowanie postępów…", "Loading progress…")}</p>}
      {report.isError && <p role="alert">{t("Nie można odczytać postępów.", "Could not load progress.")}</p>}
      {tab !== "mistakes" && data && (tab === "history" ? <>
        <Calendar report={data} t={t} settings={settings} />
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
        {settings.role === "edit" && <><ResetControls key={scope} settings={settings} scope={scope} offline={offline} t={t} />
          <ResetUndo settings={settings} offline={offline} t={t} /></>}
      </>)}
    </>}
  </>;
}
