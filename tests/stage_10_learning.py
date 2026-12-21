import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from server.catalog import Catalog
from server.database import database
from server.editor import Editor, SetDraft
from server.learning import Learning, Progress, next_round
from server.learning_routes import Settings
from server.library import Conflict, Library, Missing


class LearningTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.library = Library(root)
        self.engine = Learning(self.library)
        self.deck = Catalog(self.library).create("author", self.command(0), "Przyroda", "", "pl")["id"]
        rows = [{"id": str(uuid4()), "front": f"Pojęcie {index}", "back": f"Definicja numer {index}"}
                for index in range(8)]
        draft = SetDraft(title="Przyroda", language="pl", rows=rows)
        Editor(self.library).save(self.deck, "author", self.command(), draft.model_dump(mode="json"))

    def command(self, revision=1):
        return {"operation_id": str(uuid4()), "installation_id": self.library.installation_id,
                "base_revision": revision}

    def start(self, mode="learn", *, minutes=None, **options):
        settings = Settings(mode=mode, seed=42, filters={"set_id": self.deck}, options=options, minutes=minutes)
        ident = self.engine.new("laptop", self.command(0), settings.model_dump(mode="json"))["id"]
        return self.engine.view(ident)

    def act(self, state, action, actor="laptop", **values):
        return self.engine.change(state["id"], actor, self.command(state["revision"]), {"action": action, **values})

    def slot(self, state):
        with database(self.library.path) as db:
            row, snapshot = self.engine.load(db, state["id"])
        slot = snapshot["slots"][row["position"]]
        return slot, self.engine.question(snapshot, slot)

    def answer(self, state, decision=None, correct=False):
        if correct:
            _, question = self.slot(state)
            decision = question["key"] if question["type"] == "choice" else question["model"]
        return self.act(state, "answer", question_id=state["question"]["id"], answer=decision)

    def finish_round(self, state):
        while state["phase"] == "question":
            state = self.act(self.answer(state, correct=True), "next")
        return state

    def test_time_budget_carries_active_time_across_pause_and_keeps_current_round(self):
        state = self.start(minutes=5, familiarity="good")
        self.assertEqual(state["budget"]["limit_ms"], 300_000)
        paused = self.act(state, "pause", active_ms=120_000)
        resumed = self.act(paused, "resume", actor="phone")
        self.assertEqual(resumed["budget"]["elapsed_ms"], 120_000)
        self.assertEqual(resumed["question"], state["question"])
        feedback = self.act(resumed, "answer", actor="phone", question_id=resumed["question"]["id"],
                            answer="wrong", active_ms=180_000)
        boundary = self.act(feedback, "next", actor="phone")
        self.assertEqual(boundary["phase"], "round")
        self.assertEqual(boundary["budget"]["elapsed_ms"], 300_000)
        continued = self.act(boundary, "extend", actor="phone")
        self.assertEqual(continued["phase"], "question")
        self.assertEqual(continued["round"], state["round"])
        self.assertEqual(continued["position"], 2)

    def test_delayed_retry_stays_pending_across_pause(self):
        state=self.start(retry_later=True,types=["written"])
        slot,_=self.slot(state)
        feedback=self.answer(state,decision="wrong")
        with database(self.library.path) as db:
            _,snapshot=self.engine.load(db,state["id"])
        key=slot[0]+":"+slot[1]
        self.assertEqual(snapshot["retry_queue"][key],4)
        state=self.act(self.act(feedback,"pause"),"resume")
        state=self.act(state,"next")
        for _ in range(3):
            self.assertNotEqual(self.slot(state)[0][0],slot[0])
            state=self.act(self.answer(state,correct=True),"next")
        with database(self.library.path) as db:
            _,snapshot=self.engine.load(db,state["id"])
        self.assertEqual(snapshot["graded_count"],4)

    def test_eight_cards_recognition_to_writing_and_retry(self):
        state = self.start()
        visited = {}
        self.assertEqual(state["round_size"], 7)
        while state["phase"] == "question":
            slot, question = self.slot(state)
            self.assertEqual(question["type"], "choice")
            visited[slot[0]] = state["position"] > 1
            state = self.act(self.answer(state, correct=visited[slot[0]]), "next")
        self.assertEqual(len(visited), 7)
        self.assertEqual(state["summary"], {"new": 7, "correct": 6, "difficult": 1})
        state = self.act(state, "next")
        seen_in_round = {}
        first, _ = self.slot(state)
        self.assertFalse(visited[first[0]])
        while state["phase"] == "question":
            slot, question = self.slot(state)
            self.assertNotIn(slot[0], seen_in_round)
            seen_in_round[slot[0]] = question["type"]
            state = self.act(self.answer(state, correct=True), "next")
        self.assertEqual(seen_in_round[first[0]], "choice")
        self.assertEqual(sum(kind == "written" for kind in seen_in_round.values()), 5)
        self.assertEqual(len(set(seen_in_round) - visited.keys()), 1)
        self.assertEqual(state["finished"], 5)
        self.assertEqual(self.act(self.finish_round(self.act(state, "next")), "next")["phase"], "complete")

    def test_pause_resume_conflict_and_first_attempt(self):
        initial = self.start(familiarity="good")
        self.assertEqual(initial["question"]["type"], "written")
        paused = self.act(initial, "pause")
        with self.assertRaises(Conflict):
            self.answer(paused, "celem")
        self.engine = Learning(self.library)
        resumed = self.act(self.engine.view(initial["id"]), "resume", actor="phone")
        self.assertEqual(resumed["question"], initial["question"])
        self.assertEqual(resumed["position"], initial["position"])
        with self.assertRaises(Conflict):
            self.answer(initial, "tekst")
        op = self.command(resumed["revision"])
        action = {"action": "answer", "question_id": resumed["question"]["id"], "answer": None}
        first = self.engine.change(initial["id"], "phone", op, action)
        self.assertEqual(first, self.engine.change(initial["id"], "phone", op, action))

    def test_help_copy_and_correction_have_distinct_effects(self):
        state = self.start(goal="quick", familiarity="good")
        record = self.answer(state, "Inne znaczenie")
        self.assertEqual(record["feedback"]["streak"], 0)
        with self.assertRaises(Conflict):
            self.act(record, "copy", copied_text="x")
        copied = self.act(record, "copy", copied_text=record["feedback"]["model"])
        self.assertTrue(copied["feedback"]["copied"])
        self.assertEqual(copied["finished"], 0)
        corrected = self.act(copied, "correct")
        self.assertEqual(corrected["feedback"]["streak"], 1)
        self.assertEqual(corrected["finished"], 1)
        second = self.act(corrected, "next")
        hinted = self.act(second, "help", question_id=second["question"]["id"])
        self.assertTrue(hinted["question"]["hint"])
        helped = self.answer(hinted, correct=True)
        self.assertTrue(helped["feedback"]["helped"])
        self.assertEqual(helped["feedback"]["streak"], 0)
        self.assertEqual(helped["finished"], 1)
        with database(self.library.path) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM assessment_correction").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT SUM(attempt_count) FROM study_progress").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM flashcard_schedule").fetchone()[0], 0)

    def test_both_directions_with_writing_disabled(self):
        state = self.start(direction="both", types=["choice"])
        observed = set()
        for _ in range(8):
            if state["phase"] == "complete":
                break
            while state["phase"] == "question":
                observed.add(state["question"]["direction"])
                self.assertEqual(state["question"]["type"], "choice")
                state = self.act(self.answer(state, correct=True), "next")
            state = self.act(state, "next")
        self.assertEqual(state["phase"], "complete")
        self.assertEqual((state["finished"], state["total"]), (16, 16))
        self.assertEqual(observed, {"front", "back"})
        self.assertTrue(state["recognition"])

    def test_writing_runs_first_pass_then_repeats_and_can_defer(self):
        state = self.start("write")
        first, _ = self.slot(state)
        state = self.act(self.answer(state), "next")
        state = self.act(self.finish_round(state), "next")
        new, _ = self.slot(state)
        self.assertNotEqual(first, new)
        state = self.act(self.answer(state, correct=True), "next")
        self.assertEqual(self.slot(state)[0], first)
        state = self.act(self.answer(state), "next")
        state = self.act(state, "next")
        record = self.answer(state)
        self.assertEqual(record["feedback"]["mistakes"], 3)
        deferred = self.act(record, "defer")
        completed = self.act(deferred, "next")
        self.assertEqual((completed["phase"], completed["finished"], completed["deferred"]), ("complete", 7, 1))

    def test_dictation_hides_text_and_requires_two_independent_rounds(self):
        with patch.object(self.engine.media, "voices", return_value={"local": None}):
            state = self.start("dictation")
        item = state["question"]
        _, question = self.slot(state)
        self.assertEqual(item["prompt"], "")
        self.assertNotIn(question["model"], json.dumps(item, ensure_ascii=False))
        self.assertNotIn("context", item)
        with patch.object(self.engine.media, "speech", return_value=Path("fake.wav")) as audio:
            self.assertEqual(self.engine.audio(state["id"], item["id"]), (Path("fake.wav"), "audio/wav"))
            audio.assert_called_once_with(question["model"], "pl", "", 100)
        helped = self.act(state, "help", question_id=item["id"])
        self.assertTrue(helped["question"]["context"])
        wrong = self.answer(helped, question["model"].replace("ę", "e"))
        self.assertFalse(wrong["feedback"]["grade"]["correct"])
        self.assertTrue(wrong["feedback"]["grade"]["diff"])
        with self.assertRaises(Missing):
            self.engine.audio(state["id"], item["id"])
        round_end = self.finish_round(self.act(wrong, "next"))
        self.assertEqual(round_end["finished"], 0)
        state = self.act(round_end, "next")
        self.assertGreater(state["round"], round_end["round"])
        for _ in range(3):
            state = self.act(self.finish_round(state), "next")
            if state["phase"] == "complete":
                break
        complete = state
        self.assertEqual((complete["phase"], complete["finished"]), ("complete", 8))

    def test_round_keeps_two_places_for_new_cards(self):
        snapshot = {"bank": {str(n): {"front": {"written": {}}} for n in range(10)}, "options": {
            "direction": "front", "types": ["written"], "familiarity": "new", "goal": "mastery"},
            "seed": 42, "round": 1, "deferred": []}
        history = {(str(n), "front"): Progress(seen=True, last_round=1, missed_round=1) for n in range(7)}
        slots = next_round(snapshot, "learn", history)
        self.assertEqual(len(slots), 7)
        self.assertEqual(sum(int(card) >= 7 for card, _, _ in slots), 2)
