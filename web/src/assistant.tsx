import "./workspaceModules.css";
import { randomUUID } from "./uuid";
import { useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, envelope, type Material, type Settings } from "./api";
import type { Translate } from "./i18n";
import { draftIssues } from "./draftIssues";

export type StudioProps = { settings: Settings; t: Translate; offline: boolean };
export type Kind = "guide" | "bank" | "podcast" | "solution";
export type Citation = { id: string; material: string; title: string; excerpt: string; url: string; image?: string; status?: "confirmed"|"changed"|"unavailable"|"unverified" };
export type CardDraft = { front: string; back: string; refs: string[] };
type Claim = { text: string; refs: string[] };
export type Job = { id: string; kind: string; state: string; input: { prompt: string; thread: string | null };
  error?: string; output?: { id?: string; claims?: Claim[]; sources?: Citation[]; insufficient?: boolean;
    criteria?: { label: string; state: string }[]; contradiction?: string; index?: number; previous?: unknown; proposed?: unknown } };
export type ItemSummary = { id: string; kind: Kind; title: string; revision: number };
type Index = { jobs: Job[]; items: ItemSummary[]; models: { text: boolean; semantic: boolean; vision: boolean } };
const working = (job: Job) => job.state === "queued" || job.state === "working";
export const kindNames = (t: Translate): Record<Kind, string> => ({
  guide: t("Opracowanie", "Study guide"), bank: t("Egzamin próbny", "Practice exam"),
  podcast: t("Podcast", "Podcast"), solution: t("Rozwiązanie", "Worked solution"),
});
export function useStudio(poll = true) {
  return useQuery({ queryKey: ["studio"], queryFn: () => api<Index>("studio"),
    refetchInterval: result => poll && result.state.data?.jobs.some(working) ? 1200 : false });
}

export function studioError(error: unknown, t: Translate) {
  return error instanceof Error && error.message.length > 3 ? error.message :
    t("Operacja się nie udała. Sprawdź dane i spróbuj ponownie.", "The action failed. Check the input and try again.");
}

export function SourcePicker({ picked, update, t }: { picked: string[]; update: (ids: string[]) => void; t: Translate }) {
  const library = useQuery({ queryKey: ["library"], queryFn: () => api<Material[]>("library") });
  const documents = useQuery({ queryKey: ["documents", "studio-sources"], queryFn: () =>
    api<{ id: string; title: string; status: string }[]>("documents") });
  const [filter, setFilter] = useState("");
  const options = new Map((library.data ?? []).map(item => [item.id, item.title]));
  (documents.data ?? []).filter(item => item.status === "review" || item.status === "published")
    .forEach(item => options.set(item.id, item.title));
  const available = [...options].filter(([id, title]) => picked.includes(id) || title.toLowerCase().includes(filter.toLowerCase()));
  return <fieldset className="studio-options">
    <legend>{t("Materiały źródłowe", "Source materials")}</legend>
    <label>{t("Filtruj materiały", "Filter materials")}<input type="search" value={filter} onChange={event => setFilter(event.target.value)} /></label>
    <div className="assessment-selection">{available.map(([id, title]) =>
      <label key={id}><input type="checkbox" checked={picked.includes(id)} disabled={!picked.includes(id) && picked.length >= 60}
        onChange={event => update(event.target.checked ? [...picked, id] : picked.filter(old => old !== id))} /> {title}</label>)}</div>
    {!available.length && <p>{t("Brak pasujących materiałów.", "No matching materials.")}</p>}
  </fieldset>;
}

export function Sources({ records,t=(pl:string)=>pl }: { records: Citation[];t?:Translate }) {
  return records.length > 0 && <ul className="studio-citations">
    {records.map(source => <li key={source.id}>{source.status==="unavailable"?<span>{t("Brak dostępu","No access")}</span>:<><Link to={source.url}>{source.title}</Link><span> · {source.status==="confirmed"?t("Potwierdzony","Confirmed"):source.status==="changed"?t("Źródło zmienione","Source changed"):t("Niezweryfikowany","Unverified")}</span><blockquote>{source.excerpt}</blockquote></>}</li>)}
  </ul>;
}

