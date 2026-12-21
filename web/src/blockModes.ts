import challengeBoards from "../../server/block_challenges.json";
import dailyRules from "../../server/block_daily.json";
import { blockPlacement, cellAnchor, figureColor, FIGURES, type Figure } from "./blockPlacement";

export type BlockMode = "classic" | "gentle" | "challenges" | "daily";
export type BlockChallenge = { number: number; total: number; goal: number; cleared: number; failed: boolean; startPoints: number };
export type BlockDaily = { day: string; version: number; assisted: boolean };
const dailyCalendar = new Intl.DateTimeFormat("sv-SE", {
  timeZone: "Europe/Warsaw", year: "numeric", month: "2-digit", day: "2-digit",
});

export function dailyBlockDate(instant = new Date()) {
  return dailyCalendar.format(instant);
}

export function newBlockChallenge(index: number, points: number) {
  const { board, pieces, goal } = challengeBoards[index];
  return {
    board: [...board], pieces: pieces.map(piece => FIGURES[piece]),
    challenge: { number: index + 1, total: challengeBoards.length, goal, cleared: 0, failed: false, startPoints: points },
  };
}

export function boardAfterPlacement(board: number[], figure: Figure, placement: ReturnType<typeof blockPlacement>) {
  const next = [...board];
  const color = figureColor(figure);
  placement.occupied.forEach(cell => { next[cell] = color; });
  placement.cleared.forEach(cell => { next[cell] = 0; });
  return next;
}

export function dailyBlockPuzzle(day: string) {
  let seed = 2166136261;
  for (const char of dailyRules.version + ":" + day) seed = Math.imul(seed ^ char.charCodeAt(0), 16777619) >>> 0;
  for (let attempt = 0; attempt <= 12; attempt++) {
    const fallback = attempt === 12;
    const index = fallback ? 0 : (seed + attempt) % challengeBoards.length;
    const { board, pieces, goal } = challengeBoards[index];
    const rows = fallback ? 0 : ((seed >>> 4) + attempt) % 8;
    const cols = fallback ? 0 : ((seed >>> 12) + 3 * attempt) % 8;
    const colors = (seed >>> 20) % FIGURES.length;
    const shifted = (cell: number) => ((Math.floor(cell / 8) + rows) % 8) * 8 + (cell % 8 + cols) % 8;
    const initial = Array<number>(64).fill(0);
    board.forEach((color, cell) => {
      if (color) initial[shifted(cell)] = (color - 1 + colors) % FIGURES.length + 1;
    });
    const figures = pieces.map(piece => FIGURES[piece]);
    let trial = initial, cleared = 0;
    for (const [piece, anchor] of dailyRules.solutions[index]) {
      const move = blockPlacement(trial, figures[piece], cellAnchor(shifted(anchor)));
      if (!move.valid) break;
      trial = boardAfterPlacement(trial, figures[piece], move);
      cleared += move.lines;
      if (cleared >= goal) return { board: initial, pieces: figures,
        challenge: { number: 1, total: 1, goal, cleared: 0, failed: false, startPoints: 0 },
        daily: { day, version: dailyRules.version, assisted: false } };
    }
  }
  throw new Error("The fixed daily Blocks puzzle has no valid solution.");
}

export function drawBlocks(board: number[], mode: BlockMode) {
  if (mode !== "gentle") return Array.from({ length: 3 }, () => FIGURES[Math.floor(Math.random() * FIGURES.length)]);
  const pieces: Figure[] = [];
  let trial = board;
  for (let count = 0; count < 3; count++) {
    const available = FIGURES.flatMap(figure => {
      const placements = trial.map((_, cell) => blockPlacement(trial, figure, cellAnchor(cell))).filter(move => move.valid);
      return placements.length ? [{ figure, placements }] : [];
    });
    if (!available.length) break;
    const { figure, placements } = available[Math.floor(Math.random() * available.length)];
    trial = boardAfterPlacement(trial, figure, placements[Math.floor(Math.random() * placements.length)]);
    pieces.push(figure);
  }
  for (let index = pieces.length - 1; index > 0; index--) {
    const other = Math.floor(Math.random() * (index + 1));
    [pieces[index], pieces[other]] = [pieces[other], pieces[index]];
  }
  return pieces;
}

type Hint = { index: number; cell: number };

export function* blockHint(board: number[], pieces: (Figure | null)[], goal?: number): Generator<void, Hint | null> {
  const remaining = pieces.flatMap((figure, index) => figure ? [{ figure, index }] : []);
  let fallback: Hint | null = null;
  let bestLines = -1;

  function* search(trial: number[], options: typeof remaining, needed: number | undefined, first?: Hint): Generator<void, Hint | null> {
    if (needed !== undefined ? needed <= 0 : options.length === 0) return first ?? null;
    const tried = new Set<number>();
    for (const [slot, { figure, index }] of options.entries()) {
      const color = figureColor(figure);
      if (tried.has(color)) continue;
      tried.add(color);
      for (let cell = 0; cell < trial.length; cell++) {
        yield;
        const move = blockPlacement(trial, figure, cellAnchor(cell));
        if (!move.valid) continue;
        const initial = first ?? { index, cell };
        if (!first && move.lines > bestLines) {
          fallback = initial;
          bestLines = move.lines;
        }
        const found = yield* search(boardAfterPlacement(trial, figure, move), options.filter((_, n) => n !== slot),
          needed === undefined ? undefined : needed - move.lines, initial);
        if (found) return found;
      }
    }
    return null;
  }
  return (yield* search(board, remaining, goal)) ?? fallback;
}
