import { useEffect, useRef, useState, type PointerEvent } from "react";
import Markdown from "react-markdown";
import remarkMath from "remark-math";
import rehypeKatex from "rehype-katex";
import "katex/dist/katex.min.css";
import { api, type Settings } from "./api";
import type { Translate } from "./i18n";
import type { AuthorRules } from "./assessmentEditor";

export type Side = "front" | "back";
export type Point = [number, number];
export type Region = { id: string; shape: "point" | "rect" | "polygon"; points: Point[]; label: string; definition: string; mask: boolean };
export type Clip = { digest: string; start: number; end: number | null };
export type Media = { image?: string | null; alt?: string; crop?: [number, number, number, number] | null; audio?: Clip | null; regions?: Region[] };
export type Card = { id: string; front: string; back: string; front_language?: "pl" | "en" | null; back_language?: "pl" | "en" | null; options?: {
  aliases?: string[]; distractors?: string[]; hint?: string; explanation?: string; media?: Partial<Record<Side, Media>>;
  assessment?: Partial<Record<Side, AuthorRules>>;
}};
export type Draft = { title: string; description: string; language: "pl" | "en" | null; rows: Card[] };

export const mediaUrl = (digest: string) => "/api/v1/media/blob/" + encodeURIComponent(digest);

type MarkdownNode = { type: string; value?: string; children?: MarkdownNode[]; data?: { hName: string } };
const markers: Record<string, string> = { "++": "u", "==": "mark", "~": "sub", "^": "sup" };
function extraFormatting() {
  const pattern = /(\+\+|==|~|\^)([^\n]+?)\1/g;
  function transform(node: MarkdownNode) {
    if (!node.children) return;
    node.children = node.children.flatMap(child => {
      if (child.type !== "text" || !child.value) { transform(child); return [child]; }
      const result: MarkdownNode[] = [];
      let start = 0;
      for (const match of child.value.matchAll(pattern)) {
        const index = match.index ?? 0;
        if (index > start) result.push({ type: "text", value: child.value.slice(start, index) });
        result.push({ type: "cardFormat", data: { hName: markers[match[1]] }, children: [{ type: "text", value: match[2] }] });
        start = index + match[0].length;
      }
      if (start < child.value.length) result.push({ type: "text", value: child.value.slice(start) });
      return result;
    });
  }
  return transform;
}

export function Rich({ text }: { text: string }) {
  return <Markdown skipHtml allowedElements={["p", "span", "div", "strong", "em", "u", "mark", "sub", "sup", "ul", "ol", "li", "br",
    "pre", "code", "math", "semantics", "annotation", "mrow", "mi", "mn", "mo", "msup", "msub", "mfrac", "msqrt", "mtext",
    "mtable", "mtr", "mtd", "munder", "mover", "munderover", "mstyle", "mspace", "mroot"]} unwrapDisallowed
    remarkPlugins={[remarkMath, extraFormatting]} rehypePlugins={[[rehypeKatex, { trust: false, output: "htmlAndMathml" }]]}>{text}</Markdown>;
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

export function CardAudio({ card, side, t, settings, defaultLanguage, autoplay }: {
  card: Card; side: Side; t: Translate; settings: Settings; defaultLanguage?: "pl" | "en" | null; autoplay?: boolean;
}) {
  const recorded = card.options?.media?.[side]?.audio;
  const volume = settings.local.volume ?? settings.global.volume;
  const ref = useRef<HTMLAudioElement>(null);
  const [url, setUrl] = useState("");
  const [status, setStatus] = useState("");
  useEffect(() => () => { if (url) URL.revokeObjectURL(url); }, [url]);
  async function speak() {
    setStatus(t("Przygotowuję głos…", "Preparing audio…"));
    try {
      const reply = await fetch("/api/v1/media/speech", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: card[side], language: card[side === "front" ? "front_language" : "back_language"] ?? defaultLanguage ?? settings.global.language,
          voice: settings.global[side === "front" ? "front_voice" : "back_voice"], speed: settings.global[side === "front" ? "front_speed" : "back_speed"] }) });
      if (!reply.ok) throw new Error(String(reply.status));
      const next = URL.createObjectURL(await reply.blob());
      setUrl(next);
      setStatus("");
      if (ref.current) {
        ref.current.src = next;
        ref.current.volume = volume / 100;
        await ref.current.play();
      }
    } catch { setStatus(t("Brak dostępnego lokalnego głosu.", "No local voice is available.")); }
  }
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
