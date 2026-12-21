import "./workspaceModules.css";
import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, envelope } from "./api";
import { CreateCards, JobStatus, SourcePicker, Sources, kindNames, studioError, useStudio,
  type CardDraft, type Citation, type ItemSummary, type Kind, type StudioProps } from "./assistant";

type Section = { heading: string; summary: string; glossary: CardDraft[]; questions: CardDraft[]; cards: CardDraft[]; refs: string[] };
type Question = { kind: string; prompt: string; answer: string; explanation: string; options: string[];
  criteria: { label: string; points: number }[]; refs: string[] };
type Bank = { minutes: number; difficulty: string; topic: string; hidden: boolean; questions: Question[] };
type Line = { speaker: "A" | "B"; chapter: string; text: string; refs: string[] };
type Podcast = { goal: string; minutes: number; lines: Line[]; cues?: { start: number; end: number }[] };
type Solution = { subject: string; book: string; chapter: string; number: string; isbn: string; page: number | null;
  author: string; origin: string; checked: boolean; problem: string; illustration: string | null;
  hints: string[]; solution: string; similar: string; refs: string[] };
type Item = ItemSummary & { body: unknown; sources: Citation[]; stale?: boolean; media_digest?: string };
const empty: Solution = { subject: "", book: "", chapter: "", number: "", isbn: "", page: null, author: "",
  origin: "Materiał własny", checked: false, problem: "", illustration: null, hints: [""], solution: "", similar: "", refs: [] };
const isKind = (value: string | null): value is Kind => ["guide", "bank", "podcast", "solution"].includes(value ?? "");

