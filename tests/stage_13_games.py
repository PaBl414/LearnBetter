from collections import Counter
from pathlib import Path
from random import Random
import tempfile
import unittest
from uuid import uuid4

from server.database import database
from server.game_routes import Settings
from server.game_rules import FIGURES, SIZE, block_cells, can_place, gem_matches, has_swap, new_gems, place, shuffle_gems
from server.games import Games, distinct_pairs, question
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
        self.assertEqual(bad["feedback"]["correct_target"], correct)
        next_question = self.act(bad, "next")
        hit = self.act(next_question, "pick", target=question(self.snapshot(next_question))[2])
        self.assertEqual(hit["points"], 100)
        _, options, correct = question(self.snapshot(hit))
        bad = self.act(hit, "pick", target=(correct + 1) % len(options))
        self.assertEqual(bad["points"], 75)
        self.instant += 5_000
        paused = self.act(bad, "pause")
        self.assertNotIn("question", paused)
        self.instant += 55_000
        ended = self.games.view(paused["id"], "a")
        self.assertEqual((ended["status"], ended["points"], ended["elapsed_ms"]), ("closed", 75, 60_000))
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
