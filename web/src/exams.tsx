import { useSessionCommand } from "./sessionCommand";
import { BusyIndicator, useDelayed } from "./pageStatus";
import { SaveStatus } from "./pageStatus";
import { useConfirm } from "./accessibility";
import { StudyUnavailable } from "./pageStatus";
import { useUnsavedChanges } from "./unsavedChanges";
import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api, errorMessage, hasFeature, envelope, type Settings } from "./api";
import { mediaUrl, Picture } from "./cardMedia";
import { AnswerFields, Feedback, Prompt, kinds, type Given, type Question } from "./exercises";
import { examKey, isUnanswered, useExamDraft, type ExamResult, type ExamState, type ExamStatus } from "./examDraft";
import type { Translate } from "./i18n";
import { Sources } from "./assistant";
import { SessionProfiles } from "./sessionProfiles";
import { Modal,useModal } from "./accessibility";

type Preview = { token: string; cards: number; scope: number; questions: number; distribution: Record<string, number>; maximum: number;
  quality?: { available: Record<string, number>; issue_count: number;
    issues: { card: string; set: string; direction: "front" | "back"; code: string }[] } };
type History = { id: string; status: ExamStatus; started_at: string; deadline_ms: number | null; set_id: string | null };
type Catalog = { items: { id: string; title: string; kind: string; card_count: number }[];
  folders: { id: string; name: string }[]; tags: { id: string; name: string }[] };
type Props = { settings: Settings; t: Translate; offline: boolean };
type Draft = ReturnType<typeof useExamDraft>;
const kindName = (type: string, t: Translate) => {
  const kind = kinds.find(([value]) => value === type);
  return kind ? t(kind[1], kind[2]) : type;
};

