import { LessonSetup, reasonExplanation } from "./lesson/LessonSetup";
import { LessonResult, type LessonInfo } from "./lesson/LessonResult";
import { HttpError } from "./api";
import { useSessionCommand } from "./sessionCommand";
import { useStudySound } from "./studySound";
import { RoundProgress, FeedbackHeading } from "./studyPresentation";
import { BusyIndicator, useDelayed } from "./pageStatus";
import { StudyUnavailable } from "./pageStatus";
import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useLocation, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api, canRetryCommand, envelope, errorMessage, type Settings } from "./api";
import { Rich } from "./cardMedia";
import { GradeExplanation, kinds, Respond, type Grade, type Question } from "./exercises";
import type { Translate } from "./i18n";
import { MeaningReview } from "./assistant";
import { SessionProfiles } from "./sessionProfiles";
import { markBatch } from "./setView/setStudy";
import { ReturnToSet } from "./setView/ReturnToSet";

type Mode = "learn" | "write" | "dictation";
type Goal = "quick" | "mastery" | "deadline";
type Option = {
  goal: Goal; familiarity: "new" | "good"; direction: "front" | "back" | "both";
  types: string[]; deadline: string | null;
  retry_later?: boolean;
};
type Phase = "question" | "feedback" | "round" | "complete";
type Recent = { lesson_kind?: "lesson"|"check"; id: string; mode: Mode; status: "paused" | "active" | "closed"; phase: Phase; round: number };
type Item = Question & { has_context: boolean; context?: string };
type Feedback = {
  grade: Grade; kind?: Question["type"]; model: string; copy_target: string; explanation: string; helped: boolean; copied: boolean;
  material: string; card_id?: string; answer_side?: "front" | "back"; mistakes: number; can_correct: boolean; streak: number;
};
type State = Recent & {
  lesson?: LessonInfo;
  budget?: { limit_ms: number; elapsed_ms: number; estimate: number } | null;
  revision: number; options: Option; position: number; round_size: number;
  filters: { set_id?: string | null; flashcard_id?: string | null; folder_id?: string | null; tag_id?: string | null; stars?: boolean; errors?: boolean };
  question: Item | null; feedback: Feedback | null; summary: Partial<Record<"new" | "correct" | "difficult" | "aided" | "independent" | "return", number>>;
  streak: number; deferred: number; unavailable: number; finished: number; total: number; recognition: boolean;
};
type Scope = { items: { id: string; title: string; kind: string; card_count: number }[];
  folders: { id: string; name: string }[]; tags: { id: string; name: string }[] };

const initial: Option = { goal: "mastery", familiarity: "new", direction: "front", types: ["choice", "written"], deadline: null };
const learningTypes = kinds.filter(([kind]) => !["match", "dictation", "open"].includes(kind));
const modeName = (mode: Mode, t: Translate) => ({ learn: t("Ucz się", "Learn"), write: t("Pisanie", "Writing"),
  dictation: t("Dyktando", "Dictation") })[mode];
const key = ["study", "learning"];

