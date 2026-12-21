from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import tempfile
import unittest
from uuid import uuid4

from server.catalog import Catalog
from server.database import database
from server.editor import Editor, SetDraft
from server.exam_routes import Settings
from server.exams import Exams
from server.exercises import Exercises
from server.library import Conflict, Library


class ExamTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.library = Library(root)
        self.now = 1800000000000
        self.engine = Exams(self.library, clock=lambda: self.now)
        self.deck = Catalog(self.library).create("author", self.command(0), "Przyroda", "", "pl")["id"]
        self.rows = [{"id": str(uuid4()), "front": f"Pojęcie {index}", "back": f"Definicja numer {index}",
                      "options": {"explanation": f"Rozwinięcie {index}", "assessment": {
                          "back": {"rubric": {"sample": f"Wzorzec {index}", "criteria": [
                              {"label": "Pierwsze kryterium", "points": 2}, {"label": "Drugie kryterium", "points": 1}]}}}}}
                     for index in range(22)]
        self.author()

    def author(self, revision=1):
        draft = SetDraft(title="Przyroda", language="pl", rows=self.rows).model_dump(mode="json")
        Editor(self.library).save(self.deck, "author", self.command(revision), draft)

    def command(self, revision):
        return {"operation_id": str(uuid4()), "installation_id": self.library.installation_id,
                "base_revision": revision}

    def config(self, **settings):
        return Settings(filters={"set_id": self.deck}, seed=42, **settings).model_dump(mode="json")

    def start(self, **settings):
        config = self.config(**settings)
        preview = self.engine.preview(config)
        ident = self.engine.start("phone", self.command(0), config, preview["token"])["id"]
        return self.engine.view(ident, "phone"), preview

    def act(self, state, action, actor="phone", editor=False, **values):
        return self.engine.change(state["id"], actor, self.command(state["revision"]), {"action": action, **values}, editor)

    def draft(self, state, answers, actor="phone", **extra):
        return self.act(state, "save", actor=actor, answers=answers, lease=state["lease"],
                        marked=extra.get("marked", {}), position=extra.get("position"))

    def snapshot(self, ident):
        with database(self.library.path) as db:
            return self.engine.load(db, ident)[1]

    def test_quality_preview_reports_shortage_and_missing_recordings(self):
        config = self.config(count=20, weights={"written": 1})
        config["filters"]["selected"] = [card["id"] for card in self.rows[:13]]
        preview = self.engine.preview(config)
        self.assertEqual(preview["questions"], 13)
        self.assertEqual(preview["quality"]["available"], {"written": 13})
        config["weights"] = {"dictation": 1}
        preview = self.engine.preview(config)
        self.assertEqual(preview["questions"], 0)
        self.assertEqual(preview["quality"]["available"], {"dictation": 0})
        self.assertEqual(preview["quality"]["issue_count"], 13)
        with self.assertRaises(Conflict):
            self.engine.start("phone", self.command(0), config, preview["token"])

    def test_equal_card_distribution_and_frozen_sheet(self):
        state, preview = self.start()
        self.assertEqual(preview["distribution"], {"choice": 5, "truth": 5, "written": 5, "match": 5})
        self.assertEqual((preview["cards"], preview["maximum"]), (20, 20))
        questions = self.snapshot(state["id"])["questions"]
        refs = [ref[0] for question in questions for ref in question["refs"]]
        self.assertEqual((len(refs), len(set(refs))), (20, 20))
        self.assertEqual(state["results"], [])
        self.assertIsNone(state["summary"])
        for item in state["questions"]:
            self.assertTrue({"key", "model", "hint", "explanation", "refs"}.isdisjoint(item))
        config = self.config()
        changed = next(row for row in self.rows if row["id"] == refs[0])
        changed["front"] = "Zmienione pojęcie"
        self.author(2)
        with self.assertRaises(Conflict):
            self.engine.start("phone", self.command(0), config, preview["token"])
        self.assertEqual(self.engine.view(state["id"], "phone")["questions"], state["questions"])

    def test_phone_to_desktop_preserves_confirmed_answers_marks_and_position(self):
        original, _ = self.start(direction="front", weights={"written": 1}, count=3)
        draft = self.draft(original, {"q1": "potwierdzona"}, marked={"q2": True}, position=1)
        read_only = self.engine.view(draft["id"], "laptop")
        self.assertFalse(read_only["can_write"])
        with self.assertRaises(Conflict):
            self.draft(read_only, {"q1": "inna"}, actor="laptop")
        taken = self.act(read_only, "takeover", actor="laptop")
        self.assertTrue(taken["can_write"])
        self.assertEqual((taken["answers"], taken["marked"], taken["position"]), ({"q1": "potwierdzona"}, {"q2": True}, 1))
        self.assertNotEqual(taken["lease"], draft["lease"])
        with self.assertRaises(Conflict):
            self.draft(self.engine.view(taken["id"], "phone"), {"q2": "stara odpowiedź"})
        paused = self.act(taken, "pause", actor="laptop")
        rebooted = Exams(self.library, clock=lambda: self.now)
        self.assertEqual(rebooted.view(paused["id"], "laptop")["status"], "paused")
        resumed = self.act(paused, "resume", actor="laptop")
        self.assertEqual(resumed["position"], 1)

    def test_comparison_requires_closed_attempts_and_counts_shared_cards(self):
        first,_=self.start(direction="front",weights={"written":1},count=6)
        second,_=self.start(direction="front",weights={"written":1},count=6)
        with self.assertRaises(Conflict): self.engine.compare(first["id"],second["id"],"phone")
        for state,correct in ((first,False),(second,True)):
            answers={q["id"]:q["model"] if correct else "not correct" for q in self.snapshot(state["id"])["questions"]}
            saved=self.draft(state,answers)
            self.act(saved,"submit",confirm_blank=False)
        report=self.engine.compare(first["id"],second["id"],"phone")
        self.assertEqual(report["common"],6)
        self.assertEqual(report["improved"],6)

    def test_deadline_restart_idempotent_submit_and_late_draft(self):
        state, _ = self.start(direction="front", weights={"written": 1}, count=3, minutes=1)
        question = self.snapshot(state["id"])["questions"][0]
        saved = self.draft(state, {"q1": question["model"]})
        self.assertEqual(saved["deadline_ms"], self.now + 60000)
        with self.assertRaises(Conflict):
            self.act(saved, "pause")
        self.now += 60000
        self.engine = Exams(self.library, clock=lambda: self.now)
        self.engine.expire()
        closed = self.engine.view(state["id"], "phone")
        self.assertEqual(closed["closed_by"], "timeout")
        self.assertEqual((closed["summary"]["points"], closed["summary"]["percent"]), (1, 33.3))
        late = self.draft(saved, {"q1": "inna wersja", "q2": "dopisana po terminie"})
        self.assertEqual(late["late"], {"q1": "inna wersja", "q2": "dopisana po terminie"})
        self.assertEqual(late["answers"], saved["answers"])
        self.assertEqual(late["summary"], closed["summary"])
        repeat = self.act(saved, "submit", confirm_blank=False)
        self.assertEqual([item["id"] for item in repeat["results"]], [item["id"] for item in closed["results"]])

    def test_matching_partial_points_concurrent_submission_and_retry(self):
        state, preview = self.start(direction="front", weights={"match": 1}, count=7)
        self.assertEqual((preview["cards"], preview["questions"], preview["maximum"]), (7, 2, 7))
        question = self.snapshot(state["id"])["questions"][0]
        left, right = next(iter(question["key"].items()))
        saved = self.draft(state, {"q1": {left: right}})
        self.assertEqual(saved["missing"], ["q1", "q2"])
        with self.assertRaises(Conflict):
            self.act(saved, "submit", confirm_blank=False)
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(self.act, saved, "submit", confirm_blank=True) for _ in range(2)]
            first, second = [future.result() for future in futures]
        self.assertEqual(first["results"], second["results"])
        self.assertEqual((first["summary"]["points"], first["summary"]["percent"]), (1, 14.3))
        with database(self.library.path) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM attempt WHERE session_id=?", (state["id"],)).fetchone()[0], 2)
        same = self.act(first, "same")
        self.assertEqual(self.snapshot(same["id"])["questions"], self.snapshot(state["id"])["questions"])
        variant = self.act(first, "variant")
        self.assertNotEqual(self.snapshot(variant["id"])["questions"], self.snapshot(state["id"])["questions"])
        training = self.act(first, "retry")
        self.assertEqual(Exercises(self.library).view(training["id"], "phone")["total"], 2)

    def test_pending_rubric_can_be_corrected_after_submission(self):
        state, _ = self.start(direction="back", weights={"open": 1}, count=1, minutes=1)
        saved = self.draft(state, {"q1": "Odpowiedź opisowa"})
        result = self.act(saved, "submit", confirm_blank=False)
        self.assertTrue(result["summary"]["pending"])
        self.assertEqual(result["summary"]["maximum"], 3)
        attempt = result["results"][0]["id"]
        with self.assertRaises(Conflict):
            self.act(result, "correct", attempt_id=attempt, decision=None, criteria=[0])
        corrected = self.act(result, "correct", editor=True, attempt_id=attempt, decision=None, criteria=[0])
        self.assertFalse(corrected["summary"]["pending"])
        self.assertEqual(corrected["summary"]["percent"], 66.7)
        self.assertIn("Wzorzec", corrected["results"][0]["model"])
        self.assertIn("Rozwinięcie", corrected["results"][0]["explanation"])
        with database(self.library.path) as db:
            attempt = db.execute("SELECT payload_json FROM attempt WHERE id=?", (attempt,)).fetchone()
            self.assertTrue(json.loads(attempt[0])["automatic"]["pending"])
