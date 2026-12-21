"""Original board rules for Blocks and Gems."""

from itertools import chain
import json
from pathlib import Path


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
        result[cell] = piece + 1
    full = [line for line in LINES if all(result[index] for index in line)]
    for index in set(chain.from_iterable(full)):
        result[index] = 0
    return result, len(cells) + 10 * len(full), len(full)


def draw_blocks(board, rng, mode):
    if mode != "gentle":
        return rng.choices(range(len(FIGURES)), k=3)
    trial, pieces = board, []
    for _ in range(3):
        available = [(piece, cells) for piece, shape in enumerate(FIGURES)
                     if (cells := [cell for cell in range(CELLS) if block_cells(trial, shape, cell)])]
        if not available:
            break
        piece, cells = rng.choice(available)
        trial, _, _ = place(trial, piece, rng.choice(cells))
        pieces.append(piece)
    rng.shuffle(pieces)
    return pieces


BLOCK_CHALLENGES = json.loads(Path(__file__).with_name("block_challenges.json").read_text(encoding="utf-8"))
BLOCK_DAILY = json.loads(Path(__file__).with_name("block_daily.json").read_text(encoding="utf-8"))


def daily_blocks(day):
    seed = 2166136261
    version = BLOCK_DAILY["version"]
    for char in f"{version}:{day}":
        seed = ((seed ^ ord(char)) * 16777619) & 0xFFFFFFFF
    for attempt in range(13):
        fallback = attempt == 12
        index = 0 if fallback else (seed + attempt) % len(BLOCK_CHALLENGES)
        level = BLOCK_CHALLENGES[index]
        rows = 0 if fallback else ((seed >> 4) + attempt) % SIZE
        cols = 0 if fallback else ((seed >> 12) + 3 * attempt) % SIZE
        colors = (seed >> 20) % len(FIGURES)

        def shifted(cell):
            row, col = divmod(cell, SIZE)
            return (row + rows) % SIZE * SIZE + (col + cols) % SIZE

        board = [0] * CELLS
        for cell, color in enumerate(level["board"]):
            if color:
                board[shifted(cell)] = (color - 1 + colors) % len(FIGURES) + 1
        trial, cleared = board, 0
        moves = []
        for piece, anchor in BLOCK_DAILY["solutions"][index]:
            cell = shifted(anchor)
            result = place(trial, level["pieces"][piece], cell)
            if result is None:
                break
            trial, _, lines = result
            cleared += lines
            moves.append((piece, cell))
            if cleared >= level["goal"]:
                return {"board": board, "pieces": list(level["pieces"]), "goal": level["goal"],
                        "day": day, "version": version, "solution": moves}
    raise RuntimeError("The fixed daily Blocks puzzle has no valid solution.")


def start_daily_blocks(state, puzzle):
    state.update(board=list(puzzle["board"]), pieces=list(puzzle["pieces"]), lines=0,
                 challenge={"number": 1, "total": 1, "goal": puzzle["goal"], "cleared": 0,
                            "failed": False, "startPoints": state["points"]})


def new_block_challenge(state, index):
    level = BLOCK_CHALLENGES[index]
    state.update(board=list(level["board"]), pieces=list(level["pieces"]), lines=0,
                 challenge={"number": index + 1, "total": len(BLOCK_CHALLENGES), "goal": level["goal"],
                            "cleared": 0, "failed": False, "startPoints": state["points"]})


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


def gem_swap_matches(board, first, second):
    if not (0 <= first < CELLS and 0 <= second < CELLS and neighbors(first, second)):
        return []
    if board[first] % COLORS == board[second] % COLORS:
        return []
    trial = list(board)
    trial[first], trial[second] = trial[second], trial[first]
    return sorted(gem_matches(trial))


def gem_hint(board):
    for first in range(CELLS):
        for second in (first + 1, first + SIZE):
            if matched := gem_swap_matches(board, first, second):
                return {"first": first, "second": second, "cells": matched}
    return None


def has_swap(board):
    return gem_hint(board) is not None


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
    matched = gem_swap_matches(board, first, second)
    if not matched:
        return None
    board = list(board)
    board[first], board[second] = board[second], board[first]
    removed = []
    questions = 0
    while matched:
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
        matched = gem_matches(board)
    shuffled = not has_swap(board)
    if shuffled:
        board = shuffle_gems(board, rng)
    return board, spawned, removed, questions, shuffled