export function ExamSetup({ settings, t, offline }: Props) {
  const [params] = useSearchParams();
  const [scope, setScope] = useState(params.get("set") ? "set_id:" + params.get("set") : "");
  const [stars, setStars] = useState(false);
  const [errors, setErrors] = useState(false);
  const [knowledge, setKnowledge] = useState("");
  const [count, setCount] = useState(20);
  const [minutes, setMinutes] = useState<number | null>(null);
  const [direction, setDirection] = useState(["front", "back"].includes(params.get("direction") ?? "") ? params.get("direction")! : "alternating");
  const [language, setLanguage] = useState(settings.global.language);
  const [mode, setMode] = useState("strict");
  const [diacritics, setDiacritics] = useState(true);
  const [weights, setWeights] = useState<Record<string, number>>({ choice: 1, truth: 1, match: 1, written: 1 });
  const [seed] = useState(() => crypto.getRandomValues(new Uint32Array(1))[0] % 2147483648);
  const [preview, setPreview] = useState<Preview>();
  const [busy, setBusy] = useState(false);
  const setupLock=useRef(false);
  const [busyAction,setBusyAction]=useState<"preview"|"start"|null>(null);
  const [error, setError] = useState("");
  const catalog = useQuery({ queryKey: ["library", "exam-catalog"], queryFn: () => api<Catalog>("catalog") });
  const recent = useQuery({ queryKey: ["study", "exam-history"], queryFn: () => api<History[]>("exams") });
  const query = useQueryClient();
  const navigate = useNavigate();
  const sets = catalog.data?.items.filter(item => item.kind === "set" && item.card_count > 0) ?? [];
  const [field, value] = scope.split(":");
  const config = { filters: { ...(value ? { [field]: value } : {}), stars, errors, knowledge: knowledge || null },
    count, direction, language, mode, diacritics, minutes, weights, seed };
  const disabled = busy || offline;
  async function inspect() {
    if(setupLock.current||offline)return;setupLock.current=true;setBusyAction("preview");
    setError(""); setBusy(true);
    try { setPreview(await api<Preview>("exams/preview", config)); }
    catch { setPreview(undefined); setError(t("Nie udało się przygotować arkusza.", "Could not prepare the test sheet.")); }
    finally { setupLock.current=false;setBusyAction(null);setBusy(false); }
  }
  async function start() {
    if (!preview?.questions || setupLock.current || offline) return;
    if (minutes && !window.confirm(t("Czas będzie biegł po zamknięciu strony. Po terminie serwer odda ostatnie potwierdzone odpowiedzi. Rozpocząć?",
      "The timer continues after you close the page. At the deadline the server submits the last confirmed answers. Start?"))) return;
    setupLock.current=true;setBusyAction("start");
    setError(""); setBusy(true);
    try {
      const exam = await api<{ id: string }>("exams", { ...envelope(settings), settings: config, token: preview.token });
      void query.invalidateQueries({ queryKey: ["study", "exam-history"] });
      navigate("/exam/" + exam.id);
    } catch {
      setPreview(undefined);
      setError(t("Nie udało się rozpocząć. Ponownie przygotuj arkusz.", "Could not start. Prepare the sheet again."));
    } finally { setupLock.current=false;setBusyAction(null);setBusy(false); }
  }
  return <>
    <h1 id="page-title" tabIndex={-1}>{t("Test z zestawu", "Test from a set")}</h1>
    <form className="panel catalog-form" onSubmit={event => { event.preventDefault(); void inspect(); }}
      onChange={() => { setPreview(undefined); setError(""); }}>
      <fieldset className="learning-options" disabled={disabled}>
        <legend>{t("Zakres i reguły testu", "Scope and test rules")}</legend>
        <label>{t("Zakres", "Scope")}<select value={scope} onChange={event => setScope(event.target.value)}>
          <option value="">{t("Wszystkie aktywne zestawy", "All active sets")}</option>
          {scope.startsWith("set_id:") && !sets.some(item => "set_id:" + item.id === scope) &&
            <option value={scope}>{t("Bieżący zestaw", "Current set")}</option>}
          <optgroup label={t("Zestawy", "Sets")}>{sets.map(item => <option key={item.id} value={"set_id:" + item.id}>{item.title}</option>)}</optgroup>
          <optgroup label={t("Foldery i kursy", "Folders and courses")}>{catalog.data?.folders.map(item =>
            <option key={item.id} value={"folder_id:" + item.id}>{item.name}</option>)}</optgroup>
          <optgroup label={t("Tagi", "Tags")}>{catalog.data?.tags.map(item =>
            <option key={item.id} value={"tag_id:" + item.id}>{item.name}</option>)}</optgroup>
        </select></label>
        <label><input type="checkbox" checked={stars} onChange={event => setStars(event.target.checked)} /> {t("Tylko z gwiazdką", "Starred only")}</label>
        <label><input type="checkbox" checked={errors} onChange={event => setErrors(event.target.checked)} /> {t("Z wcześniejszym błędem", "Previously missed")}</label>
        <label>{t("Stan wiedzy", "Knowledge status")}<select value={knowledge} onChange={event => setKnowledge(event.target.value)}>
          <option value="">{t("Dowolny", "Any")}</option>
          <option value="new">{t("Nierozpoczęte", "New")}</option>
          <option value="learning">{t("W nauce", "Learning")}</option>
          <option value="known">{t("Opanowane", "Known")}</option>
        </select></label>
        <label>{t("Liczba różnych kart", "Number of distinct cards")}<input type="number" min={1} max={100} required
          value={count || ""} onChange={event => setCount(Number(event.target.value))} /></label>
        <label>{t("Kierunek", "Direction")}<select value={direction} onChange={event => setDirection(event.target.value)}>
          <option value="alternating">{t("Naprzemiennie", "Alternating")}</option>
          <option value="front">{t("Odpowiadam pojęciem", "Answer with the term")}</option>
          <option value="back">{t("Odpowiadam definicją", "Answer with the definition")}</option>
          <option value="language">{t("Według języka odpowiedzi", "By answer language")}</option>
        </select></label>
        {direction === "language" && <label>{t("Język odpowiedzi", "Answer language")}<select value={language}
          onChange={event => setLanguage(event.target.value as "pl" | "en")}><option value="pl">Polski</option><option value="en">English</option></select></label>}
        <label>{t("Sprawdzanie pisowni", "Spelling policy")}<select value={mode} onChange={event => setMode(event.target.value)}>
          <option value="strict">{t("Ścisłe", "Strict")}</option>
          <option value="literal">{t("Dosłowne", "Literal")}</option>
          <option value="tolerant">{t("Toleruj drobną literówkę", "Allow a minor typo")}</option>
          <option value="meaning">{t("Oceń inne sformułowanie ręcznie", "Review alternative wording manually")}</option>
        </select></label>
        <label><input type="checkbox" checked={diacritics} onChange={event => setDiacritics(event.target.checked)} /> {t("Wymagaj znaków diakrytycznych", "Require diacritics")}</label>
        <label>{t("Limit w minutach (opcjonalny)", "Time limit in minutes (optional)")}<input type="number"
          min={1} max={480} value={minutes ?? ""} onChange={event => setMinutes(event.target.value ? Number(event.target.value) : null)} /></label>
        <fieldset className="exam-types">
          <legend>{t("Typy i proporcje", "Question types and proportions")}</legend>
          {kinds.map(([kind, pl, en]) => <div key={kind}>
            <label><input type="checkbox" checked={kind in weights} onChange={event => {
              const next = { ...weights };
              if (event.target.checked) next[kind] = 1; else delete next[kind];
              setWeights(next);
            }} /> {t(pl, en)}</label>
            {kind in weights && <input type="number" min={1} max={100} required aria-label={t("Waga", "Weight") + " · " + t(pl, en)}
              value={weights[kind] || ""} onChange={event => setWeights({ ...weights, [kind]: Number(event.target.value) })} />}
          </div>)}
        </fieldset>
        <SessionProfiles mode="exam" settings={settings} t={t} disabled={disabled} options={{count,direction,language,mode,diacritics,minutes,weights}} apply={profile=>{setCount(Number(profile.count));if(!params.has("direction"))setDirection(String(profile.direction));setLanguage(profile.language as "pl"|"en");setMode(String(profile.mode));setDiacritics(Boolean(profile.diacritics));setMinutes(profile.minutes as number|null);setWeights(profile.weights as Record<string,number>);setPreview(undefined);}}/>
        <button className="primary" disabled={!Object.keys(weights).length||busy} aria-busy={busyAction==="preview"}>{t("Przygotuj arkusz", "Prepare test sheet")}<BusyIndicator active={busyAction==="preview"}/></button>
      </fieldset>
      {error && <p role="alert">{error}</p>}
    </form>
    {preview && <section className="panel catalog-form" aria-live="polite">
      <h2>{t("Podgląd arkusza", "Test sheet preview")}</h2>
      <p>{t("Karty", "Cards")} {preview.cards}/{count} · {t("Pytania", "Questions")} {preview.questions} · {t("Maksimum", "Maximum")} {preview.maximum} {t("pkt", "pts")}</p>
      {preview.cards < count && <p role="status">{t("Arkusz zawiera mniej kart niż wybrano.",
        "The test sheet contains fewer cards than requested.")}</p>}
      {preview.quality && <>
        <h3>{t("Dostępne pytania według typu", "Available questions by type")}</h3>
        <ul>{Object.entries(preview.quality.available).map(([kind, amount]) =>
          <li key={kind}>{kindName(kind, t)} · {amount}</li>)}</ul>
        {!!preview.quality.issue_count && <details>
          <summary>{t("Uwagi do pytań", "Question quality notes")} · {preview.quality.issue_count}</summary>
          <ul>{preview.quality.issues.map(issue => <li key={[issue.card, issue.direction, issue.code].join("/")}>
            {({ equivalent: t("To pytanie ma kilka możliwych odpowiedzi.", "This question has multiple possible answers."),
                duplicate_options: t("Warianty odpowiedzi się powtarzają.", "Answer options are repeated."),
                few_distractors: t("Za mało rozróżnialnych błędnych wariantów.", "Too few distinct wrong options."),
                missing_audio: t("Brakuje nagrania do testu.", "The test recording is missing.") } as Record<string, string>)[issue.code]}
            {" · "}{settings.role === "edit" && <Link to={"/edit/" + issue.set + "#card-" + issue.card + "-" + issue.direction}>
              {t("Otwórz fiszkę", "Open card")}</Link>}
          </li>)}</ul>
        </details>}
      </>}
      {!!preview.questions ? <>
        <ul>{Object.entries(preview.distribution).map(([kind, cards]) => <li key={kind}>{kindName(kind, t)} · {cards} {t("kart", "cards")}</li>)}</ul>
        {minutes !== null && <p>{t("Po upływie czasu serwer odda ostatnie zapisane odpowiedzi, także po zamknięciu strony.",
          "At the deadline, the server submits the last saved answers, even after you close the page.")}</p>}
        <button className="primary" disabled={disabled} aria-busy={busyAction==="start"} onClick={() => void start()}>{t("Rozpocznij test", "Start test")}<BusyIndicator active={busyAction==="start"}/></button>
      </> : <p>{t("Brak pytań dla tych ustawień. Zmień zakres, kierunek lub typy.", "No questions fit these settings. Change the scope, direction or types.")}</p>}
    </section>}
    {!!recent.data?.length && <section className="panel">
      <h2>{t("Historia podejść", "Attempt history")}</h2>
      <ul>{recent.data.map(item => <li key={item.id}><Link to={"/exam/" + item.id}>
        {sets.find(set => set.id === item.set_id)?.title ?? t("Test", "Test")} · {new Date(item.started_at).toLocaleString(settings.global.language)}</Link>
        {" · " + (item.status === "closed" ? t("Oddany", "Submitted") : item.status === "paused" ? t("Wstrzymany", "Paused") : t("W toku", "In progress"))}
      </li>)}</ul>
    </section>}
  </>;
}

