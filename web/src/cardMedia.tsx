import { lazy, Suspense, useEffect, useLayoutEffect, useRef, useState, type PointerEvent } from "react";
import { ChunkBoundary } from "./chunkBoundary";
import { sessionFetch, api, sessionInvalidated, type Settings } from "./api";
import type { Translate } from "./i18n";
import type { AuthorRules } from "./assessmentEditor";

export type Side = "front" | "back";
export type Point = [number, number];
export type Region = { id: string; shape: "point" | "rect" | "polygon"; points: Point[]; label: string; definition: string; mask: boolean };
export type Clip = { digest: string; start: number; end: number | null };
export type Media = { image?: string | null; alt?: string; crop?: [number, number, number, number] | null; audio?: Clip | null; regions?: Region[] };
export type Card = { id: string; front: string; back: string; front_language?: "pl" | "en" | null; back_language?: "pl" | "en" | null;
  origins?: { document: string; fragment: string | null; page: number; revision: number; start: number | null; end: number | null; missing?:boolean }[]; options?: {
  aliases?: string[]; distractors?: string[]; hint?: string; explanation?: string; media?: Partial<Record<Side, Media>>;
  assessment?: Partial<Record<Side, AuthorRules>>;
}};
export type Draft = { title: string; description: string; language: "pl" | "en" | null; rows: Card[] };

export const mediaUrl = (digest: string) => "/api/v1/media/blob/" + encodeURIComponent(digest);

const MathText = lazy(() => import("./mathText"));
const RichText = lazy(() => import("./richText"));