export function JobStatus({ job, settings, t, offline, after }: StudioProps & { job: Job; after?: React.ReactNode }) {
  const query = useQueryClient();
  const [fault, setFault] = useState("");
  async function change(action: "cancel" | "delete") {
    try {
      await api("studio/jobs/" + job.id, { ...envelope(settings), action });
      await query.invalidateQueries({ queryKey: ["studio"] });
    } catch (error) { setFault(studioError(error, t)); }
  }
  return <div className="studio-job">
    {working(job) && <p role="status">{job.state === "queued" ? t("W kolejce", "Queued") : t("Przetwarzanie lokalne…", "Processing locally…")}</p>}
    {job.state === "canceled" && <p>{t("Przerwano", "Canceled")}</p>}
    {(fault || job.error) && <p role="alert">{fault || job.error}</p>}
    {after}
    <button type="button" disabled={offline} onClick={() => void change(working(job) ? "cancel" : "delete")}>
      {working(job) ? t("Przerwij", "Cancel") : t("Usuń z historii", "Delete from history")}</button>
  </div>;
}

export function CreateCards({ cards, item, job, groups, revision=0, settings, t, offline }: StudioProps & { cards: CardDraft[]; item?: string; job?: string;groups?:{heading:string;cards:CardDraft[]}[];revision?:number }) {
  const grouped=groups??[{heading:t("Propozycje","Suggestions"),cards}];
  const [values, setValues] = useState(()=>grouped.flatMap((group,g)=>group.cards.map((card,i)=>({...card,key:g+":"+i,group:g}))));
  const [selected,setSelected]=useState(()=>new Set(values.slice(0,50).map(card=>card.key)));
  const picked=values.filter(card=>selected.has(card.key));
  const issues=draftIssues(picked.map(card=>({...card,id:card.key})));
  const [title, setTitle] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const navigate = useNavigate();
  const query = useQueryClient();
  async function save() {
    setBusy(true);
    try {
      const result = await api<{ id: string }>("studio/cards", { ...envelope(settings,revision), title, cards: picked.map(({front,back,refs})=>({front,back,refs})), item, job });
      void query.invalidateQueries({ queryKey: ["library"] });
      navigate("/edit/" + result.id);
    } catch (failure) { setError(studioError(failure, t)); }
    finally { setBusy(false); }
  }
  if (settings.role !== "edit" || !cards.length) return null;
  return <details>
    <summary>{t("Zapisz jako fiszki", "Save as flashcards")}</summary>
    <div className="catalog-form">
      <label>{t("Nazwa zestawu", "Set name")}<input maxLength={120} value={title} onChange={event => setTitle(event.target.value)} /></label>
      <p>{t("Wybrane","Selected")}: {picked.length}/50 · {t("Ostrzeżenia","Warnings")}: {issues.length}</p>
      {grouped.map((group,g)=><section key={g} className="panel"><h3>{group.heading}</h3><label><input type="checkbox" checked={values.filter(card=>card.group===g).every(card=>selected.has(card.key))} onChange={event=>setSelected(old=>{const next=new Set(old);values.filter(card=>card.group===g).forEach(card=>event.target.checked?next.add(card.key):next.delete(card.key));return next;})}/>{t("Zaznacz sekcję","Select section")}</label>
      {values.map((card, index) => card.group===g&&<fieldset className="catalog-form studio-options" key={card.key}>
        <label><input type="checkbox" checked={selected.has(card.key)} onChange={event=>setSelected(old=>{const next=new Set(old);if(event.target.checked)next.add(card.key);else next.delete(card.key);return next;})}/>{t("Zapisz fiszkę","Save card")}</label>
        <label>{t("Pojęcie", "Term")}<input maxLength={160} value={card.front} onChange={event =>
          setValues(previous => previous.map((entry, pos) => pos === index ? { ...entry, front: event.target.value } : entry))} /></label>
        <label>{t("Definicja", "Definition")}<textarea value={card.back} maxLength={4500} onChange={event =>
          setValues(previous => previous.map((entry, pos) => pos === index ? { ...entry, back: event.target.value } : entry))} /></label>
        {issues.some(issue=>issue.id===card.key)&&<p>{t("Sprawdź parę","Review pair")}</p>}
      </fieldset>)}</section>)}
      {error && <p role="alert">{error}</p>}
      <button className="primary" disabled={busy || offline || !title.trim() || !picked.length || picked.length>50 ||
        picked.some(card => !card.front.trim() || !card.back.trim()||card.back.length>4000)} onClick={() => void save()}>{t("Utwórz zestaw", "Create set")}</button>
    </div>
  </details>;
}

