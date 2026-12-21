import { randomUUID } from "./uuid";
import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, errorMessage } from "./api";
import type { Translate } from "./i18n";
import { AudioClip, Drawing, Picture, mediaUrl, uploadMedia, type Media, type Point, type Region } from "./cardMedia";

function usePreviewUrl(blob: Blob | undefined) {
  const [url, setUrl] = useState<string>();
  useEffect(() => {
    if (!blob) { setUrl(undefined); return; }
    const next = URL.createObjectURL(blob);
    setUrl(next);
    return () => URL.revokeObjectURL(next);
  }, [blob]);
  return url;
}

function readDimensions(image: ImageBitmap) {
  return { width: image.width, height: image.height };
}

type Crop = { x: number; y: number; width: number; height: number };
async function prepareImage(file: File, maxEdge: number, crop?: Crop) {
  const image = await createImageBitmap(file, { imageOrientation: "from-image" });
  try {
    const original = readDimensions(image);
    const area = crop ?? { x:0,y:0,...original };
    if (area.x<0||area.y<0||area.width<1||area.height<1||area.x+area.width>original.width||area.y+area.height>original.height) throw Error();
    const scale = maxEdge ? Math.min(1, maxEdge / Math.max(area.width, area.height)) : 1;
    if (scale === 1 && !crop) return { original, dimensions: original, blob: file };
    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(area.width * scale));
    canvas.height = Math.max(1, Math.round(area.height * scale));
    const context = canvas.getContext("2d");
    if (!context) throw Error();
    context.imageSmoothingQuality = "high";
    context.drawImage(image, area.x, area.y, area.width, area.height, 0, 0, canvas.width, canvas.height);
    const mime = file.type === "image/jpeg" ? "image/jpeg" : "image/png";
    const blob = await new Promise<Blob>((resolve, reject) =>
      canvas.toBlob(result => result ? resolve(result) : reject(Error()), mime, .9));
    return { original, dimensions: { width: canvas.width, height: canvas.height }, blob };
  } finally { image.close(); }
}