function LocalDrafts({ draft, questions, t }: { draft: Draft; questions: Question[]; t: Translate }) {
  return <>{draft.old.filter(([, entry]) => Object.keys(entry.answers).length > 0).map(([lease, entry]) =>
    <details className="panel exam-no-print" key={lease}>
      <summary>{t("Lokalny szkic z wcześniejszego zapisu", "Local draft from an earlier edit")}</summary>
      {questions.filter(question => question.id in entry.answers).map(question => <div key={question.id}>
        <Prompt item={question} t={t} /><AnswerFields item={question} t={t} value={entry.answers[question.id]}
          setValue={() => undefined} disabled />
      </div>)}
      <DiscardDraft t={t} discard={()=>draft.discardLocal(Number(lease))}/>
    </details>)}</>;
}

function KeySupplement({ question, result, t }: { question: Question; result: ExamResult; t: Translate }) {
  if (question.type === "truth") return <p>{t("Klucz", "Answer key")} · {result.solution?.includes("yes") ? t("Prawda", "True") : t("Fałsz", "False")}</p>;
  if (question.type === "diagram" && question.image && result.solution?.length) {
    return <Picture media={question.image} t={t} practice picked={result.solution[0]} />;
  }
  if (question.type === "image-choice") return <div className="form-actions">
    {question.choices?.filter(choice => result.solution?.includes(choice.id) && choice.image).map(choice =>
      <img className="exam-key-image" key={choice.id} src={mediaUrl(choice.image!)} alt={t("Poprawny obraz", "Correct image")} />)}
  </div>;
  return null;
}

