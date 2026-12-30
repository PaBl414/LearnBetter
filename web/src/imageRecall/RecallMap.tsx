import { useEffect, useRef, useState, type PointerEvent } from "react";
import { mediaUrl } from "../cardMedia";
import type { Translate } from "../i18n";
import RegionCanvas, { type CanvasLocation, type CanvasRegion } from "./RegionCanvas";
import { FULL_IMAGE, hitRegions, imagePointFromScreen, type Crop, type Point } from "./geometry";

type Touch = { start: Point; current: Point; moved: boolean };
const span = ([a, b]: Point[]) => Math.hypot(a[0] - b[0], a[1] - b[1]);
const center = ([a, b]: Point[]): Point => [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];

export default function RecallMap({ image, frame, regions, t, selected, focused, correct, revealed, statuses,
  masked, choose, showRequest }: {
  image: string; frame?: Crop | null; regions: CanvasRegion[]; t: Translate;
  selected?: string; focused?: string; correct?: string; revealed?: string; statuses?: Record<string, string>;
  masked?: boolean; choose?: (ids: string[]) => void; showRequest?: number;
}) {
  const [zoom, setZoom] = useState(100);
  const [expanded, setExpanded] = useState(false);
  const windowRef = useRef<HTMLDivElement>(null);
  const expandRef = useRef<HTMLButtonElement>(null);
  const closeRef = useRef<HTMLButtonElement>(null);
  const animation = useRef(0);
  const touches = useRef(new Map<number, Touch>());
  const pinch = useRef<{ zoom: number; distance: number; anchor: Point } | undefined>(undefined);
  const unclickable = useRef(false);
  const zoomValue = useRef(100);
  const pendingCenter = useRef(false);
  const crop = frame ?? FULL_IMAGE;

  useEffect(() => {
    if (!expanded) return;
    closeRef.current?.focus();
    const exit = (event: KeyboardEvent) => {
      if (event.key === "Escape") { setExpanded(false); requestAnimationFrame(() => expandRef.current?.focus()); }
    };
    document.addEventListener("keydown", exit);
    return () => document.removeEventListener("keydown", exit);
  }, [expanded]);
  useEffect(() => () => cancelAnimationFrame(animation.current), []);

  function viewportZoom(value: number, anchor?: Point, screen?: Point) {
    const next = Math.max(100, Math.min(350, value));
    zoomValue.current = next;
    setZoom(next);
    cancelAnimationFrame(animation.current);
    const port = windowRef.current;
    if (!port) return;
    if (next === 100) { port.scrollTo(0, 0); return; }
    if (!anchor || !screen) return;
    animation.current = requestAnimationFrame(() => {
      const box = port.querySelector("svg")?.getBoundingClientRect();
      if (!box) return;
      const x = (anchor[0] - crop[0]) / (crop[2] - crop[0]), y = (anchor[1] - crop[1]) / (crop[3] - crop[1]);
      port.scrollBy(box.left + x * box.width - screen[0], box.top + y * box.height - screen[1]);
    });
  }
  function show() {
    const port = windowRef.current;
    if (!selected || !port) return;
    const match = Array.from(port.querySelectorAll<SVGGElement>("[data-region]")).find(node => node.dataset.region === selected);
    const box = match?.getBoundingClientRect();
    const limit = port.getBoundingClientRect();
    if (box) port.scrollBy(box.left + box.width / 2 - limit.left - limit.width / 2,
      box.top + box.height / 2 - limit.top - limit.height / 2);
  }
  useEffect(() => {
    if (!showRequest) return;
    pendingCenter.current = true;
    if (zoomValue.current < 200) viewportZoom(200);
  }, [showRequest]);
  useEffect(() => {
    if (!pendingCenter.current || zoom < 200) return;
    const task = requestAnimationFrame(() => { pendingCenter.current = false; show(); });
    return () => cancelAnimationFrame(task);
  }, [showRequest, zoom]);

  function down(event: PointerEvent<SVGSVGElement>, position: CanvasLocation) {
    if (event.button !== 0 || !position.point) return;
    const screen: Point = [event.clientX, event.clientY];
    if (!touches.current.size) unclickable.current = false;
    touches.current.set(event.pointerId, { start: screen, current: screen, moved: false });
    event.currentTarget.setPointerCapture(event.pointerId);
    if (touches.current.size !== 2) return;
    unclickable.current = true;
    const points = Array.from(touches.current.values(), touch => touch.current);
    const [x, y] = center(points);
    const anchor = imagePointFromScreen(position.group, position.size, crop, x, y);
    const distance = span(points);
    if (anchor && distance > 0) pinch.current = { anchor, distance, zoom: zoomValue.current };
  }
  function move(event: PointerEvent<SVGSVGElement>) {
    const touch = touches.current.get(event.pointerId);
    if (!touch) return;
    const screen: Point = [event.clientX, event.clientY];
    const dx = screen[0] - touch.current[0], dy = screen[1] - touch.current[1];
    touch.current = screen;
    touch.moved ||= Math.hypot(screen[0] - touch.start[0], screen[1] - touch.start[1]) > 8;
    const active = pinch.current;
    if (touches.current.size === 2 && active) {
      const points = Array.from(touches.current.values(), item => item.current);
      viewportZoom(active.zoom * span(points) / active.distance, active.anchor, center(points));
    } else if (touches.current.size === 1 && touch.moved) windowRef.current?.scrollBy(-dx, -dy);
  }
  function up(event: PointerEvent<SVGSVGElement>, position: CanvasLocation) {
    const touch = touches.current.get(event.pointerId);
    touches.current.delete(event.pointerId);
    pinch.current = undefined;
    if (!touch || touch.moved || unclickable.current || !position.point || !choose) return;
    const screen: Point = [event.clientX, event.clientY];
    if (span([touch.start, screen]) > 8) return;
    const matrix = position.group.getScreenCTM();
    if (!matrix) return;
    const ids = hitRegions(regions, position.point, screen, position.size, matrix).map(region => region.id);
    if (ids.length) choose(ids);
  }
  function cancel(event: PointerEvent<SVGSVGElement>) {
    if (!touches.current.delete(event.pointerId)) return;
    pinch.current = undefined;
    unclickable.current = true;
  }
  return <section className={expanded ? "recall-map recall-expanded" : "recall-map"} aria-label={t("Mapa ćwiczenia", "Exercise map")}>
    <div className="form-actions">
      <button type="button" disabled={zoom >= 350} onClick={() => viewportZoom(zoom + 50)} aria-label={t("Powiększ", "Zoom in")}>+</button>
      <button type="button" disabled={zoom <= 100} onClick={() => viewportZoom(zoom - 50)} aria-label={t("Zmniejsz", "Zoom out")}>−</button>
      <button type="button" onClick={() => viewportZoom(100)}>{t("Dopasuj", "Fit")}</button>
      <button type="button" disabled={!selected} onClick={show}>{t("Pokaż zaznaczenie", "Show selection")}</button>
      <button type="button" ref={expandRef} hidden={expanded} onClick={() => setExpanded(true)}>{t("Rozszerz mapę", "Expand map")}</button>
      {expanded && <button type="button" ref={closeRef} onClick={() => { setExpanded(false); requestAnimationFrame(() => expandRef.current?.focus()); }}>
        {t("Zamknij mapę", "Close expanded map")}</button>}
    </div>
    <div className="image-pan recall-player-map" ref={windowRef} tabIndex={0} aria-label={t("Ilustracja", "Illustration")}>
      <RegionCanvas src={mediaUrl(image)} label={t("Ilustracja z ponumerowanymi obszarami", "Illustration with numbered regions")}
        crop={crop} t={t} regions={regions} zoom={zoom} picked={focused ?? selected} correct={correct} revealed={revealed}
        statuses={statuses} showNumbers masked={masked} gestures pointer={{ down, move, up, cancel }} />
    </div>
  </section>;
}
