export type Point = [number, number];
export type Crop = [number, number, number, number];
export type Dimensions = { width: number; height: number };
export type Shape = "point" | "rect" | "polygon";
export type Geometry = { shape: Shape; points: Point[] };
export const FULL_IMAGE: Crop = [0, 0, 1, 1];
export const GEOMETRY_EPSILON = 1e-8;

export function viewBox({ width, height }: Dimensions, [left, top, right, bottom]: Crop) {
  return [width * left, height * top, width * (right - left), height * (bottom - top)].join(" ");
}

export function pixels([x, y]: Point, { width, height }: Dimensions): Point {
  return [x * width, y * height];
}

export function inCrop([x, y]: Point, [left, top, right, bottom]: Crop) {
  return Number.isFinite(x) && Number.isFinite(y) && x >= left && x <= right && y >= top && y <= bottom;
}

export function imagePointFromScreen(group: Pick<SVGGElement, "getScreenCTM">, size: Dimensions, crop: Crop,
    clientX: number, clientY: number): Point | undefined {
  const { width, height } = size;
  if (![width, height].every(value => Number.isFinite(value) && value > 0) ||
      crop[0] >= crop[2] || crop[1] >= crop[3]) return;
  const matrix = group.getScreenCTM();
  if (!matrix) return;
  try {
    const { x, y } = new DOMPoint(clientX, clientY).matrixTransform(matrix.inverse());
    const point: Point = [x / width, y / height];
    if (inCrop(point, crop)) return point;
  } catch {
    // A disconnected or singular transform cannot identify a position on the image.
  }
}

export function rectCrop(first: Point, second: Point): Crop {
  return [Math.min(first[0], second[0]), Math.min(first[1], second[1]),
    Math.max(first[0], second[0]), Math.max(first[1], second[1])];
}

export function vertices({ shape, points }: Geometry) {
  if (shape !== "rect" || points.length < 2) return points;
  const [left, top, right, bottom] = rectCrop(points[0], points[1]);
  return [[left, top], [right, top], [right, bottom], [left, bottom]] as Point[];
}

const cross = (a: Point, b: Point, c: Point) => (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]);
const sign = (value: number) => value > GEOMETRY_EPSILON ? 1 : value < -GEOMETRY_EPSILON ? -1 : 0;
const samePoint = (a: Point, b: Point) => Math.hypot(a[0] - b[0], a[1] - b[1]) <= GEOMETRY_EPSILON;
function onSegment(a: Point, b: Point, p: Point) {
  const [left, top, right, bottom] = rectCrop(a, b);
  return sign(cross(a, b, p)) === 0 && inCrop(p, [
    left - GEOMETRY_EPSILON, top - GEOMETRY_EPSILON, right + GEOMETRY_EPSILON, bottom + GEOMETRY_EPSILON,
  ]);
}

function segmentsIntersect(a: Point, b: Point, c: Point, d: Point) {
  const [ac, ad, ca, cb] = [cross(a, b, c), cross(a, b, d), cross(c, d, a), cross(c, d, b)].map(sign);
  return (ac * ad === -1 && ca * cb === -1) ||
    (!ac && onSegment(a, b, c)) || (!ad && onSegment(a, b, d)) ||
    (!ca && onSegment(c, d, a)) || (!cb && onSegment(c, d, b));
}

export function validGeometry(shape: Shape, points: Point[]) {
  if (!points.every(point => inCrop(point, FULL_IMAGE))) return false;
  if (shape === "point") return points.length === 1;
  if (shape === "rect") return points.length === 2 &&
    points[0].every((coordinate, axis) => Math.abs(coordinate - points[1][axis]) > GEOMETRY_EPSILON);
  const count = points.length;
  if (count < 3 || count > 64) return false;
  let twiceArea = 0;
  for (let i = 0; i < count; i++) {
    const a = points[i], b = points[(i + 1) % count];
    twiceArea += a[0] * b[1] - a[1] * b[0];
    for (let j = i + 1; j < count; j++) {
      if (samePoint(a, points[j])) return false;
      if (j === i + 1 || (i === 0 && j === count - 1)) continue;
      if (segmentsIntersect(a, b, points[j], points[(j + 1) % count])) return false;
    }
  }
  return Math.abs(twiceArea) > 2 * GEOMETRY_EPSILON;
}

export function containsPoint(points: Point[], point: Point) {
  let inside = false;
  for (let i = 0; i < points.length; i++) {
    const a = points[i], b = points[(i + 1) % points.length];
    if (onSegment(a, b, point)) return true;
    if ((a[1] > point[1]) !== (b[1] > point[1]) &&
        point[0] < a[0] + (point[1] - a[1]) * (b[0] - a[0]) / (b[1] - a[1])) inside = !inside;
  }
  return inside;
}

function distanceToSegment(p: Point, a: Point, b: Point) {
  const dx = b[0] - a[0], dy = b[1] - a[1];
  const length = dx * dx + dy * dy;
  const at = length ? Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / length)) : 0;
  return Math.hypot(p[0] - a[0] - dx * at, p[1] - a[1] - dy * at);
}

export function hitRegions<T extends Geometry>(regions: T[], point: Point, screen: Point, size: Dimensions, matrix: DOMMatrix) {
  return regions.filter(region => {
    const outline = vertices(region);
    if (!outline.length) return false;
    if (region.shape !== "point" && containsPoint(outline, point)) return true;
    const projected = outline.map(vertex => {
      const [x, y] = pixels(vertex, size);
      const mapped = new DOMPoint(x, y).matrixTransform(matrix);
      return [mapped.x, mapped.y] as Point;
    });
    if (region.shape === "point") return Math.hypot(screen[0] - projected[0][0], screen[1] - projected[0][1]) <= 22;
    return projected.some((vertex, index) => distanceToSegment(screen, vertex, projected[(index + 1) % projected.length]) <= 4);
  });
}
