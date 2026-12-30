import { useEffect, useId, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import { mediaUrl, type Media, type Region } from "../cardMedia";
import type { Translate } from "../i18n";
import { randomUUID } from "../uuid";
import RegionCanvas, { RegionShape, type CanvasLocation } from "./RegionCanvas";
import RegionList from "./RegionList";
import { FULL_IMAGE, hitRegions, inCrop, pixels, validGeometry, type Crop, type Geometry, type Point } from "./geometry";

type Tool = "pan" | "select" | Region["shape"];
type Gesture = { id: number; screen: Point; start: Point; moved: boolean; scroll: Point; handle?: number };
type Edit = { before?: Region; after?: Region; index: number };

function project(point: Point, location: CanvasLocation) {
  const [x, y] = pixels(point, location.size);
  const matrix = location.group.getScreenCTM();
  return matrix ? new DOMPoint(x, y).matrixTransform(matrix) : undefined;
}

export default function RegionEditor({ media, change, t, initialRegion }: { initialRegion?: string; media: Media; change: (media: Media) => void; t: Translate }) {
  const regions = media.regions ?? [];
  const [tool, setTool] = useState<Tool>("select");
  const [selected, setSelected] = useState(initialRegion);
  const [points, setPoints] = useState<Point[]>([]);
  const [draft, setDraft] = useState<Geometry>();
  const [detail, setDetail] = useState<{ crop: Crop; left: number; top: number }>();
  const [zoom, setZoom] = useState(100);
  const [preview, setPreview] = useState(false);
  const [notice, setNotice] = useState("");
  const [history, setHistory] = useState<{ undo: Edit[]; redo: Edit[] }>({ undo: [], redo: [] });
  const canvas = useRef<HTMLDivElement>(null);
  const label = useRef<HTMLInputElement>(null);
  const gesture = useRef<Gesture | undefined>(undefined);
  const animation = useRef(0);
  const inputId = useId();
  const numbered = regions.map((item, index) => ({ ...item, number: index + 1 }));
  const shown = numbered.find(item => item.id === selected);
  const tools: [Tool, string][] = [["pan", t("Przesuń obraz", "Pan image")], ["point", t("Punkt", "Point")],
    ["rect", t("Prostokąt", "Rectangle")], ["polygon", t("Wielokąt", "Polygon")], ["select", t("Zaznacz", "Select")]];

  useEffect(() => () => cancelAnimationFrame(animation.current), []);

  function cancel() {
    gesture.current = undefined;
    cancelAnimationFrame(animation.current);
    setDraft(undefined);
    setDetail(undefined);
  }
  function select(id: string, scroll = false) {
    setSelected(id);
    if (!scroll || !canvas.current) return;
    const container = canvas.current;
    const item = container.querySelectorAll<SVGGElement>("[data-region]");
    const box = Array.from(item).find(element => element.dataset.region === id)?.getBoundingClientRect();
    const port = container.getBoundingClientRect();
    if (box && (box.left < port.left || box.right > port.right || box.top < port.top || box.bottom > port.bottom)) {
      container.scrollBy({ left: box.left + box.width / 2 - port.left - port.width / 2,
        top: box.top + box.height / 2 - port.top - port.height / 2 });
    }
  }
  function apply(edit: Edit, forward: boolean) {
    const next = forward ? edit.after : edit.before;
    const previous = forward ? edit.before : edit.after;
    const current = regions.find(item => item.id === previous?.id);
    const updated = [...regions];
    if (current) {
      const index = regions.indexOf(current);
      if (next) updated[index] = { ...current, shape: next.shape, points: next.points };
      else updated.splice(index, 1);
    } else if (next) updated.splice(edit.index, 0, next);
    change({ ...media, regions: updated });
    setSelected(next?.id);
  }
  function edit(before?: Region, after?: Region) {
    const changeEntry = { before, after, index: before ? regions.indexOf(before) : regions.length };
    apply(changeEntry, true);
    setHistory({ undo: [...history.undo, changeEntry].slice(-30), redo: [] });
  }
  function undo(redo: boolean) {
    const stack = redo ? history.redo : history.undo;
    const changeEntry = stack.at(-1);
    if (!changeEntry) return;
    const live = regions.find(item => item.id === (redo ? changeEntry.before : changeEntry.after)?.id);
    if (live && !(redo ? changeEntry.after : changeEntry.before)) {
      if (redo) changeEntry.before = live;
      else changeEntry.after = live;
    }
    apply(changeEntry, redo);
    setHistory(redo ? { undo: [...history.undo, changeEntry].slice(-30), redo: stack.slice(0, -1) } :
      { undo: stack.slice(0, -1), redo: [...history.redo, changeEntry].slice(-30) });
  }
  function add(shape: Region["shape"], vertices: Point[]) {
    if (regions.length >= 80 || !validGeometry(shape, vertices)) {
      setNotice(regions.length >= 80 ? t("Osiągnięto limit 80 obszarów.", "The limit is 80 regions.") :
        t("Figura musi mieć pole i nie może się przecinać.", "The shape needs an area and cannot cross itself."));
      return;
    }
    edit(undefined, { id: randomUUID(), shape, points: vertices, label: "", definition: "", mask: shape !== "point" });
    setPoints([]);
    setNotice("");
    requestAnimationFrame(() => label.current?.focus());
  }
  function reshape(index: number, position: Point) {
    return shown?.points.map((point, i) => i === index ? position : point);
  }
  function adjust(index: number, next: Point) {
    const updated = reshape(index, next);
    if (!shown || !updated || !validGeometry(shown.shape, updated)) return;
    if (next.every((value, axis) => value === shown.points[index][axis])) return;
    edit(regions.find(item => item.id === shown.id), { ...shown, points: updated });
  }
  function down(event: PointerEvent<SVGSVGElement>, position: CanvasLocation) {
    if (!event.isPrimary) { cancel(); return; }
    if (event.button !== 0 || !position.point || preview) return;
    const screen: Point = [event.clientX, event.clientY];
    const handle = tool === "select" && shown ? shown.points.findIndex(vertex => {
      const coordinate = project(vertex, position);
      return coordinate && Math.abs(coordinate.x - screen[0]) <= 22 && Math.abs(coordinate.y - screen[1]) <= 22;
    }) : -1;
    gesture.current = { id: event.pointerId, screen, start: position.point, moved: false,
      scroll: [canvas.current?.scrollLeft ?? 0, canvas.current?.scrollTop ?? 0], handle: handle >= 0 ? handle : undefined };
    event.currentTarget.setPointerCapture(event.pointerId);
  }
  function move(event: PointerEvent<SVGSVGElement>, position: CanvasLocation) {
    const active = gesture.current;
    if (!active || active.id !== event.pointerId) return;
    const dx = event.clientX - active.screen[0], dy = event.clientY - active.screen[1];
    active.moved ||= Math.hypot(dx, dy) > 8;
    if (!active.moved) return;
    if (tool === "pan") canvas.current?.scrollTo(active.scroll[0] - dx, active.scroll[1] - dy);
    const point = position.point;
    if (!point) return;
    const { pointerType, clientX, clientY } = event;
    cancelAnimationFrame(animation.current);
    animation.current = requestAnimationFrame(() => {
      if (tool === "rect") setDraft({ shape: tool, points: [active.start, point] });
      if (active.handle !== undefined && shown) {
        const updated = reshape(active.handle, point);
        if (updated) setDraft({ shape: shown.shape, points: updated });
        if (pointerType === "touch") {
          const span = Math.min(140, position.size.width, position.size.height);
          const width = span / position.size.width, height = span / position.size.height;
          const left = Math.max(0, Math.min(1 - width, point[0] - width / 2));
          const top = Math.max(0, Math.min(1 - height, point[1] - height / 2));
          setDetail({ crop: [left, top, left + width, top + height],
            left: Math.max(8, Math.min(window.innerWidth - 128, clientX + 24)),
            top: Math.max(8, Math.min(window.innerHeight - 128, clientY < 148 ? clientY + 24 : clientY - 144)) });
        }
      }
    });
  }
  function up(event: PointerEvent<SVGSVGElement>, position: CanvasLocation) {
    const active = gesture.current;
    if (!active || active.id !== event.pointerId) return;
    cancel();
    const point = position.point;
    if (!point || tool === "pan") return;
    const screen: Point = [event.clientX, event.clientY];
    const dragged = active.moved || Math.hypot(screen[0] - active.screen[0], screen[1] - active.screen[1]) > 8;
    if (tool === "rect") {
      if (dragged) add(tool, [active.start, point]);
      else if (points.length) add(tool, [points[0], point]);
      else setPoints([point]);
    } else if (tool === "point" && !dragged) add(tool, [point]);
    else if (tool === "polygon" && !dragged) {
      const first = points.length && project(points[0], position);
      if (first && points.length >= 3 && Math.hypot(first.x - screen[0], first.y - screen[1]) <= 12) add(tool, points);
      else if (points.length < 64) setPoints([...points, point]);
    } else if (tool === "select") {
      if (active.handle !== undefined && dragged) adjust(active.handle, point);
      else if (!dragged && active.handle === undefined) {
        const matrix = position.group.getScreenCTM();
        const matches = matrix ? hitRegions(regions, point, screen, position.size, matrix) : [];
        setSelected(matches[(matches.findIndex(region => region.id === selected) + 1) % matches.length]?.id);
      }
    }
  }
  function keys(event: KeyboardEvent<HTMLElement>) {
    if (event.target instanceof HTMLInputElement || event.target instanceof HTMLTextAreaElement) return;
    if (event.key === "Escape") { cancel(); setPoints([]); setNotice(""); }
    if (event.key === "Backspace" && points.length) { event.preventDefault(); setPoints(points.slice(0, -1)); }
    if (event.key === "Enter" && tool === "polygon" && points.length >= 3 && event.target instanceof HTMLDivElement) {
      event.preventDefault(); add(tool, points);
    }
  }
  function fields(patch: Partial<Region>) {
    change({ ...media, regions: regions.map(region => region.id === selected ? { ...region, ...patch } : region) });
  }

  return <div className="recall-editor" onKeyDown={keys}>
    <div className="form-actions" aria-label={t("Narzędzia regionów", "Region tools")}>
      {tools.map(([key, title]) => <button key={key} type="button" disabled={preview} aria-pressed={tool === key}
        onClick={() => { cancel(); setPoints([]); setTool(key); }}>{title}</button>)}
      <button type="button" disabled={preview || tool !== "polygon" || points.length < 3}
        onClick={() => add("polygon", points)}>{t("Zamknij", "Close polygon")}</button>
      <button type="button" disabled={preview || !history.undo.length} onClick={() => undo(false)}>{t("Cofnij", "Undo")}</button>
      <button type="button" disabled={preview || !history.redo.length} onClick={() => undo(true)}>{t("Ponów", "Redo")}</button>
      <button type="button" aria-pressed={preview} onClick={() => { cancel(); setPoints([]); setPreview(!preview); }}>
        {t("Zobacz oczami ucznia", "View as learner")}</button>
      <label>{t("Powiększenie", "Zoom")} <select value={zoom} onChange={event => setZoom(Number(event.target.value))}>
        {[100, 150, 200, 300].map(value => <option key={value} value={value}>{value}%</option>)}
      </select></label>
    </div>
    {detail && draft && <div className="recall-corner-detail" style={{ left: detail.left, top: detail.top }} aria-hidden="true">
      <RegionCanvas src={mediaUrl(media.image!)} t={t} crop={detail.crop} label=""
        regions={[{ ...draft, id: "detail", mask: false }]} />
    </div>}
    <div className="image-pan recall-editor-map" ref={canvas} tabIndex={0} aria-label={t("Obraz do oznaczenia", "Image to annotate")}>
      <RegionCanvas src={mediaUrl(media.image!)} t={t} crop={preview ? media.crop ?? FULL_IMAGE : FULL_IMAGE}
        label={preview ? t("Obraz z zasłonami", "Image with masks") : media.alt || t("Obraz", "Image")}
        regions={numbered} showNumbers zoom={zoom} picked={preview ? undefined : selected} masked={preview}
        points={preview ? [] : points} gestures={!preview} pointer={{ down, move, up, cancel }}
        overlay={size => preview ? null : <>
          {draft && <RegionShape region={{ ...draft, id: "draft", mask: false }} size={size} selected fill="#f9731640" />}
          {tool === "polygon" && points.length > 1 && <polyline points={points.map(point => pixels(point, size).join(",")).join(" ")}
            vectorEffect="non-scaling-stroke" className="recall-draft-line" />}
          {tool === "select" && shown?.points.map((point, index) => {
            const [x, y] = pixels(draft?.points[index] ?? point, size);
            return <circle key={index} cx={x} cy={y} r={0.01} vectorEffect="non-scaling-stroke" tabIndex={0}
              role="button" aria-label={t("Uchwyt ", "Handle ") + (index + 1)} className="recall-handle"
              onKeyDown={event => {
                const direction = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[event.key];
                if (!direction) return;
                event.preventDefault();
                const delta = event.shiftKey ? 10 : 1;
                const next: Point = [point[0] + direction[0] * delta / size.width, point[1] + direction[1] * delta / size.height];
                if (inCrop(next, FULL_IMAGE)) adjust(index, next);
              }} />;
          })}
        </>} />
    </div>
    {preview && <p>{t("Sprawdź, czy zasłony całkowicie zakrywają podpisy. Napisy na obrazie sprawdzasz samodzielnie.",
      "Check that the masks fully cover the labels on the image.")}</p>}
    {!preview && <>
      <RegionList regions={numbered} selected={selected} choose={id => { setTool("select"); setPoints([]); select(id, true); }}
        t={t} label={item => t("Obszar ", "Region ") + item.number + (numbered[item.number - 1].label ? " · " + numbered[item.number - 1].label : "")} />
      {shown && <fieldset className="form-actions">
        <legend>{t("Obszar ", "Region ") + shown.number}</legend>
        <label htmlFor={inputId}>{t("Pojęcie", "Term")} <input id={inputId} ref={label} maxLength={512} value={shown.label}
          onChange={event => fields({ label: event.target.value })} onKeyDown={event => {
            if (event.key !== "Enter") return;
            event.preventDefault();
            canvas.current?.focus();
          }} /></label>
        <label>{t("Definicja", "Definition")} <input id={"recall-definition-" + shown.id} maxLength={512} value={shown.definition}
          onChange={event => fields({ definition: event.target.value })} /></label>
        <label><input type="checkbox" checked={shown.mask} onChange={event => fields({ mask: event.target.checked })} />
          {t("Zakryj podpis", "Cover label")}</label>
        <button type="button" onClick={() => edit(regions.find(region => region.id === shown.id))}>{t("Usuń obszar", "Remove region")}</button>
        {!validGeometry(shown.shape, shown.points) && <p role="status">{t("Popraw geometrię tego obszaru.", "Correct the geometry of this region.")}</p>}
      </fieldset>}
    </>}
    {notice && <p role="status">{notice}</p>}
  </div>;
}
