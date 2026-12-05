import { randomUUID } from "./uuid";
import { useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";
import { api, envelope, type Settings } from "./api";
import type { Translate } from "./i18n";
import { LanguageSelect, Recorder, type MediaLanguage } from "./recording";

type Status = "queued" | "working" | "canceled" | "failed" | "review" | "published";
type Crop = [number, number, number, number];
type Part = { id: string; unit: number; part: number; flags: string[]; confidence?: number;
  start?: number; end?: number; rotation?: number; crop?: Crop | null; language?: MediaLanguage };
type Fragment = Part & { text: string; original_text: string };
type Job = { id: string; title: string; filename: string; kind: "text" | "markdown" | "pdf" | "docx" | "pptx" | "image" | "audio"; status: Status;
  language: MediaLanguage;
  next_unit: number; total_units: number | null; revision: number; error: string | null };
type Document = Job & { parts: Part[] };
type Props = { settings: Settings; t: Translate; offline: boolean };
type CardInput = { front: string; back: string; sources: string[] };
type Draft = { text: string; revision: number };
const keys = ["documents"];
const maxUpload = 32 * 1024 * 1024;
const emptyCard = { front: "", back: "", from: {} as Partial<Record<"front" | "back", string>> };
const active = (job: Job) => job.status === "queued" || job.status === "working";
const statusName = (status: Status, t: Translate) => ({
  queued: t("Oczekuje", "Queued"), working: t("Odczyt w toku", "Reading"),
  canceled: t("Anulowany", "Canceled"), failed: t("Błąd odczytu", "Read failed"),
  review: t("Do sprawdzenia", "Ready for review"), published: t("Opublikowany", "Published"),
})[status];

export function DocumentList({ settings, t, offline }: Props) {
  const [picked, setPicked] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [language, setLanguage] = useState<MediaLanguage>("auto");
  const operation = useRef("");
  const query = useQueryClient();
  const navigate = useNavigate();
  const jobs = useQuery({ queryKey: keys, queryFn: () => api<Job[]>("documents"),
    refetchInterval: result => result.state.data?.some(active) && !offline ? 1500 : false });
  function added(id: string) {
    void query.invalidateQueries({ queryKey: keys });
    navigate("/documents/" + id);
  }
  async function upload() {
    if (!picked) return;
    if (!picked.size || picked.size > maxUpload) {
      setMessage(t("Wybierz niepusty plik do 32 MiB.", "Choose a nonempty file up to 32 MiB."));
      return;
    }
    setBusy(true); setMessage("");
    try {
      operation.current ||= randomUUID();
      const params = new URLSearchParams({ filename: picked.name, operation_id: operation.current,
        installation_id: settings.installation_id, language });
      const response = await fetch("/api/v1/documents/upload?" + params, { method: "POST",
        headers: { "Content-Type": "application/octet-stream" }, body: picked });
      if (!response.ok) {
        const error: { detail?: unknown } = await response.json().catch(() => ({}));
        throw Error(typeof error.detail === "string" ? error.detail : "");
      }
      const result: { id: string } = await response.json();
      added(result.id);
    } catch (error) {
      setMessage(error instanceof Error && error.message || t("Nie udało się dodać dokumentu.", "Could not upload the document."));
    } finally { setBusy(false); }
  }
  return <>
    <h1 id="page-title" tabIndex={-1}>{t("Dokumenty", "Documents")}</h1>
    {settings.role === "edit" && <>
      <form className="panel catalog-form" onSubmit={event => { event.preventDefault(); void upload(); }}>
      <label>{t("Dodaj plik", "Add file")}<input type="file" accept=".txt,.md,.pdf,.docx,.pptx,.jpg,.jpeg,.png,.webp,.wav,.mp3,.m4a,.webm" disabled={busy || offline}
        onChange={event => { setPicked(event.target.files?.[0] ?? null); operation.current = ""; setMessage(""); }} /></label>
      <p className="muted">TXT · Markdown · PDF · DOCX · PPTX · JPG · PNG · WebP · WAV · MP3 · M4A · WebM</p>
      <fieldset className="document-options" disabled={busy}><LanguageSelect value={language} change={value => {
        setLanguage(value); operation.current = "";
      }} t={t} /></fieldset>
      <button className="primary" disabled={!picked || busy || offline}>{busy ?
        t("Wysyłanie…", "Uploading…") : t("Dodaj dokument", "Add document")}</button>
      {message && <p role="alert">{message}</p>}
      </form>
      <Recorder installation={settings.installation_id} offline={offline} onSaved={added} t={t} />
    </>}
    <section className="panel">
      <h2>{t("Dokumenty w bibliotece", "Documents in the library")}</h2>
      {jobs.isPending && <p role="status">{t("Wczytywanie…", "Loading…")}</p>}
      {jobs.isError && <p role="alert">{t("Nie można odczytać dokumentów.", "Could not load documents.")}</p>}
      {jobs.data?.length === 0 && <p>{t("Brak dokumentów.", "No documents yet.")}</p>}
      <ul className="study-card-list">{jobs.data?.map(item => <li key={item.id}>
        <Link to={"/documents/" + item.id}><strong>{item.title}</strong></Link> · {statusName(item.status, t)}
        {item.total_units !== null && active(item) && " · " + item.next_unit + "/" + item.total_units}
      </li>)}</ul>
    </section>
  </>;
}

function partName(part: Part, kind: Job["kind"], t: Translate) {
  if (kind === "audio" && part.start !== undefined && part.end !== undefined) {
    return clock(part.start) + " – " + clock(part.end);
  }
  const unit = kind === "pdf" ? t("Strona", "Page") : kind === "pptx" ? t("Slajd", "Slide") : t("Tekst", "Text");
  return unit + " " + (part.unit + 1) + (part.part ? " · " + t("fragment", "fragment") + " " + (part.part + 1) : "");
}

function clock(seconds: number) {
  return Math.floor(seconds / 60) + ":" + String(Math.floor(seconds % 60)).padStart(2, "0");
}

function PageImage({ url, alt, t }: { url: string; alt: string; t: Translate }) {
  const [failed, setFailed] = useState(false);
  return failed ? <p role="status">{t("Podgląd obrazu strony jest niedostępny. Oryginał można pobrać.", "Page preview is unavailable. You can download the original.")}</p> :
    <img className="document-page-image" src={url} alt={alt} onError={() => setFailed(true)} />;
}

function AudioPreview({ url, part, t }: { url: string; part: Part; t: Translate }) {
  const player = useRef<HTMLAudioElement>(null);
  const clip = useRef<number | null>(null);
  const [failed, setFailed] = useState(false);
  return <div className="catalog-form">
    <audio className="document-audio" controls preload="metadata" src={url} ref={player} onError={() => setFailed(true)}
      aria-label={t("Oryginalne nagranie", "Original recording")} onTimeUpdate={event => {
        if (clip.current !== null && event.currentTarget.currentTime >= clip.current) {
          event.currentTarget.pause();
          clip.current = null;
        }
      }} />
    {part.start !== undefined && <button disabled={failed} onClick={() => {
      if (!player.current) return;
      clip.current = part.end ?? null;
      player.current.currentTime = part.start ?? 0;
      void player.current.play().catch(() => setFailed(true));
    }}>{t("Odsłuchaj fragment", "Play fragment")} {clock(part.start)}</button>}
    {failed && <p role="status">{t("Odsłuch jest niedostępny.", "Playback is unavailable.")}</p>}
  </div>;
}

function ScanPreview({ url, part, label, language, editable, locked, scan, t }: {
  url: string; part: Part; label: string; language: MediaLanguage; editable: boolean; locked: boolean;
  scan: (options: { rotation: number; crop: Crop | null; language: MediaLanguage }) => void; t: Translate;
}) {
  const [rotation, setRotation] = useState(part.rotation ?? 0);
  const [crop, setCrop] = useState<Crop>(part.crop ?? [0, 0, 100, 100]);
  const [selectedLanguage, setLanguage] = useState(part.language ?? language);
  const [preview, setPreview] = useState("");
  const [open, setOpen] = useState(false);
  const valid = crop.every(Number.isInteger) && crop[0] >= 0 && crop[1] >= 0 &&
    crop[2] > 0 && crop[3] > 0 && crop[0] + crop[2] <= 100 && crop[1] + crop[3] <= 100;
  const hasCrop = crop[0] > 0 || crop[1] > 0 || crop[2] < 100 || crop[3] < 100;
  return <div className="catalog-form">
    <PageImage key={url + preview} url={url + preview} alt={label} t={t} />
    {(part.rotation !== undefined || part.crop || preview) && <div className="form-actions">
      <button onClick={() => setPreview(preview === "&original=true" ? "" : "&original=true")}>
        {preview === "&original=true" ? t("Pokaż wycinek", "Show crop") : t("Pokaż pełny oryginał", "Show full original")}</button>
    </div>}
    {editable && <details open={open} onToggle={event => setOpen(event.currentTarget.open)}>
      <summary>{t("Obrót, przycięcie i ponowny OCR", "Rotate, crop and rerun OCR")}</summary>
      <fieldset className="catalog-form document-options" disabled={locked}>
        <LanguageSelect value={selectedLanguage} change={setLanguage} t={t} />
        <label>{t("Obrót", "Rotation")}<select value={rotation} onChange={event => setRotation(Number(event.target.value))}>
          {[0, 90, 180, 270].map(degrees => <option key={degrees} value={degrees}>{degrees}°</option>)}
        </select></label>
        <div className="document-review">
          {[t("Od lewej (%)", "Left (%)"), t("Od góry (%)", "Top (%)"),
            t("Szerokość (%)", "Width (%)"), t("Wysokość (%)", "Height (%)")].map((name, index) =>
            <label key={name}>{name}<input type="number" min={index < 2 ? 0 : 1} max={100}
              value={Number.isNaN(crop[index]) ? "" : crop[index]}
              onChange={event => {
                const next: Crop = [...crop];
                next[index] = event.target.valueAsNumber;
                setCrop(next);
              }} /></label>)}
        </div>
        {!valid && <p role="status">{t("Wycinek musi mieścić się w granicach obrazu.", "Keep the crop within the image.")}</p>}
        <div className="form-actions">
          <button disabled={!valid} onClick={() => setPreview("&rotation=" + rotation + (hasCrop ? "&crop=" + crop.join(",") : ""))}>
            {t("Sprawdź podgląd", "Preview crop")}</button>
          <button disabled={!valid} onClick={() => {
            if (window.confirm(t("Zastąpić tekst tej strony nowym wynikiem OCR?", "Replace the page text with the new OCR result?"))) {
              scan({ language: selectedLanguage, rotation, crop: hasCrop ? crop : null });
            }
          }}>{t("Odczytaj stronę ponownie", "Read page again")}</button>
        </div>
      </fieldset>
    </details>}
  </div>;
}

export function DocumentViewer({ settings, t, offline }: Props) {
  const { id = "" } = useParams();
  const location = useLocation();
  const documentKey = [...keys, id];
  const document = useQuery({ queryKey: documentKey, queryFn: () => api<Document>("documents/" + id),
    refetchInterval: result => result.state.data && active(result.state.data) && !offline ? 1000 : false });
  const data = document.data;
  const [pick, setPick] = useState(location.hash.slice(1));
  const selected = data?.parts.find(item => item.id === pick) ?? data?.parts[0];
  const fragmentKey = [...documentKey, selected?.id ?? ""];
  const fragment = useQuery({ queryKey: fragmentKey,
    queryFn: () => api<Fragment>("documents/" + id + "/fragments/" + selected!.id), enabled: !!selected });
  const local = useQueryClient();
  const navigate = useNavigate();
  const selection = useRef<HTMLTextAreaElement>(null);
  const [drafts, setDrafts] = useState<Record<string, Draft>>({});
  const [card, setCard] = useState(emptyCard);
  const [cards, setCards] = useState<CardInput[]>([]);
  const [title, setTitle] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const read = fragment.data;
  const draft = selected ? drafts[selected.id] : undefined;
  const editable = settings.role === "edit" && (data?.status === "review" || data?.status === "published");
  const locked = busy || offline;
  const dirty = Object.keys(drafts).length > 0;
  const base = "/api/v1/documents/" + id;
  const hasImage = data?.kind === "pdf" || data?.kind === "image";

  function clearDraft(fragmentId: string) {
    setDrafts(previous => Object.fromEntries(Object.entries(previous).filter(([key]) => key !== fragmentId)));
  }

  async function act(action: "cancel" | "resume" | "publish") {
    if (!data) return;
    setBusy(true); setMessage("");
    try {
      await api("documents/" + id + "/status", { ...envelope(settings, data.revision), action });
      await local.invalidateQueries({ queryKey: keys });
      if (action === "publish") await local.invalidateQueries({ queryKey: ["library"] });
    } catch { setMessage(t("Stan dokumentu się zmienił. Spróbuj ponownie.", "The document changed. Try again.")); void document.refetch(); }
    finally { setBusy(false); }
  }
  async function save() {
    if (!selected || !draft) return;
    setBusy(true); setMessage("");
    try {
      await api("documents/" + id + "/fragments/" + selected.id, { ...envelope(settings, draft.revision), text: draft.text });
      await local.invalidateQueries({ queryKey: keys });
      void local.invalidateQueries({ queryKey: ["library"] });
      clearDraft(selected.id);
      setMessage(t("Zapisano fragment.", "Fragment saved."));
    } catch { setMessage(t("Zapis się nie udał. Sprawdź najnowszą wersję fragmentu.", "Save failed. Check the latest fragment version."));
      void local.invalidateQueries({ queryKey: keys }); }
    finally { setBusy(false); }
  }
  async function scan(options: { rotation: number; crop: Crop | null; language: MediaLanguage }) {
    if (!data || !selected || dirty) return;
    setBusy(true); setMessage("");
    try {
      await api("documents/" + id + "/pages/" + selected.unit + "/scan", { ...envelope(settings, data.revision), ...options });
      await local.invalidateQueries({ queryKey: keys });
    } catch { setMessage(t("Nie udało się zlecić ponownego odczytu.", "Could not queue the page for OCR.")); }
    finally { setBusy(false); }
  }
  function capture(side: "front" | "back") {
    const node = selection.current;
    if (!node || !selected) return;
    const text = node.value.slice(node.selectionStart, node.selectionEnd).trim();
    if (!text || text.length > 4000) {
      setMessage(t("Zaznacz od 1 do 4000 znaków w tekście fragmentu.", "Select 1–4,000 characters in the fragment."));
      return;
    }
    setCard(current => ({ ...current, [side]: text, from: { ...current.from, [side]: selected.id } }));
    setMessage("");
  }
  async function createSet() {
    if (!data || !cards.length || dirty) return;
    setBusy(true); setMessage("");
    try {
      const result = await api<{ id: string }>("documents/" + id + "/cards", {
        ...envelope(settings, data.revision), title: title.trim() || data.title, cards,
      });
      void local.invalidateQueries({ queryKey: ["library"] });
      navigate("/edit/" + result.id);
    } catch { setMessage(t("Nie udało się utworzyć zestawu. Sprawdź zapis fragmentów.", "Could not create the set. Check the saved fragments.")); }
    finally { setBusy(false); }
  }
  const canAdd = Boolean(card.front.trim() && card.back.trim() && Object.keys(card.from).length && cards.length < 50);
  return <>
    <Link to={typeof location.state?.backTo === "string" ? location.state.backTo : "/documents"}>
      {typeof location.state?.backTo === "string" ? t("← Biblioteka", "← Library") : t("← Dokumenty", "← Documents")}</Link>
    <h1 id="page-title" tabIndex={-1}>{data?.title ?? t("Dokument", "Document")}</h1>
    {document.isPending && <p role="status">{t("Wczytywanie…", "Loading…")}</p>}
    {document.isError && <p role="alert">{t("Dokument jest niedostępny.", "This document is unavailable.")}</p>}
    {data && <>
      <div className="form-actions document-actions">
        <p role="status"><strong>{statusName(data.status, t)}</strong>
          {data.total_units !== null && " · " + data.next_unit + "/" + data.total_units}</p>
        <a href={base + "/original"}>{t("Pobierz oryginał", "Download original")}</a>
        {(data.status === "review" || data.status === "published") && <>
          <Link to={"/assistant?source=" + id}>{t("Zapytaj o dokument", "Ask about the document")}</Link>
          {editable && <Link to={"/studio?source=" + id}>{t("Utwórz z dokumentu", "Create from the document")}</Link>}
        </>}
        {settings.role === "edit" && active(data) && <button disabled={locked} onClick={() => void act("cancel")}>
          {t("Anuluj odczyt", "Cancel reading")}</button>}
        {settings.role === "edit" && (data.status === "failed" || data.status === "canceled") &&
          <button disabled={locked} onClick={() => void act("resume")}>{t("Wznów odczyt", "Resume reading")}</button>}
        {editable && data.status === "review" && <button disabled={locked || dirty} className="primary" onClick={() => void act("publish")}>
          {t("Opublikuj dokument", "Publish document")}</button>}
      </div>
      {data.error && <p role="alert">{data.error}</p>}
      {message && <p role="status">{message}</p>}
      {selected && <>
        <label className="document-fragments">{t("Fragment", "Fragment")}<select value={selected.id} onChange={event => {
          setPick(event.target.value); setMessage("");
        }}>
          {data.parts.map(item => <option key={item.id} value={item.id}>{partName(item, data.kind, t)}</option>)}
        </select></label>
        {selected.flags.includes("no_text") && <p role="status">{data.kind === "pdf" && selected.flags.includes("ocr") ?
          t("Strona bez warstwy tekstowej. Sprawdź wynik OCR z obrazem.", "This page has no text layer. Compare the OCR result with the image.") : data.kind === "pdf" ?
          t("Strona bez warstwy tekstowej. Tekst można przepisać z podglądu.", "This page has no text layer. You can transcribe it from the preview.") :
          t("Brak tekstu do wydobycia w tym fragmencie.", "This fragment contains no extractable text.")}</p>}
        {selected.flags.includes("low_confidence") && <p role="status">
          {t("Niska pewność OCR", "Low OCR confidence")}{selected.confidence !== undefined && " (" + selected.confidence + "%)"}
        </p>}
        {selected.flags.includes("ocr_unavailable") && <p role="status">
          {t("OCR jest niedostępny dla tej strony. Możesz poprawić tekst ręcznie.", "OCR failed for this page. You can edit the text manually.")}
        </p>}
        {selected.flags.includes("visual") && <p>{t("Sprawdź ilustracje, tabele, wzory i odręczne notatki w oryginale. Jeśli potrzeba, opisz je ręcznie.",
          "Check the original for illustrations, tables, equations and handwriting. Add a description if needed.")}</p>}
        {fragment.isError && <p role="alert">{t("Nie można odczytać fragmentu.", "Could not load the fragment.")}</p>}
        {read && <div className="document-review">
          <section className="panel">
            <h2>{hasImage ? t("Obraz źródłowy", "Source image") : data.kind === "audio" ?
              t("Oryginalne nagranie", "Original recording") : t("Tekst z oryginału", "Text from the original")}</h2>
            {hasImage ? <ScanPreview key={read.unit + ":" + data.revision}
              url={base + "/pages/" + read.unit + "?v=" + data.revision}
              part={read} label={partName(read, data.kind, t)} language={data.language}
              editable={editable} locked={locked || dirty} scan={options => void scan(options)} t={t} /> : data.kind === "audio" ?
              <AudioPreview key={read.id} url={base + "/audio"} part={read} t={t} /> :
              <pre className="document-text">{read.original_text || t("Brak tekstu", "No text")}</pre>}
          </section>
          <section className="panel catalog-form">
            <h2>{t("Tekst fragmentu", "Fragment text")}</h2>
            {editable ? <>
              <textarea ref={selection} rows={13} maxLength={8000} aria-label={t("Tekst fragmentu", "Fragment text")}
                disabled={locked} value={draft?.text ?? read.text} onChange={event => {
                  const text = event.target.value;
                  if (text === read.text) clearDraft(read.id);
                  else setDrafts(previous => ({ ...previous, [read.id]: { text, revision: previous[read.id]?.revision ?? data.revision } }));
                }} />
              <div className="form-actions">
                <button disabled={locked || !draft} onClick={() => void save()}>{t("Zapisz fragment", "Save fragment")}</button>
                {draft && <button disabled={locked} onClick={() => clearDraft(read.id)}>{t("Wczytaj zapisany tekst", "Load saved text")}</button>}
                <button disabled={locked} onMouseDown={event => event.preventDefault()} onClick={() => capture("front")}>
                  {t("Zaznaczenie do pojęcia", "Selection to term")}</button>
                <button disabled={locked} onMouseDown={event => event.preventDefault()} onClick={() => capture("back")}>
                  {t("Zaznaczenie do definicji", "Selection to definition")}</button>
              </div>
            </> : <pre className="document-text">{read.text}</pre>}
          </section>
        </div>}
      </>}
      {editable && <section className="panel catalog-form document-cards">
        <h2>{t("Fiszki z dokumentu", "Flashcards from the document")}</h2>
        <div className="document-review">
          <label>{t("Pojęcie", "Term")}<textarea rows={2} maxLength={4000} value={card.front} disabled={locked}
            onChange={event => setCard({ ...card, front: event.target.value })} /></label>
          <label>{t("Definicja", "Definition")}<textarea rows={2} maxLength={4000} value={card.back} disabled={locked}
            onChange={event => setCard({ ...card, back: event.target.value })} /></label>
        </div>
        <button disabled={locked || !canAdd} onClick={() => {
          setCards([...cards, { front: card.front, back: card.back, sources: [...new Set(Object.values(card.from))] }]);
          setCard(emptyCard);
        }}>
          {t("Dodaj fiszkę", "Add flashcard")}</button>
        {!!cards.length && <>
          <ul className="study-card-list">{cards.map((item, index) => <li key={index} className="form-actions">
            <span>{item.front} → {item.back}</span>
            <button disabled={locked} onClick={() => setCards(cards.filter((_, position) => position !== index))}>{t("Usuń", "Remove")}</button>
          </li>)}</ul>
          <label>{t("Nazwa nowego zestawu", "New set name")}<input maxLength={120} value={title} placeholder={data.title}
            disabled={locked} onChange={event => setTitle(event.target.value)} /></label>
          {dirty && <p>{t("Zapisz zmienione fragmenty, aby utworzyć zestaw.", "Save the changed fragments to create a set.")}</p>}
          <button disabled={locked || dirty} className="primary" onClick={() => void createSet()}>{t("Utwórz zestaw", "Create set")}</button>
        </>}
      </section>}
    </>}
  </>;
}
