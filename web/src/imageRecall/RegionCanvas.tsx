import { useEffect, useRef, useState, type CSSProperties, type PointerEvent, type ReactNode } from "react";
import type { Translate } from "../i18n";
import { FULL_IMAGE, imagePointFromScreen, pixels, rectCrop, viewBox, type Crop, type Dimensions, type Geometry, type Point } from "./geometry";

export type CanvasRegion = Geometry & { id: string; mask: boolean; number?: number };
export type CanvasLocation = { point?: Point; size: Dimensions; group: SVGGElement };

function useImageSize(source: string) {
  const [loaded, setLoaded] = useState<{ source: string; size?: Dimensions }>();
  useEffect(() => {
    const image = new Image();
    image.onload = () => setLoaded({ source, size: { width: image.naturalWidth, height: image.naturalHeight } });
    image.onerror = () => setLoaded({ source });
    image.src = source;
    return () => { image.onload = null; image.onerror = null; };
  }, [source]);
  return loaded?.source === source ? loaded : undefined;
}

export function RegionShape({ region, size, fill, selected, status, compact }: {
  region: CanvasRegion; size: Dimensions; fill: string; selected?: boolean; status?: string; compact?: boolean;
}) {
  const pts = region.points.map(point => pixels(point, size));
  if (!pts.length || (region.shape === "rect" && pts.length !== 2)) return null;
  const stroke = { fill, className: "recall-outline", vectorEffect: "non-scaling-stroke" as const };
  const rect = region.shape === "rect" ? rectCrop(pts[0], pts[1]) : null;
  const highlight = selected ? <RegionShape region={region} size={size} fill="none" compact={compact} /> : null;
  const radius = Math.min(size.width, size.height) * (compact ? 0.016 : 0.035);
  return <g data-selected={selected || undefined} data-result={status}>
    {highlight && <g className="recall-selected-underlay">{highlight}</g>}
    {rect ? <rect x={rect[0]} y={rect[1]} width={rect[2] - rect[0]} height={rect[3] - rect[1]} {...stroke} /> :
      region.shape === "point" ? <circle cx={pts[0][0]} cy={pts[0][1]} r={radius} {...stroke} /> :
      <polygon points={pts.map(point => point.join(",")).join(" ")} {...stroke} />}
  </g>;
}

type PointerAction = (event: PointerEvent<SVGSVGElement>, position: CanvasLocation) => void;

export default function RegionCanvas({ src, crop = FULL_IMAGE, regions = [], label, t, masked = false,
  picked, correct, zoom = 100, points, showNumbers, choose, point, overlay, pointer, gestures = false, statuses, revealed }: {
  src: string; crop?: Crop; regions?: CanvasRegion[]; label: string; t: Translate; masked?: boolean;
  picked?: string; correct?: string; zoom?: number; points?: Point[]; showNumbers?: boolean; revealed?: string;
  choose?: (id: string) => void; point?: (point: Point) => void;
  overlay?: (size: Dimensions) => ReactNode; gestures?: boolean; statuses?: Record<string, string>;
  pointer?: { down?: PointerAction; move?: PointerAction; up?: PointerAction; cancel?: (event: PointerEvent<SVGSVGElement>) => void };
}) {
  const resolution = useImageSize(src);
  const group = useRef<SVGGElement>(null);
  const size = resolution?.size;
  if (!size) return <div className="recall-placeholder" role={resolution ? "alert" : "status"}>
    {resolution ? t("Obraz jest niedostępny.", "The image is unavailable.") : t("Ładowanie obrazu…", "Loading image…")}
  </div>;
  const ratio = size.width * (crop[2] - crop[0]) / (size.height * (crop[3] - crop[1]));
  const style: CSSProperties = { width: zoom + "%", aspectRatio: ratio, minHeight: 0, height: "auto",
    touchAction: gestures ? "none" : undefined };
  function handle(action?: PointerAction) {
    return action ? (event: PointerEvent<SVGSVGElement>) => {
      if (!group.current || !size) return;
      action(event, { group: group.current, size,
        point: imagePointFromScreen(group.current, size, crop, event.clientX, event.clientY) });
    } : undefined;
  }
  return <svg className="region-canvas" role="img" aria-label={label} viewBox={viewBox(size, crop)}
    preserveAspectRatio="xMidYMid meet" style={style}
    onPointerDown={handle(pointer?.down)} onPointerMove={handle(pointer?.move)} onPointerUp={handle(pointer?.up)}
    onPointerCancel={pointer?.cancel} onLostPointerCapture={pointer?.cancel}
    onClick={point ? event => {
      const value = group.current && imagePointFromScreen(group.current, size, crop, event.clientX, event.clientY);
      if (value) point(value);
    } : undefined}>
    <g ref={group} data-image-coordinates="">
      <image href={src} width={size.width} height={size.height} preserveAspectRatio="xMidYMid meet" pointerEvents="none" />
      {regions.map(region => {
        if (!region.points.length) return null;
        const [x, y] = pixels(region.points[0], size);
        return <g key={region.id} data-region={region.id}
          onClick={choose && !point ? () => choose(region.id) : undefined}>
          <RegionShape region={region} size={size} selected={picked === region.id} compact={!masked || !region.mask}
            status={correct === region.id ? "correct" : statuses?.[region.id]}
            fill={masked && region.mask && region.id !== revealed ? "#152038" : "#2563eb38"} />
          {showNumbers && <text x={x} y={y} dy=".9em" className="recall-number" aria-hidden="true"
            fontSize={Math.min(size.width, size.height) / 18}>{region.number}</text>}
        </g>;
      })}
      {points?.map((value, index) => { const [x, y] = pixels(value, size); return <circle key={index} cx={x} cy={y}
        r={Math.min(size.width, size.height) / 80} fill="#f97316" />; })}
      {overlay?.(size)}
    </g>
  </svg>;
}