export function Rich({ text, diagnostics }: { text: string; diagnostics?: Translate }) {
  if (!/[\n$*_<>&`~^+=\[\]#]|^[>-]/u.test(text)) return <p>{text}</p>;
  const fallback = <p className="rich-fallback">{text}</p>;
  return <ChunkBoundary fallback={fallback} key={text}><Suspense fallback={fallback}>
    {text.includes("$") ? <MathText text={text} diagnostics={diagnostics} /> : <RichText text={text} />}
  </Suspense></ChunkBoundary>;
}

export type CardMotion = { kind: "flip" | "next" | "previous"; target: string };
export function CardFace({ text, identity, motion, id }: { text: string; identity: string; motion?: CardMotion; id?: string }) {
  const node = useRef<HTMLSpanElement>(null);
  const last = useRef(motion);
  const [long, setLong] = useState(false);
  useLayoutEffect(() => {
    const element = node.current;
    if (!element) return;
    let width = -1, font = "";
    const region=element.parentElement!;
    const measure = () => {
      const currentFont=getComputedStyle(region).fontSize;
      if (Math.abs(width - region.clientWidth) < 1 && currentFont===font) return;
      width = region.clientWidth; font=currentFont;
      const previous=element.dataset.layout;
      element.dataset.layout="short";
      const line = parseFloat(getComputedStyle(element).lineHeight) || 24;
      const dense=text.includes("\n") || element.scrollHeight > 2.15 * line;
      element.dataset.layout=previous??"short";
      setLong(dense);
    };
    measure();
    const observer = new ResizeObserver(measure); observer.observe(region);
    return () => observer.disconnect();
  }, [text]);
  useLayoutEffect(() => {
    const element = node.current;
    const changed = motion !== last.current;
    last.current = motion;
    if (!element || !changed || motion?.target !== identity) return;
    element.removeAttribute("data-card-motion");
    void element.offsetWidth;
    element.setAttribute("data-card-motion", motion.kind);
    const clear = () => element.removeAttribute("data-card-motion");
    element.addEventListener("animationend", clear, { once: true });
    const timer = window.setTimeout(clear, 180);
    return () => { clearTimeout(timer); element.removeEventListener("animationend", clear); clear(); };
  }, [identity, motion]);
  return <span id={id} aria-live="polite" className="card-face-region"><span ref={node} className="card-face" data-layout={long ? "long" : "short"}><Rich text={text} /></span></span>;
}

export function SwipeHint({t}:{t:Translate}){
  try{if(sessionStorage.getItem("lernbetter.swipe-hint")==="seen")return null;}catch{/* Optional hint. */}
  return <p className="swipe-hint muted">{t("Przesuń w lewo, by przejść dalej, lub w prawo, by wrócić.","Swipe left for next, right for previous.")}</p>;
}

export function fileBase64(file: Blob) {
  return new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = reject;
    reader.onload = () => resolve(String(reader.result).split(",", 2)[1]);
    reader.readAsDataURL(file);
  });
}

function regionFigure(region: Region, hidden: boolean, active: boolean) {
  const color = active ? "#f97316" : "#2563eb";
  const fill = hidden && region.mask ? "#152038" : "#2563eb38";
  const values = region.points.map(([x, y]) => [x * 1000, y * 1000]);
  const stroke = { stroke: color, strokeWidth: 4, vectorEffect: "non-scaling-stroke" as const, fill };
  if (region.shape === "point") return <circle cx={values[0][0]} cy={values[0][1]} r={hidden && region.mask ? 36 : 17} {...stroke} />;
  if (region.shape === "rect") return <rect x={Math.min(values[0][0], values[1][0])} y={Math.min(values[0][1], values[1][1])}
    width={Math.abs(values[0][0] - values[1][0])} height={Math.abs(values[0][1] - values[1][1])} {...stroke} />;
  return <polygon points={values.map(point => point.join(",")).join(" ")} {...stroke} />;
}

export function Picture({ media, t, practice = false, picked, select, points, addPoint, cropPreview = true, source = mediaUrl }:
  { media: Media; t: Translate; practice?: boolean; picked?: string; select?: (id: string) => void; points?: Point[];
    addPoint?: (point: Point) => void; cropPreview?: boolean; source?: (digest: string) => string }) {
  const [zoom, setZoom] = useState(100);
  if (!media.image) return null;
  const crop = (cropPreview ? media.crop : null) ?? [0, 0, 1, 1];
  return <figure className="card-picture">
    <div className="image-pan">
      <svg role="img" aria-label={practice ? t("Diagram ćwiczenia", "Exercise diagram") : media.alt || t("Obraz karty", "Card image")}
        width={zoom + "%"} viewBox={[crop[0], crop[1], crop[2] - crop[0], crop[3] - crop[1]].map(value => value * 1000).join(" ")}
        preserveAspectRatio="none"
        onClick={addPoint ? event => {
          const box = event.currentTarget.getBoundingClientRect();
          addPoint([Math.max(0, Math.min(1, (event.clientX - box.left) / box.width)),
            Math.max(0, Math.min(1, (event.clientY - box.top) / box.height))]);
        } : undefined}>
        <image href={source(media.image)} width="1000" height="1000" preserveAspectRatio="none" />
        {media.regions?.map(region => <g key={region.id} onClick={select && !addPoint ? () => select(region.id) : undefined}>
          {regionFigure(region, practice, picked === region.id)}
        </g>)}
        {points?.map(([x, y], i) => <circle key={i} cx={1000 * x} cy={1000 * y} r="10" fill="#f97316" />)}
      </svg>
    </div>
    <label>{t("Powiększenie", "Zoom")} <select value={zoom} onChange={event => setZoom(Number(event.target.value))}>
      <option value="100">100%</option><option value="150">150%</option><option value="200">200%</option><option value="300">300%</option>
    </select></label>
  </figure>;
}

export function DiagramPractice({ media, t }: { media: Media; t: Translate }) {
  const [mode, setMode] = useState("label");
  const [index, setIndex] = useState(0);
  const [selected, setSelected] = useState("");
  const [feedback, setFeedback] = useState("");
  const all = (media.regions ?? []).filter(region => region.label);
  const regions = mode === "definition" ? all.filter(region => region.definition) : all;
  const correct = regions[index % regions.length];
  if (!all.length) return null;
  function answer(id: string) {
    setSelected(id);
    setFeedback(id === correct?.id ? t("Dobrze.", "Correct.") : t("Spróbuj ponownie.", "Try again."));
  }
  return <details className="panel">
    <summary>{t("Ćwicz z diagramem", "Practice with the diagram")}</summary>
    <label>{t("Kierunek", "Direction")} <select value={mode} onChange={event => {
      setMode(event.target.value); setIndex(0); setSelected(""); setFeedback("");
    }}>
      <option value="label">{t("Obszar → pojęcie", "Region → term")}</option>
      <option value="region">{t("Pojęcie → obszar", "Term → region")}</option>
      <option value="definition">{t("Definicja → obszar", "Definition → region")}</option>
    </select></label>
    {correct ? <>
      <p>{mode === "label" ? t("Wskaż pojęcie dla zaznaczonego obszaru.", "Choose the term for the highlighted region.")
        : mode === "region" ? correct.label : correct.definition}</p>
      <Picture media={{ ...media, crop: null }} practice picked={mode === "label" ? correct.id : selected}
        select={mode === "label" ? undefined : answer} t={t} />
      <div className="form-actions">{regions.map((region, i) => <button key={region.id} onClick={() => answer(region.id)}>
        {mode === "label" ? region.label : t("Obszar ", "Region ") + (i + 1)}
      </button>)}</div>
      <p role="status">{feedback}</p>
      <button onClick={() => { setIndex(index + 1); setSelected(""); setFeedback(""); }}>{t("Następne", "Next")}</button>
    </> : <p>{t("Brak obszarów z definicją.", "No regions have a definition.")}</p>}
  </details>;
}

export function AudioClip({ clip, volume = 100, autoplay = false, source = mediaUrl }:
  { clip: Clip; volume?: number; autoplay?: boolean; source?: (digest: string) => string }) {
  const ref = useRef<HTMLAudioElement>(null);
  useEffect(() => { if (ref.current) ref.current.volume = volume / 100; }, [volume]);
  useEffect(() => {
    if (autoplay && ref.current && !document.hidden) void ref.current.play().catch(() => undefined);
  }, [autoplay, clip.digest]);
  return <audio controls preload="metadata" ref={ref} src={source(clip.digest)}
    onPlay={event => {
      const node = event.currentTarget;
      if (node.currentTime < clip.start || (clip.end !== null && node.currentTime >= clip.end)) node.currentTime = clip.start;
    }}
    onTimeUpdate={event => {
      const node = event.currentTarget;
      if (clip.end !== null && node.currentTime >= clip.end) node.pause();
    }} />;
}

export function CardAudio({ card, side, t, settings, defaultLanguage, autoplay, speakOnMount }: {
  card: Card; side: Side; t: Translate; settings: Settings; defaultLanguage?: "pl" | "en" | null; autoplay?: boolean; speakOnMount?: boolean;
}) {
  const recorded = card.options?.media?.[side]?.audio;
  const volume = settings.local.volume ?? settings.global.volume;
  const ref = useRef<HTMLAudioElement>(null);
  const [url, setUrl] = useState("");
  const alive=useRef(true);
  useEffect(()=>{
    alive.current=true;
    const node=ref.current;
    return()=>{alive.current=false;node?.pause();};
  },[]);
  const [status, setStatus] = useState("");
  useEffect(() => () => { if (url) URL.revokeObjectURL(url); }, [url]);
  async function speak() {
    setStatus(t("Przygotowuję głos…", "Preparing audio…"));
    try {
      const reply = await sessionFetch("media/speech", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: card[side], language: card[side === "front" ? "front_language" : "back_language"] ?? defaultLanguage ?? settings.global.language,
          voice: settings.global[side === "front" ? "front_voice" : "back_voice"], speed: settings.global[side === "front" ? "front_speed" : "back_speed"] }) });
      if (!reply.ok) throw new Error(String(reply.status));
      const blob=await reply.blob();
      if(!alive.current||sessionInvalidated)return;
      const next = URL.createObjectURL(blob);
      setUrl(next);
      setStatus("");
      if (ref.current) {
        ref.current.src = next;
        ref.current.volume = volume / 100;
        await ref.current.play();
      }
    } catch { setStatus(t("Brak dostępnego lokalnego głosu.", "No local voice is available.")); }
  }
  useEffect(() => {
    if (speakOnMount && !recorded) void speak();
  }, [speakOnMount, recorded]);
  return recorded ? <AudioClip clip={recorded} volume={volume} autoplay={autoplay} /> : <div className="form-actions">
    <button onClick={() => void speak()}>{t("Odtwórz głos", "Play voice")}</button>
    {status && <span role="status">{status}</span>}<audio ref={ref} controls={Boolean(url)} hidden={!url} />
  </div>;
}

export function Drawing({ upload, t }: { upload: (file: Blob) => Promise<void>; t: Translate }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const [inking, setInking] = useState(false);
  function pen(event: PointerEvent<HTMLCanvasElement>, start: boolean) {
    const canvas = event.currentTarget;
    const context = canvas.getContext("2d");
    if (!context) return;
    const box = canvas.getBoundingClientRect();
    const x = (event.clientX - box.left) / box.width * canvas.width;
    const y = (event.clientY - box.top) / box.height * canvas.height;
    if (start) {
      canvas.setPointerCapture(event.pointerId);
      context.beginPath(); context.moveTo(x, y); setInking(true);
    } else if (inking) {
      context.strokeStyle = "#18284f"; context.lineWidth = 5; context.lineCap = "round";
      context.lineTo(x, y); context.stroke();
    }
  }
  return <>
    <canvas ref={ref} className="drawing" width="640" height="360"
      aria-label={t("Pole rysunku", "Drawing pad")} onPointerDown={event => pen(event, true)}
      onPointerMove={event => pen(event, false)} onPointerUp={() => setInking(false)} onPointerCancel={() => setInking(false)} />
    <div className="form-actions">
      <button type="button" onClick={() => ref.current?.getContext("2d")?.clearRect(0, 0, 640, 360)}>{t("Wyczyść", "Clear")}</button>
      <button type="button" onClick={() => ref.current?.toBlob(blob => { if (blob) void upload(blob); })}>{t("Użyj rysunku", "Use drawing")}</button>
    </div>
  </>;
}

export async function uploadMedia(id: string, file: Blob, kind: "image" | "audio") {
  return api<{digest: string}>("editor/" + id + "/media", { kind, content: await fileBase64(file) });
}
