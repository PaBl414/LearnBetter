from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import tempfile
import unittest
from uuid import uuid4
from zoneinfo import ZoneInfo

from server.backup import restore_backup
from server.database import database
from server.exercises import Exercises
from server.flashcards import Flashcards
from server.goals import Goals, make_plan, reminder_at
from server.learning import Learning
from server.library import Library
from server.progress import ProgressReport
from server.progress_resets import Resets


class ProgressTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.library = Library(self.root)
        self.now = datetime(2026, 12, 4, 9, tzinfo=timezone.utc)
        self.report = ProgressReport(self.library, clock=lambda: self.now)
        self.goals = Goals(self.library, self.report)
        self.resets = Resets(self.library, self.report)
        self.exercises = Exercises(self.library)
        self.deck = self.library.seed_demo("author", self.command())["id"]
        self.card = self.library.material(self.deck)["cards"][0]["id"]

    def command(self, revision=0):
        return {"operation_id": str(uuid4()), "installation_id": self.library.installation_id,
                "base_revision": revision}

    def practice(self, side="front", kind="written", *, answer=None, actor="a"):
        config = {"filters": {"set_id": self.deck, "selected": [self.card]}, "kind": kind, "direction": side,
                  "language": "pl", "mode": "strict", "diacritics": True, "count": 1, "seed": 42, "graded": False}
        session = self.exercises.start(actor, self.command(), config)["id"]
        state = self.exercises.view(session, actor)
        with database(self.library.path) as db:
            question = self.exercises.load(db, session)[1]["questions"][0]
        result = self.exercises.submit(session, question["id"], actor, self.command(state["revision"]),
                                       answer if answer is not None else question["model"])
        with database(self.library.path, write=True) as db:
            db.execute("UPDATE attempt SET created_at=? WHERE session_id=?", (self.now.isoformat(), session))
        return result

    def term(self, direction="both"):
        report = self.report.view({"set_id": self.deck}, direction)
        return next(card for card in report["cards"] if card["id"] == self.card)

    def test_two_directions_and_corrections_rebuild_from_history(self):
        self.assertEqual(self.term()["state"], "new")
        self.practice()
        self.practice(actor="b")
        self.assertEqual(self.term()["directions"], {"front": "done", "back": "new"})
        self.assertEqual(self.term("front")["state"], "known")
        self.practice("back")
        self.practice("back", actor="b")
        self.assertEqual(self.term()["state"], "known")
        wrong = self.practice(answer="Błędna odpowiedź")
        self.assertEqual(self.term()["state"], "learning")
        self.assertEqual(self.term()["errors"], 1)
        self.exercises.correct(wrong["id"], wrong["results"][0]["id"], "a", self.command(wrong["revision"]),
                               True, [], False)
        state = self.report.view({"set_id": self.deck}, "both")
        self.assertEqual(state["counts"]["known"], 1)
        self.assertEqual(state["day_streak"], 1)
        self.assertEqual(state["calendar"][-1]["attempts"], 5)
        self.assertEqual(state["cards"][0]["errors"], 0)
        self.assertIn("pojęcie", self.report.csv({"set_id": self.deck}, "both").decode("utf-8-sig"))

    def test_path_reset_has_backup_and_preserves_flags_schedule_and_history(self):
        self.practice()
        self.practice()
        self.report.stars("a", self.command(), [self.card], True)
        flashcards = Flashcards(self.library, clock=lambda: self.now)
        with database(self.library.path, write=True) as db:
            Flashcards.set_self(db, self.card, 1, "known", self.now.isoformat())
            Flashcards.save_memory(db, self.card, 1, {"state_json": "{}", "due_at": self.now.isoformat(),
                "introduced_at": self.now.isoformat(), "algorithm": "test"})
        self.assertEqual(flashcards.home()["introduced"], 1)
        path = {"kind": "path", "session": None, "filters": {"set_id": self.deck}}
        token = self.resets.preview(path)["token"]
        command = self.command()
        result = self.resets.apply("a", command, path, token)
        self.assertEqual(result, self.resets.apply("a", command, path, token))
        self.assertEqual(self.term("front")["state"], "new")
        self.assertTrue(self.term("front")["starred"])
        self.assertEqual(flashcards.home()["introduced"], 1)
        self.assertEqual(len(self.report.view({}, "front")["history"]), 2)
        restored = self.root / "point"
        restore_backup(self.root / "backups" / result["backup"], restored)
        with database(restored / "library.sqlite3") as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM progress_reset").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM flashcard_schedule").fetchone()[0], 1)
        self.practice()
        self.practice()
        self.assertEqual(self.term("front")["state"], "known")
        history = path | {"kind": "history"}
        self.resets.apply("a", self.command(), history, self.resets.preview(history)["token"])
        self.assertEqual(self.term("front")["state"], "known")
        self.assertEqual(self.report.view({}, "front")["history"], [])
        fsrs = path | {"kind": "fsrs"}
        self.resets.apply("a", self.command(), fsrs, self.resets.preview(fsrs)["token"])
        self.assertEqual(flashcards.home()["introduced"], 0)
        self.assertEqual(self.term("front")["state"], "known")

    def test_day_rollover_and_parallel_sessions_count_time_once(self):
        config = {"filters": {"set_id": self.deck}, "kind": "written", "direction": "front", "language": "pl", "mode": "strict",
                  "diacritics": True, "count": 1, "seed": 42, "graded": False}
        first = self.exercises.start("a", self.command(), config)["id"]
        second = self.exercises.start("b", self.command(), config)["id"]
        self.now = datetime(2026, 12, 4, 22, 59, 50, tzinfo=timezone.utc)
        self.report.ping("a", "stream-a", first)
        self.now += timedelta(seconds=5)
        self.report.ping("b", "stream-b", second)
        self.now += timedelta(seconds=10)
        self.report.ping("a", "stream-a", first)
        self.now += timedelta(seconds=5)
        self.report.ping("b", "stream-b", second)
        self.now += timedelta(seconds=61)
        self.report.ping("b", "stream-b", second)
        self.now += timedelta(seconds=10)
        self.report.ping("b", "stream-b", second)
        data = self.report.view({}, "both")
        self.assertEqual(data["activity_seconds"], 30)
        self.assertEqual(data["calendar"][-2]["seconds"], 10)
        self.assertEqual(data["calendar"][-1]["seconds"], 20)
        self.now = datetime(2026, 12, 4, 22, 59, 50, tzinfo=timezone.utc)
        self.practice()
        self.now += timedelta(seconds=12)
        self.practice()
        data = self.report.view({}, "front")
        self.assertEqual(data["today"], "2026-12-05")
        self.assertEqual(data["day_streak"], 2)

    def test_calendar_reminders_are_quiet_deduplicated_and_keep_final_review(self):
        self.now = datetime(2026, 12, 4, 4, 30, tzinfo=timezone.utc)
        self.goals.set_config("a", self.command(), {"reminder_time": "05:00", "quiet_start": "22:00", "quiet_end": "07:00"})
        goal = {"title": "Sprawdzian, żywienie", "filters": {"set_id": self.deck}, "direction": "front",
                "deadline": "2026-12-07", "weekdays": [0, 4], "minutes": 5, "reminder": True}
        saved = self.goals.save("a", self.command(), None, goal)
        before = self.goals.list()["items"][0]["plan"]
        self.assertEqual((before["daily_cards"], before["review_day"], before["seconds_per_card"]), (6, "2026-12-07", 90))
        self.assertTrue(before["overload"])
        self.goals.notify()
        self.assertEqual(self.goals.panel_reminders(), [])
        self.now += timedelta(hours=2)
        self.goals.notify()
        self.goals.notify()
        messages = [row for row in self.library.notifications("a") if row["kind"] == "study_reminder"]
        self.assertEqual([row["title"] for row in messages], [goal["title"]])
        self.assertEqual(self.goals.panel_reminders(), [goal["title"]])
        calendar = self.goals.calendar(saved["id"]).decode()
        self.assertIn("BEGIN:VCALENDAR", calendar)
        self.assertIn("DTSTART:20261204T060000Z", calendar)
        self.assertIn("Sprawdzian\\, żywienie", calendar)
        self.now += timedelta(days=3)
        after = self.goals.list()["items"][0]["plan"]
        self.assertEqual((after["daily_cards"], after["review_day"], after["excess_cards"]), (0, "2026-12-07", 6))
        self.assertTrue(after["days"][0]["review"])
        plan = make_plan(date(2026, 12, 4), date(2026, 12, 8), {0, 1, 4}, 11, 80, 10)
        self.assertEqual((plan["daily_cards"], plan["review_day"]), (6, "2026-12-08"))
        with_day_off = make_plan(date(2026, 12, 4), date(2026, 12, 8), {0, 1, 4}, 11, 80, 10,
                                 days_off={date(2026, 12, 8)})
        self.assertEqual((with_day_off["daily_cards"], with_day_off["review_day"]), (11, "2026-12-07"))
        overnight = reminder_at(date(2026, 12, 4), {"reminder_time": "23:00", "quiet_start": "22:00",
                               "quiet_end": "07:00"}, ZoneInfo("Europe/Warsaw"))
        self.assertEqual(overnight.isoformat(), "2026-12-05T07:00:00+01:00")

    def test_round_reset_repeats_same_question_without_erasing_attempt(self):
        learning = Learning(self.library)
        data = {"mode": "write", "filters": {"set_id": self.deck}, "options": {
            "direction": "front", "familiarity": "good", "goal": "mastery", "types": ["written"]}, "seed": 42}
        ident = learning.new("a", self.command(), data)["id"]
        initial = learning.view(ident)
        answered = learning.change(ident, "a", self.command(initial["revision"]), {
            "action": "answer", "question_id": initial["question"]["id"], "answer": None})
        self.assertEqual(answered["phase"], "feedback")
        reset = {"kind": "round", "session": ident, "filters": {}}
        self.resets.apply("a", self.command(), reset, self.resets.preview(reset)["token"])
        result = learning.view(ident)
        self.assertEqual(result["round"], 2)
        self.assertEqual(result["question"]["prompt"], initial["question"]["prompt"])
        self.assertEqual(result["summary"], {})
        self.assertEqual(len(self.report.view({}, "front")["history"]), 1)
