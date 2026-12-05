import { randomUUID } from "./uuid";
import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "./api";
import type { Translate } from "./i18n";
import { AudioClip, Drawing, Picture, mediaUrl, uploadMedia, type Media, type Point, type Region } from "./cardMedia";

export function MediaEditor({ id, value, change, t }: { id: string; value: Media; change: (value: Media) => void; t: Translate }) {
  const latest = useRef(value);
  latest.current = value;
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [recording, setRecording] = useState(false);
  const recorder = useRef<MediaRecorder | null>(null);
  const stream = useRef<MediaStream | null>(null);
  const [gallery, setGallery] = useState<"image" | "audio" | null>(null);
  const search = useQuery({ queryKey: ["gallery", gallery], enabled: Boolean(gallery),
    queryFn: () => api<string[]>("media/gallery/" + gallery) });
  const [shape, setShape] = useState<Region["shape"]>("point");
  const [drawing, setDrawing] = useState(false);
  const [points, setPoints] = useState<Point[]>([]);
  useEffect(() => () => {
    if (recorder.current) recorder.current.onstop = null;
    stream.current?.getTracks().forEach(track => track.stop());
  }, []);

  function assign(kind: "image" | "audio", digest: string) {
    change(kind === "image" ? { ...latest.current, image: digest } : { ...latest.current, audio: { digest, start: 0, end: null } });
  }
  async function send(file: Blob, kind: "image" | "audio") {
    if (file.size > 12 * 1024 * 1024) { setNotice(t("Limit załącznika to 12 MiB.", "Attachment limit is 12 MiB.")); return; }
    setBusy(true); setNotice("");
    try { assign(kind, (await uploadMedia(id, file, kind)).digest); }
    catch { setNotice(t("Nie można dodać pliku.", "Could not attach the file.")); }
    finally { setBusy(false); }
  }
  async function record() {
    if (recorder.current?.state === "recording") { recorder.current.stop(); return; }
    try {
      stream.current = await navigator.mediaDevices.getUserMedia({ audio: true });
      const current = new MediaRecorder(stream.current);
      recorder.current = current;
      const pieces: Blob[] = [];
      let bytes = 0;
      current.ondataavailable = event => {
        pieces.push(event.data);
        bytes += event.data.size;
        if (bytes >= 11 * 1024 * 1024 && current.state === "recording") current.stop();
      };
      current.onstop = () => {
        stream.current?.getTracks().forEach(track => track.stop());
        setRecording(false);
        void send(new Blob(pieces, { type: current.mimeType }), "audio");
      };
      current.start(500);
      setRecording(true);
    } catch { setNotice(t("Nie udało się uruchomić mikrofonu.", "Could not start the microphone.")); }
  }
  function updateRegion(id: string, patch: Partial<Region>) {
    change({ ...value, regions: value.regions?.map(region => region.id === id ? { ...region, ...patch } : region) });
  }
  function addRegion() {
    const required = shape === "point" ? 1 : shape === "rect" ? 2 : 3;
    if (points.length < required) return;
    if (shape === "rect" && (points[0][0] === points[1][0] || points[0][1] === points[1][1])) return;
    change({ ...value, regions: [...(value.regions ?? []), { id: randomUUID(), shape, points, label: "", definition: "", mask: true }] });
    setDrawing(false); setPoints([]);
  }

  return <div className="media-editor">
    <div className="form-actions">
      <label>{t("Obraz", "Image")} <input disabled={busy} type="file" accept="image/png,image/jpeg,image/gif,image/webp"
        onChange={event => { if (event.target.files?.[0]) void send(event.target.files[0], "image"); }} /></label>
      <label>{t("Nagranie", "Recording")} <input disabled={busy} type="file" accept="audio/wav,audio/mpeg,audio/ogg,audio/webm,audio/mp4"
        onChange={event => { if (event.target.files?.[0]) void send(event.target.files[0], "audio"); }} /></label>
      <button type="button" disabled={busy} onClick={() => void record()}>{recording ? t("Zatrzymaj", "Stop") : t("Nagraj", "Record")}</button>
      {(["image", "audio"] as const).map(kind => <button key={kind} type="button" onClick={() => setGallery(gallery === kind ? null : kind)}>
        {kind === "image" ? t("Galeria obrazów", "Image gallery") : t("Galeria nagrań", "Audio gallery")}</button>)}
    </div>
    {gallery && <div>
      {search.isPending ? <p>{t("Ładowanie…", "Loading…")}</p> : search.isError
        ? <p role="alert">{t("Brak dostępu do galerii.", "Could not open the gallery.")}</p>
        : !search.data?.length ? <p>{t("Galeria jest pusta.", "The gallery is empty.")}</p>
        : <ul className="media-gallery">{search.data.map((digest, number) => <li key={digest}>
          {gallery === "image" ? <img src={mediaUrl(digest)} alt={t("Obraz ", "Image ") + (number + 1)} /> : <audio src={mediaUrl(digest)} controls preload="none" />}
          <button type="button" disabled={busy} onClick={async () => {
            setBusy(true);
            try {
              await api("editor/" + id + "/reuse", { kind: gallery, digest });
              assign(gallery, digest); setGallery(null);
            } catch { setNotice(t("Nie można użyć załącznika.", "Could not reuse the attachment.")); }
            finally { setBusy(false); }
          }}>{t("Użyj", "Use")} {number + 1}</button>
        </li>)}</ul>}
    </div>}
    <details><summary>{t("Narysuj obraz", "Draw an image")}</summary><Drawing upload={file => send(file, "image")} t={t} /></details>
    {value.image && <>
      <label>{t("Opis alternatywny", "Alternative text")} <input maxLength={512} value={value.alt ?? ""} onChange={event => change({ ...value, alt: event.target.value })} /></label>
      <Picture media={value} t={t} cropPreview={!drawing} points={points}
        addPoint={drawing ? point => setPoints(current => (shape === "polygon" ? [...current, point].slice(0, 64) :
          [...current, point].slice(shape === "point" ? -1 : -2))) : undefined} />
      <button type="button" onClick={() => change({ ...value, image: null, regions: [], crop: null })}>{t("Usuń obraz", "Remove image")}</button>
      <button type="button" onClick={() => {
        if (value.crop) { change({ ...value, crop: null }); return; }
        setDrawing(true); setShape("rect"); setPoints([]);
      }}>{value.crop ? t("Usuń kadr", "Reset crop") : t("Zaznacz kadr", "Select crop")}</button>
      {drawing && shape === "rect" && points.length === 2 && <button type="button" onClick={() => {
        const [a, b] = points;
        if (a[0] === b[0] || a[1] === b[1]) return;
        change({ ...value, crop: [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[0], b[0]), Math.max(a[1], b[1])] });
        setDrawing(false); setPoints([]);
      }}>{t("Zapisz kadr", "Save crop")}</button>}
      <details className="panel"><summary>{t("Obszary diagramu", "Diagram regions")}</summary>
        <div className="form-actions">
          <label>{t("Kształt", "Shape")} <select value={shape} onChange={event => { setShape(event.target.value as Region["shape"]); setPoints([]); }}>
            <option value="point">{t("Punkt", "Point")}</option><option value="rect">{t("Prostokąt", "Rectangle")}</option>
            <option value="polygon">{t("Wielokąt", "Polygon")}</option>
          </select></label>
          <button type="button" onClick={() => { setDrawing(!drawing); setPoints([]); }}>{drawing ? t("Anuluj zaznaczanie", "Cancel selection") : t("Zaznacz obszar na obrazie", "Select region on image")}</button>
          <button type="button" disabled={!points.length} onClick={addRegion}>{t("Dodaj obszar", "Add region")}</button>
        </div>
        {value.regions?.map((region, index) => <fieldset key={region.id} className="form-actions">
          <legend>{t("Obszar ", "Region ") + (index + 1)}</legend>
          <label>{t("Pojęcie", "Term")} <input value={region.label} maxLength={512} onChange={event => updateRegion(region.id, { label: event.target.value })} /></label>
          <label>{t("Definicja", "Definition")} <input value={region.definition} maxLength={512} onChange={event => updateRegion(region.id, { definition: event.target.value })} /></label>
          <label><input type="checkbox" checked={region.mask} onChange={event => updateRegion(region.id, { mask: event.target.checked })} /> {t("Maskuj w ćwiczeniu", "Mask during practice")}</label>
          <button type="button" onClick={() => change({ ...value, regions: value.regions?.filter(item => item.id !== region.id) })}>{t("Usuń obszar", "Remove region")}</button>
        </fieldset>)}
      </details>
    </>}
    {value.audio && <div className="form-actions">
      <AudioClip clip={value.audio} />
      <label>{t("Początek w sekundach", "Start in seconds")} <input type="number" min="0" step="0.1" max="86400" value={value.audio.start}
        onChange={event => { if (value.audio && Number.isFinite(event.target.valueAsNumber)) {
          const start = Math.max(0, Math.min(86400, event.target.valueAsNumber));
          change({ ...value, audio: { ...value.audio, start, end: value.audio.end !== null && value.audio.end <= start ? null : value.audio.end } });
        } }} /></label>
      <label>{t("Koniec w sekundach", "End in seconds")} <input type="number" min="0" step="0.1" max="86400" value={value.audio.end ?? ""}
        onChange={event => { if (value.audio) {
          const end = event.target.valueAsNumber;
          change({ ...value, audio: { ...value.audio, end: Number.isFinite(end) && end > value.audio.start ? Math.min(86400, end) : null } });
        } }} /></label>
      <button type="button" onClick={() => change({ ...value, audio: null })}>{t("Usuń nagranie", "Remove recording")}</button>
    </div>}
    {notice && <p role="status">{notice}</p>}
  </div>;
}