function PrintableFields({ question, t }: { question: Question; t: Translate }) {
  if (question.type === "truth") return <p>□ {t("Prawda", "True")} · □ {t("Fałsz", "False")}</p>;
  if (question.type === "match") return <div className="exam-match-print">
    <ol>{question.left?.map(choice => <li key={choice.id}>{choice.label} ____</li>)}</ol>
    <ol type="A">{question.choices?.map(choice => <li key={choice.id}>{choice.label}</li>)}</ol>
  </div>;
  if (question.choices?.length) return <ul className="exam-print-choices">
    {question.choices.map(choice => <li key={choice.id}>□ {choice.label ?? (choice.image &&
      <img className="exam-key-image" src={mediaUrl(choice.image)} alt={t("Wariant obrazkowy", "Image option")} />)}</li>)}
  </ul>;
  return <>{question.type === "dictation" && <p>{t("Odsłuchaj nagranie w aplikacji.", "Play the recording in the app.")}</p>}
    {Array.from({ length: question.fields ?? (question.type === "open" ? 4 : 1) }, (_, index) =>
      <div className="exam-writing-line" key={index} />)}</>;
}

function ExamReview({ data, t, canCorrect, disabled, command, settings }: {
  data: ExamState; t: Translate; canCorrect: boolean; disabled: boolean; settings: Settings;
  command: (action: string, values?: object) => Promise<void>;
}) {
  const [before,setBefore]=useState("");
  const history=useQuery({queryKey:["study","exam-history"],queryFn:()=>api<History[]>("exams")});
  const comparison=useQuery({queryKey:["study","exam-compare",data.id,before,data.revision],enabled:!!before,queryFn:()=>api<Record<string,number>>("exams/"+data.id+"/compare/"+before)});
  return <section className="exam-review">
    <section className="panel exam-no-print"><label>{t("Porównaj z innym podejściem","Compare with another attempt")}<select value={before} onChange={event=>setBefore(event.target.value)}><option value="">—</option>{history.data?.filter(item=>item.status==="closed"&&item.id!==data.id).map(item=><option key={item.id} value={item.id}>{new Date(item.started_at).toLocaleString()}</option>)}</select></label>
    {comparison.isError&&<p role="alert">{t("Nie można porównać podejść","Could not compare attempts")}</p>}
    {comparison.data&&<><p>{t("Wspólne pytania","Comparable questions")}: {comparison.data.common} · {t("Nieporównywalne","Not comparable")}: {comparison.data.unmatched_before} / {comparison.data.unmatched_after}</p>{comparison.data.common>0&&<ul>{([['improved','Poprawione','Improved'],['still_wrong','Nadal błędne','Still incorrect'],['worse','Pogorszone','Worse'],['still_correct','Nadal poprawne','Still correct'],['partial','Częściowo (w nadal błędnych)','Partial (among still incorrect)']] as const).map(([key,pl,en])=><li key={key}>{t(pl,en)}: {comparison.data[key]}</li>)}</ul>}</>}
    </section>
    {data.results.map((result, index) => {
      const question = data.questions[index];
      return <article className="panel exam-question" key={result.id}>
        <h2>{t("Pytanie", "Question")} {index + 1}</h2>
        <Prompt item={question} t={t} />
        <KeySupplement question={question} result={result} t={t} />
        <Feedback item={{ ...result, prompt: "" }} t={t} allowed={canCorrect} busy={disabled} canAlias={false} settings={settings}
          correct={(decision, criteria) => void command("correct", { attempt_id: result.id, decision, criteria })}
          undo={() => void command("correct", { attempt_id: result.id, undo: true })} alias={() => undefined} />
        <Sources records={result.citations ?? []} />
        {result.issue && <p>{result.issue.excluded ? t("Wykluczone z punktacji", "Excluded from scoring") :
          t("Zgłoszone pytanie", "Reported question")} · {result.issue.reason}</p>}
        {data.generated && !result.issue?.excluded && <div className="form-actions exam-no-print">
          {!result.issue && <button disabled={disabled} onClick={() => {
            const reason = window.prompt(t("Co jest wadliwe w pytaniu?", "What is wrong with this question?"))?.trim();
            if (reason) void command("report", { question: result.question_id, reason: reason.slice(0, 500) });
          }}>{t("Zgłoś pytanie", "Report question")}</button>}
          {settings.role === "edit" && <button disabled={disabled} onClick={() => {
            const reason = result.issue?.reason || window.prompt(t("Dlaczego wykluczyć to pytanie?", "Why exclude this question?"))?.trim();
            if (reason) void command("exclude", { question: result.question_id, reason: reason.slice(0, 500) });
          }}>{t("Wyklucz z punktacji", "Exclude from scoring")}</button>}
        </div>}
      </article>;
    })}
  </section>;
}

