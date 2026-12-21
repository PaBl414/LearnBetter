export type PrintEdge = "long" | "short";

export function duplexSlot(position: number, back: boolean, edge: PrintEdge) {
  if (!back) return position;
  if (edge === "long") return position ^ 1;
  return (3 - Math.floor(position / 2)) * 2 + position % 2;
}