function Options({ data, mode, change, t }: { data: Option; mode: Mode; change: (data: Option) => void; t: Translate }) {
  return <>
    {mode === "learn" && <>
      <label>{t("Cel", "Goal")}<select value={data.goal} onChange={event => change({ ...data, goal: event.target.value as Goal })}>
        <option value="quick">{t("Szybka powtórka", "Quick review")}</option>
        <option value="mastery">{t("Opanowanie", "Mastery")}</option>
        <option value="deadline">{t("Do sprawdzianu", "Prepare for a test")}</option>
      </select></label>
      {data.goal === "deadline" && <label>{t("Data sprawdzianu", "Test date")}<input type="date" required
        value={data.deadline ?? ""} onChange={event => change({ ...data, deadline: event.target.value || null })} /></label>}
      <label>{t("Znajomość wstępna", "Prior knowledge")}<select value={data.familiarity}
        onChange={event => change({ ...data, familiarity: event.target.value as Option["familiarity"] })}>
        <option value="new">{t("Dopiero poznaję", "Just getting started")}</option>
        <option value="good">{t("Znam już dobrze", "Already familiar")}</option>
      </select></label>
      <fieldset className="learning-types"><legend>{t("Typy pytań", "Question types")}</legend>
        {learningTypes.map(([kind, pl, en]) => <label key={kind}><input type="checkbox" checked={data.types.includes(kind)}
          onChange={event => change({ ...data, types: event.target.checked ? [...data.types, kind] : data.types.filter(item => item !== kind) })} /> {t(pl, en)}</label>)}
      </fieldset>
      <label><input type="checkbox" checked={!!data.retry_later} onChange={event=>change({...data,retry_later:event.target.checked})}/>{t("Sprawdź błąd ponownie później","Retry mistakes later")}</label>
    </>}
    <label>{t("Kierunek", "Direction")}<select value={data.direction}
      onChange={event => change({ ...data, direction: event.target.value as Option["direction"] })}>
      <option value="front">{t("Odpowiadam pojęciem", "Answer with the term")}</option>
      <option value="back">{t("Odpowiadam definicją", "Answer with the definition")}</option>
      <option value="both">{t("Oba kierunki", "Both directions")}</option>
    </select></label>
  </>;
}

