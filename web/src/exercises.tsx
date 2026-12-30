import { useSessionCommand } from "./sessionCommand";
import { useStudySound } from "./studySound";
import { RoundProgress, FeedbackHeading } from "./studyPresentation";
import { BusyIndicator, useDelayed } from "./pageStatus";
import { WrittenAnswerDiff } from "./writtenAnswerDiff";
import { StudyUnavailable } from "./pageStatus";
import { useRef, useState, type ReactNode } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, Navigate, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api, hasFeature, envelope, type Settings } from "./api";
import { AudioClip, mediaUrl, Picture, Rich, type Clip, type Media } from "./cardMedia";
import type { CatalogSet } from "./catalog";
import type { Translate } from "./i18n";
import { MeaningReview } from "./assistant";
import { SessionProfiles } from "./sessionProfiles";

export const kinds = [
  ["choice", "Wybór", "Choice"], ["truth", "Prawda / fałsz", "True / false"],
  ["match", "Dopasowanie", "Matching"], ["written", "Pisemne", "Written"],
  ["cloze", "Luki", "Blanks"], ["number", "Liczby", "Numbers"], ["formula", "Wzory", "Formulas"],
  ["image", "Rozpoznaj obraz", "Identify image"], ["image-choice", "Wybierz obraz", "Choose image"],
  ["diagram", "Wskaż obszar diagramu", "Select diagram region"], ["dictation", "Dyktando", "Dictation"],
  ["open", "Odpowiedź otwarta", "Open answer"],
] as const;
type Option = { id: string; label?: string; image?: string };
type Criterion = { label: string; points: number };
export type Question = { id: string; type: string; direction: "front" | "back"; language: "pl" | "en"; prompt: string;
  maximum: number; image?: Media; audio?: Clip; choices?: Option[]; left?: Option[];
  fields?: number; criteria?: Criterion[]; multiple?: boolean; proposed?: string; hint?: string };
export type Given = string | string[] | Record<string, string> | null;
export type Grade = { points: number; maximum: number; correct: boolean; pending: boolean; rule: string; reason?: string;
  diff?: {kind: string; given: string; expected: string}[]; criteria?: number[] };
export type Result = { id: string; question_id: string; type: string; answer: Given; grade: Grade; corrected?: boolean; model: string;
  explanation: string; prompt: string; criteria?: Criterion[]; rule_version: string; choices?: Option[]; left?: Option[] };
type Session = { id: string; revision: number; position: number; total: number; closed: boolean;
  contrast_check?: boolean;
  confusion_set?: string | null; graded: boolean; can_answer: boolean; question: Question | null; results: Result[];
  summary: { points: number; maximum: number; streak: number; wrong: string[]; pending: boolean } | null };
type Catalog = { items: { id: string; title: string }[]; folders: { id: string; name: string }[]; tags: { id: string; name: string }[] };
type Scope = { set_id: string | null; flashcard_id: string | null; folder_id: string | null; tag_id: string | null; selected: string[] | null;
  stars: boolean; errors: boolean; knowledge: string | null };
type Config = { filters: Scope; kind: string; direction: string; language: string; mode: string; diacritics: boolean; count: number; seed: number; graded: boolean };
type Preview = { scope: number; available: number; remove: (keyof Scope)[]; suggestion: string; example: Question | null };

const filterTitle = (key: keyof Scope, t: Translate) => ({
  set_id: t("zestaw", "set"), folder_id: t("folder", "folder"), tag_id: t("tag", "tag"),
  selected: t("zaznaczenie", "selected cards"), stars: t("gwiazdki", "stars"), errors: t("błędy", "errors"),
  knowledge: t("grupa wiedzy", "knowledge group"),
  flashcard_id: t("sesja fiszek", "flashcard session"),
})[key];