export function StudioPage(props: StudioProps) {
  const { settings, t, offline } = props;
  const [params] = useSearchParams();
  const [picked, setPicked] = useState(params.get("source") ? [params.get("source")!] : []);
  const [kind, setKind] = useState<Kind>(isKind(params.get("kind")) ? params.get("kind") as Kind : "guide");
  const [prompt, setPrompt] = useState("");
  const [title, setTitle] = useState("");
  const [podcastMinutes, setPodcastMinutes] = useState(5);
  const [minutes, setMinutes] = useState(20);
  const [count, setCount] = useState(6);
  const [difficulty, setDifficulty] = useState("medium");
  const [types, setTypes] = useState(["open", "choice", "written"]);
  const [hidden, setHidden] = useState(true);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [filter, setFilter] = useState("");
  const [starter, openStarter] = useState<Item | null>(null);
  const index = useStudio(!offline);
  const samples = useQuery({ queryKey: ["studio-starter"], queryFn: () => api<Item[]>("studio/starter") });
  const query = useQueryClient();
  const navigate = useNavigate();
  const names = kindNames(t);
  async function generate() {
    setBusy(true); setMessage("");
    try {
      await api("studio/jobs", { ...envelope(settings), kind, prompt, title, sources: picked, count,
        difficulty, minutes: kind === "podcast" ? podcastMinutes : minutes, question_types: types, hidden });
      await query.invalidateQueries({ queryKey: ["studio"] });
    } catch (error) { setMessage(studioError(error, t)); }
    finally { setBusy(false); }
  }
  async function importSolution(file: File) {
    setMessage("");
    try {
      if (file.size > 256 * 1024) throw Error(t("Plik przekracza 256 KiB.", "The file exceeds 256 KiB."));
      const imported = JSON.parse(await file.text());
      const result = await api<{ id: string }>("studio/items", { ...envelope(settings), kind: "solution",
        title: imported.title ?? imported.body?.chapter ?? t("Rozwiązanie", "Solution"), body: { ...empty, ...(imported.body ?? imported) } });
      void query.invalidateQueries({ queryKey: ["studio"] });
      navigate("/studio/" + result.id);
    } catch (error) { setMessage(studioError(error, t)); }
  }
  const ordered = (index.data?.items ?? []).filter(item => item.kind === "solution");
  const owned = useQuery({ queryKey: ["studio", "solutions", ordered.map(item => item.revision + item.id).join(",")],
    queryFn: () => Promise.all(ordered.map(item => api<Item>("studio/items/" + item.id))), enabled: !!index.data });
  const matches = (item: Item) => {
    const body = item.body as Solution;
    const needle = filter.toLocaleLowerCase().trim();
    const fields = [body.subject, body.book, body.chapter, body.number, body.isbn,
      body.isbn.replace(/[- ]/g, ""), String(body.page ?? "")].join(" ").toLocaleLowerCase();
    return needle.split(/\s+/).every(word => fields.includes(word));
  };
  return <>
    <h1 id="page-title" tabIndex={-1}>{t("Pracownia materiałów", "Study material studio")}</h1>
    {settings.role === "edit" && <>
      <form className="panel catalog-form" onSubmit={event => { event.preventDefault(); void generate(); }}>
        <h2>{t("Utwórz z materiałów", "Create from sources")}</h2>
        <label>{t("Rodzaj", "Type")}<select value={kind} onChange={event => setKind(event.target.value as Kind)}>
          {Object.entries(names).map(([key, name]) => <option key={key} value={key}>{name}</option>)}</select></label>
        <label>{t("Temat lub cel", "Topic or goal")}<input value={prompt} maxLength={1500} onChange={event => setPrompt(event.target.value)} /></label>
        <label>{t("Tytuł (opcjonalny)", "Title (optional)")}<input value={title} maxLength={160} onChange={event => setTitle(event.target.value)} /></label>
        {kind === "bank" && <fieldset className="catalog-form studio-options">
          <label>{t("Poziom", "Difficulty")}<select value={difficulty} onChange={event => setDifficulty(event.target.value)}>
            <option value="basic">{t("Podstawowy", "Basic")}</option><option value="medium">{t("Średni", "Medium")}</option>
            <option value="advanced">{t("Zaawansowany", "Advanced")}</option></select></label>
          <label>{t("Liczba pytań", "Question count")}<input type="number" min={1} max={50} required value={count} onChange={event => setCount(event.target.valueAsNumber)} /></label>
          <label>{t("Czas w minutach", "Time in minutes")}<input type="number" min={1} max={480} required value={minutes} onChange={event => setMinutes(event.target.valueAsNumber)} /></label>
          {(["open", "written", "choice"] as const).map(type => <label key={type}>
            <input type="checkbox" checked={types.includes(type)} onChange={event =>
              setTypes(event.target.checked ? [...types, type] : types.filter(old => old !== type))} />{
              ({ open: t("Otwarte", "Open"), written: t("Krótka odpowiedź", "Short answer"), choice: t("Wybór", "Choice") })[type]}
          </label>)}
          <label><input type="checkbox" checked={hidden} onChange={event => setHidden(event.target.checked)} />
            {t("Ukryj pytania do startu", "Hide questions until the exam starts")}</label>
        </fieldset>}
        {kind === "podcast" && <label>{t("Docelowa długość", "Target length")}<select value={podcastMinutes} onChange={event => setPodcastMinutes(Number(event.target.value))}>
          {[5, 10, 20].map(value => <option key={value} value={value}>{value} min</option>)}</select></label>}
        <SourcePicker picked={picked} update={setPicked} t={t} />
        <button className="primary" disabled={busy || offline || !picked.length || kind === "bank" && !types.length}>
          {t("Utwórz szkic", "Generate draft")}</button>
      </form>
      <section className="panel catalog-form">
        <Link to="/studio/new">{t("Wpisz własne rozwiązanie", "Enter a worked solution")}</Link>
        <label>{t("Import rozwiązania JSON", "Import a solution JSON")}<input type="file" accept=".json,application/json" disabled={offline}
          onChange={event => { const file = event.target.files?.[0]; if (file) void importSolution(file); event.target.value = ""; }} /></label>
      </section>
    </>}
    {message && <p role="alert">{message}</p>}
    {!!index.data?.jobs.some(item => ["guide", "bank", "solution", "podcast"].includes(item.kind)) && <section className="panel">
      <h2>{t("Zadania generowania", "Generation jobs")}</h2>
      {index.data.jobs.filter(item => ["guide", "bank", "solution", "podcast"].includes(item.kind)).map(job =>
        <JobStatus key={job.id} {...props} job={job} after={<p>{names[job.kind as Kind]} {job.output?.id && " · "}
          {job.output?.id && <Link to={"/studio/" + job.output.id}>{t("Otwórz szkic", "Open draft")}</Link>}</p>} />)}
    </section>}
    <section className="panel">
      <h2>{t("Zapisane materiały", "Saved materials")}</h2>
      <ul className="study-card-list">{(index.data?.items ?? []).filter(item => item.kind !== "solution").map(item =>
        <li key={item.id}><Link to={"/studio/" + item.id}>{item.title}</Link> · {names[item.kind]}</li>)}</ul>
    </section>
    <section className="panel catalog-form">
      <h2>{t("Katalog rozwiązań", "Worked solutions")}</h2>
      <label>{t("Przedmiot, podręcznik, rozdział, numer, ISBN lub strona", "Subject, book, chapter, number, ISBN or page")}
        <input type="search" value={filter} onChange={event => setFilter(event.target.value)} /></label>
      <ul className="study-card-list">{[...(owned.data ?? []), ...(samples.data ?? [])].filter(matches).map(item =>
        <li key={item.id}>{item.id.startsWith("start-") ? <button onClick={() => openStarter(item)}>{item.title}</button> :
          <Link to={"/studio/" + item.id}>{item.title}</Link>} · {(item.body as Solution).subject} · {(item.body as Solution).book}</li>)}</ul>
      {starter && <section className="panel"><div className="form-actions"><h3>{starter.title}</h3>
        <button onClick={() => openStarter(null)}>{t("Zamknij", "Close")}</button></div>
        <SolutionView key={starter.id} value={starter.body as Solution} version={starter.revision} t={t} /></section>}
    </section>
  </>;
}

