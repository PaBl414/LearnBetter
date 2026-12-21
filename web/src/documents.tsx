import "./workspaceModules.css";
import { putIncoming,codePointOffset,type Reference } from "./workshop/workshopDraft";
import { OriginReview } from "./workshop/OriginReview";
import { randomUUID } from "./uuid";
import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";
import { api, errorMessage, hasFeature, envelope, HttpError, sessionFetch, type Settings } from "./api";
import type { Translate } from "./i18n";
import { LanguageSelect, Recorder, type MediaLanguage } from "./recording";

type Status = "queued" | "working" | "canceled" | "failed" | "review" | "published";
type Crop = [number, number, number, number];
type Part = { id: string; unit: number; part: number; flags: string[]; confidence?: number;
  reviewed?: boolean; transcript?:string;
  start?: number; end?: number; rotation?: number; crop?: Crop | null; language?: MediaLanguage };
type Fragment = Part & { text: string; original_text: string };
type Job = { id: string; title: string; filename: string; kind: "text" | "markdown" | "pdf" | "docx" | "pptx" | "image" | "audio"; status: Status;
  language: MediaLanguage;
  next_unit: number; total_units: number | null; revision: number; source_revision:number; error: string | null };
type Document = Job & { parts: Part[] };
type Props = { settings: Settings; t: Translate; offline: boolean };
type SourceSelection = { fragment: string; start: number; end: number };
type CardInput = { front: string; back: string; sources: string[]; selections: SourceSelection[] };
type Draft = { text: string; revision: number };
const keys = ["documents"];
const maxUpload = 32 * 1024 * 1024;
const emptyCard = { front: "", back: "", from: {} as Partial<Record<"front" | "back", SourceSelection>> };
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
      const response = await sessionFetch("documents/upload?" + params, { method: "POST",
        headers: { "Content-Type": "application/octet-stream" }, body: picked });
      if (!response.ok) {
        const error: { detail?: string; code?: string; missing_bytes?: number } = await response.json().catch(() => ({}));
        throw new HttpError(response.status, error.detail, error.missing_bytes, error.code);
      }
      const result: { id: string } = await response.json();
      added(result.id);
    } catch (error) {
      setMessage(errorMessage(error, t, true) ?? (error instanceof Error && error.message ||
        t("Nie udało się dodać dokumentu.", "Could not upload the document.")));
    } finally { setBusy(false); }
  }
  return <>
    <h1 id="page-title" tabIndex={-1}>{t("Dokumenty", "Documents")}</h1>
    {settings.role === "edit" && <>
      <form className="panel catalog-form" onSubmit={event => { event.preventDefault(); void upload(); }}>
      <label>{t("Dodaj plik", "Add file")}<input type="file" accept={settings.session_context ?
        ".txt,.md,.pdf,.jpg,.jpeg,.png,.webp,.wav,.mp3,.m4a,.webm" : ".txt,.md,.pdf,.docx,.pptx,.jpg,.jpeg,.png,.webp,.wav,.mp3,.m4a,.webm"} disabled={busy || offline}
        onChange={event => { setPicked(event.target.files?.[0] ?? null); operation.current = ""; setMessage(""); }} /></label>
      <p className="muted">{settings.session_context ? "TXT · Markdown · PDF · JPG · PNG · WebP · WAV · MP3 · M4A · WebM" :
        "TXT · Markdown · PDF · DOCX · PPTX · JPG · PNG · WebP · WAV · MP3 · M4A · WebM"}</p>
      <fieldset className="document-options" disabled={busy}><LanguageSelect value={language} change={value => {
        setLanguage(value); operation.current = "";
      }} t={t} /></fieldset>
      <button className="primary" disabled={!picked || busy || offline}>{busy ?
        t("Wysyłanie…", "Uploading…") : t("Dodaj dokument", "Add document")}</button>
      {message && <p role="alert">{message}</p>}
      </form>
      {window.isSecureContext && !!navigator.mediaDevices?.getUserMedia && typeof MediaRecorder !== "undefined" ?
        <Recorder installation={settings.installation_id} offline={offline} onSaved={added} t={t} privateMode={!!settings.session_context} /> :
        <p>{t("Mikrofon jest niedostępny w tym połączeniu. Możesz wczytać plik audio powyżej.",
          "The microphone is unavailable on this connection. Upload an audio file above.")}</p>}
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

function AudioPreview({ url, part, parts, t }: { url: string; part: Part; parts:Part[]; t: Translate }) {
  const player = useRef<HTMLAudioElement>(null);
  const clip = useRef<number | null>(null);
  const [failed, setFailed] = useState(false);
  const [time,setTime]=useState(0),[follow,setFollow]=useState(false);
  const list=useRef<HTMLDivElement>(null);
  const activePart=parts.find(item=>item.start!==undefined&&item.end!==undefined&&item.start<=time&&time<item.end);
  useEffect(()=>{if(follow&&activePart)list.current?.querySelector<HTMLElement>('[data-part="'+activePart.id+'"]')?.scrollIntoView({block:"nearest"});},[follow,activePart?.id]);
  useEffect(()=>{const audio=player.current;return()=>{audio?.pause();};},[]);
  useEffect(() => {
    if (player.current && part.start !== undefined) {
      clip.current = null;
      player.current.currentTime = part.start;
    }
  }, []);
  return <div className="catalog-form">
    <audio className="document-audio" controls preload="metadata" src={url} ref={player} onError={() => setFailed(true)}
      aria-label={t("Oryginalne nagranie", "Original recording")} onTimeUpdate={event => {
        setTime(event.currentTarget.currentTime);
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
    <label><input type="checkbox" checked={follow} onChange={event=>setFollow(event.target.checked)}/>{t("Śledź nagranie","Follow recording")}</label>
    <div ref={list} className="document-timestamps" onWheel={()=>setFollow(false)} onTouchStart={()=>setFollow(false)}>
      {parts.filter(item=>item.start!==undefined).map(item=><button type="button" data-part={item.id} key={item.id} aria-current={activePart?.id===item.id?"true":undefined} onClick={()=>{if(player.current){clip.current=null;player.current.currentTime=item.start!;}}}>{partName(item,"audio",t)}{activePart?.id===item.id?" · ▶":""} {item.transcript && <span className="transcript-line">{item.transcript}</span>}</button>)}
    </div>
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
  useEffect(()=>{if(location.hash)setPick(location.hash.slice(1));},[location.hash]);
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
  async function toWorkshop(){
    const node=selection.current;
    if(!node||!selected||!data||dirty||!read||node.value!==read.text)return;
    const start=codePointOffset(node.value,node.selectionStart),end=codePointOffset(node.value,node.selectionEnd);
    if(start===end){setMessage(t("Najpierw zaznacz cytat.","Select a quote first."));return;}
    setBusy(true);
    try{
      const quote=await api<{text:string;reference:Reference;meta?:{flags?:string[];confidence?:number}}>("workshops/capture",{document_id:id,fragment_id:selected.id,document_revision:data.revision,source_revision:data.source_revision,start,end});
      putIncoming({text:quote.text,reference:quote.reference,returnTo:"/documents/"+id+"#"+selected.id,title:data.title,warning:quote.meta?.flags?.includes("low_confidence")||(quote.meta?.confidence!==undefined&&quote.meta.confidence<65)});
      navigate("/workshop");
    }catch{setMessage(t("Zapisz lub odśwież fragment i ponów zaznaczenie.","Save or refresh the fragment and select again."));}
    finally{setBusy(false);}
  }
  const hasImage = data?.kind === "pdf" || data?.kind === "image";
  const [searchText,setSearchText]=useState("");const [searchTerm,setSearchTerm]=useState("");const [searchPage,setSearchPage]=useState(1);
  const [searchIndex,setSearchIndex]=useState(0);
  type Hit={id:string;unit:number;part:number;start:number;end:number;context:string};
  const hits=useQuery({queryKey:[...documentKey,"search",searchTerm,searchPage,data?.revision],enabled:!!searchTerm&&!!data&&!offline,queryFn:()=>api<{items:Hit[];total:number;revision:number}>("documents/"+id+"/search?"+new URLSearchParams({q:searchTerm,page:String(searchPage)}))});
  const hit=hits.data?.items[searchIndex];
  const queue=data?.parts.filter(item=>hasImage&&!item.reviewed&&(item.flags.some(flag=>["no_text","low_confidence","ocr_unavailable"].includes(flag))||(item.confidence!==undefined&&item.confidence<65)))??[];
  const [reviewOnly,setReviewOnly]=useState(false);
  function openHit(value:Hit){if(!hits.data||!data)return;setPick(value.id);navigate({pathname:location.pathname,search:new URLSearchParams({start:String(value.start),end:String(value.end),revision:String(hits.data.revision)}).toString(),hash:value.id},{replace:true,state:location.state,preventScrollReset:true});}
  useEffect(() => {
    const node = selection.current;
    const params = new URLSearchParams(location.search);
    if (!node || !read || draft || read.id !== location.hash.slice(1) ||
        Number(params.get("revision")) !== data?.revision || !params.has("start")) return;
    const points = Array.from(read.text);
    const start = Number(params.get("start")), end = Number(params.get("end"));
    if (!Number.isInteger(start) || !Number.isInteger(end) || start < 0 || end <= start || end > points.length) return;
    const frame = requestAnimationFrame(() => {
      node.focus();
      node.setSelectionRange(points.slice(0, start).join("").length, points.slice(0, end).join("").length);
    });
    return () => cancelAnimationFrame(frame);
  }, [read, location.search, location.hash, data?.revision,draft]);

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
  async function save(reviewed=false) {
    if (!selected || !read || (!draft&&!reviewed)) return;
    setBusy(true); setMessage("");
    try {
      await api("documents/" + id + "/fragments/" + selected.id, { ...envelope(settings, draft?.revision??data!.revision), text: draft?.text??read.text,reviewed });
      await local.invalidateQueries({ queryKey: keys });
      void local.invalidateQueries({ queryKey: ["library"] });
      clearDraft(selected.id);
      if(reviewed){const next=queue.find(item=>item.id!==selected.id);if(next)setPick(next.id);}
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
    const range = { fragment: selected.id, start: Array.from(node.value.slice(0, node.selectionStart)).length,
      end: Array.from(node.value.slice(0, node.selectionEnd)).length };
    setCard(current => ({ ...current, [side]: text, from: { ...current.from, [side]: range } }));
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
          {hasFeature(settings.capabilities, "assistant") && <Link to={"/assistant?source=" + id}>{t("Zapytaj o dokument", "Ask about the document")}</Link>}
          {editable && hasFeature(settings.capabilities, "studio") && <Link to={"/studio?source=" + id}>{t("Utwórz z dokumentu", "Create from the document")}</Link>}
        </>}
        {settings.role === "edit" && active(data) && <button disabled={locked} onClick={() => void act("cancel")}>
          {t("Anuluj odczyt", "Cancel reading")}</button>}
        {settings.role === "edit" && (data.status === "failed" || data.status === "canceled") &&
          <button disabled={locked} onClick={() => void act("resume")}>{t("Wznów odczyt", "Resume reading")}</button>}
        {editable && data.status === "review" && <button disabled={locked || dirty} className="primary" onClick={() => void act("publish")}>
          {t("Opublikuj dokument", "Publish document")}</button>}
      </div>
      {data.error && <p role="alert">{data.error}</p>}
      <form className="form-actions" onSubmit={event=>{event.preventDefault();setSearchTerm(searchText.trim());setSearchPage(1);setSearchIndex(0);}}><label>{t("Szukaj w dokumencie","Search document")}<input type="search" value={searchText} maxLength={200} onChange={event=>setSearchText(event.target.value)}/></label><button disabled={offline||!searchText.trim()}>{t("Szukaj","Search")}</button></form>
      {hits.isError&&<p role="alert">{t("Nie można wyszukać fragmentów","Could not search fragments")}</p>}
      {hits.data&&<section className="panel"><p>{hits.data.total} {t("trafień","matches")}{hit&&" · "+((searchPage-1)*25+searchIndex+1)}</p>
        {hit&&<><p>{hit.context}</p><button disabled={locked} onClick={()=>openHit(hit)}>{t("Otwórz trafienie","Open match")}</button></>}
        <button disabled={searchPage===1&&searchIndex===0} onClick={()=>{if(searchIndex>0)setSearchIndex(searchIndex-1);else{setSearchPage(searchPage-1);setSearchIndex(24);}}}>←</button>
        <button disabled={(searchPage-1)*25+searchIndex+1>=hits.data.total} onClick={()=>{if(searchIndex<24)setSearchIndex(searchIndex+1);else{setSearchPage(searchPage+1);setSearchIndex(0);}}}>→</button>
      </section>}
      {hasImage&&editable&&<div className="form-actions"><label><input type="checkbox" checked={reviewOnly} onChange={event=>{setReviewOnly(event.target.checked);if(event.target.checked&&queue.length)setPick(queue[0].id);}}/>{t("Wymaga sprawdzenia","Needs review")} · {queue.length}</label>{reviewOnly&&queue.length>0&&<button disabled={locked} onClick={()=>{const i=queue.findIndex(item=>item.id===selected?.id);setPick(queue[(i+1)%queue.length].id);}}>{t("Pomiń","Skip")}</button>}</div>}
      {message && <p role="status">{message}</p>}
      {selected && <>
        <label className="document-fragments">{t("Fragment", "Fragment")}<select value={selected.id} onChange={event => {
          setPick(event.target.value); setMessage("");
        }}>
          {(reviewOnly?[...queue,...(selected&&!queue.some(item=>item.id===selected.id)?[selected]:[])]:data.parts).map(item => <option key={item.id} value={item.id}>{partName(item, data.kind, t)}</option>)}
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
        {data.kind==="audio" && <section className="panel"><h2>{t("Oryginalne nagranie","Original recording")}</h2><AudioPreview url={base+"/audio"} part={selected} parts={data.parts} t={t}/></section>}
        {read && <div className="document-review">
          {data.kind!=="audio" && <section className="panel">
            <h2>{hasImage ? t("Obraz źródłowy", "Source image") : t("Tekst z oryginału", "Text from the original")}</h2>
            {hasImage ? <ScanPreview key={read.unit + ":" + data.revision}
              url={base + "/pages/" + read.unit + "?v=" + data.revision}
              part={read} label={partName(read, data.kind, t)} language={data.language}
              editable={editable} locked={locked || dirty} scan={options => void scan(options)} t={t} /> :
              <pre className="document-text">{read.original_text || t("Brak tekstu", "No text")}</pre>}
          </section>}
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
                {hasImage&&queue.some(item=>item.id===read.id)&&<button disabled={locked} onClick={()=>void save(true)}>{t("Zapisz i przejdź dalej","Save and continue")}</button>}
                {draft && <button disabled={locked} onClick={() => clearDraft(read.id)}>{t("Wczytaj zapisany tekst", "Load saved text")}</button>}
                {hasFeature(settings.capabilities,"card_workshop") && <button disabled={locked||dirty} onMouseDown={event=>event.preventDefault()} onClick={()=>void toWorkshop()}>{t("Do warsztatu","To workshop")}</button>}
                <button disabled={locked} onMouseDown={event => event.preventDefault()} onClick={() => capture("front")}>
                  {t("Zaznaczenie do pojęcia", "Selection to term")}</button>
                <button disabled={locked} onMouseDown={event => event.preventDefault()} onClick={() => capture("back")}>
                  {t("Zaznaczenie do definicji", "Selection to definition")}</button>
              </div>
            </> : <pre className="document-text">{read.text}</pre>}
          </section>
        </div>}
      </>}
      {editable && hasFeature(settings.capabilities,"card_workshop") && <OriginReview documentId={id} settings={settings} t={t} offline={offline}/>}
      {editable && <section className="panel catalog-form document-cards">
        <h2>{t("Fiszki z dokumentu", "Flashcards from the document")}</h2>
        <div className="document-review">
          <label>{t("Pojęcie", "Term")}<textarea rows={2} maxLength={4000} value={card.front} disabled={locked}
            onChange={event => setCard({ ...card, front: event.target.value })} /></label>
          <label>{t("Definicja", "Definition")}<textarea rows={2} maxLength={4000} value={card.back} disabled={locked}
            onChange={event => setCard({ ...card, back: event.target.value })} /></label>
        </div>
        <button disabled={locked || !canAdd} onClick={() => {
          const selections = Object.values(card.from);
          setCards([...cards, { front: card.front, back: card.back, selections,
            sources: [...new Set(selections.map(range => range.fragment))] }]);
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