export function LearningSetup(props: { settings: Settings; t: Translate; offline: boolean }) {
  const [params]=useSearchParams();
  return params.get("tab")==="lesson"?<LessonSetup {...props}/>:<RegularLearningSetup {...props}/>;
}
function RegularLearningSetup({ settings, t, offline }: { settings: Settings; t: Translate; offline: boolean }) {
  const {state:routeState}=useLocation();
  const [params] = useSearchParams();
  const [mode, setMode] = useState<Mode>("learn");
  const [minutes, setMinutes] = useState(() => [5, 10, 20].includes(Number(params.get("minutes"))) ? Number(params.get("minutes")) : 0);
  const estimates = useQuery({ queryKey: ["study", "estimates"], queryFn: () => api<Record<string, number>>("learning/estimates") });
  const voices = useQuery({ queryKey: ["voices"], queryFn: () => api<Record<string, string[]>>("media/voices") });
  const [options, setOptions] = useState<Option>(() => {
    const direction = params.get("direction");
    const deadline = params.get("deadline");
    return { ...initial, direction: direction === "back" || direction === "both" ? direction : "front",
      goal: params.get("goal") === "deadline" && deadline ? "deadline" : initial.goal, deadline };
  });
  const [scope, setScope] = useState(() => {
    const match = ([["set", "set_id"], ["flashcards", "flashcard_id"], ["folder", "folder_id"], ["tag", "tag_id"]] as const)
      .find(([name]) => params.has(name));
    return match ? match[1] + ":" + params.get(match[0]) : "";
  });
  const [stars, setStars] = useState(params.get("stars") === "1");
  const [errors, setErrors] = useState(params.get("errors") === "1");
  const [busy, setBusy] = useState(false);
  const startLock = useRef(false);
  const [message, setMessage] = useState("");
  const query = useQueryClient();
  const navigate = useNavigate();
  const catalog = useQuery({ queryKey: ["library", "learning-scope"], queryFn: () => api<Scope>("catalog") });
  const recent = useQuery({ queryKey: [...key, "recent"], queryFn: () => api<Recent[]>("learning") });
  const items = catalog.data?.items.filter(item => item.kind === "set" && item.card_count > 0) ?? [];
  async function start() {
    if (startLock.current || offline) return;
    startLock.current=true;
    setBusy(true); setMessage("");
    const [field, value] = scope.split(":");
    const filters = { stars, errors, ...(value ? { [field]: value } : {}) };
    try {
      const selectedOptions = mode === "learn" ? options : { ...initial, direction: options.direction };
      const session = await api<{ id: string }>("learning", { ...envelope(settings), settings: { mode, options: selectedOptions, filters, minutes: minutes || null,
        seed: crypto.getRandomValues(new Uint32Array(1))[0] % 2147483648 } });
      void query.invalidateQueries({ queryKey: [...key, "recent"] });
      navigate("/learn/" + session.id,{state:routeState});
    } catch { setMessage(t("Nie udało się rozpocząć. Sprawdź zakres, typy pytań i kierunek.", "Could not start. Check the scope, question types and direction.")); }
    finally { startLock.current=false; setBusy(false); }
  }
  return <>
    <h1 id="page-title" tabIndex={-1}>{t("Ucz się", "Learn")}</h1>
    <Link to={"/learn?tab=lesson"+(params.has("set")?"&set="+params.get("set"):"")}>{t("Ułóż lekcję","Plan a lesson")}</Link>
    <form className="panel catalog-form" onSubmit={event => { event.preventDefault(); void start(); }}>
      <fieldset disabled={busy || offline} className="learning-options">
        <legend>{t("Ustawienia sesji", "Session options")}</legend>
        <label>{t("Tryb", "Mode")}<select value={mode} onChange={event => setMode(event.target.value as Mode)}>
          {(["learn", "write", "dictation"] as const).map(item => <option key={item} value={item}>{modeName(item, t)}</option>)}
        </select></label>
        <label>{t("Zakres", "Scope")}<select value={scope} onChange={event => setScope(event.target.value)}>
          <option value="">{t("Wszystkie aktywne zestawy", "All active sets")}</option>
          {scope.startsWith("flashcard_id:") && <option value={scope}>{t("Karty z sesji fiszek", "Cards from the flashcard session")}</option>}
          {scope.startsWith("set_id:") && !items.some(item => "set_id:" + item.id === scope) &&
            <option value={scope}>{t("Bieżący zestaw", "Current set")}</option>}
          <optgroup label={t("Zestawy", "Sets")}>{items.map(item => <option key={item.id} value={"set_id:" + item.id}>{item.title}</option>)}</optgroup>
          <optgroup label={t("Foldery i kursy", "Folders and courses")}>{catalog.data?.folders.map(item =>
            <option key={item.id} value={"folder_id:" + item.id}>{item.name}</option>)}</optgroup>
          <optgroup label={t("Tagi", "Tags")}>{catalog.data?.tags.map(item =>
            <option key={item.id} value={"tag_id:" + item.id}>{item.name}</option>)}</optgroup>
        </select></label>
        <label><input type="checkbox" checked={stars} onChange={event => setStars(event.target.checked)} /> {t("Tylko z gwiazdką", "Starred only")}</label>
        <label><input type="checkbox" checked={errors} onChange={event => setErrors(event.target.checked)} /> {t("Z wcześniejszym błędem", "Previously missed")}</label>
        <Options data={options} mode={mode} change={setOptions} t={t} />
        <SessionProfiles key={mode} mode={mode} settings={settings} t={t} disabled={busy||offline} options={{...options}} apply={profile=>setOptions(current=>({...current,...profile,direction:params.has("direction")?current.direction:(profile.direction as Option["direction"]??current.direction)}))}/>
        <label>{t("Czas, który masz na naukę", "Time available")} <select value={minutes} onChange={event => setMinutes(Number(event.target.value))}>
        <option value={0}>{t("Bez limitu", "No time target")}</option>
        {[5, 10, 20].map(value => <option value={value} key={value}>{value} min</option>)}
      </select></label>
      {!!minutes && <p>{t("Szacowana liczba pytań", "Estimated questions")} · {Math.max(1,
        Math.floor(minutes * 60 / (estimates.data?.[mode === "dictation" ? mode : mode === "write" ? "written" : options.types[0]] ?? 30)))}</p>}
      {mode === "dictation" && voices.data && <p>{t("Dostępne głosy", "Available voices")} · {
        (["pl", "en"] as const).map(language => language.toUpperCase() + " " + (voices.data?.[language]?.length || "—")).join(" / ")}
        {" · "}<Link to="/settings">{t("Konfiguracja i instalacja głosów", "Voice setup and installation")}</Link>
        {" · "}{t("Nagrania z fiszek działają także bez modelu.", "Card recordings work without a voice model.")}</p>}
      <button className="primary" disabled={busy || (mode === "learn" && !options.types.length)} aria-busy={busy}>{t("Rozpocznij", "Start")}<BusyIndicator active={busy}/></button>
      </fieldset>
      {message && <p role="alert">{message}</p>}
    </form>
    {!!recent.data?.length && <section className="panel">
      <h2>{t("Ostatnie sesje", "Recent sessions")}</h2>
      <ul>{recent.data.map(item => <li key={item.id}><Link to={"/learn/" + item.id}>
        {item.lesson_kind?item.lesson_kind==="check"?t("Sprawdzenie po lekcji","Post-lesson check"):t("Lekcja","Lesson"):modeName(item.mode, t)} · {t("Runda", "Round")} {item.round}</Link>
        {item.phase === "complete" ? " · " + t("Zakończona", "Completed") :
          item.status === "paused" ? " · " + t("Wstrzymana", "Paused") : ""}</li>)}</ul>
    </section>}
  </>;
}