function TextEdit({ label, value, set, max = 4500 }: { label: string; value: string; set: (value: string) => void; max?: number }) {
  return <label>{label}<textarea value={value} maxLength={max} onChange={event => set(event.target.value)} /></label>;
}

function SolutionView({ value, version, t }: { value: Solution; version: number; t: StudioProps["t"] }) {
  const [hint, setHint] = useState(0);
  return <>
    <p>{value.subject} · {value.book} · {value.chapter} · {value.number}</p>
    <p>{value.origin} · {value.author} · {value.checked ? t("Sprawdzone", "Verified") : t("Do sprawdzenia", "Unverified")} · {t("Wersja", "Version")} {version}</p>
    <p>{value.problem}</p>
    {value.hints.slice(0, hint).map((text, index) => <p key={index}>{index + 1}. {text}</p>)}
    {hint < value.hints.length && <button onClick={() => setHint(hint + 1)}>{t("Pokaż kolejną podpowiedź", "Reveal next hint")}</button>}
    <details><summary>{t("Pełne rozwiązanie", "Full solution")}</summary><p>{value.solution}</p></details>
    <details><summary>{t("Zadanie podobne", "Similar problem")}</summary><p>{value.similar}</p></details>
  </>;
}

function SolutionFields({ value, set, records, t }: { value: Solution; set: (data: Solution) => void; records: Citation[]; t: StudioProps["t"] }) {
  const labels = { subject: t("Przedmiot", "Subject"), book: t("Podręcznik lub zbiór", "Book"), chapter: t("Rozdział", "Chapter"),
    number: t("Numer zadania", "Question number"), author: t("Autor", "Author"), origin: t("Pochodzenie", "Origin"), isbn: "ISBN" };
  return <div className="catalog-form">
    <div className="studio-columns">{(Object.keys(labels) as (keyof typeof labels)[]).map(field =>
      <label key={field}>{labels[field]}<input maxLength={160} value={value[field]} onChange={event => set({ ...value, [field]: event.target.value })} /></label>)}
      <label>{t("Strona", "Page")}<input type="number" min={1} value={value.page ?? ""} onChange={event =>
        set({ ...value, page: event.target.value ? event.target.valueAsNumber : null })} /></label></div>
    <label><input type="checkbox" checked={value.checked} onChange={event => set({ ...value, checked: event.target.checked })} />
      {t("Sprawdzone merytorycznie", "Content verified")}</label>
    {records.length > 0 && <label>{t("Źródło ilustracji", "Illustration source")}<select value={value.illustration ?? ""}
      onChange={event => set({ ...value, illustration: event.target.value || null })}>
      <option value="">{t("Brak", "None")}</option>
      {records.filter(source => source.image).map(source => <option key={source.id} value={source.id}>{source.title} · {source.excerpt.slice(0, 40)}</option>)}
    </select></label>}
    <TextEdit label={t("Treść zadania", "Problem")} value={value.problem} set={problem => set({ ...value, problem })} />
    <TextEdit label={t("Podpowiedzi, po jednej w wierszu", "One hint per line")} value={value.hints.join("\n")} set={hints => set({ ...value, hints: hints.split("\n") })} />
    <TextEdit label={t("Rozwiązanie", "Solution")} value={value.solution} set={solution => set({ ...value, solution })} />
    <TextEdit label={t("Zadanie podobne", "Similar problem")} value={value.similar} set={similar => set({ ...value, similar })} />
  </div>;
}

