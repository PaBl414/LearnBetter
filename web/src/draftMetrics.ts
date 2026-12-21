import type { Draft } from "./cardMedia";
import type { TextCard } from "./draftIssues";

// Immutable editor rows allow unchanged references to bypass serialization.
export class DraftMetrics<T extends TextCard> {
  private saved: Map<string, { row: T; index: number }>;
  private changed = new Set<string>();
  constructor(rows: T[]) {
    this.saved = new Map(rows.map((row, index) => [row.id, { row, index }]));
  }
  edit(row: T, index: number) {
    const saved = this.saved.get(row.id);
    if (!saved || saved.index !== index || (saved.row !== row && JSON.stringify(saved.row) !== JSON.stringify(row)))
      this.changed.add(row.id);
    else this.changed.delete(row.id);
  }
  rebuild(rows: T[]) {
    this.changed.clear();
    const remaining = new Set(this.saved.keys());
    rows.forEach((row, index) => { remaining.delete(row.id); this.edit(row, index); });
    for (const id of remaining) this.changed.add(id);
  }
  get count() { return this.changed.size; }
}
export function headerChanged(a: Draft, b: Draft) {
  return Number(a.title !== b.title) + Number(a.description !== b.description) + Number(a.language !== b.language);
}
