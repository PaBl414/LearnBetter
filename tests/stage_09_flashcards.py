from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import tempfile
import unittest
from uuid import uuid4

from server.catalog import Catalog
from server.database import database
from server.editor import Editor, SetDraft
from server.exercises import Exercises
from server.flashcard_routes import Scope
from server.flashcards import Flashcards, shuffled
from server.library import Conflict, Library
from server.review_scheduler import SCHEDULER, day_bounds
from server.study_coach import mistakes


class FlashcardTests(unittest.TestCase):
    def setUp(self):
        temporary = self.enterContext(tempfile.TemporaryDirectory())
        self.library = Library(Path(temporary))
        self.now = datetime(2026, 12, 4, 12, tzinfo=timezone.utc)
        self.engine = Flashcards(self.library, clock=lambda: self.now)
        self.catalog = Catalog(self.library)
        self.deck = self.make_deck("A", 4)

    def operation(self, revision=0):
        return {"operation_id": str(uuid4()), "installation_id": self.library.installation_id,
                "base_revision": revision}

    def make_deck(self, title, size):
        ident = self.catalog.create("owner", self.operation(), title, "", "pl")["id"]
        draft = SetDraft(title=title, rows=[{"id": str(uuid4()), "front": f"{title} term {n}",
                    "back": f"{title} definition {n}"} for n in range(size)]).model_dump(mode="json")
        Editor(self.library).save(ident, "owner", self.operation(1), draft)
        return ident

    def start(self, mode, set_id=None):
        active = self.engine.home()["active"]
        ident = self.engine.start("owner", self.operation(), {
            "mode": mode, "set_id": set_id if set_id is not None else self.deck, "origin": None,
            "seed": 42, "replace": active["id"] if active else None,
        })["id"]
        return self.engine.view(ident, "owner")

    def change(self, value, action, actor="owner", **extra):
        return self.engine.change(value["id"], actor, self.operation(value["revision"]), {"action": action, **extra})

    def test_definitions_and_cross_device_state_with_revision(self):
        view = self.start("browse")
        self.assertIn("definition", view["card"]["back"])
        self.assertNotIn("front", view["card"])
        shown = self.change(view, "flip")
        self.assertIn("term", shown["card"]["front"])
        self.assertEqual(self.engine.view(shown["id"], "phone"), shown)
        with self.assertRaises(Conflict):
            self.change(view, "next", actor="phone")
        next_card = self.change(shown, "next", actor="phone")
        self.assertNotEqual(view["card"]["id"], next_card["card"]["id"])
        self.assertFalse(next_card["flipped"])
        self.assertEqual(self.engine.home()["introduced"], 0)

    def test_reverse_direction_in_all_player_modes(self):
        for mode in ("browse", "sort", "review"):
            with self.subTest(mode=mode):
                active = self.engine.home()["active"]
                scope = Scope(mode=mode, seed=42, set_id=self.deck, answer_side="back",
                              replace=active["id"] if active else None).model_dump(mode="json")
                ident = self.engine.start("owner", self.operation(), scope)["id"]
                view = self.engine.view(ident, "owner")
                self.assertIn("term", view["card"]["front"])
                self.assertNotIn("back", view["card"])
                self.assertEqual(set(view["card"]["options"]["media"]), {"front"})
                shown = self.change(view, "flip")
                self.assertIn("definition", shown["card"]["back"])
                self.assertEqual(self.engine.view(ident, "phone"), shown)
                if mode == "review":
                    self.change(shown, "rate", rating=1)
                    with database(self.library.path) as db:
                        self.assertEqual([item["direction"] for item in mistakes(db, self.now)["items"]], ["back"])

    def test_sort_round_and_undo_separate_from_memory(self):
        first = self.start("sort")
        hard = self.change(first, "sort", outcome="learning")
        restored = self.change(hard, "undo")
        self.assertEqual(restored["card"]["id"], first["card"]["id"])
        self.assertEqual(restored["learning"], 0)
        self.assertIsNone(restored["outcome"])
        done = self.change(restored, "sort", outcome="learning")
        while done["card"]:
            done = self.change(done, "sort", outcome="known")
        self.assertEqual((done["learning"], done["known"]), (1, 3))
        replay = self.change(done, "hard-only")
        self.assertEqual(replay["total"], 1)
        self.assertEqual(replay["outcome"], "learning")
        self.assertEqual(replay["card"]["id"], first["card"]["id"])
        with database(self.library.path) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM flashcard_schedule").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM study_progress").fetchone()[0], 0)
            self.assertEqual([card["id"] for card in Exercises(self.library).cards(
                db, {"flashcard_id": replay["id"]})], [first["card"]["id"]])

    def test_due_matches_forecast_repeat_and_undo(self):
        self.engine.configure("owner", self.operation(), {"timezone": "Europe/Warsaw", "daily_limit": 1})
        started = self.start("review")
        with self.assertRaises(Conflict):
            self.change(started, "rate", rating=1)
        open_card = self.change(started, "flip")
        self.assertEqual(SCHEDULER.desired_retention, 0.90)
        self.assertEqual(set(open_card["predictions"]), {1, 2, 3, 4})
        action = {"action": "rate", "rating": 1}
        operation = self.operation(open_card["revision"])
        rated = self.engine.change(open_card["id"], "owner", operation, action)
        self.assertEqual(self.engine.change(open_card["id"], "owner", operation, action), rated)
        self.assertEqual(rated["next_due"], open_card["predictions"][1])
        self.assertIsNone(rated["card"])
        self.assertEqual((rated["introduced"], rated["ratings"]), (1, 1))
        with database(self.library.path) as db:
            saved = db.execute("SELECT state_json,due_at FROM flashcard_schedule").fetchone()
            self.assertEqual((json.loads(saved[0])["due"], saved[1]), (rated["next_due"], rated["next_due"]))
            self.assertEqual(db.execute("SELECT COUNT(*) FROM flashcard_rating").fetchone()[0], 1)
        self.now += timedelta(minutes=1)
        returned = self.engine.view(rated["id"], "phone")
        self.assertEqual(returned["card"]["id"], started["card"]["id"])
        self.assertEqual(returned["introduced"], 1)
        rolled_back = self.change(returned, "undo", actor="phone")
        self.assertEqual((rolled_back["introduced"], rolled_back["ratings"]), (0, 0))
        self.assertTrue(rolled_back["flipped"])
        with database(self.library.path) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM flashcard_schedule").fetchone()[0], 0)
            self.assertIsNotNone(db.execute("SELECT undone_at FROM flashcard_rating").fetchone()[0])

    def test_short_review_before_new_and_across_sets(self):
        self.engine.configure("owner", self.operation(), {"timezone": "Europe/Warsaw", "daily_limit": 1})
        other = self.make_deck("B", 2)
        first = self.change(self.start("review"), "flip")
        self.change(first, "rate", rating=1)
        nowhere = self.start("review", other)
        self.assertIsNone(nowhere["card"])
        self.assertEqual(nowhere["introduced"], 1)
        self.now += timedelta(days=1, minutes=1)
        self.assertIsNotNone(self.engine.view(nowhere["id"], "owner")["card"])

    def test_day_rollover_invalidates_offer_and_flags_new_slot(self):
        self.engine.configure("owner", self.operation(), {"timezone": "Europe/Warsaw", "daily_limit": 1})
        self.now = datetime(2026, 12, 4, 22, 59, tzinfo=timezone.utc)
        revealed = self.change(self.start("review"), "flip")
        self.now += timedelta(minutes=1)
        with self.assertRaises(Conflict):
            self.change(revealed, "rate", rating=4)
        after_midnight = self.change(revealed, "forecast")
        reviewed = self.change(after_midnight, "rate", rating=4)
        self.assertEqual(reviewed["introduced"], 1)
        self.now -= timedelta(seconds=1)
        self.assertEqual(self.engine.home()["introduced"], 0)

    def test_dst_days_and_seeded_order(self):
        spring = day_bounds(datetime(2026, 3, 29, 12, tzinfo=timezone.utc), "Europe/Warsaw")
        autumn = day_bounds(datetime(2026, 10, 25, 12, tzinfo=timezone.utc), "Europe/Warsaw")
        self.assertEqual(spring[1] - spring[0], timedelta(hours=23))
        self.assertEqual(autumn[1] - autumn[0], timedelta(hours=25))
        old = self.start("browse")
        last = self.change(self.change(old, "flip"), "next")
        # A flip or advance exposes the card in a shared order without scheduling it.
        final = self.change(last, "flip")
        first = self.change(final, "shuffle")
        self.assertNotEqual(first["card"]["id"], final["card"]["id"])
        self.assertEqual(shuffled(["a", "b", "c"], 42, "b"), shuffled(["a", "b", "c"], 42, "b"))
        self.assertNotEqual(shuffled(["a", "b", "c"], 42, "b")[0], "b")