function EditPairs({ rows, set, t }: { rows: CardDraft[]; set: (rows: CardDraft[]) => void; t: StudioProps["t"] }) {
  return <>{rows.map((card, index) => <div className="studio-columns" key={index}>
    <TextEdit label={t("Hasło", "Term")} value={card.front} max={160} set={front =>
      set(rows.map((row, i) => i === index ? { ...row, front } : row))} />
    <TextEdit label={t("Treść", "Content")} value={card.back} set={back =>
      set(rows.map((row, i) => i === index ? { ...row, back } : row))} />
  </div>)}</>;
}

function GuideFields({ value, change, regenerate, t }: {
  value: { sections: Section[] }; change: (data: { sections: Section[] }) => void; regenerate: (index: number) => void;
  t: StudioProps["t"];
}) {
  const labels = { glossary: t("Słownik", "Glossary"), questions: t("Pytania kontrolne", "Review questions"),
    cards: t("Fiszki", "Flashcards") };
  return <>{value.sections.map((section, index) => {
    const patch = (update: Partial<Section>) => change({ sections: value.sections.map((entry, pos) =>
      pos === index ? { ...entry, ...update } : entry) });
    return <details key={index} className="panel" open>
      <summary>{section.heading}</summary>
      <div className="catalog-form">
        <TextEdit label={t("Punkt konspektu", "Outline section")} value={section.heading} set={heading => patch({ heading })} max={160} />
        <TextEdit label={t("Streszczenie", "Summary")} value={section.summary} set={summary => patch({ summary })} />
        {(Object.keys(labels) as (keyof typeof labels)[]).map(field => <details key={field}><summary>{labels[field]}</summary>
          <EditPairs rows={section[field]} set={entries => patch({ [field]: entries })} t={t} /></details>)}
        <button onClick={() => regenerate(index)}>{t("Zaproponuj nową wersję sekcji", "Suggest a new section version")}</button>
      </div>
    </details>;
  })}</>;
}