export function Prompt({ item, t, ordered }: { item: Question; t: Translate; ordered?: boolean }) {
  const title = kinds.find(kind => kind[0] === item.type);
  return <>
    <p className="muted">{title && t(title[1], title[2])} · {item.direction === "front" ? t("Odpowiedz pojęciem", "Answer with the term")
      : t("Odpowiedz definicją", "Answer with the definition")} ({item.language.toUpperCase()})</p>
    {item.prompt && <div className="question-copy"><Rich text={item.type === "cloze" ? item.prompt.replace(/\{\{(\d+)\}\}/g, " [$1] … ") : item.prompt} /></div>}
    {item.proposed && <blockquote><Rich text={item.proposed} /></blockquote>}
    {item.audio && <AudioClip clip={item.audio} />}
    {item.image && (item.type !== "diagram" || ordered) && <Picture media={item.image} t={t} practice={item.type === "diagram" || item.type === "image"} />}
  </>;
}

export function ExerciseSetup({ settings, t, offline }: { settings: Settings; t: Translate; offline: boolean }) {
  const [params] = useSearchParams();
  const [config, setConfig] = useState<Config>({
    filters: { set_id: params.get("set"), flashcard_id: params.get("flashcards"), folder_id: null, tag_id: null,
      selected: null, stars: false, errors: false, knowledge: null },
    kind: "written", direction: params.get("direction") === "front" ? "front" : "back", language: settings.global.language, mode: "strict", diacritics: true, count: 6, seed: 42, graded: false,
  });
  const [preview, setPreview] = useState<Preview>();
  const [busy, setBusy] = useState(false);
  const setupLock=useRef(false);
  const [busyAction,setBusyAction]=useState<"preview"|"start"|null>(null);
  const [error, setError] = useState("");
  const browse = useQuery({ queryKey: ["library", "exercise-catalog"], queryFn: () => api<Catalog>("catalog") });
  const cards = useQuery({ queryKey: ["library", config.filters.set_id], enabled: Boolean(config.filters.set_id),
    queryFn: () => api<CatalogSet>("catalog/set/" + config.filters.set_id) });
  const navigate = useNavigate();
  function change(patch: Partial<Config>) { setConfig(current => ({ ...current, ...patch })); setPreview(undefined); setError(""); }
  function filter(key: keyof Scope, value: Scope[keyof Scope]) {
    const next = { ...config.filters, [key]: value };
    if (key === "set_id") next.selected = null;
    change({ filters: next });
  }
  async function inspect(next = config) {
    if(setupLock.current||offline)return;setupLock.current=true;setBusyAction("preview");
    setBusy(true); setError(""); setPreview(undefined);
    try { setPreview(await api<Preview>("exercises/preview", next)); } catch { setError(t("Podgląd jest niedostępny.", "Preview unavailable.")); }
    finally { setupLock.current=false;setBusyAction(null);setBusy(false); }
  }
  async function start() {
    if(setupLock.current||offline)return;setupLock.current=true;setBusyAction("start");
    setBusy(true); setError("");
    try {
      const result = await api<{ id: string }>("exercises", { ...envelope(settings), settings: config });
      navigate("/exercise/" + result.id);
    } catch { setPreview(undefined); setError(t("Zakres się zmienił. Odśwież podgląd.", "The scope changed. Refresh the preview.")); }
    finally { setupLock.current=false;setBusyAction(null);setBusy(false); }
  }
  const filters = [
    ["set_id", t("Zestaw", "Set"), browse.data?.items.map(item => ({ id: item.id, name: item.title }))],
    ["folder_id", t("Folder lub kurs", "Folder or course"), browse.data?.folders],
    ["tag_id", t("Tag", "Tag"), browse.data?.tags],
  ] as const;
  const disabled = busy || offline;
  return <>
    <h1 id="page-title" tabIndex={-1}>{t("Ćwiczenia", "Exercises")}</h1>
    <div className="panel catalog-form">
      <fieldset className="catalog-filters assessment-filters" disabled={disabled}><legend>{t("Zakres", "Scope")}</legend>
        {config.filters.flashcard_id && <button onClick={() => filter("flashcard_id", null)}>
          {t("Usuń zakres z sesji fiszek", "Remove flashcard session scope")}</button>}
        {filters.map(([key, label, options]) => <label key={key}>{label}<select value={config.filters[key] ?? ""} onChange={event => filter(key, event.target.value || null)}>
          <option value="">{t("Dowolny", "Any")}</option>
          {config.filters[key] && !options?.some(item => item.id === config.filters[key]) &&
            <option value={config.filters[key] ?? ""}>{t("Bieżący", "Current")}</option>}
          {options?.map(item => <option value={item.id} key={item.id}>{item.name}</option>)}
        </select></label>)}
        <label>{t("Grupa wiedzy", "Knowledge group")} <select value={config.filters.knowledge ?? ""} onChange={event => filter("knowledge", event.target.value || null)}>
          <option value="">{t("Dowolna", "Any")}</option><option value="new">{t("Nierozpoczęte", "New")}</option>
          <option value="learning">{t("W nauce", "Learning")}</option><option value="known">{t("Opanowane", "Known")}</option>
        </select></label>
        <label><input type="checkbox" checked={config.filters.stars} onChange={event => filter("stars", event.target.checked)} /> {t("Tylko z gwiazdką", "Starred only")}</label>
        <label><input type="checkbox" checked={config.filters.errors} onChange={event => filter("errors", event.target.checked)} /> {t("Z wcześniejszym błędem", "Previously missed")}</label>
      </fieldset>
      {!!cards.data?.cards.length && <details><summary>{t("Zaznacz konkretne fiszki", "Select specific cards")}</summary>
        <div className="assessment-selection">{cards.data.cards.map(card => <label key={card.id}><input disabled={disabled} type="checkbox"
          checked={config.filters.selected?.includes(card.id) ?? false} onChange={event => {
            const selected = config.filters.selected ?? [];
            const next = event.target.checked ? [...selected, card.id] : selected.filter(id => id !== card.id);
            filter("selected", next.length ? next : null);
          }} /> {card.front}</label>)}</div>
      </details>}
      <fieldset className="catalog-filters assessment-filters" disabled={disabled}><legend>{t("Pytania i ocena", "Questions and grading")}</legend>
        <label>{t("Typ pytań", "Question type")}<select value={config.kind} onChange={event => change({ kind: event.target.value })}>
          {kinds.map(([kind, pl, en]) => <option key={kind} value={kind}>{t(pl, en)}</option>)}</select></label>
        <label>{t("Oczekiwana strona", "Answer side")}<select value={config.direction} onChange={event => change({ direction: event.target.value })}>
          <option value="back">{t("Definicja", "Definition")}</option><option value="front">{t("Pojęcie", "Term")}</option>
          <option value="alternating">{t("Na przemian", "Alternating")}</option><option value="language">{t("Według języka", "By language")}</option>
        </select></label>
        {config.direction === "language" && <label>{t("Język", "Language")}<select value={config.language} onChange={event => change({ language: event.target.value })}>
          <option value="pl">PL</option><option value="en">EN</option>
        </select></label>}
        <label>{t("Ocenianie tekstu", "Text grading")}<select value={config.mode} onChange={event => change({ mode: event.target.value })}>
          <option value="literal">{t("Dosłowne", "Literal")}</option><option value="strict">{t("Ścisłe językowe", "Language strict")}</option>
          <option value="tolerant">{t("Z tolerancją literówek", "Typo tolerance")}</option><option value="meaning">{t("Znaczeniowe z ręczną decyzją", "Meaning with manual review")}</option>
        </select></label>
        <label>{t("Liczba pytań", "Question count")}<input type="number" min="1" max="100" value={config.count}
          onChange={event => change({ count: Math.max(1, Math.min(100, Number(event.target.value) || 1)) })} /></label>
        <label><input type="checkbox" checked={config.diacritics} onChange={event => change({ diacritics: event.target.checked })} /> {t("Wymagaj znaków diakrytycznych", "Require diacritics")}</label>
        {settings.role === "edit" && <label><input type="checkbox" checked={config.graded} onChange={event => change({ graded: event.target.checked })} /> {t("Zadanie oceniane", "Graded activity")}</label>}
      </fieldset>
      <SessionProfiles mode="exercise" settings={settings} t={t} disabled={disabled} options={{...config}} apply={profile=>change({...profile,direction:params.has("direction")?config.direction:String(profile.direction??config.direction)})}/>
      <button className="primary" disabled={disabled || (config.filters.selected?.length ?? 0) > 120}
        onClick={() => void inspect()}>{t("Pokaż podgląd", "Show preview")}</button>
      {error && <p role="alert">{error}</p>}
      {busy && <p role="status">{t("Przygotowuję ćwiczenie…", "Preparing exercise…")}</p>}
    </div>
    {preview && <section className="panel">
      <h2>{t("Podgląd", "Preview")}</h2>
      <p>{t("Karty w zakresie", "Cards in scope")}: {preview.scope} · {t("Dostępne pytania", "Available questions")}: {preview.available}</p>
      {preview.example && <Prompt item={preview.example} t={t} ordered />}
      {preview.suggestion && <p>{settings.global.language === "pl" ? preview.suggestion : t("", "Change the scope, type, or requested number.")}</p>}
      <div className="form-actions">
        {preview.remove.map(key => <button key={key} disabled={disabled}
          onClick={() => filter(key, key === "errors" || key === "stars" ? false : null)}>
          {t("Usuń filtr", "Remove filter")} · {filterTitle(key, t)}</button>)}
        {preview.available > 0 && preview.available < config.count && <button disabled={disabled} onClick={() => {
          const next = { ...config, count: preview.available }; change(next); void inspect(next);
        }}>{t("Ustaw liczbę na", "Set count to")} {preview.available}</button>}
        {!preview.available && config.kind !== "written" && <button disabled={disabled} onClick={() => {
          const next = { ...config, kind: "written" }; change(next); void inspect(next);
        }}>{t("Zamień na pisemne", "Switch to written")}</button>}
        <button className="primary" disabled={disabled || preview.available !== config.count} aria-busy={busyAction==="start"} onClick={() => void start()}>
          {t("Rozpocznij", "Start")}<BusyIndicator active={busyAction==="start"}/></button>
      </div>
    </section>}
  </>;
}

