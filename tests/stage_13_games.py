from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from random import Random
import tempfile
import unittest
from uuid import uuid4

from server.database import database
from server.flashcards import Flashcards
from server.game_routes import Settings
from server.game_rules import (BLOCK_CHALLENGES, FIGURES, SIZE, block_cells, can_place, daily_blocks, draw_blocks,
                               gem_hint, gem_matches, has_swap, new_gems, place, shuffle_gems, swap_gems)
from server.games import Games, distinct_pairs, pair_round_size, question, results_key
from server.library import Conflict, Library, encode


class GameTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.library = Library(root)
        self.instant = 10_000
        self.games = Games(self.library, clock=lambda: self.instant)
        self.deck = self.library.seed_demo("author", self.command())["id"]

    def command(self, revision=0):
        return {"operation_id": str(uuid4()), "base_revision": revision, "installation_id": self.library.installation_id}

    def start(self, game, **settings):
        config = Settings(game=game, set_id=self.deck, **settings).model_dump(mode="json")
        ident = self.games.start("a", self.command(), config)["id"]
        return self.games.view(ident, "a")

    def act(self, data, action, actor="a", **fields):
        return self.games.change(data["id"], actor, self.command(data["revision"]), {"action": action, **fields})

    def snapshot(self, data):
        with database(self.library.path) as db:
            return self.games.load(db, data["id"])[1]

    def fixture(self, data, **fields):
        snapshot = self.snapshot(data)
        snapshot["state"].update(fields)
        with database(self.library.path, write=True) as db:
            db.execute("UPDATE session SET snapshot_json=? WHERE id=?", (encode(snapshot), data["id"]))

    def finish_pairs(self, data):
        tiles = self.snapshot(data)["state"]["tiles"]
        for index in {item[0] for item in tiles}:
            first, second = [position for position, pair in enumerate(tiles) if pair[0] == index]
            data = self.act(data, "pair", first=first, second=second)
        return data

    def test_pairs_training_and_directional_evidence(self):
        data = self.start("pairs", pair_training=True, ranked=True)
        self.assertFalse(data["settings"]["ranked"])
        tiles = self.snapshot(data)["state"]["tiles"]
        first = next(i for i, (_, side) in enumerate(tiles) if side == "answer")
        second = next(i for i, (card, side) in enumerate(tiles) if side == "prompt" and card != tiles[first][0])
        data = self.act(data, "pair", first=first, second=second)
        self.assertEqual(data["phase"], "feedback")
        evidence = self.snapshot(data)["state"]["study"]
        self.assertEqual(evidence[-1]["direction"], "back")
        self.assertFalse(evidence[-1]["correct"])
        with self.assertRaises(Conflict):
            self.act(data, "pair", first=first, second=second)
        data = self.act(data, "next")
        self.assertEqual(data["phase"], "play")
        data = self.finish_pairs(data)
        self.assertEqual(data["records"], [])

    def test_daily_boards_have_verified_solutions_for_a_year(self):
        boards = set()
        for offset in range(365):
            day = (date(2026, 12, 7) + timedelta(days=offset)).isoformat()
            puzzle = daily_blocks(day)
            self.assertEqual(puzzle, daily_blocks(day))
            board = puzzle["board"]
            boards.add(tuple(board))
            cleared = 0
            for piece, cell in puzzle["solution"]:
                board, _, lines = place(board, puzzle["pieces"][piece], cell)
                cleared += lines
            self.assertGreaterEqual(cleared, puzzle["goal"], day)
        self.assertGreater(len(boards), 50)

    def test_daily_uses_frozen_day_and_separate_hint_records(self):
        self.instant = int(datetime(2026, 12, 7, 22, 59, tzinfo=timezone.utc).timestamp() * 1000)
        started = self.start("blocks", block_mode="daily")
        self.assertEqual(started["daily"]["day"], "2026-12-07")
        daily = self.snapshot(started)
        clean_key = results_key(daily)
        self.assertNotEqual(clean_key, results_key(self.snapshot(self.start("blocks"))))
        self.instant += 60_000
        next_day = self.start("blocks", block_mode="daily")
        self.assertEqual(next_day["daily"]["day"], "2026-12-08")
        hinted = self.act(started, "block_hint")
        self.assertEqual(hinted["board"], started["board"])
        self.assertEqual(hinted["daily"]["day"], started["daily"]["day"])
        self.assertTrue(hinted["daily"]["assisted"])
        self.assertNotEqual(results_key(self.snapshot(hinted)), clean_key)
        puzzle = daily_blocks(hinted["daily"]["day"])
        for piece, cell in puzzle["solution"]:
            hinted = self.act(hinted, "place", piece=piece, cell=cell)
        ended = self.act(hinted, "answer", target=question(self.snapshot(hinted))[2])
        self.assertEqual(ended["status"], "closed")
        with database(self.library.path) as db:
            self.assertEqual(db.execute("SELECT board_key FROM game_result WHERE id=?", (ended["id"],)).fetchone()[0],
                             results_key(self.snapshot(ended)))

    def test_gem_hints_use_the_first_real_cascade_without_moving_tiles(self):
        rng = Random(53)
        for _ in range(1000):
            board = new_gems(rng)
            original = board.copy()
            hint = gem_hint(board)
            steps = []
            swap_gems(board, hint["first"], hint["second"], 0, rng, steps=steps)
            self.assertEqual(hint["cells"], steps[0]["removed"])
            self.assertEqual(board, original)

    def test_adaptive_orbit_uses_active_question_time(self):
        started = self.start("orbit", orbit_mode="training", orbit_pace="adaptive")
        self.assertEqual(started["pace"]["seconds"], 12)
        self.instant += 4_000
        state = self.act(started, "pause")
        self.instant += 60_000
        state = self.act(state, "takeover", actor="b")
        self.assertEqual(state["pace_elapsed_ms"], 4_000)
        state = self.act(state, "resume", actor="b")
        for _ in range(3):
            with database(self.library.path) as db:
                _, snapshot = self.games.load(db, state["id"])
            state = self.act(state, "pick", actor="b", target=question(snapshot)[2])
            self.assertEqual(state["pace_elapsed_ms"], 0)
        self.assertEqual(state["pace"]["seconds"], 10)
        ordinary = self.start("orbit", orbit_pace="adaptive")
        self.assertEqual(ordinary["settings"]["orbit_pace"], "free")
        self.assertNotIn("pace", ordinary)

    def test_orbit_training_retries_only_once_and_survives_pause(self):
        started = self.start("orbit", orbit_mode="training", ranked=True)
        self.assertFalse(started["settings"]["ranked"])
        self.instant += 65_000
        stopped = self.act(started, "pause")
        engine = Games(self.library, clock=lambda: self.instant)
        self.assertTrue(engine.view(stopped["id"], "a")["paused"])
        state = self.act(stopped, "resume")
        self.assertEqual(state["question"], started["question"])
        items = self.snapshot(state)["state"]["training"]
        for _ in range(9):
            state = self.act(state, "pick", target=question(self.snapshot(state))[2])
        _, options, correct = question(self.snapshot(state))
        state = self.act(state, "pick", target=(correct + 1) % len(options))
        self.assertEqual(self.snapshot(state)["state"]["training"][-1], [items[-1][0], True])
        state = self.act(state, "next")
        _, options, correct = question(self.snapshot(state))
        state = self.act(state, "pick", target=(correct + 1) % len(options))
        self.assertIn("feedback", state)
        state = self.act(state, "next")
        self.assertEqual(state["status"], "closed")
        self.assertEqual(state["training_done"], 10)
        self.assertEqual(state["study_summary"]["answered"], 11)
        self.assertEqual(state["records"], [])
        self.assertEqual(len(state["errors"]), 2)

    def test_pair_round_limits_long_cards_and_keeps_rich_text(self):
        self.assertEqual(pair_round_size([{"prompt": "x" * 300, "answer": "$x^2$"}] * 6, 6), 3)
        self.assertEqual(pair_round_size([{"prompt": "a", "answer": "b"}] * 2, 6), 2)

    def test_distinguishable_pairs_include_alternatives_and_respect_scope(self):
        def row(index, front, back):
            return {"id": str(index), "knowledge_revision": 1, "front": front, "back": back, "options": {}}
        pool = distinct_pairs([row(1, "A", "1"), row(2, "a", "2"), row(3, "B", "1"),
                               row(4, "B  ", "1.")], "back")
        self.assertEqual(len(pool), 2)
        self.assertEqual({pair["card"] for pair in pool}, {"2", "3"})
        with self.assertRaises(Conflict):
            self.start("pairs", stars=True)
        with self.assertRaises(Conflict):
            self.start("blocks", stars=True)

    def test_pair_penalty_and_record_ties_by_version(self):
        first = self.start("pairs", pairs=2, seed=3)
        tiles = self.snapshot(first)["state"]["tiles"]
        wrong = next(index for index, tile in enumerate(tiles) if tile[0] != tiles[0][0])
        first = self.act(first, "pair", first=0, second=wrong)
        self.assertEqual(first["penalties"], 1)
        self.assertEqual(len(first["tiles"]), 4)
        self.instant += 1700
        one = self.finish_pairs(first)
        self.assertEqual(one["elapsed_ms"], 2700)
        self.assertEqual(one["study_summary"], {"correct": 2, "answered": 3, "cards": 2})
        self.assertEqual(one["errors"][0]["expected"], self.snapshot(first)["pool"][tiles[0][0]][
            "answer" if tiles[0][1] == "prompt" else "prompt"])
        second = self.start("pairs", pairs=2, seed=44)
        self.instant += 2700
        two = self.finish_pairs(second)
        self.assertEqual([entry["rank"] for entry in two["records"]], [1, 1])
        with database(self.library.path, write=True) as db:
            db.execute("UPDATE material SET revision=revision+1 WHERE id=?", (self.deck,))
        self.assertEqual(len(self.finish_pairs(self.start("pairs", pairs=2))["records"]), 1)

    def test_pause_resume_takeover_preserve_tiles_and_clock(self):
        initial = self.start("pairs", seed=2)
        self.instant += 1500
        paused = self.act(initial, "conceal")
        self.assertNotIn("tiles", paused)
        self.assertEqual(paused["elapsed_ms"], 1500)
        self.instant += 15_000
        rebuilt = Games(self.library, clock=lambda: self.instant)
        view = rebuilt.view(initial["id"], "b")
        self.assertEqual(view["elapsed_ms"], 1500)
        taken = self.act(view, "takeover", actor="b")
        with self.assertRaises(Conflict):
            self.act(taken, "conceal", actor="a")
        resumed = self.act(taken, "resume", actor="b")
        self.assertEqual(resumed["tiles"], initial["tiles"])
        self.assertEqual(resumed["elapsed_ms"], 1500)

    def test_orbit_points_feedback_and_ranked_deadline(self):
        initial = self.start("orbit", ranked=True, static=True)
        question1 = self.snapshot(initial)
        _, options, correct = question(question1)
        self.assertLessEqual(len(options), 4)
        self.assertNotIn("seed", initial["settings"])
        self.assertNotIn("correct_target", initial["question"])
        bad = self.act(initial, "pick", target=(correct + 1) % len(options))
        self.assertEqual(bad["points"], 0)
        self.assertEqual(bad["orbit"]["delta"], 0)
        self.assertEqual(bad["feedback"]["correct_target"], correct)
        next_question = self.act(bad, "next")
        hit = self.act(next_question, "pick", target=question(self.snapshot(next_question))[2])
        self.assertEqual(hit["points"], 100)
        self.assertEqual(hit["orbit"], {"correct": 1, "streak": 1, "best": 1, "delta": 100})
        second_hit = self.act(hit, "pick", target=question(self.snapshot(hit))[2])
        self.assertEqual(second_hit["orbit"]["streak"], 2)
        _, options, correct = question(self.snapshot(second_hit))
        bad = self.act(second_hit, "pick", target=(correct + 1) % len(options))
        self.assertEqual(bad["points"], 175)
        self.assertEqual(bad["orbit"], {"correct": 2, "streak": 0, "best": 2, "delta": -25})
        self.instant += 5_000
        paused = self.act(bad, "pause")
        self.assertNotIn("question", paused)
        self.instant += 55_000
        ended = self.games.view(paused["id"], "a")
        self.assertEqual((ended["status"], ended["points"], ended["elapsed_ms"]), ("closed", 175, 60_000))
        self.assertEqual(ended["orbit"]["best"], 2)
        self.assertEqual(ended["study_summary"], {"correct": 2, "answered": 4,
                                                 "cards": min(4, len(question1["pool"]))})
        self.assertEqual(Games(self.library, clock=lambda: self.instant).view(ended["id"], "b")["study_summary"],
                         ended["study_summary"])
        self.assertEqual(len(ended["records"]), 1)
        static_key = self.snapshot(ended)["key"]
        self.assertNotEqual(static_key, self.snapshot(self.start("orbit", ranked=True, static=False))["key"])

    def test_blocks_clear_both_lines_and_stop_without_a_fit(self):
        row, col = 2, 5
        board = [int(i // SIZE == row or i % SIZE == col) for i in range(64)]
        anchor = row * SIZE + col
        board[anchor] = 0
        cleared, points, lines = place(board, 0, anchor)
        self.assertEqual((sum(cleared), points, lines), (0, 21, 2))
        blocked = [(index // SIZE + index % SIZE) % 2 for index in range(64)]
        self.assertFalse(can_place(blocked, [1, 2]))
        initial = self.start("blocks")
        self.fixture(initial, board=blocked, pieces=[0, 1, 2])
        ended = self.act(initial, "place", piece=0, cell=0)
        self.assertEqual((ended["status"], ended["points"]), ("closed", 1))
        self.assertEqual(ended["study_summary"], {"correct": 0, "answered": 0, "cards": 0})

    def test_blocks_require_a_correct_answer_after_three_pieces(self):
        data = self.start("blocks", quiz="written")
        for index in range(3):
            state = self.snapshot(data)["state"]
            shape = FIGURES[state["pieces"][index]]
            target = next(cell for cell in range(64) if block_cells(state["board"], shape, cell))
            self.assertNotIn("question", data)
            data = self.act(data, "place", piece=index, cell=target)
        self.assertEqual(data["phase"], "question")
        wrong = self.act(data, "answer", text="błąd")
        self.assertEqual(wrong["phase"], "feedback")
        again = self.act(wrong, "next")
        expected = question(self.snapshot(again))[0]["answer"]
        unlocked = self.act(again, "answer", text=expected)
        self.assertEqual(len([piece for piece in unlocked["pieces"] if piece]), 3)

    def test_gentle_blocks_draw_has_a_full_sequence_and_separate_records(self):
        def solvable(board, pieces):
            if not pieces:
                return True
            for index, piece in enumerate(pieces):
                for cell in range(64):
                    move = place(board, piece, cell)
                    if move and solvable(move[0], pieces[:index] + pieces[index + 1:]):
                        return True
            return False

        rng = Random(23)
        boards = [[(i // SIZE + i % SIZE) % 2 for i in range(64)]]
        boards.extend([[rng.randrange(2) for _ in range(64)] for _ in range(16)])
        for board in boards:
            pieces = draw_blocks(board, rng, "gentle")
            self.assertEqual(len(pieces), 3)
            self.assertTrue(solvable(board, pieces))
        classic = self.start("blocks")
        gentle = self.start("blocks", block_mode="gentle")
        self.assertNotEqual(self.snapshot(classic)["key"], self.snapshot(gentle)["key"])

    def test_blocks_challenges_retry_complete_and_review_only_errors(self):
        data = self.start("blocks", block_mode="challenges", quiz="written")
        original_board = data["board"]
        for piece, cell in enumerate((16, 20, 32)):
            data = self.act(data, "place", piece=piece, cell=cell)
        self.assertTrue(data["challenge"]["failed"])
        data = self.act(data, "retry_challenge")
        self.assertEqual((data["board"], data["points"]), (original_board, 0))
        solutions = [(0, 3, 7), (1, 25, 57), (24, 27, 30), (2, 26, 50), (9, 11, 13),
                     (24, 35, 37), (16, 29, 21), (48, 51, 62), (0, 3, 6), (0, 24, 48)]
        missed = None
        self.assertEqual(len(solutions), len(BLOCK_CHALLENGES))
        for number, solution in enumerate(solutions, 1):
            self.assertEqual(data["challenge"]["number"], number)
            for piece, cell in enumerate(solution):
                data = self.act(data, "place", piece=piece, cell=cell)
                if data["phase"] == "question":
                    break
            self.assertEqual(data["phase"], "question")
            if missed is None:
                missed = question(self.snapshot(data))[0]["card"]
                data = self.act(data, "answer", text="!!")
                self.assertEqual(data["phase"], "feedback")
                data = self.act(data, "next")
            expected = question(self.snapshot(data))[0]["answer"]
            data = self.act(data, "answer", text=expected)
        self.assertEqual((data["phase"], data["status"]), ("done", "closed"))
        self.assertEqual(len(data["board"]), 64)
        with database(self.library.path) as db:
            self.assertEqual([card["id"] for card in Flashcards(self.library).snapshot(db, None, data["id"])], [missed])

    def test_gem_cascades_and_questions_resolve_before_last_move_ends(self):
        board = new_gems(Random(0))
        board[4] += 5
        started = self.start("gems", seed=0)
        self.fixture(started, board=board, moves=1, spawned=4)
        invalid = self.act(started, "swap", first=0, second=1)
        self.assertEqual(invalid["signal"], "invalid")
        self.assertNotIn("gem_steps", invalid)
        self.assertEqual(invalid["moves"], 1)
        self.assertEqual(invalid["board"], board)
        self.assertEqual(self.snapshot(invalid)["state"]["draws"], 0)
        played = self.act(invalid, "swap", first=19, second=20)
        self.assertEqual((played["moves"], played["cascades"], played["points"]), (0, [3, 6, 3], 120))
        swapped = board.copy()
        swapped[19], swapped[20] = swapped[20], swapped[19]
        self.assertEqual(played["gem_steps"][0]["board"], swapped)
        self.assertEqual([len(step["removed"]) for step in played["gem_steps"]], played["cascades"])
        for step in played["gem_steps"]:
            self.assertEqual(step["removed"], sorted(gem_matches(step["board"])))
        self.assertEqual((played["status"], played["phase"]), ("active", "question"))
        self.assertEqual(self.snapshot(played)["state"]["spawned"], 16)
        self.assertEqual(self.snapshot(played)["state"]["waiting"], 2)
        right = self.act(played, "answer", target=question(self.snapshot(played))[2])
        self.assertNotIn("gem_steps", right)
        self.assertEqual((right["moves"], right["phase"]), (2, "question"))
        wrong = self.act(right, "answer")
        continued = self.act(wrong, "next")
        self.assertEqual((continued["moves"], continued["phase"]), (2, "play"))

        no_bonus = self.start("gems", seed=0)
        self.fixture(no_bonus, board=board, moves=1, spawned=4)
        data = self.act(no_bonus, "swap", first=19, second=20)
        for number in range(2):
            data = self.act(data, "answer")
            self.assertEqual((data["status"], data["phase"]), ("active", "feedback"))
            data = self.act(data, "next")
        self.assertEqual((data["status"], data["moves"], len(data["errors"])), ("closed", 0, 2))
        self.assertEqual(data["study_summary"], {"correct": 0, "answered": 2, "cards": 2})

    def test_gem_shuffle_of_stuck_board_keeps_markers_and_creates_move(self):
        stuck = [(index // SIZE * 2 + index % SIZE) % 5 for index in range(64)]
        stuck[10] += 5
        stuck[23] += 5
        self.assertFalse(gem_matches(stuck))
        self.assertFalse(has_swap(stuck))
        shuffled = shuffle_gems(stuck, Random(42))
        self.assertFalse(gem_matches(shuffled))
        self.assertTrue(has_swap(shuffled))
        self.assertEqual(Counter(stuck), Counter(shuffled))
