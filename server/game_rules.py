"""Original board rules for Blocks and Gems."""

from itertools import chain


SIZE = 8
CELLS = SIZE * SIZE
COLORS = 5
FIGURES = (
    ((0, 0),),
    ((0, 0), (0, 1)),
    ((0, 0), (1, 0)),
    ((0, 0), (0, 1), (0, 2)),
    ((0, 0), (1, 0), (2, 0)),
    ((0, 0), (1, 0), (1, 1)),
    ((0, 0), (0, 1), (1, 1)),
    ((0, 0), (0, 1), (1, 0), (1, 1)),
    ((0, 0), (1, 0), (2, 0), (2, 1)),
    ((0, 0), (0, 1), (0, 2), (1, 1)),
    ((0, 1), (0, 2), (1, 0), (1, 1)),
)


def block_cells(board, shape, anchor):
    row, col = divmod(anchor, SIZE)
    if any(row + dr >= SIZE or col + dc >= SIZE for dr, dc in shape):
        return []
    cells = [(row + dr) * SIZE + col + dc for dr, dc in shape]
    return cells if all(not board[index] for index in cells) else []


def can_place(board, pieces):
    return any(block_cells(board, FIGURES[piece], index) for piece in pieces if piece is not None
               for index in range(CELLS))


LINES = tuple(tuple(row * SIZE + col for col in range(SIZE)) for row in range(SIZE)) + tuple(
    tuple(row * SIZE + col for row in range(SIZE)) for col in range(SIZE))


def place(board, piece, anchor):
    cells = block_cells(board, FIGURES[piece], anchor)
    if not cells:
        return None
    result = list(board)
    for cell in cells:
        result[cell] = piece % COLORS + 1
    full = [line for line in LINES if all(result[index] for index in line)]
    for index in set(chain.from_iterable(full)):
        result[index] = 0
    return result, len(cells) + 10 * len(full), len(full)


def gem_matches(board):
    found = set()
    for line in LINES:
        before, run = None, []
        for index in line:
            color = board[index] % COLORS
            if color != before:
                if len(run) >= 3:
                    found.update(run)
                run = []
            run.append(index)
            before = color
        if len(run) >= 3:
            found.update(run)
    return found


def neighbors(first, second):
    r1, c1 = divmod(first, SIZE)
    r2, c2 = divmod(second, SIZE)
    return abs(r1 - r2) + abs(c1 - c2) == 1


def has_swap(board):
    trial = list(board)
    for first in range(CELLS):
        for second in (first + 1, first + SIZE):
            if second >= CELLS or not neighbors(first, second) or board[first] % COLORS == board[second] % COLORS:
                continue
            trial[first], trial[second] = trial[second], trial[first]
            matched = bool(gem_matches(trial))
            trial[first], trial[second] = trial[second], trial[first]
            if matched:
                return True
    return False


def new_gems(rng):
    while True:
        board = []
        for index in range(CELLS):
            row, col = divmod(index, SIZE)
            excluded = set()
            if col >= 2 and board[index - 1] == board[index - 2]:
                excluded.add(board[index - 1])
            if row >= 2 and board[index - SIZE] == board[index - 2 * SIZE]:
                excluded.add(board[index - SIZE])
            board.append(rng.choice([color for color in range(COLORS) if color not in excluded]))
        if has_swap(board):
            return board


def shuffle_gems(board, rng):
    trial = list(board)
    for _ in range(120):
        rng.shuffle(trial)
        if not gem_matches(trial) and has_swap(trial):
            return trial
    marks = sum(gem >= COLORS for gem in board)
    trial = new_gems(rng)
    for index in rng.sample(range(CELLS), marks):
        trial[index] += COLORS
    return trial


def swap_gems(board, first, second, spawned, rng, *, steps=None):
    if not neighbors(first, second):
        return None
    board = list(board)
    board[first], board[second] = board[second], board[first]
    removed = []
    questions = 0
    while matched := gem_matches(board):
        if steps is not None:
            steps.append({"board": board.copy(), "removed": sorted(matched)})
        removed.append(len(matched))
        questions += sum(board[index] >= COLORS for index in matched)
        for col in range(SIZE):
            column = list(range(col, CELLS, SIZE))
            kept = [board[index] for index in column if index not in matched]
            fresh = []
            for _ in range(SIZE - len(kept)):
                spawned += 1
                fresh.append(rng.randrange(COLORS) + (COLORS if spawned % 5 == 0 else 0))
            for index, value in zip(column, fresh + kept):
                board[index] = value
    if not removed:
        return None
    shuffled = not has_swap(board)
    if shuffled:
        board = shuffle_gems(board, rng)
    return board, spawned, removed, questions, shuffled