export function AssistantPage(props: StudioProps) {
  const { settings, t, offline } = props;
  const [params] = useSearchParams();
  const scope = params.get("source") ?? "";
  const [picked, setPicked] = useState(scope ? [scope] : []);
  const [whole, setWhole] = useState(false);
  const [general, setGeneral] = useState(false);
  const [prompt, setPrompt] = useState(params.get("q") ?? "");
  const [action, setAction] = useState(params.get("action") ?? "explain");
  const [page, setPage] = useState(1);
  const [thread, setThread] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const index = useStudio(!offline);
  const query = useQueryClient();
  const history = (index.data?.jobs ?? []).filter(job => job.kind === "assistant");
  const latest = [...new Set(history.map(job => job.input.thread).filter(id => id !== null))];
  const activeThread = thread || latest[0] || "";
  async function ask() {
    setBusy(true); setMessage("");
    try {
      const conversation = activeThread || randomUUID();
      await api("studio/jobs", { ...envelope(settings), kind: "assistant", action, prompt, whole: whole && action !== "image",
        general, sources: picked, page: page - 1, thread: conversation });
      setThread(conversation); setPrompt("");
      await query.invalidateQueries({ queryKey: ["studio"] });
    } catch (error) { setMessage(studioError(error, t)); }
    finally { setBusy(false); }
  }
  const actions = {
    explain: t("Wyjaśnij prościej", "Explain simply"), example: t("Podaj przykład", "Give an example"),
    hints: t("Daj wskazówki", "Give hints"), recommend: t("Dobierz zestaw", "Find a set"),
    quiz: t("Odpytuj mnie", "Quiz me"), image: t("Przeanalizuj obraz", "Analyze an image"),
    definitions: t("Definicje", "Definitions"), translations: t("Tłumaczenia", "Translations"),
    synonyms: t("Synonimy", "Synonyms"), distractors: t("Błędne warianty", "Distractors"),
  };
  return <>
    <h1 id="page-title" tabIndex={-1}>{t("Lokalny asystent", "Local assistant")}</h1>
    {index.data && (!index.data.models.text || !index.data.models.semantic || !index.data.models.vision) &&
      <p role="status">{t("Brak części pakietów lokalnych", "Local packages missing")} · {
        Object.entries(index.data.models).filter(([, ready]) => !ready).map(([name]) =>
          ({ text: "Qwen3", vision: "Qwen2.5-VL", semantic: "multilingual-e5-small" })[name]).join(", ")}</p>}
    <form className="panel catalog-form" onSubmit={event => { event.preventDefault(); void ask(); }}>
      <label>{t("Zadanie asystenta", "Assistant task")}<select value={action} onChange={event => setAction(event.target.value)}>
        {Object.entries(actions).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label>
      {!settings.session_context && action !== "image" && <label><input type="checkbox" checked={whole} onChange={event => setWhole(event.target.checked)} />
        {t("Przeszukuj całą dostępną bibliotekę", "Search the whole available library")}</label>}
      {(!whole || action === "image") && <SourcePicker picked={picked} update={setPicked} t={t} />}
      {action === "image" && <label>{t("Numer strony PDF lub 1 dla zdjęcia", "PDF page or 1 for an image")}
        <input type="number" min={1} max={1500} required value={page} onChange={event => setPage(Number(event.target.value))} /></label>}
      {!settings.session_context && <label><input type="checkbox" checked={general} onChange={event => setGeneral(event.target.checked)} />
        {t("Zezwól na odpowiedzi poza materiałem", "Allow answers beyond the sources")}</label>}
      <label>{t("Pytanie", "Question")}<textarea value={prompt} maxLength={1500} onChange={event => setPrompt(event.target.value)} required /></label>
      <button className="primary" disabled={offline || busy || !prompt.trim() || action === "image" && picked.length !== 1 ||
        !!settings.session_context && picked.length === 0}>
        {t("Zapytaj", "Ask")}</button>
      {message && <p role="alert">{message}</p>}
    </form>
    <section className="panel catalog-form">
      <h2>{t("Rozmowa", "Conversation")}</h2>
      <div className="form-actions"><label>{t("Historia rozmów", "Conversation history")}
        <select value={activeThread} onChange={event => setThread(event.target.value)}>
          {activeThread && !latest.includes(activeThread) && <option value={activeThread}>{t("Nowa", "New")}</option>}
          {latest.map(id => <option key={id} value={id}>{history.find(job => job.input.thread === id)?.input.prompt.slice(0, 80)}</option>)}
        </select></label>
        <button onClick={() => setThread(randomUUID())}>{t("Nowa rozmowa", "New conversation")}</button></div>
      {history.filter(job => job.input.thread === activeThread).reverse().map(job => <article key={job.id} className="studio-answer">
        <h3>{job.input.prompt}</h3>
        <JobStatus {...props} job={job} after={<>
          {job.output?.insufficient && <p>{t("Brak podstaw w wybranych materiałach.", "The selected sources do not provide an answer.")}</p>}
          {job.output?.claims?.map((claim, i) => <div key={i}>
            {!claim.refs.length && <strong>{t("Poza materiałem", "Beyond the source material")}</strong>}
            <p>{claim.text}</p><Sources t={t} records={(job.output?.sources ?? []).filter(source => claim.refs.includes(source.id))} />
          </div>)}
          <CreateCards {...props} job={job.id} cards={(job.output?.claims ?? []).map(claim =>
            ({ front: job.input.prompt.slice(0, 160), back: claim.text, refs: claim.refs }))} />
        </>} />
      </article>)}
    </section>
  </>;
}

export function MeaningReview({ settings, t, offline, given, sample, criteria, apply }: StudioProps & {
  given: string; sample: string; criteria: string[]; apply?: (indices: number[]) => void;
}) {
  const [jobId, setJob] = useState("");
  const [message, setMessage] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const result = useStudio(!!jobId && !offline);
  const query = useQueryClient();
  const job = result.data?.jobs.find(item => item.id === jobId);
  async function submit() {
    setSubmitting(true); setMessage("");
    try {
      const reply = await api<{ id: string }>("studio/jobs", {
        ...envelope(settings), kind: "review", given, sample, criteria: criteria.length ? criteria : [t("Znaczenie odpowiedzi", "Answer meaning")],
      });
      setJob(reply.id);
      await query.invalidateQueries({ queryKey: ["studio"] });
    } catch (error) { setMessage(studioError(error, t)); }
    finally { setSubmitting(false); }
  }
  if (!given.trim() || !sample.trim()) return null;
  return <div className="catalog-form exam-no-print">
    {!job && <button disabled={offline || submitting} onClick={() => void submit()}>{t("Zaproponuj ocenę znaczenia", "Suggest a meaning-based assessment")}</button>}
    {message && <p role="alert">{message}</p>}
    {job && <JobStatus {...{ settings, t, offline }} job={job} after={job.output && <>
      <p><strong>{t("Propozycja do potwierdzenia", "Suggestion for confirmation")}</strong></p>
      {job.output.contradiction && <p role="alert">{job.output.contradiction}</p>}
      <ul>{job.output.criteria?.map((item, index) => <li key={index}>{item.label} · {
        ({ met: t("spełnione", "met"), missing: t("brak", "missing"), conflict: t("sprzeczność", "contradiction"),
          review: t("sprawdź ręcznie", "review manually") })[item.state]}</li>)}</ul>
      {apply && !job.output.contradiction && <button onClick={() => apply((job.output?.criteria ?? [])
        .flatMap((item, index) => item.state === "met" ? [index] : []))}>{t("Zaznacz proponowane kryteria", "Select suggested criteria")}</button>}
    </>} />}
  </div>;
}
