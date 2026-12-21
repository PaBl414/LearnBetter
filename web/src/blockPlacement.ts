export const BOARD_SIZE = 8;
export type Figure = [number, number][];
export type Anchor = { row: number; col: number };

export const FIGURES: Figure[] = [
  [[0, 0]], [[0, 0], [0, 1]], [[0, 0], [1, 0]], [[0, 0], [0, 1], [0, 2]], [[0, 0], [1, 0], [2, 0]],
  [[0, 0], [1, 0], [1, 1]], [[0, 0], [0, 1], [1, 1]], [[0, 0], [0, 1], [1, 0], [1, 1]],
  [[0, 0], [1, 0], [2, 0], [2, 1]], [[0, 0], [0, 1], [0, 2], [1, 1]], [[0, 1], [0, 2], [1, 0], [1, 1]],
];
const figureColors = new Map(FIGURES.map((figure, i) => [JSON.stringify(figure), i + 1]));

export function figureColor(figure: Figure) {
  return figureColors.get(JSON.stringify(figure)) ?? 1;
}

export function cellAnchor(index: number): Anchor {
  return { row: Math.floor(index / BOARD_SIZE), col: index % BOARD_SIZE };
}

export function snapBlockAxis(position: number, previous: number | undefined, cellRatio: number) {
  const threshold = .5 + .08 * cellRatio;
  return previous !== undefined && Math.abs(position - previous) <= threshold
    ? previous : Math.round(position);
}

const lines = Array.from({ length: 2 * BOARD_SIZE }, (_, line) =>
  Array.from({ length: BOARD_SIZE }, (_, offset) =>
    line < BOARD_SIZE ? line * BOARD_SIZE + offset : line - BOARD_SIZE + offset * BOARD_SIZE));

export function blockPlacement(board: number[], piece: Figure, { row, col }: Anchor) {
  const cells = piece.flatMap(([dr, dc]) => {
    const r = row + dr, c = col + dc;
    return r >= 0 && c >= 0 && r < BOARD_SIZE && c < BOARD_SIZE ? [r * BOARD_SIZE + c] : [];
  });
  const occupied = new Set(cells);
  const inside = row >= 0 && col >= 0 && row < BOARD_SIZE && col < BOARD_SIZE;
  const collisions = new Set(cells.filter(index => board[index] !== 0));
  const outside = !inside || cells.length !== piece.length;
  const valid = !outside && collisions.size === 0;
  const completed = valid ? lines.filter(line => line.every(index => board[index] || occupied.has(index))) : [];
  const wave = new Map<number, number>();
  for (const line of completed) {
    const sources = line.map((cell, index) => occupied.has(cell) ? index : -1).filter(index => index >= 0);
    for (const [index, cell] of line.entries()) {
      const distance = Math.min(...sources.map(source => Math.abs(index - source)), BOARD_SIZE - 1);
      wave.set(cell, Math.min(distance, wave.get(cell) ?? distance));
    }
  }
  return { occupied, collisions, outside, valid, cleared: new Set(wave.keys()), wave, lines: completed.length };
}