function Listening({ item, id, settings, t, disabled }: { item: Item; id: string; settings: Settings; t: Translate; disabled:boolean }) {
  const audio = useRef<HTMLAudioElement>(null);
  const [failure, setFailure] = useState(false);
  const remaining=useRef(0),timer=useRef(0),rateRef=useRef(1);
  const [looping,setLooping]=useState(false);
  function stop(){remaining.current=0;window.clearTimeout(timer.current);audio.current?.pause();setLooping(false);}
  useEffect(()=>{const hidden=()=>{if(document.hidden)stop();};document.addEventListener("visibilitychange",hidden);return()=>{remaining.current=0;window.clearTimeout(timer.current);audio.current?.pause();document.removeEventListener("visibilitychange",hidden);};},[item.id]);
  useEffect(()=>{if(disabled)stop();},[disabled]);
  function play(rate: number) {
    if (!audio.current) return;
    setFailure(false);
    const player = audio.current;
    player.currentTime = item.audio?.start ?? 0;
    const side = item.direction ?? "back";
    player.playbackRate = rate * (item.audio ? settings.global[side === "front" ? "front_speed" : "back_speed"] / 100 : 1);
    player.volume = (settings.local.volume ?? settings.global.volume) / 100;
    rateRef.current=rate;
    void player.play().catch(() => {stop();setFailure(true);});
  }
  function ended(){if(remaining.current>1){remaining.current--;window.clearTimeout(timer.current);timer.current=window.setTimeout(()=>play(rateRef.current),2000);}else stop();}
  return <div className="form-actions">
    <audio ref={audio} preload="none" src={"/api/v1/learning/" + id + "/audio/" + item.id} onEnded={ended} onError={()=>{stop();setFailure(true);}}
      onTimeUpdate={event => {
        if (item.audio?.end != null && event.currentTarget.currentTime >= item.audio.end && !event.currentTarget.paused) {event.currentTarget.pause();ended();}
      }} />
    <button type="button" disabled={disabled} onClick={() => {stop();play(1);}}>{t("Odtwórz lub powtórz", "Play or replay")}</button>
    <button type="button" disabled={disabled} onClick={() => {stop();play(0.75);}}>{t("Odtwórz wolniej", "Play slowly")}</button>
    <button type="button" disabled={disabled||looping} onClick={()=>{stop();remaining.current=3;setLooping(true);play(rateRef.current);}}>{t("Odtwórz 3 razy","Play 3 times")}</button>
    <button type="button" onClick={stop}>{t("Zatrzymaj","Stop")}</button>
    {failure && <p role="alert">{t("Nie udało się odtworzyć dźwięku.", "Could not play audio.")}</p>}
  </div>;
}