export function Respond({ item, t, locked, send, support }: {
  item: Question; t: Translate; locked: boolean; send: (given: Given) => Promise<void>; support?: ReactNode;
}) {
  const [value, setValue] = useState<Given>(null);
  const [sending, setSending] = useState(false);
  const submitLock=useRef(false), composing=useRef(false);
  async function submit(given: Given) {
    if(locked||submitLock.current||composing.current)return;
    submitLock.current=true;setSending(true);
    try { await send(given); } finally { submitLock.current=false;setSending(false); }
  }
  const disabled = locked || sending;
  return <section className="panel">
    <Prompt item={item} t={t} />
    {support ?? (item.hint && <details><summary>{t("Podpowiedź", "Hint")}</summary><Rich text={item.hint} /></details>)}
    <form className="catalog-form" onCompositionStart={()=>{composing.current=true;}} onCompositionEnd={()=>{composing.current=false;}} onSubmit={event => { event.preventDefault(); void submit(value); }}>
      <AnswerFields item={item} t={t} value={value} setValue={setValue} disabled={disabled} />
      <div className="form-actions">
        <button className="primary" disabled={disabled}>{t("Sprawdź odpowiedź", "Submit answer")}</button>
        <button type="button" disabled={disabled} onClick={() => void submit(null)}>
          {support ? t("Nie wiem", "I don't know") : t("Pomiń", "Skip")}</button>
      </div>
    </form>
  </section>;
}

