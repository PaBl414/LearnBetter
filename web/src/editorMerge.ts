import type { Card, Draft } from "./cardMedia";

type Path = string[];
type Choice = "local" | "server";
export type MergeChoices = Record<string, Choice>;
export type MergeConflict = { key: string; path: Path; base: unknown; baseKnown: boolean; local: unknown; server: unknown };
const unknownBase = Symbol("unknown base");

function record(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function emptyDefault(value: unknown): boolean {
  return value == null || value === "" || (Array.isArray(value) && !value.length) ||
    (record(value) && Object.values(value).every(emptyDefault));
}

function keys(...values: Record<string, unknown>[]) {
  return new Set(values.flatMap(value => Object.keys(value)));
}

function equal(a: unknown, b: unknown): boolean {
  if (Object.is(a, b)) return true;
  if (a == null || b == null) return emptyDefault(a) && emptyDefault(b);
  if (Array.isArray(a) && Array.isArray(b))
    return a.length === b.length && a.every((value, index) => equal(value, b[index]));
  return record(a) && record(b) && [...keys(a, b)].every(key => equal(a[key], b[key]));
}

function combineOrder(primary: string[], secondary: string[]) {
  const anchors = new Set(primary);
  const additions = new Map<string | undefined, string[]>();
  let next: string | undefined;
  for (let index = secondary.length - 1; index >= 0; index--) {
    const id = secondary[index];
    if (anchors.has(id)) next = id;
    else {
      if (!additions.has(next)) additions.set(next, []);
      additions.get(next)!.push(id);
    }
  }
  return primary.flatMap(id => [...(additions.get(id) ?? []).reverse(), id])
    .concat((additions.get(undefined) ?? []).reverse());
}

export function mergeEditorDraft(base: Draft | null, local: Draft, server: Draft, choices: MergeChoices) {
  const conflicts: MergeConflict[] = [];
  function choose(path: Path, original: unknown, left: unknown, right: unknown) {
    const key = JSON.stringify(path);
    const choice = choices[key];
    if (!choice) conflicts.push({ key, path, base: original, baseKnown: original !== unknownBase, local: left, server: right });
    return choice === "server" ? right : left;
  }
  function merge(path: Path, original: unknown, left: unknown, right: unknown): unknown {
    if (equal(left, right) || equal(right, original)) return left;
    if (equal(left, original)) return right;
    if (record(left) && record(right) && (record(original) || original == null || original === unknownBase)) {
      const fields = record(original) ? original : {};
      return Object.fromEntries([...keys(fields, left, right)].map(key => [
        key, merge([...path, key], original === unknownBase ? unknownBase : fields[key], left[key], right[key]),
      ]).filter(([, value]) => value !== undefined));
    }
    return choose(path, original, left, right);
  }

  const original = new Map(base?.rows.map(card => [card.id, card]));
  const left = new Map(local.rows.map(card => [card.id, card]));
  const right = new Map(server.rows.map(card => [card.id, card]));
  const cards = new Map<string, Card>();
  for (const id of new Set([...original.keys(), ...left.keys(), ...right.keys()])) {
    const card = merge(["card", id], base ? original.get(id) : unknownBase, left.get(id), right.get(id)) as Card | undefined;
    if (card) cards.set(id, card);
  }

  const leftOrder = [...left.keys()].filter(id => cards.has(id));
  const rightOrder = [...right.keys()].filter(id => cards.has(id));
  const common = new Set(leftOrder.filter(id => right.has(id) && (!base || original.has(id))));
  const leftCommon = leftOrder.filter(id => common.has(id));
  const rightCommon = rightOrder.filter(id => common.has(id));
  const originalCommon = [...original.keys()].filter(id => common.has(id));
  let master = leftOrder;
  if (!equal(leftCommon, rightCommon) && (!base || !equal(leftCommon, originalCommon) || !equal(rightCommon, originalCommon))) {
    master = choose(["order"], base ? [...original.keys()] : unknownBase, leftOrder, rightOrder) as string[];
  }

  const draft: Draft = {
    title: merge(["title"], base ? base.title : unknownBase, local.title, server.title) as string,
    description: merge(["description"], base ? base.description : unknownBase, local.description, server.description) as string,
    language: merge(["language"], base ? base.language : unknownBase, local.language, server.language) as Draft["language"],
    rows: combineOrder(master, master === leftOrder ? rightOrder : leftOrder).map(id => cards.get(id)!),
  };
  return { draft, conflicts };
}
