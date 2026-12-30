import { lazy, Suspense, useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link,useNavigate } from "react-router-dom";
import { api, envelope, hasFeature, refreshInterval, useConnectionHealth, type Settings } from "./api";
import type { Translate } from "./i18n";
import { Status } from "./pageStatus";
import { useCapacity, type Profile } from "./capacity/api";
import CapacityGoalRule from "./capacity/CapacityGoalRule";

const CapacityProfile = lazy(() => import("./capacity/CapacityProfile"));
const CapacityWeek = lazy(() => import("./capacity/CapacityWeek"));

export type Direction = "front" | "back" | "both";
export type SetItem = { id: string; title: string; kind: string; card_count: number };
type Filters = { set_id?: string | null; flashcard_id?: string | null; folder_id?: string | null; tag_id?: string | null;
  stars?: boolean; errors?: boolean };
type Goal = { title: string; filters: Filters; direction: Direction; deadline: string; weekdays: number[]; days_off: string[];
  minutes: number; reminder: boolean };
type Schedule = { remaining: number; available_days: number; learning_days: number; review_day: string | null;
  daily_cards: number; capacity: number; seconds_per_card: number; median_based: boolean; overload: boolean;
  excess_cards: number; today_available: boolean; today_completed: number; today_planned: number;
  missing_days: number | null; missing_minutes: number; proposed_deadline: string | null;
  days: { day: string; cards: number; minutes: number; review: boolean }[] };
type Saved = Goal & { id: string; revision: number; plan: Schedule };
type Reminders = { reminder_time: string; quiet_start: string; quiet_end: string };
type Listing = { refresh_after_ms?:number; items: Saved[]; settings: Reminders; today: string; timezone: string; unique_remaining: number; unique_today: number };

export function DirectionSelect({ value, change, t }: { value: Direction; change: (item: Direction) => void; t: Translate }) {
  return <label>{t("Kierunek", "Direction")}<select value={value} onChange={event => change(event.target.value as Direction)}>
    <option value="both">{t("Oba kierunki", "Both directions")}</option>
    <option value="front">{t("Odpowiadam pojęciem", "Answer with the term")}</option>
    <option value="back">{t("Odpowiadam definicją", "Answer with the definition")}</option>
  </select></label>;
}

function fromSearch(params: URLSearchParams): Goal {
  const direction = params.get("direction");
  return { title: "", filters: { set_id: params.get("set"), folder_id: params.get("folder"), tag_id: params.get("tag"),
    flashcard_id: params.get("flashcards"), stars: params.get("stars") === "1", errors: params.get("errors") === "1" },
    direction: direction === "front" || direction === "back" ? direction : "both",
    deadline: params.get("deadline") ?? "", weekdays: [0, 1, 2, 3, 4], days_off: [], minutes: 25, reminder: true };
}

export function learnPath(goal: Pick<Goal, "filters" | "direction" | "deadline">) {
  const params = new URLSearchParams({ goal: "deadline", deadline: goal.deadline, direction: goal.direction });
  if (goal.filters.set_id) params.set("set", goal.filters.set_id);
  if (goal.filters.flashcard_id) params.set("flashcards", goal.filters.flashcard_id);
  if (goal.filters.folder_id) params.set("folder", goal.filters.folder_id);
  if (goal.filters.tag_id) params.set("tag", goal.filters.tag_id);
  if (goal.filters.stars) params.set("stars", "1");
  if (goal.filters.errors) params.set("errors", "1");
  return "/learn?" + params.toString();
}