function BankFields({ value, set, t }: { value: Bank; set: (data: Bank) => void; t: StudioProps["t"] }) {
  return <details className="panel"><summary>{t("Edytuj pytania i klucz", "Edit questions and answer key")}</summary>
    {value.questions.map((question, index) => {
      const patch = (change: Partial<Question>) => set({ ...value, questions: value.questions.map((row, pos) =>
        pos === index ? { ...row, ...change } : row) });
      return <fieldset key={index} className="catalog-form studio-options">
        <legend>{index + 1} · {question.kind}</legend>
        <TextEdit label={t("Treść zadania", "Question")} value={question.prompt} set={prompt => patch({ prompt })} />
        {!!question.options.length && <TextEdit label={t("Opcje, po jednej w wierszu", "One option per line")} value={question.options.join("\n")}
          set={options => patch({ options: options.split("\n") })} />}
        <TextEdit label={t("Klucz", "Answer key")} value={question.answer} set={answer => patch({ answer })} />
        <TextEdit label={t("Uzasadnienie", "Explanation")} value={question.explanation} set={explanation => patch({ explanation })} />
        {question.criteria.map((criterion, pos) => <div className="studio-columns" key={pos}>
          <label>{t("Kryterium", "Criterion")}<input value={criterion.label} onChange={event => patch({ criteria: question.criteria.map((row, i) =>
            i === pos ? { ...row, label: event.target.value } : row) })} /></label>
          <label>{t("Punkty", "Points")}<input type="number" min={1} max={20} value={criterion.points} onChange={event =>
            patch({ criteria: question.criteria.map((row, i) => i === pos ? { ...row, points: event.target.valueAsNumber } : row) })} /></label>
        </div>)}
        <button disabled={value.questions.length <= 1} onClick={() =>
          set({ ...value, questions: value.questions.filter((_, pos) => pos !== index) })}>{t("Wycofaj pytanie", "Remove question")}</button>
      </fieldset>;
    })}
  </details>;
}

function PodcastPlayer({ item, value, t }: { item: Item; value: Podcast; t: StudioProps["t"] }) {
  const player = useRef<HTMLAudioElement>(null);
  const [active, setActive] = useState(0);
  const storage = "lernbetter-podcast-" + item.id + "-" + item.revision;
  const path = "/api/v1/studio/items/" + item.id + "/audio";
  return <section className="panel catalog-form">
    <h2>{t("Odtwarzacz", "Player")}</h2>
    <audio className="document-audio" controls ref={player} src={path} onLoadedMetadata={event => {
      try { event.currentTarget.currentTime = Math.min(Number(localStorage.getItem(storage)) || 0, event.currentTarget.duration || 0); }
      catch { /* Playback is available without local storage. */ }
    }} onTimeUpdate={event => {
      const moment = event.currentTarget.currentTime;
      try { localStorage.setItem(storage, String(moment)); } catch { /* Ignore blocked storage. */ }
      const index = value.cues?.findIndex(cue => cue.start <= moment && cue.end > moment) ?? -1;
      if (index >= 0) setActive(index);
    }} />
    <label>{t("Tempo", "Speed")}<select defaultValue="1" onChange={event => {
      if (player.current) player.current.playbackRate = Number(event.target.value);
    }}>{[0.75, 1, 1.25, 1.5, 2].map(speed => <option key={speed} value={speed}>{speed}×</option>)}</select></label>
    <a href={path + "?download=true"}>{t("Eksportuj WAV", "Export WAV")}</a>
    <ol className="study-card-list">{value.lines.map((line, index) => <li key={index} aria-current={active === index || undefined}>
      {(index === 0 || value.lines[index - 1].chapter !== line.chapter) && <h3>{line.chapter}</h3>}
      <button onClick={() => { const cue = value.cues?.[index]; if (cue && player.current) player.current.currentTime = cue.start; }}>{line.speaker}</button> {line.text}
    </li>)}</ol>
  </section>;
}