function LearningFeedback({ state, settings, t, disabled, send, fresh }: { state: State; settings: Settings; t: Translate;
  fresh?: boolean; disabled: boolean; send: (action: string, values?: object) => Promise<void> }) {
  const [copy, setCopy] = useState("");
  const feedback = state.feedback!;
  const grade = feedback.grade;
  return <section className="panel catalog-form">
    <FeedbackHeading fresh={fresh} result={grade.pending?"partial":grade.correct?"correct":"wrong"}>{grade.pending?t("Wymaga decyzji", "Needs review"):grade.correct ? t("Poprawna odpowiedź", "Correct answer") : t("Do powtórki", "Review again")}</FeedbackHeading>
    <div><strong>{t("Wzorzec", "Model answer")}</strong><Rich text={feedback.model} /></div>
    {feedback.explanation && <details><summary>{t("Wyjaśnienie","Explanation")}</summary><Rich text={feedback.explanation} /></details>}
    {!feedback.explanation && !grade.correct && <p>{t("Porównaj swoją odpowiedź ze wzorcem.", "Compare your answer with the model.")}</p>}

    {grade.pending && grade.diff && <MeaningReview settings={settings} t={t} offline={disabled}
      given={grade.diff.map(part => part.given).join("")} sample={feedback.model} criteria={[]} />}
    {feedback.helped && <p>{t("Próba z podpowiedzią nie zwiększa serii.", "An aided attempt does not increase your streak.")}</p>}
    <GradeExplanation grade={feedback.grade} t={t} showDiff={["written", "image", "dictation", "formula", "number"].includes(feedback.kind ?? "")} />
    {!(settings.local.hide_streak ?? settings.global.hide_streak) && <p>{t("Seria dla tego kierunku", "Streak for this direction")} · {feedback.streak}</p>}
    {state.lesson?.kind!=="check"&&!grade.correct && !feedback.copied && <form className="catalog-form" onSubmit={event => {
      event.preventDefault(); void send("copy", { copied_text: copy });
    }}>
      {feedback.copy_target !== feedback.model && <Rich text={feedback.copy_target} />}
      <label>{t("Przepisz poprawną odpowiedź", "Copy the model answer")}<textarea rows={2} maxLength={10000}
        value={copy} onChange={event => setCopy(event.target.value)} /></label>
      <button disabled={disabled || !copy.trim()}>{t("Sprawdź przepisanie", "Check copied answer")}</button>
    </form>}
    {feedback.copied && <p role="status">{t("Poprawka zapisana jako ćwiczenie.", "The copied answer was saved as practice.")}</p>}
    {feedback.mistakes >= 3 && <p>{t("Ta karta sprawia trudność. Możesz użyć podpowiedzi przy następnej próbie lub odłożyć kartę.",
      "This card has been difficult. You can use a hint on the next attempt or set it aside.")}</p>}
    <div className="form-actions">
      {settings.role === "edit" && !disabled && !grade.pending && feedback.material && <Link
        to={"/edit/" + feedback.material + (feedback.card_id && feedback.answer_side
          ? "#card-" + feedback.card_id + "-" + feedback.answer_side : "")}
        state={{ studyReturn: "/learn/" + state.id }}>
        {feedback.card_id && feedback.answer_side ? t("Popraw fiszkę", "Edit this card") : t("Edytuj zestaw", "Edit set")}
      </Link>}
      <button className="primary" disabled={disabled} onClick={() => void send("next")}>{state.position < state.round_size ?
        t("Dalej", "Next") : t("Podsumowanie rundy", "Round summary")}</button>
      {feedback.can_correct && <button disabled={disabled} onClick={() => void send("correct")}>{t("Moja odpowiedź była poprawna", "My answer was correct")}</button>}
      {state.lesson?.kind!=="check"&&(feedback.mistakes >= 3||!!state.lesson) && <>
        <button disabled={disabled} onClick={() => void send("defer")}>{t("Odłóż kartę", "Set card aside")}</button>

      </>}
    </div>
  </section>;
}

function useQuestionTime(token: string | undefined, counting: boolean) {
  const meter = useRef({ token: undefined as string | undefined, total: 0, start: null as number | null });
  const [elapsed, setElapsed] = useState(0);
  const read = () => Math.min(1200000, Math.round(meter.current.total +
    (meter.current.start === null ? 0 : performance.now() - meter.current.start)));
  useEffect(() => {
    const clock = meter.current;
    if (clock.token !== token) { clock.token = token; clock.total = 0; clock.start = null; }
    function refresh() {
      const active = !!token && counting && !document.hidden && document.hasFocus();
      if (active && clock.start === null) clock.start = performance.now();
      else if (!active && clock.start !== null) {
        clock.total += performance.now() - clock.start;
        clock.start = null;
      }
      setElapsed(read());
    }
    refresh();
    const timer = window.setInterval(refresh, 400);
    document.addEventListener("visibilitychange", refresh);
    window.addEventListener("focus", refresh);
    window.addEventListener("blur", refresh);
    return () => {
      clearInterval(timer);
      document.removeEventListener("visibilitychange", refresh);
      window.removeEventListener("focus", refresh);
      window.removeEventListener("blur", refresh);
    };
  }, [counting, token]);
  return { elapsed, read };
}