function GoalForm({ initial, sets, t, busy, onSave }: {
  initial: Goal; sets: SetItem[]; t: Translate; busy: boolean; onSave: (goal: Goal) => Promise<void>;
}) {
  const [values, setValues] = useState(initial);
  const [preview,setPreview]=useState<{before:Schedule|null;after:Schedule}>();const [previewError,setPreviewError]=useState(false);
  useEffect(()=>{setPreview(undefined);setPreviewError(false);if(!values.title.trim()||!values.deadline||!values.weekdays.length||values.minutes<1||values.minutes>720||busy)return;let active=true;const timer=window.setTimeout(()=>{const {title,filters,direction,deadline,weekdays,days_off,minutes,reminder}=values;void api<{before:Schedule|null;after:Schedule}>("progress/goals/preview",{goal:{title,filters,direction,deadline,weekdays,days_off,minutes,reminder},ident:"id" in initial?(initial as Saved).id:null}).then(result=>{if(active)setPreview(result);},()=>{if(active)setPreviewError(true);});},350);return()=>{active=false;window.clearTimeout(timer);};},[values,initial,busy]);
  const [dayOff, setDayOff] = useState("");
  const scoped = Boolean(values.filters.folder_id || values.filters.tag_id || values.filters.flashcard_id ||
    values.filters.stars || values.filters.errors);
  const weekdays = [t("Pon", "Mon"), t("Wt", "Tue"), t("Śr", "Wed"), t("Czw", "Thu"), t("Pt", "Fri"), t("Sob", "Sat"), t("Nd", "Sun")];
  return <form className="catalog-form" onSubmit={event => { event.preventDefault(); void onSave(values); }}>
    <fieldset className="learning-options" disabled={busy}>
      <legend>{t("Termin i dni nauki", "Deadline and study days")}</legend>
      <label>{t("Nazwa celu", "Goal name")}<input value={values.title} required maxLength={120}
        onChange={event => setValues({ ...values, title: event.target.value })} /></label>
      <label>{t("Zakres", "Scope")}<select value={scoped ? "current" : values.filters.set_id ?? ""}
        onChange={event => setValues({ ...values, filters: { set_id: event.target.value || null } })}>
        <option value="">{t("Wszystkie aktywne zestawy", "All active sets")}</option>
        {scoped && <option value="current">{t("Zakres z sesji nauki", "Scope from learning session")}</option>}
        {!scoped && values.filters.set_id && !sets.some(set => set.id === values.filters.set_id) &&
          <option value={values.filters.set_id}>{t("Bieżący zestaw", "Current set")}</option>}
        {sets.map(set => <option key={set.id} value={set.id}>{set.title}</option>)}
      </select></label>
      <DirectionSelect value={values.direction} change={direction => setValues({ ...values, direction })} t={t} />
      <label>{t("Data sprawdzianu", "Test date")}<input type="date" required value={values.deadline}
        onChange={event => setValues({ ...values, deadline: event.target.value })} /></label>
      <fieldset className="study-weekdays"><legend>{t("Dni przeznaczone na naukę", "Available study days")}</legend>
        {weekdays.map((day, index) => <label key={day}><input type="checkbox" checked={values.weekdays.includes(index)}
          onChange={event => setValues({ ...values, weekdays: event.target.checked ? [...values.weekdays, index] :
            values.weekdays.filter(value => value !== index) })} /> {day}</label>)}
      </fieldset>
      <div className="form-actions">
        <label>{t("Dodatkowy dzień wolny", "Additional day off")}<input type="date" value={dayOff}
          onChange={event => setDayOff(event.target.value)} /></label>
        <button type="button" disabled={!dayOff || values.days_off.includes(dayOff)} onClick={() => {
          setValues({ ...values, days_off: [...values.days_off, dayOff].sort() }); setDayOff("");
        }}>{t("Dodaj dzień wolny", "Add day off")}</button>
      </div>
      {!!values.days_off.length && <ul>{values.days_off.map(day => <li key={day}>{day}{" "}
        <button type="button" aria-label={t("Usuń dzień wolny", "Remove day off") + " " + day}
          onClick={() => setValues({ ...values, days_off: values.days_off.filter(value => value !== day) })}>{t("Usuń", "Remove")}</button></li>)}</ul>}
      <label>{t("Minuty dziennie", "Minutes per day")}<input required type="number" min={1} max={720} value={values.minutes || ""}
        onChange={event => setValues({ ...values, minutes: Number(event.target.value) })} /></label>
      <label><input type="checkbox" checked={values.reminder} onChange={event => setValues({ ...values, reminder: event.target.checked })} />
        {" "}{t("Przypominaj w dni nauki", "Remind me on study days")}</label>
      <button className="primary" disabled={!values.weekdays.length}>{t("Zapisz cel", "Save goal")}</button>
      {previewError&&<p role="alert">{t("Nie można przygotować planu. Sprawdź zakres i dni.","Cannot prepare the plan. Check scope and days.")}</p>}
      {preview&&<section aria-live="polite"><h3>{t("Podgląd zmiany","Change preview")}</h3>{preview.before&&<p>{t("Dotychczas","Before")}: {preview.before.learning_days} {t("dni","days")} · {preview.before.missing_minutes} {t("brakujących minut","missing minutes")}</p>}<p>{t("Po zmianie","After")}: {preview.after.learning_days} {t("dni","days")} · {preview.after.days.reduce((sum,day)=>sum+day.minutes,0)} min ({t("widoczne dni planu","visible plan days")}) · {preview.after.missing_minutes} {t("brakujących minut","missing minutes")}</p>{!preview.after.available_days&&<p>{t("Brak dostępnych dni przed terminem.","No available days before deadline.")}</p>}{preview.after.proposed_deadline&&<p>{t("Proponowany termin","Feasible deadline")}: {preview.after.proposed_deadline}</p>}</section>}
    </fieldset>
  </form>;
}

