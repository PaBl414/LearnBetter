import { useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api, envelope, type Settings } from "./api";
import { Rich } from "./cardMedia";
import { kinds, Respond, type Grade, type Question } from "./exercises";
import type { Translate } from "./i18n";
import { MeaningReview } from "./assistant";

type Mode = "learn" | "write" | "dictation";
type Goal = "quick" | "mastery" | "deadline";
type Option = {
  goal: Goal; familiarity: "new" | "good"; direction: "front" | "back" | "both";
  types: string[]; deadline: string | null;
};
type Phase = "question" | "feedback" | "round" | "complete";
type Recent = { id: string; mode: Mode; status: "paused" | "active"; phase: Phase; round: number };
type Item = Question & { has_context: boolean; context?: string };
type Feedback = {
  grade: Grade; model: string; copy_target: string; explanation: string; helped: boolean; copied: boolean;
  material: string; mistakes: number; can_correct: boolean; streak: number;
};
type State = Recent & {
  revision: number; options: Option; position: number; round_size: number;
  filters: { set_id?: string | null; flashcard_id?: string | null; folder_id?: string | null; tag_id?: string | null; stars?: boolean; errors?: boolean };
  question: Item | null; feedback: Feedback | null; summary: Partial<Record<"new" | "correct" | "difficult", number>>;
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
    </>}
    <label>{t("Kierunek", "Direction")}<select value={data.direction}
      onChange={event => change({ ...data, direction: event.target.value as Option["direction"] })}>
      <option value="front">{t("Odpowiadam pojęciem", "Answer with the term")}</option>
      <option value="back">{t("Odpowiadam definicją", "Answer with the definition")}</option>
      <option value="both">{t("Oba kierunki", "Both directions")}</option>
    </select></label>
  </>;
}

export function LearningSetup({ settings, t, offline }: { settings: Settings; t: Translate; offline: boolean }) {
  const [params] = useSearchParams();
  const [mode, setMode] = useState<Mode>("learn");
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
  const [message, setMessage] = useState("");
  const query = useQueryClient();
  const navigate = useNavigate();
  const catalog = useQuery({ queryKey: ["library", "learning-scope"], queryFn: () => api<Scope>("catalog") });
  const recent = useQuery({ queryKey: [...key, "recent"], queryFn: () => api<Recent[]>("learning") });
  const items = catalog.data?.items.filter(item => item.kind === "set" && item.card_count > 0) ?? [];
  async function start() {
    setBusy(true); setMessage("");
    const [field, value] = scope.split(":");
    const filters = { stars, errors, ...(value ? { [field]: value } : {}) };
    try {
      const selectedOptions = mode === "learn" ? options : { ...initial, direction: options.direction };
      const session = await api<{ id: string }>("learning", { ...envelope(settings), settings: { mode, options: selectedOptions, filters,
        seed: crypto.getRandomValues(new Uint32Array(1))[0] % 2147483648 } });
      void query.invalidateQueries({ queryKey: [...key, "recent"] });
      navigate("/learn/" + session.id);
    } catch { setMessage(t("Nie udało się rozpocząć. Sprawdź zakres, typy pytań i kierunek.", "Could not start. Check the scope, question types and direction.")); }
    finally { setBusy(false); }
  }
  return <>
    <h1 id="page-title" tabIndex={-1}>{t("Ucz się", "Learn")}</h1>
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
        <button className="primary" disabled={mode === "learn" && !options.types.length}>{t("Rozpocznij", "Start")}</button>
      </fieldset>
      {message && <p role="alert">{message}</p>}
    </form>
    {!!recent.data?.length && <section className="panel">
      <h2>{t("Ostatnie sesje", "Recent sessions")}</h2>
      <ul>{recent.data.map(item => <li key={item.id}><Link to={"/learn/" + item.id}>
        {modeName(item.mode, t)} · {t("Runda", "Round")} {item.round}</Link>
        {item.phase === "complete" ? " · " + t("Zakończona", "Completed") :
          item.status === "paused" ? " · " + t("Wstrzymana", "Paused") : ""}</li>)}</ul>
    </section>}
  </>;
}

