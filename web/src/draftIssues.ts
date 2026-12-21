export type TextCard = { id: string; front: string; back: string };
export type Issue = { id: string; side: "front" | "back"; index: number; kind: "missing" | "duplicate" | "ambiguous" };
const normalized = (value: string) => value.normalize("NFC").trim().replace(/\s+/gu, " ");

export function draftIssues(rows: TextCard[]): Issue[] {
  const issues: Issue[] = [], pairs = new Set<string>(), definitions = new Map<string, Set<string>>();
  for (const card of rows) {
    const front = normalized(card.front), back = normalized(card.back);
    if (!front || !back) continue;
    const values = definitions.get(front) ?? new Set<string>();
    values.add(back); definitions.set(front, values);
  }
  rows.forEach((card, index) => {
    const front = normalized(card.front), back = normalized(card.back);
    if (!front || !back) { issues.push({ id: card.id, index, side: !front ? "front" : "back", kind: "missing" }); return; }
    const pair = JSON.stringify([front, back]);
    if (pairs.has(pair)) issues.push({ id: card.id, index, side: "front", kind: "duplicate" });
    else if ((definitions.get(front)?.size ?? 0) > 1) issues.push({ id: card.id, index, side: "back", kind: "ambiguous" });
    pairs.add(pair);
  });
  return issues;
}

// A single edit can change the first occurrence of a pair and every conflict
// sharing its previous or new prompt. Rebuild only for structural edits.
export class DraftIssueIndex {
  private rows = new Map<string,{ index:number; front:string; back:string }>();
  private groups = new Map<string,Set<string>>();
  private byId = new Map<string,Issue>();
  constructor(rows:TextCard[]) { this.rebuild(rows); }
  private insert(card:TextCard,index:number){
    const row={index,front:normalized(card.front),back:normalized(card.back)};
    this.rows.set(card.id,row);
    const group=this.groups.get(row.front)??new Set<string>();
    group.add(card.id);this.groups.set(row.front,group);
    return row.front;
  }
  private refresh(front:string){
    const ids=[...(this.groups.get(front)??[])].sort((a,b)=>this.rows.get(a)!.index-this.rows.get(b)!.index);
    const definitions=new Set(ids.map(id=>this.rows.get(id)!.back).filter(Boolean));
    const seen=new Set<string>();
    for(const id of ids){
      const row=this.rows.get(id)!;
      this.byId.delete(id);
      if(!front||!row.back)this.byId.set(id,{id,index:row.index,side:!front?"front":"back",kind:"missing"});
      else if(seen.has(row.back))this.byId.set(id,{id,index:row.index,side:"front",kind:"duplicate"});
      else if(definitions.size>1)this.byId.set(id,{id,index:row.index,side:"back",kind:"ambiguous"});
      if(front&&row.back)seen.add(row.back);
    }
  }
  rebuild(rows:TextCard[]){
    this.rows.clear();this.groups.clear();this.byId.clear();
    rows.forEach((card,index)=>this.insert(card,index));
    for(const front of this.groups.keys())this.refresh(front);
  }
  edit(card:TextCard,index:number){
    const old=this.rows.get(card.id);
    if(old){const group=this.groups.get(old.front)!;group.delete(card.id);if(!group.size)this.groups.delete(old.front);}
    this.byId.delete(card.id);
    const front=this.insert(card,index);
    if(old&&old.front!==front)this.refresh(old.front);
    this.refresh(front);
  }
  get issues(){return [...this.byId.values()].sort((a,b)=>a.index-b.index);}
}

export function replaceText<T extends TextCard>(rows: T[], needle: string, value: string, scope: "front" | "back" | "both", selected?: Set<string>) {
  let hits = 0;
  const changes: { id: string; side: "front" | "back"; before: string; after: string }[] = [];
  const next = rows.map(card => {
    if (!needle || (selected && !selected.has(card.id))) return card;
    let updated = card;
    for (const side of ["front", "back"] as const) {
      if (scope !== "both" && side !== scope) continue;
      const parts = card[side].split(needle);
      if (parts.length === 1) continue;
      hits += parts.length - 1;
      const after = parts.join(value);
      if (after === card[side]) continue;
      changes.push({ id: card.id, side, before: card[side], after });
      updated = { ...updated, [side]: after };
    }
    return updated;
  });
  return { rows: next, hits, changes, cards: new Set(changes.map(item => item.id)).size, tooLong: changes.some(item => item.after.length > 4000) };
}

// TSV with CSV-style quoted fields, doubled quotes and embedded line endings.
export function parsePastedTable(text: string): string[][] | null {
  const rows: string[][] = []; let row: string[] = [], field = "", quoted = false, closed = false;
  const finishField = () => { row.push(field); field = ""; closed = false; };
  const finishRow = () => { finishField(); rows.push(row); row = []; };
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (quoted) {
      if (c === '"' && text[i + 1] === '"') { field += '"'; i++; }
      else if (c === '"') { quoted = false; closed = true; }
      else field += c;
    } else if (c === "\t") finishField();
    else if (c === "\r" || c === "\n") { if (c === "\r" && text[i+1] === "\n") i++; finishRow(); }
    else if (closed) return null;
    else if (c === '"' && !field) quoted = true;
    else field += c;
  }
  if (quoted) return null;
  if (row.length || field || closed) finishRow();
  return rows;
}

export function lineRange(text: string, line: number): [number, number] {
  let start = 0;
  for (let i = 1; i < line; i++) { const match = /\r\n|\n|\r/.exec(text.slice(start)); if (!match) return [text.length, text.length]; start += match.index + match[0].length; }
  const end = /\r\n|\n|\r/.exec(text.slice(start));
  return [start, end ? start + end.index : text.length];
}
