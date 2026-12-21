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
from server.library import Conflict, Library, encode
from server.progress import ProgressReport
from server.progress_resets import Resets
from server.review_scheduler import schedule
from server.study_coach import agenda, mistakes, review_status, snooze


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

    def test_agenda_skips_day_off_and_mistake_recovery_counts_sessions(self):
        goal = {"title": "Day off", "filters": {"set_id": self.deck}, "direction": "front",
                "deadline": "2026-12-07", "weekdays": [0], "minutes": 20, "reminder": False}
        self.goals.save("a", self.command(), None, goal)
        self.goals.save("a", self.command(), None, goal | {"title": "Today", "weekdays": [0, 4], "direction": "back"})
        with database(self.library.path) as db:
            today = agenda(db, self.now, self.goals)["goal"]
            self.assertEqual((today["title"], today["direction"]), ("Today", "back"))
            self.assertGreater(today["today_planned"], today["today_completed"])
        self.practice(answer="incorrect")
        self.now += timedelta(minutes=1)
        self.practice()
        with database(self.library.path) as db:
            self.assertEqual(mistakes(db, self.now, listing="errors", status="open")["items"][0]["recovery"], 1)
        self.now += timedelta(minutes=1)
        self.practice()
        with database(self.library.path) as db:
            self.assertEqual(mistakes(db, self.now, listing="errors", status="fixed")["items"][0]["recovery"], 2)

    def test_week_preview_readiness_and_card_history(self):
        from server.study_coach import card_history
        goal = {"title":"Test","filters":{"set_id":self.deck},"direction":"both","deadline":"2026-12-10",
                "weekdays":[0,1,2,3,4],"days_off":[],"minutes":20,"reminder":False}
        preview = self.goals.preview(goal)["after"]
        saved = self.goals.save("a",self.command(),None,goal)
        self.assertEqual(preview,self.goals.preview(goal,saved["id"])["after"])
        week=self.goals.week()
        self.assertEqual(len({day["day"] for day in week}),7)
        readiness=self.goals.readiness(saved["id"])
        self.assertEqual(readiness["missing"],2*len(self.library.material(self.deck)["cards"]))
        self.practice(answer="incorrect")
        readiness=self.goals.readiness(saved["id"])
        self.assertEqual(readiness["errors"],1)
        with database(self.library.path) as db:
            history=card_history(db,self.card,1)
            self.assertEqual(history["total"],1)
            self.assertFalse(history["items"][0]["correct"])
        from server.progress_routes import profile_options
        profile=profile_options("exam",{"direction":"front","count":8,"seed":3,"filters":{"set_id":self.deck}})
        self.assertEqual(profile["count"],8)
        self.assertNotIn("filters",profile)
        self.assertNotIn("seed",profile)

    def test_daily_agenda_and_review_preferences_preserve_existing_schedule(self):
        instant = datetime(2026, 10, 25, 22, 59, tzinfo=timezone.utc)
        flashcards = Flashcards(self.library, clock=lambda: instant)
        state = schedule(self.card, None, 3, instant - timedelta(days=2))
        memory = {"state_json": encode(state), "due_at": instant.isoformat(),
                  "introduced_at": (instant - timedelta(days=2)).isoformat(), "algorithm": "test"}
        with database(self.library.path, write=True) as db:
            Flashcards.save_memory(db, self.card, 1, memory)
            self.assertEqual(agenda(db, instant)["today"], "2026-10-25")
            self.assertEqual(agenda(db, instant + timedelta(minutes=1))["today"], "2026-10-26")
            self.assertEqual(agenda(db, instant)["due"], flashcards.due_count(db, instant))
        flashcards.configure("a", self.command(), {"timezone": "Europe/Warsaw", "daily_limit": 20, "retention": 95})
        with database(self.library.path) as db:
            self.assertEqual(flashcards.settings(db)["retention"], 95)
            self.assertEqual(db.execute("SELECT due_at FROM flashcard_schedule").fetchone()[0], memory["due_at"])
        self.assertEqual(set(flashcards.workload()["reviews"]), {85, 90, 95})
        started = flashcards.start("a", self.command(), dict(mode="browse", set_id=None, origin=None, replace=None,
                                   selected=[self.card], answer_side="back", seed=1))["id"]
        self.assertNotIn("back", flashcards.view(started, "a")["card"])
        with database(self.library.path) as db:
            self.assertEqual(agenda(db, instant)["pending"]["id"], started)
            self.assertEqual(db.execute("SELECT due_at FROM flashcard_schedule").fetchone()[0], memory["due_at"])

    def test_confusion_round_and_catalog_review_status(self):
        cards = self.library.material(self.deck)["cards"]
        first, second = cards[:2]
        self.practice(answer=second["front"])
        with database(self.library.path) as db:
            self.assertEqual(mistakes(db, self.now)["confusion_pairs"], [])
        self.now += timedelta(minutes=1)
        self.practice(answer=second["front"])
        with database(self.library.path, write=True) as db:
            pair, = mistakes(db, self.now)["confusion_pairs"]
            self.assertEqual(pair["count"], 2)
            self.assertEqual({card["id"] for card in pair["cards"]}, {first["id"], second["id"]})
            memory = schedule(first["id"], None, 3, self.now - timedelta(days=2))
            Flashcards.save_memory(db, first["id"], 1, {
                "state_json": encode(memory), "due_at": self.now.isoformat(),
                "introduced_at": self.now.isoformat(), "algorithm": "test",
            })
            item = {"id": self.deck, "kind": "set"}
            review_status(db, [item], self.now)
            self.assertEqual(item["due_count"], Flashcards.due_count(db, self.now))
            self.assertEqual(item["last_studied_at"], self.now.isoformat())
        refs = [{"id": card["id"], "revision": card["revision"]} for card in pair["cards"]]
        operation = self.command()
        result = self.exercises.start_confusion("a", operation, self.deck, "front", refs)
        self.assertEqual(self.exercises.start_confusion("a", operation, self.deck, "front", refs), result)
        ident = result["id"]
        with database(self.library.path) as db:
            _, snapshot = self.exercises.load(db, ident)
        for question in snapshot["questions"]:
            current = self.exercises.view(ident, "a")
            self.assertEqual(current["question"]["choices"], question["choices"])
            state = self.exercises.submit(ident, question["id"], "a", self.command(current["revision"]), question["key"])
        self.assertTrue(state["closed"])
        self.assertEqual(state["summary"]["points"], 4)
        self.now += timedelta(minutes=1)
        self.practice()
        self.card = second["id"]
        self.practice()
        with database(self.library.path) as db:
            self.assertEqual(mistakes(db, self.now)["confusion_pairs"], [])

    def test_combined_mistakes_snooze_and_correction_undo(self):
        for _ in range(3):
            attempt = self.practice(answer="wrong")
        with database(self.library.path) as db:
            self.assertEqual(mistakes(db, self.now)["difficult"], [])
        self.now += timedelta(days=1)
        game = {"settings": {"game": "blocks", "direction": "front"}, "state": {"study": [
            {"card": self.card, "version": 1, "at": self.now.isoformat(), "correct": False, "model": "term", "given": "wrong"}
        ]}}
        with database(self.library.path, write=True) as db:
            db.execute("""INSERT INTO session(id,material_id,subject_id,mode,status,snapshot_json,leading_device,started_at)
                VALUES(?,?,'owner','game','closed',?,'a',?)""", (str(uuid4()), self.deck, encode(game), self.now.isoformat()))
            evidence = mistakes(db, self.now)
            self.assertEqual(len(evidence["items"]), 1)
            self.assertEqual(evidence["difficult"][0]["sources"], ["blocks", "questions"])
        snooze(self.library, "a", self.command(), self.card, "front", 1)
        with database(self.library.path) as db:
            self.assertEqual(mistakes(db, self.now)["difficult"], [])
        ident, item = attempt["id"], attempt["results"][0]["id"]
        corrected = self.exercises.correct(ident, item, "a", self.command(attempt["revision"]), True, [], False)
        self.assertEqual(self.term()["errors"], 2)
        command = self.command(corrected["revision"])
        result = self.exercises.correct(ident, item, "a", command, None, [], False, undo=True)
        self.assertEqual(result, self.exercises.correct(ident, item, "a", command, None, [], False, undo=True))
        self.assertEqual(self.term()["errors"], 3)

    def test_reset_undo_is_scoped_and_rejects_later_grading(self):
        self.practice()
        self.practice()
        selected = {"kind": "path", "session": None, "filters": {"set_id": self.deck}}
        self.resets.apply("a", self.command(), selected, self.resets.preview(selected)["token"])
        point = self.resets.undo_points()[0]["id"]
        token = self.resets.undo_preview(point)["token"]
        with database(self.library.path, write=True) as db:
            db.execute("UPDATE card SET front='New content' WHERE id=?", (self.card,))
        self.resets.undo("a", self.command(), point, token)
        self.assertEqual(self.term("front")["state"], "known")
        self.assertEqual(self.library.material(self.deck)["cards"][0]["front"], "New content")
        self.resets.apply("a", self.command(), selected, self.resets.preview(selected)["token"])
        point = self.resets.undo_points()[0]["id"]
        self.practice()
        with self.assertRaises(Conflict):
            self.resets.undo_preview(point)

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