function Listening({ item, id, settings, t }: { item: Item; id: string; settings: Settings; t: Translate }) {
  const audio = useRef<HTMLAudioElement>(null);
  const [failure, setFailure] = useState(false);
  function play(rate: number) {
    if (!audio.current) return;
    setFailure(false);
    const player = audio.current;
    player.currentTime = item.audio?.start ?? 0;
    player.playbackRate = rate;
    player.volume = (settings.local.volume ?? settings.global.volume) / 100;
    void player.play().catch(() => setFailure(true));
  }
  return <div className="form-actions">
    <audio ref={audio} preload="none" src={"/api/v1/learning/" + id + "/audio/" + item.id}
      onTimeUpdate={event => {
        if (item.audio?.end != null && event.currentTarget.currentTime >= item.audio.end) event.currentTarget.pause();
      }} />
    <button type="button" onClick={() => play(1)}>{t("Odtwórz lub powtórz", "Play or replay")}</button>
    <button type="button" onClick={() => play(0.75)}>{t("Odtwórz wolniej", "Play slowly")}</button>
    {failure && <p role="alert">{t("Nie udało się odtworzyć dźwięku.", "Could not play audio.")}</p>}
  </div>;
}

function LearningFeedback({ state, settings, t, disabled, send }: { state: State; settings: Settings; t: Translate;
  disabled: boolean; send: (action: string, values?: object) => Promise<void> }) {
  const [copy, setCopy] = useState("");
  const feedback = state.feedback!;
  const grade = feedback.grade;
  return <section className="panel catalog-form">
    <h2>{grade.correct ? t("Poprawna odpowiedź", "Correct answer") : t("Do powtórki", "Review again")}</h2>
    <div><strong>{t("Wzorzec", "Model answer")}</strong><Rich text={feedback.model} /></div>
    {feedback.explanation && <Rich text={feedback.explanation} />}
    {!feedback.explanation && !grade.correct && <p>{t("Porównaj swoją odpowiedź ze wzorcem.", "Compare your answer with the model.")}</p>}
    {grade.diff && <p className="assessment-diff">{grade.diff.map((part, index) => part.kind === "equal"
      ? <span key={index}>{part.expected}</span>
      : <span key={index}><del>{part.given}</del><ins>{part.expected}</ins></span>)}</p>}
    {grade.pending && grade.diff && <MeaningReview settings={settings} t={t} offline={disabled}
      given={grade.diff.map(part => part.given).join("")} sample={feedback.model} criteria={[]} />}
    {feedback.helped && <p>{t("Próba z podpowiedzią nie zwiększa serii.", "An aided attempt does not increase your streak.")}</p>}
    {!settings.global.hide_streak && <p>{t("Seria dla tego kierunku", "Streak for this direction")} · {feedback.streak}</p>}
    {!grade.correct && !feedback.copied && <form className="catalog-form" onSubmit={event => {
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
      <button className="primary" disabled={disabled} onClick={() => void send("next")}>{state.position < state.round_size ?
        t("Dalej", "Next") : t("Podsumowanie rundy", "Round summary")}</button>
      {feedback.can_correct && <button disabled={disabled} onClick={() => void send("correct")}>{t("Moja odpowiedź była poprawna", "My answer was correct")}</button>}
      {feedback.mistakes >= 3 && <>
        <button disabled={disabled} onClick={() => void send("defer")}>{t("Odłóż kartę", "Set card aside")}</button>
        {settings.role === "edit" && <Link to={"/edit/" + feedback.material}>{t("Edytuj zestaw", "Edit set")}</Link>}
      </>}
    </div>
  </section>;
}

export function LearningSession({ settings, t, offline }: { settings: Settings; t: Translate; offline: boolean }) {
  const { id = "" } = useParams();
  const query = useQueryClient();
  const queryKey = [...key, id];
  const current = useQuery({ queryKey, queryFn: () => api<State>("learning/" + id) });
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [draft, setDraft] = useState<Option | null>(null);
  const sending = useRef(false);
  const state = current.data;
  async function send(action: string, values: object = {}) {
    if (!state || offline || sending.current) return;
    sending.current = true;
    setBusy(true); setMessage("");
    try {
      const data = await api<State>("learning/" + id + "/action", { ...envelope(settings, state.revision),
        operation: { action, ...values } });
      query.setQueryData<State>(queryKey, previous => previous && previous.revision > data.revision ? previous : data);
      if (action === "options") setDraft(null);
    } catch {
      setMessage(action === "copy" ? t("Sprawdź pisownię i przepisz wzorzec.", "Check the spelling and copy the model.") :
        t("Nie udało się zapisać zmiany. Sprawdź opcje lub spróbuj ponownie.", "Could not save the change. Check options or try again."));
      await current.refetch();
    } finally { sending.current = false; setBusy(false); }
  }
  if (!state) return <p role={current.isError ? "alert" : "status"}>{current.isError ?
    t("Nie można otworzyć sesji.", "Could not open the session.") : t("Ładowanie…", "Loading…")}</p>;
  const disabled = busy || offline;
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
    <Link to="/learn">{t("← Sesje nauki", "← Learning sessions")}</Link>
    <h1 id="page-title" tabIndex={-1}>{modeName(state.mode, t)}</h1>
    <p>{t("Runda", "Round")} {state.round} · {t("Zaliczone kierunki", "Completed directions")} {state.finished}/{state.total}
      {state.recognition && " · " + t("Rozpoznawanie", "Recognition")}
      {state.mode === "learn" && state.options.goal === "deadline" && " · " + t("Sprawdzian", "Test") + " " + state.options.deadline}</p>
    {state.mode === "learn" && state.options.goal === "deadline" &&
      <Link to={"/progress?" + goal.toString()}>{t("Otwórz plan do sprawdzianu", "Open the study plan")}</Link>}
    {message && <p role="alert">{message}</p>}
    {!!state.unavailable && <p>{t("Kierunki bez dostępnych pytań", "Directions without eligible questions")} · {state.unavailable}</p>}
    {state.status === "paused" ? <button className="primary" disabled={disabled} onClick={() => void send("resume")}>
      {t("Wznów naukę", "Resume learning")}</button> : <>
      {item && <>
        <p>{t("Pytanie", "Question")} {state.position}/{state.round_size}</p>
        <Respond key={item.id} item={{ ...item, audio: undefined }} t={t} locked={disabled}
          send={answer => send("answer", { question_id: item.id, answer })} support={<div className="learning-support">
            {item.type === "dictation" && <Listening item={item} id={state.id} settings={settings} t={t} />}
            {item.hint || item.context ? <Rich text={item.hint ?? item.context ?? ""} /> :
              (item.type !== "dictation" || item.has_context) &&
                <button type="button" disabled={disabled} onClick={() => void send("help", { question_id: item.id })}>
                  {item.type === "dictation" ? t("Pokaż kontekst", "Show context") : t("Pokaż podpowiedź", "Show hint")}</button>}
          </div>} />
      </>}
      {!!state.feedback && <LearningFeedback key={state.round + "-" + state.position} state={state} settings={settings}
        t={t} disabled={disabled} send={send} />}
      {(state.phase === "round" || state.phase === "complete") && <section className="panel catalog-form">
        <h2>{state.phase === "round" ? t("Podsumowanie rundy", "Round summary") : t("Koniec sesji", "Session complete")}</h2>
        <ul className="learning-totals">
          <li>{t("Nowe", "New")} <strong>{state.summary.new ?? 0}</strong></li>
          <li>{t("Poprawne", "Correct")} <strong>{state.summary.correct ?? 0}</strong></li>
          <li>{t("Trudne", "Difficult")} <strong>{state.summary.difficult ?? 0}</strong></li>
          {!!state.deferred && <li>{t("Odłożone", "Set aside")} <strong>{state.deferred}</strong></li>}
          {!settings.global.hide_streak && <li>{t("Najdłuższa bieżąca seria", "Longest current streak")} <strong>{state.streak}</strong></li>}
        </ul>
        {draft ? <form className="catalog-form" onSubmit={event => { event.preventDefault(); void send("options", { options: draft }); }}>
          <fieldset className="learning-options" disabled={disabled}><legend>{t("Opcje następnej rundy", "Next round options")}</legend>
            <Options data={draft} mode={state.mode} change={setDraft} t={t} />
            <button disabled={state.mode === "learn" && !draft.types.length}>{t("Zapisz i kontynuuj", "Save and continue")}</button>
            <button type="button" onClick={() => setDraft(null)}>{t("Anuluj", "Cancel")}</button>
          </fieldset>
        </form> : <div className="form-actions">
          {state.phase === "round" && <button className="primary" disabled={disabled} onClick={() => void send("next")}>{t("Dalej", "Next")}</button>}
          <button disabled={disabled} onClick={() => setDraft(state.options)}>{t("Zmień opcje", "Change options")}</button>
        </div>}
      </section>}
      {state.phase !== "complete" && <div className="form-actions learning-pause"><button disabled={disabled}
        onClick={() => void send("pause")}>{t("Zakończ na dziś", "Finish for today")}</button></div>}
    </>}
  </>;
}