function ReminderForm({ settings, busy, save, t }: { settings: Reminders; busy: boolean; save: (value: Reminders) => Promise<void>; t: Translate }) {
  const [draft, setDraft] = useState(settings);
  return <form className="catalog-form" onSubmit={event => { event.preventDefault(); void save(draft); }}>
    <fieldset className="learning-options" disabled={busy}>
      <legend>{t("Przypomnienia i godziny ciszy", "Reminders and quiet hours")}</legend>
      {([["reminder_time", t("Godzina przypomnienia", "Reminder time")], ["quiet_start", t("Początek ciszy", "Quiet hours start")],
        ["quiet_end", t("Koniec ciszy", "Quiet hours end")]] as const).map(([field, label]) => <label key={field}>{label}
          <input type="time" required value={draft[field]} onChange={event => setDraft({ ...draft, [field]: event.target.value })} /></label>)}
      <button>{t("Zapisz przypomnienia", "Save reminders")}</button>
    </fieldset>
  </form>;
}

function GoalCard({ item, today, t, disabled, edit, remove, replan, settings, capacity }: { item: Saved; today: string; t: Translate;
  disabled: boolean; edit: () => void; remove: () => void; replan: (deadline: string) => void; settings: Settings; capacity?: Profile }) {
  const plan = item.plan;
  const [showReady,setShowReady]=useState(false);const [message,setMessage]=useState("");const [practicing,setPracticing]=useState(false);const navigate=useNavigate();
  const ready=useQuery({queryKey:["study","readiness",item.id,item.revision],enabled:showReady,queryFn:()=>api<{missing:number;errors:number;written:number;other:number;missing_front:number;missing_back:number;last_at:string|null}>("progress/goals/"+item.id+"/readiness")});
  async function practice(direction:"front"|"back"){setPracticing(true);setMessage("");try{const result=await api<{origin:string}>("progress/goals/"+item.id+"/missing",{...envelope(settings),direction});navigate("/flashcards?"+new URLSearchParams({origin:result.origin,answer:direction,mistakes:"1"}));}catch{setMessage(t("Nie można przygotować zakresu.","Could not prepare scope."));}finally{setPracticing(false);}}
  const current = plan.days.find(day => day.day === today);
  const shared = capacity?.projection;
  const goal = shared?.goals[item.id];
  const blocks = shared?.days[0]?.blocks.filter(block => block.goal_ids.includes(item.id)) ?? [];
  return <article className="panel goal-card">
    <h3>{item.title}</h3>
    <p>{t("Do", "Due")} {item.deadline} · {t("Pozostało", "Remaining")} {plan.remaining} · {t("Budżet", "Budget")} {item.minutes} min/{t("dzień", "day")}</p>
    {capacity && <CapacityGoalRule id={item.id} profile={capacity} settings={settings} disabled={disabled} t={t} />}
    {shared ? <>
      {goal && <p>{t("Dzisiejsze bloki dla celu", "Today's blocks for this goal")} · {blocks.length}
        {" · " + t("Współdzielone pytania", "Shared questions")} · {blocks.reduce((value, block) => value + block.shared_count, 0)}</p>}
      {!!goal?.unplaced && <p>{t("Pozycje poza planem", "Items left out")} · {goal.unplaced}</p>}
    </> : <>
    {current ? <p><strong>{current.review ? t("Dziś powtórka błędów", "Review mistakes today") :
      t("Dziś do nauki", "Study today") + " · " + current.cards + " · " + current.minutes + " min"}</strong></p> :
      <p>{plan.available_days ? t("Dziś dzień wolny", "Rest day today") : t("Brak dni nauki do terminu", "No study days before the deadline")}</p>}
    {plan.overload && <p className="study-overload" role="status">{t("Budżet nie wystarcza na pozostałe karty", "The budget cannot cover the remaining cards")} · {plan.excess_cards}</p>}
    <p>{t("Dziś wykonano z planu", "Done today")} · {plan.today_completed}/{plan.today_planned}</p>
    {plan.overload && <p>{t("Brakuje minut", "Missing minutes")} · {plan.missing_minutes}
      {plan.missing_days !== null && " · " + t("Dodatkowe dni nauki", "Extra study days") + " " + plan.missing_days}</p>}
    {plan.proposed_deadline && <button disabled={disabled} onClick={() => replan(plan.proposed_deadline!)}>
      {t("Przyjmij nowy termin", "Accept new deadline")} · {plan.proposed_deadline}</button>}
    <p>{t("Szacowany czas na pojęcie", "Estimated time per term")} · {plan.seconds_per_card} s ({plan.median_based ?
      t("mediana", "median") : t("wartość startowa", "starting estimate")})</p>
    {!!plan.days.length && <details>
      <summary>{t("Rozkład nauki", "Study schedule")}</summary>
      <ul className="goal-days">{plan.days.map(day => <li key={day.day}>{day.day} · {day.review ?
        t("Powtórka błędów", "Review mistakes") : day.cards + " · " + day.minutes + " min"}</li>)}</ul>
      {plan.review_day && !plan.days.some(day => day.review) && <p>{t("Powtórka błędów", "Review mistakes")} · {plan.review_day}</p>}
    </details>}
    </>}
    <details onToggle={event=>setShowReady(event.currentTarget.open)}><summary>{t("Gotowość do sprawdzianu","Test readiness")}</summary>
    {ready.isError&&<p role="alert">{t("Nie można odczytać gotowości","Could not load readiness")}</p>}
    {ready.data&&<><ul><li>{t("Jeszcze nie sprawdzono","Not checked yet")}: {ready.data.missing}</li><li>{t("Otwarte błędy","Open mistakes")}: {ready.data.errors}</li><li>{t("Poprawne odtworzenie pisemne","Correct written recall")}: {ready.data.written}</li><li>{t("Pozostałe próby","Other attempts")}: {ready.data.other}</li></ul><p>{t("Liczby dotyczą kierunków, nie przewidywanej oceny.","Counts refer to directions, not a predicted grade.")} {ready.data.last_at&&new Date(ready.data.last_at).toLocaleString()}</p>
    {(["front","back"] as const).map(side=>ready.data![`missing_${side}`]>0&&<button key={side} disabled={disabled||practicing} onClick={()=>void practice(side)}>{t("Przejrzyj niesprawdzone","Review unchecked")} · {side==="front"?t("Pojęcia","Terms"):t("Definicje","Definitions")} ({ready.data![`missing_${side}`]})</button>)}{message&&<p role="alert">{message}</p>}</>}
    </details>
    <div className="form-actions">
      <Link to={"/learn?tab=lesson&goals="+item.id}>{t("Ułóż lekcję","Plan a lesson")}</Link><Link className="primary" to={learnPath(item)}>{t("Ucz się według celu", "Study for this goal")}</Link>
      <a href={"/api/v1/progress/goals/" + item.id + "/calendar.ics"}>{t("Pobierz kalendarz ICS", "Download ICS calendar")}</a>
      <button disabled={disabled} onClick={edit}>{t("Edytuj cel", "Edit goal")}</button>
      <button disabled={disabled} onClick={remove}>{t("Usuń cel", "Delete goal")}</button>
    </div>
  </article>;
}

