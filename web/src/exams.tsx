import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api, envelope, type Settings } from "./api";
import { mediaUrl, Picture } from "./cardMedia";
import { AnswerFields, Feedback, Prompt, kinds, type Given, type Question } from "./exercises";
import { examKey, isUnanswered, useExamDraft, type ExamResult, type ExamState, type ExamStatus } from "./examDraft";
import type { Translate } from "./i18n";
import { Sources } from "./assistant";

type Preview = { token: string; cards: number; scope: number; questions: number; distribution: Record<string, number>; maximum: number };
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
  const [direction, setDirection] = useState("alternating");
  const [language, setLanguage] = useState(settings.global.language);
  const [mode, setMode] = useState("strict");
  const [diacritics, setDiacritics] = useState(true);
  const [weights, setWeights] = useState<Record<string, number>>({ choice: 1, truth: 1, match: 1, written: 1 });
  const [seed] = useState(() => crypto.getRandomValues(new Uint32Array(1))[0] % 2147483648);
  const [preview, setPreview] = useState<Preview>();
  const [busy, setBusy] = useState(false);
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
    setError(""); setBusy(true);
    try { setPreview(await api<Preview>("exams/preview", config)); }
    catch { setPreview(undefined); setError(t("Nie udało się przygotować arkusza.", "Could not prepare the test sheet.")); }
    finally { setBusy(false); }
  }
  async function start() {
    if (!preview?.questions) return;
    if (minutes && !window.confirm(t("Czas będzie biegł po zamknięciu strony. Po terminie serwer odda ostatnie potwierdzone odpowiedzi. Rozpocząć?",
      "The timer continues after you close the page. At the deadline the server submits the last confirmed answers. Start?"))) return;
    setError(""); setBusy(true);
    try {
      const exam = await api<{ id: string }>("exams", { ...envelope(settings), settings: config, token: preview.token });
      void query.invalidateQueries({ queryKey: ["study", "exam-history"] });
      navigate("/exam/" + exam.id);
    } catch {
      setPreview(undefined);
      setError(t("Nie udało się rozpocząć. Ponownie przygotuj arkusz.", "Could not start. Prepare the sheet again."));
    } finally { setBusy(false); }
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
        <button className="primary" disabled={!Object.keys(weights).length}>{t("Przygotuj arkusz", "Prepare test sheet")}</button>
      </fieldset>
      {error && <p role="alert">{error}</p>}
    </form>
    {preview && <section className="panel catalog-form" aria-live="polite">
      <h2>{t("Podgląd arkusza", "Test sheet preview")}</h2>
      <p>{t("Karty", "Cards")} {preview.cards}/{count} · {t("Pytania", "Questions")} {preview.questions} · {t("Maksimum", "Maximum")} {preview.maximum} {t("pkt", "pts")}</p>
      {!!preview.questions ? <>
        <ul>{Object.entries(preview.distribution).map(([kind, cards]) => <li key={kind}>{kindName(kind, t)} · {cards} {t("kart", "cards")}</li>)}</ul>
        {minutes !== null && <p>{t("Po upływie czasu serwer odda ostatnie zapisane odpowiedzi, także po zamknięciu strony.",
          "At the deadline, the server submits the last saved answers, even after you close the page.")}</p>}
        <button className="primary" disabled={disabled} onClick={() => void start()}>{t("Rozpocznij test", "Start test")}</button>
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
      <button onClick={() => {
        if (window.confirm(t("Usunąć ten niezapisany lokalny szkic?", "Delete this unsaved local draft?"))) draft.discardLocal(Number(lease));
      }}>{t("Usuń lokalny szkic", "Delete local draft")}</button>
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
  return <section className="exam-review">
    {data.results.map((result, index) => {
      const question = data.questions[index];
      return <article className="panel exam-question" key={result.id}>
        <h2>{t("Pytanie", "Question")} {index + 1}</h2>
        <Prompt item={question} t={t} />
        <KeySupplement question={question} result={result} t={t} />
        <Feedback item={{ ...result, prompt: "" }} t={t} allowed={canCorrect} busy={disabled} canAlias={false} settings={settings}
          correct={(decision, criteria) => void command("correct", { attempt_id: result.id, decision, criteria })} alias={() => undefined} />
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
  const [layout, setLayout] = useState<"sheet" | "single">("single");
  const [readIndex, setReadIndex] = useState<number>();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [remaining, setRemaining] = useState<number>();
  const actionBusy = useRef(false);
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
      if ((action === "submit" || action === "pause") && !await draft.flush()) throw Error();
      const latest = query.getQueryData<ExamState>(queryKey) ?? data;
      if (latest.status === "closed" && action === "pause") return;
      if (action === "submit" && latest.status !== "closed") {
        if (latest.missing.length && !window.confirm(t("Oddać test mimo pustych pól?", "Submit with unanswered fields?"))) return;
        values = { confirm_blank: latest.missing.length > 0 };
      }
      if (action === "submit" && latest.status === "closed") return;
      const reply = await api<ExamState>("exams/" + id + "/action", { ...envelope(settings, latest.revision),
        operation: { action, ...values } });
      if (["same", "variant", "retry"].includes(action)) {
        navigate((action === "retry" ? "/exercise/" : "/exam/") + reply.id);
      } else {
        if (action === "takeover" || action === "resume") setReadIndex(undefined);
        query.setQueryData<ExamState>(queryKey, previous => previous && previous.revision > reply.revision ? previous : reply);
      }
    } catch {
      setMessage(t("Nie udało się wykonać operacji. Sprawdź zapis i spróbuj ponownie.", "Could not complete the action. Check the save and try again."));
      void refetch();
    } finally { actionBusy.current = false; setBusy(false); }
  }

  if (!data) return <p role={session.isError ? "alert" : "status"}>{session.isError ?
    t("Nie można otworzyć testu.", "Could not open the test.") : t("Ładowanie testu…", "Loading the test…")}</p>;
  const closed = data.status === "closed";
  const timed = data.deadline_ms !== null;
  const timedOut = timed && remaining === 0;
  const usable = data.can_write && data.status === "active" && !timedOut && !busy;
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
    {draft.localError && <p className="exam-no-print" role="alert">{t("Pamięć lokalna jest niedostępna. Nie zamykaj strony przed zapisem.",
      "Local storage is unavailable. Keep this page open until your answers are saved.")}</p>}
    {timed && !closed && <p className="exam-no-print"><strong>{t("Pozostały czas", "Time left")} · {duration(remaining ?? data.deadline_ms! - data.server_ms)}</strong></p>}
    {offline && !closed && <p className="exam-no-print" role="alert">{timed ?
      t("Brak połączenia. Czas nadal biegnie. Odpowiedzi bez potwierdzenia zostaną zachowane jako szkic.",
        "Offline. The timer continues. Unconfirmed answers are kept as a draft.") :
      t("Brak połączenia. Odpowiedzi zapisują się lokalnie i trafią na serwer po powrocie połączenia.",
        "Offline. Answers are saved locally and will sync when the connection returns.")}</p>}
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
        <Link to={"/assistant" + (cited ? "?source=" + cited.material : "")}>{t("Omów z asystentem", "Discuss with the assistant")}</Link>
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
      <p className="exam-no-print" role="status">{t("Niepełne pytania", "Unanswered or incomplete")} · {missing.length}/{data.questions.length}
        {data.can_write && " · " + (draft.saving ? t("Zapisywanie…", "Saving…") : draft.failed || draft.pending ?
          t("Szkic lokalny", "Local draft") : t("Zapis potwierdzony", "Save confirmed"))}</p>
      <nav className="exam-map exam-no-print" aria-label={t("Mapa pytań", "Question map")}>
        {data.questions.map((question, index) => <button key={question.id} onClick={() => show(index)}
          className={missing.includes(question) ? "exam-missing" : "exam-answered"} aria-current={current === index ? "step" : undefined}
          aria-label={t("Pytanie", "Question") + " " + (index + 1) + (marks[question.id] ? " · " + t("do powrotu", "marked for review") : "")}>
          {index + 1}{marks[question.id] && <span aria-hidden="true"> ★</span>}</button>)}
      </nav>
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