export function AnswerFields({ item, t, value, setValue, disabled }: { item: Question; t: Translate;
  value: Given; setValue: (given: Given) => void; disabled: boolean }) {
  const selected = Array.isArray(value) ? value : [];
  const matches = value && typeof value === "object" && !Array.isArray(value) ? value : {};
  const option = (id: string) => setValue(item.multiple ? (selected.includes(id) ? selected.filter(v => v !== id) : [...selected, id]) : [id]);
  return <fieldset className="assessment-controls" disabled={disabled}>
        {(item.type === "choice" || item.type === "image-choice" || item.type === "truth") &&
          <div className="form-actions">{(item.type === "truth" ? [{ id: "yes", label: t("Prawda", "True") }, { id: "no", label: t("Fałsz", "False") }] : item.choices ?? [])
            .map((choice, index) => <button type="button" className="assessment-option" aria-pressed={selected.includes(choice.id)} key={choice.id} onClick={() => option(choice.id)}>
              {choice.image ? <img src={mediaUrl(choice.image)} alt={t("Obraz ", "Image ") + (index + 1)} /> : choice.label}</button>)}</div>}
        {item.type === "match" && item.left?.map(left => <label key={left.id}>{left.label}<select value={matches[left.id] ?? ""}
          onChange={event => setValue({ ...matches, [left.id]: event.target.value })}><option value="">{t("Wybierz", "Choose")}</option>
          {item.choices?.map(choice => <option key={choice.id} value={choice.id}>{choice.label}</option>)}
        </select></label>)}
        {item.type === "diagram" && item.image && <>
          <Picture media={item.image} t={t} practice picked={selected[0]} select={disabled ? undefined : option} />
          <div className="form-actions">{item.image.regions?.map((region, index) => <button type="button" className="assessment-option" key={region.id}
            aria-pressed={selected.includes(region.id)} onClick={() => option(region.id)}>{t("Obszar ", "Region ") + (index + 1)}</button>)}</div>
        </>}
        {!["choice", "image-choice", "truth", "match", "diagram"].includes(item.type) && (
          item.type === "cloze" || (item.fields ?? 1) > 1
            ? Array.from({ length: item.fields ?? 1 }, (_, idx) => <label key={idx}>{t("Pole", "Field")} {idx + 1}
              <textarea rows={2} maxLength={4000} value={selected[idx] ?? ""} onChange={event => {
                const fields = Array.from({ length: item.fields ?? 1 }, (_, i) => selected[i] ?? "");
                fields[idx] = event.target.value; setValue(fields);
              }} /></label>)
            : <label>{t("Twoja odpowiedź", "Your answer")}<textarea rows={item.type === "open" ? 6 : 2}
              maxLength={4000} value={typeof value === "string" ? value : ""} onChange={event => setValue(event.target.value)} /></label>
        )}
        {item.criteria && <ul>{item.criteria.map((criterion, index) => <li key={index}>{criterion.label} · {criterion.points} {t("pkt", "pts")}</li>)}</ul>}
  </fieldset>;
}