type Timer = { mode: "focus" | "break"; focus: number; break: number; left: number; end: number | null };
const timerDefault: Timer = { mode: "focus", focus: 25, break: 5, left: 25 * 60_000, end: null };
function readTimer(key: string) {
  try { return (JSON.parse(localStorage.getItem(key) ?? "null") as Timer | null) ?? timerDefault; }
  catch { return timerDefault; }
}

function Pomodoro({ id, t }: { id: string; t: Translate }) {
  const key = "lernbetter.pomodoro." + id;
  const [timer, setTimer] = useState(() => readTimer(key));
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    try { localStorage.setItem(key, JSON.stringify(timer)); } catch { /* Timer still works for the open page. */ }
    if (timer.end === null) return;
    const handle = window.setInterval(() => {
      const current = Date.now();
      setNow(current);
      if (current >= timer.end!) {
        const mode = timer.mode === "focus" ? "break" : "focus";
        setTimer({ ...timer, mode, left: timer[mode] * 60_000, end: null });
      }
    }, 250);
    return () => window.clearInterval(handle);
  }, [key, timer]);
  const left = Math.max(0, timer.end === null ? timer.left : timer.end - now);
  const seconds = Math.ceil(left / 1000);
  function changeDuration(field: "focus" | "break", input: string) {
    const value = Number(input);
    if (!Number.isInteger(value) || value < 1 || value > 180) return;
    setTimer({ ...timer, [field]: value, left: timer.mode === field ? value * 60_000 : timer.left });
  }
  return <section className="panel catalog-form">
    <h2>Pomodoro</h2>
    <div className="form-actions">
      <label>{t("Nauka (min)", "Focus (min)")}<input type="number" min={1} max={180} value={timer.focus} disabled={timer.end !== null}
        onChange={event => changeDuration("focus", event.target.value)} /></label>
      <label>{t("Przerwa (min)", "Break (min)")}<input type="number" min={1} max={180} value={timer.break} disabled={timer.end !== null}
        onChange={event => changeDuration("break", event.target.value)} /></label>
    </div>
    <p role="status">{timer.mode === "focus" ? t("Nauka", "Focus") : t("Przerwa", "Break")}</p>
    <output className="study-timer" aria-live="off">{Math.floor(seconds / 60)}:{String(seconds % 60).padStart(2, "0")}</output>
    <div className="form-actions">
      <button className="primary" onClick={() => {
        const current = Date.now(); setNow(current);
        setTimer(timer.end === null ? { ...timer, end: current + timer.left } :
          { ...timer, end: null, left: Math.max(0, timer.end - current) });
      }}>{timer.end === null ? t("Uruchom", "Start") : t("Wstrzymaj", "Pause")}</button>
      <button onClick={() => setTimer({ ...timer, mode: "focus", end: null, left: timer.focus * 60_000 })}>{t("Od nowa", "Reset")}</button>
    </div>
  </section>;
}