export function LearningSession({ settings, t, offline }: { settings: Settings; t: Translate; offline: boolean }) {
  const { id = "" } = useParams();
  const {state:routeState}=useLocation();
  const query = useQueryClient();
  const queryKey = [...key, id];
  const current = useQuery({ queryKey, queryFn: () => api<State>("learning/" + id), refetchOnMount: "always" });
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [draft, setDraft] = useState<Option | null>(null);
  const sending = useRef(false);
  const [freshRevision,setFreshRevision] = useState<number>();
  const commands = useSessionCommand();
  const savingCommand = useDelayed(busy,180);
  const [frozen,setFrozen]=useState<State>();
  const state = frozen ?? current.data;
  const sound=useStudySound(settings,state?.mode!=="dictation");
  const [freshRound,setFreshRound]=useState<number>();
  const timer = useQuestionTime(state?.status === "active" ? state.question?.id : undefined, !offline && !busy && !commands.uncertain);
  const budgetLeft = state?.budget ? Math.max(0, state.budget.limit_ms - state.budget.elapsed_ms - (state.question ? timer.elapsed : 0)) : undefined;
  async function send(action: string, values: object = {}) {
    if (!state || offline || sending.current) return;
    if (!commands.pending.current && (action==="answer"||action==="next")) sound.prepare();
    sending.current = true;
    setFrozen(state);
    setBusy(true); setMessage("");
    try {
      const { result: data, replay } = await commands.send<State>(settings,state.revision,"learning/" + id + "/action",action,values,{operation:{action,...values,...(["answer","pause","finish"].includes(action)?{active_ms:timer.read()}: {})}});
      if(!replay && data.revision>state.revision && (query.getQueryData<State>(queryKey)?.revision??0)<=state.revision){
        if(action==="answer"&&data.feedback){setFreshRevision(data.revision);if(!data.feedback.grade.pending)sound.play(id+"/answer/"+data.revision,data.position===data.round_size,!data.feedback.grade.correct);}
        if(action==="next"&&(data.phase==="round"||data.phase==="complete")&&state.phase==="feedback"){setFreshRound(data.revision);}
      }
      query.setQueryData<State>(queryKey, previous => previous && previous.revision > data.revision ? previous : data);
      if (action === "options") setDraft(null);
    } catch (error) {

      setMessage(error instanceof HttpError && error.status===409 ? t("Sesja zmieniła się na innym urządzeniu. Pobrano aktualny stan.","The session changed on another device. Loaded the latest state.") : errorMessage(error, t, true) ?? (action === "copy"
        ? t("Sprawdź pisownię i przepisz wzorzec.", "Check the spelling and copy the model.")
        : t("Nie udało się zapisać zmiany. Sprawdź opcje lub spróbuj ponownie.", "Could not save the change. Check options or try again.")));
      if (!commands.pending.current) await current.refetch();
    } finally { if(!commands.pending.current)setFrozen(undefined);sending.current = false; setBusy(false); }
  }
  useEffect(()=>{
    if(state?.phase!=="complete")return;
    document.getElementById("page-title")?.focus({preventScroll:true});
    if(state.lesson&&state.status==="closed")markBatch(routeState?.setBatch,"finished");
  },[state?.phase,state?.status,state?.lesson,routeState?.setBatch]);
  if (!state) return <StudyUnavailable t={t} error={current.error} retry={current.isError ? () => void current.refetch() : undefined} />;
  const disabled = busy || offline || Boolean(commands.uncertain);
  const item = state.question;
  const goal = new URLSearchParams({ tab: "plan", direction: state.options.direction });
  if (state.options.deadline) goal.set("deadline", state.options.deadline);
  for (const [field, param] of [["set_id", "set"], ["flashcard_id", "flashcards"], ["folder_id", "folder"], ["tag_id", "tag"]] as const) {
    const value = state.filters[field];
    if (value) goal.set(param, value);
  }
  if (state.filters.stars) goal.set("stars", "1");
  if (state.filters.errors) goal.set("errors", "1");
  return <>
    <ReturnToSet settings={settings} t={t}/>
    <Link to="/learn">{t("← Sesje nauki", "← Learning sessions")}</Link>
    <h1 id="page-title" tabIndex={-1}>{state.lesson?state.lesson.kind==="check"?t("Sprawdzenie po lekcji","Post-lesson check"):t("Lekcja","Lesson"):modeName(state.mode, t)}</h1>
    <p className="study-minor">{t("Runda", "Round")} {state.round} · {t("Zaliczone kierunki", "Completed directions")} {state.finished}/{state.total}
      {state.recognition && " · " + t("Rozpoznawanie", "Recognition")}
      {state.mode === "learn" && state.options.goal === "deadline" && " · " + t("Sprawdzian", "Test") + " " + state.options.deadline}</p>
    {state.mode === "learn" && state.options.goal === "deadline" &&
      <Link to={"/progress?" + goal.toString()}>{t("Otwórz plan do sprawdzianu", "Open the study plan")}</Link>}
    {message && <p role="alert">{message}</p>}
    {savingCommand&&<p role="status">{t("Zapisywanie…","Saving…")}</p>}
    {commands.uncertain && <p role="status">{t("Nie znamy wyniku zapisu.", "Save outcome unknown.")} <button disabled={busy||offline} onClick={()=>void send(commands.uncertain!.action,commands.uncertain!.values)}>{t("Sprawdź i ponów","Check and retry")}</button></p>}
    {state.status === "active" && budgetLeft !== undefined && <>
      {!(settings.local.hide_time ?? settings.global.hide_time) && <p>{t("Pozostały czas", "Time left")} · {
        Math.floor(Math.ceil(budgetLeft / 1000) / 60)}:{String(Math.ceil(budgetLeft / 1000) % 60).padStart(2, "0")}</p>}
      {budgetLeft === 0 && <p role="status">{item ? t("Czas minął. Dokończ bieżące pytanie.", "Time is up. Finish this question.") :
        t("Czas minął. Zakończ albo dodaj 5 minut.", "Time is up. Finish or add five minutes.")}</p>}
      {budgetLeft === 0 && !item && <div className="form-actions">
        <button disabled={disabled} onClick={() => void send("finish")}>{t("Zakończ sesję", "Finish session")}</button>
        {(!state.lesson||state.lesson.can_extend)&&<button disabled={disabled} onClick={() => void send("extend")}>{t("Dodaj 5 minut", "Add five minutes")}</button>}
      </div>}
    </>}
    {!!state.unavailable && <p>{t("Kierunki bez dostępnych pytań", "Directions without eligible questions")} · {state.unavailable}</p>}
    {state.status === "paused" ? <button className="primary" disabled={disabled} onClick={() => void send("resume")}>
      {t("Wznów naukę", "Resume learning")}</button> : <>
      {(item || state.feedback) && <RoundProgress completed={item ? state.position-1 : state.position} total={state.round_size} current={item ? state.position : undefined} t={t} />}
      {item && <>
        {state.lesson?.current&&<details><summary>{state.lesson.current.retry?t("Wracamy do tego pytania","Returning to this question"):t("Dlaczego to pytanie?","Why this question?")}</summary><p>{reasonExplanation(state.lesson.current.reason,t)}</p></details>}
        <Respond key={item.id} item={{ ...item, audio: undefined }} t={t} locked={disabled}
          send={answer => send("answer", { question_id: item.id, answer })} support={<div className="learning-support">
            {item.type === "dictation" && <Listening item={item} id={state.id} settings={settings} t={t} disabled={disabled} />}
            {item.hint || item.context ? <Rich text={item.hint ?? item.context ?? ""} /> :
              (item.type !== "dictation" || item.has_context) &&
                state.lesson?.kind!=="check"&&<button type="button" disabled={disabled} onClick={() => void send("help", { question_id: item.id })}>
                  {item.type === "dictation" ? t("Pokaż kontekst", "Show context") : t("Pokaż podpowiedź", "Show hint")}</button>}
          </div>} />
      </>}
      <p className="sr-only" role="status">{state.feedback ? (state.feedback.grade.pending
        ? t("Odpowiedź wymaga oceny.", "Answer needs review.")
        : state.feedback.grade.correct ? t("Poprawna odpowiedź. Zapisano.", "Correct answer. Saved.")
        : t("Błędna odpowiedź. Zapisano.", "Incorrect answer. Saved.")) : ""}</p>
      {!!state.feedback && <LearningFeedback key={state.round + "-" + state.position} state={state} settings={settings}
        t={t} disabled={disabled} send={send} fresh={freshRevision===state.revision} />}
      {state.phase==="complete"&&state.lesson?<LessonResult id={state.id} lesson={state.lesson} settings={settings} t={t} offline={offline}/>: (state.phase === "round" || state.phase === "complete") && <section className="panel catalog-form">
        <FeedbackHeading fresh={freshRound===state.revision} result="correct">{state.phase === "round" ? t("Runda ukończona", "Round complete") : t("Koniec sesji", "Session complete")}</FeedbackHeading>
        <div className="round-result-main"><strong>{state.summary.correct ?? 0}</strong><span>{t("Poprawne odpowiedzi","Correct answers")}</span></div>
        <ul className="learning-totals">
          <li>{t("Nowe", "New")} <strong>{state.summary.new ?? 0}</strong></li>{state.lesson&&<><li>{t("Samodzielne","Independent")} <strong>{state.summary.independent??0}</strong></li><li>{t("Z pomocą","With help")} <strong>{state.summary.aided??0}</strong></li></>}
          <li>{t("Trudne", "Difficult")} <strong>{state.summary.difficult ?? 0}</strong></li>
          {!!state.deferred && <li>{t("Odłożone", "Set aside")} <strong>{state.deferred}</strong></li>}
          {!(settings.local.hide_streak ?? settings.global.hide_streak) && <li>{t("Najdłuższa bieżąca seria", "Longest current streak")} <strong>{state.streak}</strong></li>}
        </ul>
        {state.status === "closed" || budgetLeft === 0 ? null : draft ? <form className="catalog-form" onSubmit={event => { event.preventDefault(); void send("options", { options: draft }); }}>
          <fieldset className="learning-options" disabled={disabled}><legend>{t("Opcje następnej rundy", "Next round options")}</legend>
            <Options data={draft} mode={state.mode} change={setDraft} t={t} />
            <button disabled={state.mode === "learn" && !draft.types.length}>{t("Zapisz i kontynuuj", "Save and continue")}</button>
            <button type="button" onClick={() => setDraft(null)}>{t("Anuluj", "Cancel")}</button>
          </fieldset>
        </form> : <div className="form-actions">
          {state.phase === "round" && <button className="primary" disabled={disabled} onClick={() => void send("next")}>{t("Dalej", "Next")}</button>}
          {state.phase==="round"&&!state.lesson&&<button disabled={disabled} onClick={() => setDraft(state.options)}>{t("Zmień opcje", "Change options")}</button>}
        </div>}
        {(state.status==="closed"||state.phase==="complete")&&<div className="form-actions"><Link className="primary" to={"/progress?"+new URLSearchParams({...Object.fromEntries(goal),tab:"mistakes"})}>{t("Przećwicz błędy","Practice mistakes")}</Link><Link to="/">{t("Wróć do strony głównej","Return home")}</Link></div>}
      </section>}
      {state.status === "active" && state.phase !== "complete" && <div className="form-actions learning-pause"><button disabled={disabled}
        onClick={() => void send("pause")}>{t("Zakończ na dziś", "Finish for today")}</button>{state.lesson&&<button disabled={disabled} onClick={()=>{if(!item||window.confirm(t("Pominąć bieżące pytanie i zakończyć lekcję?","Skip the current question and finish the lesson?")))void send("finish");}}>{t("Zakończ lekcję","Finish lesson")}</button>}</div>}
    </>}
  </>;
}