export function GradeExplanation({ grade, t, showDiff = true }: { grade: Grade; t: Translate; showDiff?: boolean }) {
  const reasons = {
    sign: t("Sprawdź znak liczby.", "Check the sign of the number."),
    unit: t("Sprawdź jednostkę.", "Check the unit."),
    case: t("Wielkość liter we wzorze ma znaczenie.", "Letter case matters in this formula."),
    fragment: t("Brakuje wymaganej części odpowiedzi.", "A required part of the answer is missing."),
    accepted_typo: t("Zaliczono odpowiedź z dopuszczalną literówką.", "Accepted with an allowed typo."),
    different: t("Odpowiedź różni się od wzorca.", "The answer differs from the model."),
  } as Record<string, string>;
  return <>
    {grade.reason && reasons[grade.reason] && <p>{reasons[grade.reason]}</p>}
    {showDiff && !grade.correct && !grade.pending && grade.diff?.some(part => part.kind !== "equal") &&
      <WrittenAnswerDiff parts={grade.diff} t={t} />}
  </>;
}

export function Feedback({ item, t, allowed, canAlias, busy, correct, alias, settings, undo, fresh }: {
  fresh?: boolean; item: Result; t: Translate; allowed: boolean; canAlias: boolean; busy: boolean;
  correct: (decision: boolean | null, criteria: number[]) => void; alias: () => void; settings?: Settings; undo?: () => void;
}) {
  const [criteria, setCriteria] = useState(item.grade.criteria ?? []);
  const format = (given: Given) => {
    const choices = item.choices;
    const label = (id: string) => choices?.find(choice => choice.id === id)?.label ??
      (item.type === "truth" ? (id === "yes" ? t("Prawda", "True") : t("Fałsz", "False")) : id);
    if (Array.isArray(given)) return given.map(label).join(" · ");
    if (given && typeof given === "object") return Object.entries(given).map(([id, value]) =>
      (item.left?.find(left => left.id === id)?.label ?? id) + " → " + label(value)).join(" · ");
    return given ?? "";
  };
  return <div className="assessment-feedback">
    {item.prompt && <Rich text={item.prompt} />}
    <FeedbackHeading fresh={fresh} result={item.grade.pending||(!item.grade.correct&&item.grade.points>0)?"partial":item.grade.correct?"correct":"wrong"}>{item.grade.points} / {item.grade.maximum} · {item.grade.pending ? t("Wymaga decyzji", "Needs review") : item.grade.correct ? t("Poprawna", "Correct") : t("Niepełna lub błędna", "Incomplete or incorrect")}</FeedbackHeading>
    <p>{t("Twoja odpowiedź", "Your answer")}: {format(item.answer) || t("brak", "empty")}</p>
    <p>{t("Wzorzec", "Model answer")}: {item.model}</p>
    <details><summary>{t("Szczegóły oceny","Grading details")}</summary><p className="muted">{t("Reguła", "Rule")}: {item.grade.rule} · {item.rule_version}</p>{item.explanation && <Rich text={item.explanation} />}</details>
    {settings && item.grade.pending && typeof item.answer === "string" && <MeaningReview settings={settings} t={t}
      offline={busy} given={item.answer} sample={item.model} criteria={item.criteria?.map(row => row.label) ?? []}
      apply={allowed && item.criteria ? setCriteria : undefined} />}
    <GradeExplanation grade={item.grade} t={t} showDiff={typeof item.answer === "string"} />
    {allowed && item.criteria ? <div className="catalog-form">
      {item.criteria.map((criterion, index) => <label key={index}><input type="checkbox" checked={criteria.includes(index)}
        disabled={busy} onChange={event => setCriteria(event.target.checked ? [...criteria, index] : criteria.filter(value => value !== index))} /> {criterion.label} · {criterion.points}</label>)}
      <button disabled={busy} onClick={() => correct(null, criteria)}>{t("Zapisz ocenę", "Save review")}</button>
    </div> : allowed && <div className="form-actions">
      <button disabled={busy} onClick={() => correct(true, [])}>{t("Moja odpowiedź była poprawna", "My answer was correct")}</button>
      <button disabled={busy} onClick={() => correct(false, [])}>{t("Jednak błędna", "Actually incorrect")}</button>
    </div>}
    {allowed && item.corrected && undo && <button type="button" disabled={busy} onClick={undo}>
      {t("Cofnij korektę oceny", "Undo grade correction")}</button>}
    {canAlias && item.grade.correct && typeof item.answer === "string" && item.answer.trim().length <= 512 &&
      ["written", "image", "dictation"].includes(item.type) &&
      <button disabled={busy} onClick={alias}>{t("Dodaj odpowiedź jako alias", "Add answer as alias")}</button>}
  </div>;
}