function ImageUpload({ t, busy, send }: { t: Translate; busy: boolean; send: (image: Blob) => Promise<boolean> }) {
  const [file, setFile] = useState<File>();
  const [maxEdge, setMaxEdge] = useState(0);
  const [crop,setCrop]=useState<Crop>();
  const [dimensions,setDimensions]=useState<{width:number;height:number}>();
  const [preview, setPreview] = useState<Awaited<ReturnType<typeof prepareImage>>>();
  const [failed, setFailed] = useState(false);
  const original = usePreviewUrl(file);
  const output = usePreviewUrl(preview?.blob === file ? undefined : preview?.blob);
  const canResize = file && (file.type === "image/jpeg" || file.type === "image/png");
  const size = ({ width, height }: { width: number; height: number }) => width + " × " + height + " px";
  useEffect(() => {
    if (!file) return;
    let active = true;
    setPreview(undefined);
    setFailed(false);
    void prepareImage(file, maxEdge, crop).then(value => { if (active) {setPreview(value);setDimensions(value.original);} },
      () => { if (active) setFailed(true); });
    return () => { active = false; };
  }, [file, maxEdge,crop]);
  function updateCrop(key:keyof Crop,value:number){if(!crop||!dimensions||!Number.isFinite(value))return;const next={...crop,[key]:Math.round(value)};next.x=Math.max(0,Math.min(dimensions.width-1,next.x));next.y=Math.max(0,Math.min(dimensions.height-1,next.y));next.width=Math.max(1,Math.min(dimensions.width-next.x,next.width));next.height=Math.max(1,Math.min(dimensions.height-next.y,next.height));setPreview(undefined);setCrop(next);}
  return <div className="image-upload">
    <label>{t("Obraz", "Image")} <input disabled={busy} type="file" accept="image/png,image/jpeg,image/gif,image/webp"
      onChange={event => {
        setFile(event.target.files?.[0]);
        setPreview(undefined);
        setMaxEdge(0);
        setCrop(undefined);setDimensions(undefined);
        event.target.value = "";
      }} /></label>
    {file && <div>
      {canResize&&dimensions&&<><button type="button" disabled={busy} onClick={()=>{setPreview(undefined);setCrop(crop?undefined:{x:0,y:0,...dimensions});}}>{crop?t("Resetuj kadr","Reset crop"):t("Przytnij","Crop")}</button>
      {crop&&<fieldset><legend>{t("Kadr w pikselach oryginału","Crop in original pixels")}</legend>
        {([['x','Lewo','Left',dimensions.width-1],['y','Góra','Top',dimensions.height-1],['width','Szerokość','Width',dimensions.width-crop.x],['height','Wysokość','Height',dimensions.height-crop.y]] as const).map(([key,pl,en,max])=><label key={key}>{t(pl,en)}<input type="number" min={key==='x'||key==='y'?0:1} max={max} value={crop[key]} disabled={busy} onChange={event=>updateCrop(key,event.target.valueAsNumber)}/><input aria-label={t(pl,en)} type="range" min={key==='x'||key==='y'?0:1} max={max} value={crop[key]} disabled={busy} onChange={event=>updateCrop(key,event.target.valueAsNumber)}/></label>)}
      </fieldset>}</>}
      {canResize && <label>{t("Najdłuższa krawędź", "Longest edge")} <select value={maxEdge} disabled={busy}
        onChange={event => { setPreview(undefined); setMaxEdge(Number(event.target.value)); }}>
        <option value={0}>{t("Zachowaj rozdzielczość", "Keep resolution")}</option>
        {[2400, 1600, 1000, 600].map(edge => <option key={edge} value={edge}>{edge} px</option>)}
      </select></label>}
      {!canResize && <p>{t("Rozmiar GIF i WebP jest zachowany, aby nie spłaszczać animacji.",
        "GIF and WebP keep their size to preserve animation.")}</p>}
      {failed && <p role="alert">{t("Nie można przygotować podglądu obrazu.", "Could not preview the image.")}</p>}
      {!failed && !preview && <p role="status">{t("Przygotowuję podgląd…", "Preparing preview…")}</p>}
      {preview && <div className="image-previews">
        <figure>{original && <div style={{position:"relative",display:"inline-block"}}><img src={original} alt={t("Oryginał", "Original")} style={{display:"block"}}/>{crop&&<span aria-hidden="true" style={{position:"absolute",left:100*crop.x/preview.original.width+"%",top:100*crop.y/preview.original.height+"%",width:100*crop.width/preview.original.width+"%",height:100*crop.height/preview.original.height+"%",outline:"2px solid white",boxShadow:"0 0 0 1px black",pointerEvents:"none"}}/>}</div>}
          <figcaption>{t("Oryginał", "Original")} · {size(preview.original)} · {file.size.toLocaleString()} B</figcaption></figure>
        <figure>{(output ?? original) && <img src={output ?? original} alt={t("Po zmianie", "After resizing")} />}
          <figcaption>{t("Do zapisu", "To upload")} · {size(preview.dimensions)} · {preview.blob.size.toLocaleString()} B</figcaption></figure>
      </div>}
      {preview && preview.blob.size > 12 * 1024 * 1024 && <p role="alert">
        {t("Plik przekracza 12 MiB.", "The file exceeds 12 MiB.")}</p>}
      <div className="form-actions">
        <button type="button" disabled={busy || !preview || preview.blob.size > 12 * 1024 * 1024} onClick={async () => {
          if (preview && await send(preview.blob)) setFile(undefined);
        }}>{t("Dodaj ten obraz", "Attach this image")}</button>
        <button type="button" disabled={busy} onClick={() => setFile(undefined)}>{t("Anuluj", "Cancel")}</button>
      </div>
    </div>}
  </div>;
}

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
    change(kind === "image" ? { ...latest.current, image: digest, crop: null, regions: [] } : { ...latest.current, audio: { digest, start: 0, end: null } });
  }
  async function send(file: Blob, kind: "image" | "audio") {
    if (file.size > 12 * 1024 * 1024) { setNotice(t("Limit załącznika to 12 MiB.", "Attachment limit is 12 MiB.")); return false; }
    setBusy(true); setNotice("");
    try { assign(kind, (await uploadMedia(id, file, kind)).digest); return true; }
    catch (error) { setNotice(errorMessage(error, t, true) ?? t("Nie można dodać pliku.", "Could not attach the file.")); return false; }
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
      <ImageUpload t={t} busy={busy} send={file => send(file, "image")} />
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
            } catch (error) { setNotice(errorMessage(error, t, true) ?? t("Nie można użyć załącznika.", "Could not reuse the attachment.")); }
            finally { setBusy(false); }
          }}>{t("Użyj", "Use")} {number + 1}</button>
        </li>)}</ul>}
    </div>}
    <details><summary>{t("Narysuj obraz", "Draw an image")}</summary><Drawing upload={async file => { await send(file, "image"); }} t={t} /></details>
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