function duration(milliseconds: number) {
  const seconds = Math.ceil(Math.max(0, milliseconds) / 1000);
  return Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0");
}

export function ExamSession({ settings, t, offline }: Props) {
  const { id = "" } = useParams();
  const queryKey = examKey(id);
  const query = useQueryClient();
  const navigate = useNavigate();
  const session = useQuery({ queryKey, queryFn: () => api<ExamState>("exams/" + id) });
  const data = session.data;
  const draft = useExamDraft(id, settings, offline, data);
  useUnsavedChanges(draft.hasDraft, t("Część odpowiedzi może zniknąć po wyjściu. Opuścić test?",
    "Some answers may be lost. Leave the test?"));
  const [mapExpanded,setMapExpanded]=useState(false);
  const [layout, setLayout] = useState<"sheet" | "single">("single");
  const [readIndex, setReadIndex] = useState<number>();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [remaining, setRemaining] = useState<number>();
  const [reviewSubmit,setReviewSubmit]=useState(false);
  const reviewModal=useModal();
  useEffect(()=>{if(reviewSubmit&&data?.status!=="closed")reviewModal.open();else reviewModal.close();},[reviewSubmit,data?.status]);
  const actionBusy = useRef(false);
  const commands = useSessionCommand();
  const savingCommand = useDelayed(busy,180);
  const reviewed = useRef<string | undefined>(undefined);
  const refetch = session.refetch;
  useEffect(() => {
    if (!data?.deadline_ms || data.status === "closed") return;
    const at = performance.now();
    const initial = data.deadline_ms - data.server_ms;
    let refetched = false;
    function tick() {
      const left = Math.max(0, initial - (performance.now() - at));
      setRemaining(left);
      if (!left && !offline && !refetched) { refetched = true; void refetch(); }
    }
    tick();
    const handle = window.setInterval(tick, 250);
    return () => window.clearInterval(handle);
  }, [data?.deadline_ms, data?.server_ms, data?.status, offline, refetch]);

  async function command(action: string, values: object = {}) {
    if (!data || offline || actionBusy.current) return;
    actionBusy.current = true;
    setBusy(true); setMessage("");
    try {
      if (!commands.pending.current && (action === "submit" || action === "pause") && !await draft.flush()) {
        if ((query.getQueryData<ExamState>(queryKey)??data).status !== "closed") throw Error();
      }
      const latest = query.getQueryData<ExamState>(queryKey) ?? data;
      if (latest.status === "closed" && action === "pause") return;
      if (action === "submit" && latest.status !== "closed" && !commands.pending.current) {
        if (!latest.can_write || latest.status!=="active") throw Error();
        const version = JSON.stringify([latest.revision,latest.lease,latest.missing]);
        if (!reviewSubmit || reviewed.current !== version) {
          if(reviewSubmit)setMessage(t("Stan testu się zmienił. Sprawdź go ponownie przed oddaniem.","The exam changed. Review it again before submitting."));
          reviewed.current=version;setReviewSubmit(true);return;
        }
        values = { confirm_blank: latest.missing.length > 0 };
      }
      if (action === "submit" && latest.status === "closed" && !commands.pending.current) {setReviewSubmit(false);return;}
      const {result:reply} = await commands.send<ExamState>(settings,latest.revision,"exams/"+id+"/action",action,values,{operation:{action,...values}});
      if (["same", "variant", "retry"].includes(action)) {
        navigate((action === "retry" ? "/exercise/" : "/exam/") + reply.id);
      } else {
        if(action==="submit")setReviewSubmit(false);
        if (action === "takeover" || action === "resume") setReadIndex(undefined);
        query.setQueryData<ExamState>(queryKey, previous => previous && previous.revision > reply.revision ? previous : reply);
      }
    } catch {
      setMessage(t("Nie udało się wykonać operacji. Sprawdź zapis i spróbuj ponownie.", "Could not complete the action. Check the save and try again."));
      if(!commands.pending.current) void refetch();
    } finally { actionBusy.current = false; setBusy(false); }
  }

  if (!data) return <StudyUnavailable t={t} error={session.error} retry={session.isError ? () => void session.refetch() : undefined} />;
  const closed = data.status === "closed";
  const timed = data.deadline_ms !== null;
  const timedOut = timed && remaining === 0;
  const usable = data.can_write && data.status === "active" && !timedOut && !busy && !commands.uncertain;
  const answers = data.can_write && !closed ? { ...data.answers, ...draft.current.answers } : data.answers;
  const marks = data.can_write && !closed ? { ...data.marked, ...draft.current.marked } : data.marked;
  const current = readIndex ?? (data.can_write ? draft.current.position : undefined) ?? data.position;
  const missing = data.questions.filter(question => isUnanswered(question, answers[question.id] ?? null));
  const show = (index: number) => {
    if (usable) {
      setReadIndex(undefined);
      draft.edit(data.lease, { position: index });
    }
    else setReadIndex(index);
    if (layout === "sheet") document.getElementById("exam-question-" + index)?.focus();
  };
  const parts = layout === "single" ? [current] : data.questions.map((_, index) => index);
  const canCorrect = !timed || settings.role === "edit";
  const cited = data.results.find(row => row.citations?.length)?.citations?.[0];
  return <div className="exam-screen">
    <Link className="exam-no-print" to="/exam">{t("← Testy", "← Tests")}</Link>
    <h1 id="page-title" tabIndex={-1}>{closed ? t("Wynik testu", "Test result") : t("Arkusz testu", "Test sheet")}</h1>
    {message && <p className="exam-no-print" role="alert">{message}</p>}
    {savingCommand&&<p role="status">{t("Zapisywanie…","Saving…")}</p>}
    {commands.uncertain && <p role="status">{t("Nie znamy wyniku zapisu.","Save outcome unknown.")} <button disabled={offline||busy} onClick={()=>void command(commands.uncertain!.action,commands.uncertain!.values)}>{t("Sprawdź i ponów","Check and retry")}</button></p>}
    {draft.localError && <p className="exam-no-print" role="alert">{t("Pamięć lokalna jest niedostępna. Nie zamykaj strony przed zapisem.",
      "Local storage is unavailable. Keep this page open until your answers are saved.")}</p>}
    {timed && !closed && <p className="exam-no-print"><strong>{t("Pozostały czas", "Time left")} · {duration(remaining ?? data.deadline_ms! - data.server_ms)}</strong></p>}
    {!closed && <SaveStatus t={t} phase={draft.failed?"unknown":draft.saving?"sending":draft.pending?"memory":"saved"}/>}
    {draft.failed && <div className="exam-no-print">
      <p role="status">{errorMessage(draft.failure, t, true) ?? t("Nie udało się potwierdzić zapisu.", "Could not confirm the save.")}
        {" "}{t("Szkic odpowiedzi jest nadal w tej karcie.", "The answer draft is still in this tab.")}</p>
      {draft.pending && data.can_write && <button disabled={offline || draft.saving} onClick={() => void draft.retrySave()}>
        {t("Ponów zapis", "Retry save")}</button>}
    </div>}
    {offline && !closed && <p className="exam-no-print" role="alert">{timed ?
      t("Brak połączenia. Czas nadal biegnie. Nie zamykaj karty z niezapisanymi odpowiedziami.",
        "Offline. The timer continues. Keep this tab open with unsaved answers.") :
      t("Brak połączenia. Odpowiedzi trafią na serwer po powrocie połączenia, jeśli karta pozostanie otwarta.",
        "Offline. Answers will sync when the connection returns if this tab stays open.")}</p>}
    {!closed && !data.can_write && <p className="exam-no-print" role="status">{t("Test jest otwarty do edycji na innym urządzeniu.",
      "Another device is editing this test.")} <button disabled={offline || busy} onClick={() => {
      if (window.confirm(t("Przejąć test z ostatnimi zapisanymi odpowiedziami?", "Take over with the last saved answers?"))) void command("takeover");
    }}>{t("Przejmij test", "Take over test")}</button></p>}
    <LocalDrafts draft={draft} questions={data.questions} t={t} />
    {closed && data.summary ? <>
      <p className="exam-score"><strong>{data.summary.points}/{data.summary.maximum} {t("pkt", "pts")} · {
        data.summary.percent.toLocaleString(settings.global.language, { minimumFractionDigits: 1 })}%</strong>
        {data.summary.pending && " · " + t("Wynik wstępny", "Provisional score")}</p>
      {data.closed_by === "timeout" && <p>{t("Serwer oddał test po upływie czasu.", "The server submitted the test at the deadline.")}</p>}
      <div className="form-actions exam-no-print">
        <button onClick={() => window.print()}>{t("Drukuj wynik i klucz", "Print result and answer key")}</button>
        <button disabled={busy || offline} onClick={() => void command("same")}>{t("Powtórz ten arkusz", "Repeat this sheet")}</button>
        {!data.generated && <button disabled={busy || offline} onClick={() => void command("variant")}>{t("Nowy wariant", "New variant")}</button>}
        {hasFeature(settings.capabilities, "assistant") && <Link to={"/assistant" + (cited ? "?source=" + cited.material : "")}>{t("Omów z asystentem", "Discuss with the assistant")}</Link>}
        {!!data.summary.wrong && <button className="primary" disabled={busy || offline} onClick={() => void command("retry")}>
          {t("Trenuj błędy", "Practice mistakes")} · {data.summary.wrong}</button>}
      </div>
      {(Object.keys(data.late).length > 0 || draft.pending) && <details className="panel exam-no-print">
        <summary>{t("Spóźniony szkic", "Late draft")}</summary>
        <p>{t("Ten szkic nie zmienia wyniku.", "This draft does not affect the score.")}</p>
        {data.questions.filter(question => question.id in data.late || question.id in draft.current.answers).map(question =>
          <div key={question.id}><Prompt item={question} t={t} />
            <AnswerFields item={question} t={t} value={(question.id in draft.current.answers ? draft.current.answers : data.late)[question.id]}
              setValue={() => undefined} disabled />
          </div>)}
      </details>}
      <ExamReview data={data} t={t} canCorrect={canCorrect} disabled={busy || offline} command={command} settings={settings} />
    </> : <>
      <div className="form-actions exam-no-print">
        <button aria-pressed={layout === "single"} onClick={() => setLayout("single")}>{t("Jedno pytanie", "One question")}</button>
        <button aria-pressed={layout === "sheet"} onClick={() => setLayout("sheet")}>{t("Cały arkusz", "Full sheet")}</button>
        <button onClick={() => window.print()}>{t("Drukuj arkusz", "Print test sheet")}</button>
      </div>
      <p className="exam-no-print" role="status">{t("Niepełne pytania", "Unanswered or incomplete")} · {missing.length}/{data.questions.length} · {t("Do powrotu","Marked")} {data.questions.filter(question=>marks[question.id]).length}
        {data.can_write && " · " + (draft.saving ? t("Zapisywanie…", "Saving…") : draft.failed || draft.pending ?
          t("Oczekuje na zapis", "Awaiting save") : t("Zapis potwierdzony", "Save confirmed"))}</p>
      <div className="exam-no-print exam-map-region" data-collapsible={data.questions.length>10||undefined} data-expanded={mapExpanded}>
      <button className="exam-map-toggle" aria-expanded={mapExpanded} onClick={()=>setMapExpanded(value=>!value)}>{t("Mapa pytań","Question map")} · {current+1}/{data.questions.length}</button>
      <nav className="exam-map" aria-label={t("Mapa pytań", "Question map")}>
        {data.questions.map((question, index) => <button key={question.id} onClick={() => {show(index);setMapExpanded(false);requestAnimationFrame(()=>document.getElementById("exam-question-"+index)?.focus());}}
          className={missing.includes(question) ? "exam-missing" : "exam-answered"} aria-current={current === index ? "step" : undefined}
          aria-label={t("Pytanie", "Question") + " " + (index + 1) + " · " + (missing.includes(question)?t("brak odpowiedzi","unanswered"):t("odpowiedziano","answered")) + (marks[question.id] ? " · " + t("do powrotu", "marked for review") : "")}>
          {index + 1}{!missing.includes(question)&&<span aria-hidden="true"> ✓</span>}{marks[question.id] && <span aria-hidden="true"> ★</span>}</button>)}
      </nav>
      <p className="exam-map-legend"><span>✓ {t("Odpowiedziano","Answered")}</span><span className="legend-missing">{t("Brak odpowiedzi","Unanswered")}</span><span className="legend-current">{t("Bieżące","Current")}</span><span>★ {t("Do powrotu","Marked")}</span></p>
      </div>
      {data.status === "paused" && <p className="exam-no-print" role="status">{t("Test wstrzymany.", "Test paused.")}
        {data.can_write && <button disabled={offline || busy} onClick={() => void command("resume")}>{t("Wznów", "Resume")}</button>}</p>}
      <div className="exam-live exam-no-print">
        {parts.map(index => {
          const question = data.questions[index];
          return <article className="panel exam-question" key={question.id} id={"exam-question-" + index} tabIndex={-1}>
            <div className="title-row"><h2>{t("Pytanie", "Question")} {index + 1}</h2>
              <button aria-pressed={Boolean(marks[question.id])} disabled={!usable}
                onClick={() => draft.edit(data.lease, { marked: { [question.id]: !marks[question.id] } })}>
                {marks[question.id] ? t("Usuń oznaczenie", "Clear review mark") : t("Oznacz do powrotu", "Mark for review")}</button>
            </div>
            {question.id in draft.current.answers ? <p role="status">{t("Oczekuje na zapis", "Awaiting save")}</p>
              : question.id in data.answers && <p>{t("Odpowiedź zapisana", "Answer saved")}</p>}
            <Prompt item={question} t={t} />
            <AnswerFields item={question} t={t} disabled={!usable} value={answers[question.id] ?? null}
              setValue={value => draft.edit(data.lease, { answers: { [question.id]: value } })} />
          </article>;
        })}
      </div>
      <div className="form-actions exam-no-print">
        {layout === "single" && <>
          <button disabled={current === 0} onClick={() => show(current - 1)}>{t("Poprzednie", "Previous")}</button>
          <button disabled={current === data.questions.length - 1} onClick={() => show(current + 1)}>{t("Następne", "Next")}</button>
        </>}
        {!timed && usable && <button disabled={offline} onClick={() => void command("pause")}>{t("Wstrzymaj", "Pause")}</button>}
        <button className="primary" disabled={!usable || offline} onClick={() => void command("submit")}>{t("Oddaj test", "Submit test")}</button>
      </div>
      <Modal modal={reviewModal} className="panel exam-no-print" aria-labelledby="review-submit-title" onCancel={()=>setReviewSubmit(false)}>
        <h2 id="review-submit-title">{t("Sprawdź przed oddaniem","Review before submitting")}</h2><p>{t("Pozostały czas","Time remaining")}: {timed?duration(remaining??0):t("Bez limitu","Unlimited")} · {draft.hasDraft?t("Oczekuje na zapis","Awaiting save"):t("Zapisano","Saved")}</p>
        {message&&<p role="alert">{message}</p>}
        {commands.uncertain&&<button disabled={offline||busy} onClick={()=>void command(commands.uncertain!.action,commands.uncertain!.values)}>{t("Sprawdź i ponów","Check and retry")}</button>}
        {draft.hasDraft&&<button disabled={offline||busy} onClick={()=>void draft.flush()}>{t("Ponów zapis","Retry save")}</button>}
        <p>{t("Braki","Unanswered")}: {missing.length}</p><div className="form-actions">{data.questions.map((question,index)=>(missing.includes(question)||marks[question.id])&&<button key={question.id} onClick={()=>{setReviewSubmit(false);show(index);}}>{index+1} {missing.includes(question)?t("Brak","Blank"):t("Do powrotu","Marked")}</button>)}</div>
        <button disabled={!usable||offline} onClick={()=>void command("submit")}>{t("Potwierdź oddanie","Confirm submission")}</button><button data-dialog-focus onClick={()=>setReviewSubmit(false)}>{t("Wróć do arkusza","Return to sheet")}</button>
      </Modal>
      <section className="exam-print" aria-hidden="true">
        {data.questions.map((question, index) => <article className="exam-question" key={question.id}>
          <h2>{t("Pytanie", "Question")} {index + 1} · {question.maximum} {t("pkt", "pts")}</h2>
          <Prompt item={question} t={t} ordered />
          <PrintableFields question={question} t={t} />
        </article>)}
      </section>
    </>}
  </div>;
}

function DiscardDraft({t,discard}:{t:Translate;discard:()=>void}) {
 const confirm=useConfirm();
 return <><button onClick={async()=>{if(await confirm.ask({title:t("Usunąć lokalny szkic?","Delete local draft?"),consequence:t("Niezapisane lokalne odpowiedzi znikną.","Unsaved local answers will be lost."),accept:t("Usuń szkic","Delete draft"),cancel:t("Anuluj","Cancel")}))discard();}}>{t("Usuń lokalny szkic","Delete local draft")}</button>{confirm.dialog}</>;
}