export function ExerciseSession({ settings, t, offline }: { settings: Settings; t: Translate; offline: boolean }) {
  const { id = "" } = useParams();
  const [params] = useSearchParams();
  const key = ["study", "assessment", id];
  const query = useQueryClient();
  const navigate = useNavigate();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [freshAttempt,setFreshAttempt]=useState<string>();
  const session = useQuery({ queryKey: key, queryFn: () => api<Session>("exercises/" + id) });
  const [frozen,setFrozen]=useState<Session>();
  const data = frozen ?? session.data;
  const sound=useStudySound(settings,!data?.graded&&data?.question?.type!=="dictation");
  const commandLock=useRef(false);
  const commands=useSessionCommand();
  const savingCommand = useDelayed(busy,180);
  async function command(action: string, values: object = {}) {
    if (!data || offline || commandLock.current) return;
    commandLock.current=true;setFrozen(data);
    if(action==="answer"&&!commands.pending.current)sound.prepare();else setFreshAttempt(undefined);
    setBusy(true); setMessage("");
    try {
      const {result:reply,replay}=await commands.send<Session>(settings,data.revision,"exercises/"+id+"/"+action,action,values,values);
      if (action === "alias") setMessage(t("Dodano alias.", "Alias added."));
      else if (action === "retry") navigate("/exercise/" + reply.id);
      else { if(!replay && action==="answer" && !reply.graded && reply.revision>data.revision && (query.getQueryData<Session>(key)?.revision??0)<=data.revision){const attempt=reply.results.at(-1);setFreshAttempt(attempt?.id);if(attempt&&!attempt.grade.pending&&attempt.type!=="dictation")sound.play(attempt.id,reply.closed,!attempt.grade.correct);} query.setQueryData<Session>(key, previous=>previous && previous.revision>reply.revision?previous:reply); }
    } catch {
      setMessage(t("Nie udało się wykonać operacji. Odświeżono stan ćwiczenia.", "Action failed. Exercise state refreshed."));
      if(!commands.pending.current) void session.refetch();
    } finally { if(!commands.pending.current)setFrozen(undefined);commandLock.current=false;setBusy(false); }
  }
  if (!data) return <StudyUnavailable t={t} error={session.error} retry={session.isError ? () => void session.refetch() : undefined} />;
  if (data.contrast_check && (!data.closed || params.get("review") !== "1" || settings.role !== "edit"))
    return <Navigate to={"/progress/contrast?check="+id} replace />;
  const correct = data.graded ? settings.role === "edit" && data.closed : data.can_answer;
  const disabled = busy || offline || Boolean(commands.uncertain);
  return <>
    <Link to={data.contrast_check ? "/progress/contrast?check="+id : "/exercise"}>{data.contrast_check ?
      t("← Wynik sprawdzenia pary", "← Pair check result") : t("← Ustawienia ćwiczeń", "← Exercise settings")}</Link>
    <h1 id="page-title" tabIndex={-1}>{data.closed ? t("Wynik ćwiczenia", "Exercise result") : t("Ćwiczenie", "Exercise")}</h1>
    {message && <p role="status">{message}</p>}
    {savingCommand&&<p role="status">{t("Zapisywanie…","Saving…")}</p>}
    {commands.uncertain&&<p role="status">{t("Nie znamy wyniku zapisu.","Save outcome unknown.")} <button disabled={offline||busy} onClick={()=>void command(commands.uncertain!.action,commands.uncertain!.values)}>{t("Sprawdź i ponów","Check and retry")}</button></p>}
    <RoundProgress completed={data.position} total={data.total} current={data.question ? data.position+1 : undefined} t={t} />
    {data.summary && <p><strong>{data.summary.points} / {data.summary.maximum} {t("pkt", "pts")}</strong> · {t("Seria", "Streak")} {data.summary.streak}
      {data.summary.pending && " · " + t("Wynik wstępny", "Provisional score")}</p>}
    {data.graded && !data.closed && <p>{t("Wynik i wzorce pojawią się po zakończeniu.", "Scores and model answers appear at the end.")}</p>}
    {!data.closed && !data.can_answer && hasFeature(settings.capabilities, "exercise_takeover") &&
      <button disabled={disabled} onClick={() => {
        if (window.confirm(t("Przejąć ćwiczenie na tym urządzeniu?", "Take over the exercise on this device?"))) void command("takeover");
      }}>{t("Przejmij ćwiczenie", "Take over exercise")}</button>}
    {data.question && <Respond key={data.question.id} item={data.question} t={t} locked={disabled || !data.can_answer}
      send={answer => command("answer", { question_id: data.question?.id, answer })} />}
    {data.closed && data.confusion_set && <Link to={"/material/" + data.confusion_set}>{t("Wróć do zestawu", "Back to the set")}</Link>}
    {data.closed && !data.contrast_check && !data.confusion_set && Boolean(data.summary?.wrong.length) && (!data.graded || settings.role === "edit") &&
      <button className="primary" disabled={disabled} onClick={() => void command("retry")}>{t("Powtórz błędy", "Retry errors")} · {data.summary?.wrong.length}</button>}
    {data.results.length > 0 && <section>
      <h2>{t("Sprawdzone odpowiedzi", "Reviewed answers")}</h2>
      {[...data.results].reverse().map((attempt, index) =>
        <details key={attempt.id} className="panel assessment-result" open={index === 0 || data.closed}>
          <summary>{t("Pytanie", "Question")} {data.results.length - index} · {attempt.grade.points}/{attempt.grade.maximum}</summary>
          <Feedback item={attempt} fresh={index===0 && attempt.id===freshAttempt} t={t} busy={disabled} allowed={correct} canAlias={settings.role === "edit"} settings={settings}
            correct={(decision, criteria) => void command("correct", { attempt_id: attempt.id, decision, criteria })}
            undo={() => void command("correct", { attempt_id: attempt.id, undo: true })}
            alias={() => void command("alias", { attempt_id: attempt.id })} />
        </details>)}
    </section>}
  </>;
}