export function StudyGoals({ settings, t, offline, sets, params }: {
  settings: Settings; t: Translate; offline: boolean; sets: SetItem[]; params: URLSearchParams;
}) {
  const key = ["study", "goals"];
  const store = useQueryClient();
  const connected=useConnectionHealth();
  const capacityAvailable = hasFeature(settings.capabilities, "study_capacity");
  const capacity = useCapacity(capacityAvailable);
  const listing = useQuery({ queryKey: key, queryFn: () => api<Listing>("progress/goals"), refetchInterval:query=>refreshInterval(connected,query.state.data,30000),refetchOnWindowFocus:"always" });
  const week = useQuery({queryKey:["study","week"],enabled: !capacity.data?.projection,queryFn:()=>api<{day:string;minutes:number;reviews:number;overdue:number}[]>("progress/week"),refetchInterval:refreshInterval(connected,listing.data,30000),refetchOnWindowFocus:"always"});
  const [editing, setEditing] = useState<Saved | "new" | null>(params.has("deadline") ? "new" : null);
  const [working, setWorking] = useState(false);
  const [message, setMessage] = useState("");
  const disabled = working || offline;
  async function send(path: string, value: object, version = 0, close = false) {
    setWorking(true); setMessage("");
    try {
      await api("progress/" + path, { ...envelope(settings, version), ...value });
      if (close) setEditing(null);
      await store.invalidateQueries({ queryKey: key });
      if (capacityAvailable) void store.invalidateQueries({ queryKey: ["study", "capacity"] });
      setMessage(t("Zapisano.", "Saved."));
    } catch { setMessage(t("Zapis się nie udał. Sprawdź zakres i spróbuj ponownie.", "Could not save. Check the scope and try again.")); }
    finally { setWorking(false); }
  }
  return <>
    {capacity.data?.projection ? <Suspense fallback={<Status t={t} />}>
      <CapacityWeek profile={capacity.data} settings={settings} offline={offline} t={t} />
    </Suspense> : <section className="panel"><h2>{t("Najbliższe 7 dni","Next 7 days")}</h2><p>{t("Minuty to suma planów celów. Powtórki to aktualnie znane terminy FSRS.","Minutes sum goal plans. Reviews show currently known FSRS due dates.")}</p>
    {week.isError&&<button onClick={()=>void week.refetch()}>{t("Ponów odczyt","Retry loading")}</button>}
    {week.data&&<><div className="week-bars" aria-hidden="true">{week.data.map(day=><div key={day.day}><span>{day.day.slice(5)}</span><meter min={0} max={Math.max(1,...week.data!.map(item=>item.minutes))} value={day.minutes}/></div>)}</div><table><thead><tr><th>{t("Dzień","Day")}</th><th>{t("Minuty","Minutes")}</th><th>{t("Powtórki","Reviews")}</th><th>{t("Zaległe","Overdue")}</th></tr></thead><tbody>{week.data.map(day=><tr key={day.day}><td>{day.day}</td><td>{day.minutes}</td><td>{day.reviews}</td><td>{day.overdue}</td></tr>)}</tbody></table></>}
    </section>}
    <section className="panel catalog-form">
      <div className="title-row"><h2>{t("Cele nauki", "Study goals")}</h2>
        <button disabled={disabled} onClick={() => setEditing("new")}>{t("Dodaj cel", "Add goal")}</button></div>
      {capacityAvailable && <Suspense fallback={<Status t={t} />}>
        <CapacityProfile settings={settings} t={t} offline={offline} goals={listing.data} editToday={params.get("capacity") === "less"} />
      </Suspense>}
      {message && <p role="status">{message}</p>}
      {listing.isError && <p role="alert">{t("Brak dostępu do planu.", "Could not load the plan.")}</p>}
      {editing && <GoalForm key={editing === "new" ? "new" : editing.id}
        initial={editing === "new" ? fromSearch(params) : editing} t={t} sets={sets} busy={disabled}
        onSave={goal => send(editing === "new" ? "goals" : "goals/" + editing.id,
          { goal: { title: goal.title, filters: goal.filters, direction: goal.direction, deadline: goal.deadline,
            weekdays: goal.weekdays, days_off: goal.days_off, minutes: goal.minutes, reminder: goal.reminder } },
          editing === "new" ? 0 : editing.revision, true)} />}
      {editing && <button onClick={() => setEditing(null)}>{t("Anuluj", "Cancel")}</button>}
      {listing.data && !!listing.data.items.length && <p>{t("Unikalne fiszki we wszystkich celach", "Distinct cards across all goals")} · {
        t("pozostało", "remaining")} {listing.data.unique_remaining} · {t("dziś wykonano", "done today")} {listing.data.unique_today}</p>}
      {listing.data?.items.map(item => <GoalCard key={item.id} item={item} today={listing.data.today} t={t} disabled={disabled} settings={settings} capacity={capacity.data}
        edit={() => setEditing(item)}
        replan={deadline => {
          if (window.confirm(t("Zapisać zaproponowany termin?", "Save the suggested deadline?"))) {
            const { title, filters, direction, weekdays, days_off, minutes, reminder } = item;
            void send("goals/" + item.id, { goal: { title, filters, direction, deadline, weekdays, days_off, minutes, reminder } }, item.revision);
          }
        }} remove={() => {
          if (window.confirm(t("Usunąć ten cel i jego przypomnienia?", "Delete this goal and its reminders?"))) {
            void send("goals/" + item.id + "/remove", {}, item.revision, true);
          }
        }} />)}
      {listing.data?.items.length === 0 && !editing && <p>{t("Brak zaplanowanych celów.", "No study goals yet.")}</p>}
    </section>
    {listing.data && <section className="panel">
      <h2>{t("Przypomnienia", "Reminders")}</h2>
      <p>{listing.data.timezone}</p>
      <ReminderForm key={JSON.stringify(listing.data.settings)} settings={listing.data.settings} t={t} busy={disabled}
        save={values => send("reminders", { settings: values })} />
    </section>}
    <Pomodoro id={settings.installation_id} t={t} />
  </>;
}
