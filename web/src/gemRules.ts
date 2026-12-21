const size = 8;
const cells = size * size;
const colors = 5;
const lines = [
  ...Array.from({ length: size }, (_, row) => Array.from({ length: size }, (_, col) => row * size + col)),
  ...Array.from({ length: size }, (_, col) => Array.from({ length: size }, (_, row) => row * size + col)),
];

export function gemNeighbors(first: number, second: number) {
  return first >= 0 && second >= 0 && first < cells && second < cells &&
    Math.abs(Math.floor(first / size) - Math.floor(second / size)) + Math.abs(first % size - second % size) === 1;
}

export function gemMatches(board: number[]) {
  const found = new Set<number>();
  for (const line of lines) {
    let start = 0;
    for (let end = 1; end <= line.length; end++) {
      if (end < line.length && board[line[end]] % colors === board[line[start]] % colors) continue;
      if (end - start >= 3) for (const cell of line.slice(start, end)) found.add(cell);
      start = end;
    }
  }
  return found;
}

export function gemSwap(board: number[], first: number, second: number) {
  const next = [...board];
  [next[first], next[second]] = [next[second], next[first]];
  return next;
}

export function gemSwapMatches(board: number[], first: number, second: number) {
  return gemNeighbors(first, second) && board[first] % colors !== board[second] % colors
    ? gemMatches(gemSwap(board, first, second)) : new Set<number>();
}

export function gemHint(board: number[]) {
  for (let first = 0; first < cells; first++) {
    for (const second of [first + 1, first + size]) {
      const matched = gemSwapMatches(board, first, second);
      if (matched.size) return { first, second, cells: [...matched].sort((a, b) => a - b) };
    }
  }
  return null;
}