function ItemEditor({ item, ...props }: StudioProps & { item: Item }) {
  const { t, settings, offline } = props;
  const [title, setTitle] = useState(item.title);
  const [body, setBody] = useState(item.body);
  const [proposedSources, setSources] = useState<Citation[]>([]);
  const [picked, setPicked] = useState<string[]>([]);
  const [sectionJob, setSectionJob] = useState("");
  const [renderJob, setRenderJob] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const index = useStudio(!offline);
  const query = useQueryClient();
  const navigate = useNavigate();
  const isNew = item.id === "new";
  const editor = settings.role === "edit";
  const added = useQuery({ queryKey: ["studio", "extra-sources", picked.join(",")],
    queryFn: async () => (await Promise.all(picked.map(id => api<Citation[]>("studio/sources/" + id)))).flat(),
    enabled: item.kind === "solution" && !!picked.length });
  const update = body !== item.body || title !== item.title;
  const records = [...new Map([...item.sources, ...proposedSources, ...(added.data ?? [])].map(row => [row.id, row])).values()];
  const suggestion = index.data?.jobs.find(job => job.id === sectionJob);
  const rendering = index.data?.jobs.find(job => job.id === renderJob || job.kind === "render" &&
    (job.input as { item?: string }).item === item.id && job.state !== "done");
  useEffect(() => {
    if (rendering?.state === "done" && !item.media_digest) void query.invalidateQueries({ queryKey: ["studio", "item", item.id] });
  }, [rendering?.state, item.media_digest, item.id, query]);
  async function send(route: string, values: object, next: (id: string) => void) {
    setBusy(true); setMessage("");
    try {
      const response = await api<{ id: string }>("studio/" + route, { ...envelope(settings, item.revision), ...values });
      next(response.id);
      await query.invalidateQueries({ queryKey: ["studio"] });
    } catch (error) { setMessage(studioError(error, t)); }
    finally { setBusy(false); }
  }
  const save = () => {
    const data = item.kind === "podcast" ? { goal: (body as Podcast).goal, lines: (body as Podcast).lines, minutes: (body as Podcast).minutes } : body;
    return send("items" + (isNew ? "" : "/" + item.id), { kind: item.kind, title, body: data,
      sources: [...new Set([...proposedSources.filter(source=>source.status!=="unavailable").map(source => source.material), ...picked])] }, id => navigate("/studio/" + id));
  };
  const names = kindNames(t);
  const disabled = busy || offline;
  const guide = body as { sections: Section[] };
  const solution = body as Solution;
  const bank = body as Bank;
  const podcast = body as Podcast;
  return <>
    <Link to="/studio">{t("Pracownia", "Studio")}</Link>
    <h1 id="page-title" tabIndex={-1}>{item.title || names[item.kind]}</h1>
    {!isNew && <Link to={"/assistant" + (records.some(row=>row.status!=="unavailable") ? "?" + new URLSearchParams({ source: records.find(row=>row.status!=="unavailable")!.material }) : "")}>
      {t("Zapytaj asystenta o źródło", "Ask the assistant about the source")}</Link>}
    {item.stale && <p role="alert">{t("Źródło zmieniło się od utworzenia materiału. Sprawdź treść przed użyciem.",
      "A source changed after this material was prepared. Review the content before using it.")}</p>}
    {message && <p role="alert">{message}</p>}
    {editor && <section className="panel catalog-form">
      <label>{t("Tytuł", "Title")}<input value={title} maxLength={160} onChange={event => setTitle(event.target.value)} /></label>
      <button className="primary" disabled={disabled || !update || !title.trim()} onClick={() => void save()}>{t("Zapisz materiał", "Save material")}</button>
    </section>}
    {item.kind === "guide" && <>
      {editor ? <GuideFields value={guide} change={setBody} t={t} regenerate={position => {
        if (offline || busy || update) { setMessage(t("Najpierw zapisz zmiany sekcji.", "Save section edits first.")); return; }
        void send("jobs", { kind: "regenerate", item: item.id, index: position, prompt: guide.sections[position].heading }, setSectionJob);
      }} /> : guide.sections.map((row, index) => <section key={index} className="panel"><h2>{row.heading}</h2><p>{row.summary}</p></section>)}
      {suggestion && <section className="panel">
        <JobStatus {...props} job={suggestion} after={suggestion.output?.proposed ? <div className="catalog-form">
          <div className="studio-columns"><section><h3>{t("Poprzednia wersja", "Previous version")}</h3>
            <p>{(suggestion.output.previous as Section).summary}</p></section><section><h3>{t("Propozycja", "Proposal")}</h3>
            <p>{(suggestion.output.proposed as Section).summary}</p></section></div>
          <button onClick={() => {
            setBody({ sections: guide.sections.map((section, position) =>
              suggestion.output?.index === position ? suggestion.output.proposed as Section : section) });
            setSources(suggestion.output?.sources ?? []);
          }}>{t("Przenieś do szkicu", "Apply to draft")}</button>
        </div> : null} />
      </section>}
      {!update && <CreateCards key={item.id+":"+item.revision} {...props} item={item.id} revision={item.revision} cards={guide.sections.flatMap(section => section.cards)} groups={guide.sections.map(section=>({heading:section.heading,cards:section.cards}))} />}
    </>}
    {item.kind === "bank" && <section className="panel catalog-form">
      <p>{bank.topic} · {bank.questions.length} {t("zadań", "questions")} · {bank.minutes} min</p>
      {!bank.hidden && <ol>{bank.questions.map((question, i) => <li key={i}>{question.prompt}</li>)}</ol>}
      <button className="primary" disabled={disabled || update} onClick={() =>
        void send("items/" + item.id + "/exam", {}, id => navigate("/exam/" + id))}>{t("Rozpocznij egzamin", "Start exam")}</button>
      {editor && <BankFields value={bank} set={setBody} t={t} />}
    </section>}
    {item.kind === "podcast" && <>
      {item.media_digest && <PodcastPlayer item={item} value={item.body as Podcast} t={t} />}
      <section className="panel catalog-form">
        <h2>{t("Dialog", "Script")} · {podcast.minutes} min</h2>
        {editor && <button disabled={disabled || update || rendering?.state === "working" || rendering?.state === "queued"} onClick={() =>
          void send("jobs", { kind: "render", item: item.id, revision: item.revision }, setRenderJob)}>
          {t("Zatwierdź i nagraj dialog", "Approve and synthesize script")}</button>}
        {rendering && <JobStatus {...props} job={rendering} />}
        {podcast.lines.map((line, position) => <fieldset key={position} className="catalog-form studio-options">
          <legend>{line.chapter} · {line.speaker}</legend>
          {editor ? <TextEdit label={t("Kwestia", "Line")} value={line.text} max={520} set={text =>
            setBody({ ...podcast, lines: podcast.lines.map((row, pos) => pos === position ? { ...row, text } : row) })} /> : <p>{line.text}</p>}
        </fieldset>)}
      </section>
    </>}
    {item.kind === "solution" && <>
      {!isNew && <section className="panel">
        <SolutionView key={item.revision} value={solution} version={item.revision} t={t} />
        {records.filter(source => source.id === solution.illustration && source.image).map(source =>
          <figure key={source.id}><img className="document-page-image" src={source.image} alt={source.title} />
            <figcaption><Link to={source.url}>{source.title}</Link></figcaption></figure>)}
      </section>}
      {editor && <section className="panel">
        <details><summary>{t("Dołącz źródło ilustracji", "Attach an illustration source")}</summary>
          <SourcePicker picked={picked} update={setPicked} t={t} /></details>
        <SolutionFields value={solution} set={setBody} records={records} t={t} />
      </section>}
    </>}
    {!!records.length && <section className="panel">
      <h2>{t("Źródła", "Sources")}</h2><Sources records={records} t={t} />
    </section>}
  </>;
}

export function StudioItem(props: StudioProps) {
  const { id = "new" } = useParams();
  const query = useQuery({ queryKey: ["studio", "item", id], queryFn: () => api<Item>("studio/items/" + id),
    enabled: id !== "new" });
  if (id === "new") return <ItemEditor {...props} item={{ id, revision: 0, kind: "solution", title: "", sources: [], body: empty }} />;
  if (!query.data) return <p role={query.isError ? "alert" : "status"}>{query.isError ?
    props.t("Materiał niedostępny.", "Material unavailable.") : props.t("Wczytywanie…", "Loading…")}</p>;
  return <ItemEditor key={query.data.id + ":" + query.data.revision} {...props} item={query.data} />;
}
