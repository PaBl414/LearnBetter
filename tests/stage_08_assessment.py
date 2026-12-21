import copy
from pathlib import Path
import tempfile
import unittest
from uuid import uuid4

from server.catalog import Catalog
from server.database import database
from server.editor import Editor, SetDraft
from server.exercises import Exercises
from server.grading import VERSION, compare, evaluate
from server.library import Conflict, Library
from server.questions import build, public


def sample(front, back, *, options=None, image=None, audio=None):
    item = copy.deepcopy(options or {})
    if image or audio:
        item["media"] = {"back": {"image": image, "audio": {"digest": audio} if audio else None}}
    return {"id": str(uuid4()), "material_id": "deck", "knowledge_revision": 1, "front": front, "back": back, "options": item}


def make(cards, kind, *, direction="back", available=frozenset()):
    return build(cards, kind, direction, "pl", "strict", True, 20, 42, available)


class GradingTests(unittest.TestCase):
    def test_text_policies(self):
        for given, key, mode, marks, expected in (
                ("CO", "Co", "literal", True, "no"), ("Kąt. ", "kąt", "strict", True, "match"),
                ("kat", "kąt", "strict", True, "no"), ("kat", "kąt", "strict", False, "match"),
                ("ma", "nie ma", "meaning", True, "no"), ("−2", "2", "tolerant", True, "no"),
                ("chemiza", "chemika", "tolerant", True, "typo"), ("porszek", "proszek", "tolerant", True, "typo"),
                ("prosszek", "proszek", "tolerant", True, "typo"), ("sekundy", "sekund", "tolerant", True, "no"),
                ("synonim", "odpowiedź", "meaning", True, "review")):
            with self.subTest(given=given, key=key):
                self.assertEqual(compare(given, key, mode, marks), expected)

    def test_numeric_and_formula(self):
        question = {"type": "number", "maximum": 1, "language": "pl",
                    "key": {"value": "0.5", "tolerance": "0", "relative": False, "unit": "mol"}}
        self.assertTrue(evaluate(question, "0,5 mol")["correct"])
        self.assertTrue(evaluate(question, "0.5 mol")["correct"])
        self.assertFalse(evaluate(question, "0.5 Mol")["correct"])
        self.assertFalse(evaluate(question, "−0,5 mol")["correct"])
        self.assertEqual(evaluate(question, "0.5 g")["reason"], "unit")
        self.assertEqual(evaluate(question, "-0,5 mol")["reason"], "sign")
        self.assertFalse(evaluate({**question, "language": "en"}, "0,5 mol")["correct"])
        question["key"].update(tolerance="0.05", relative=True)
        self.assertTrue(evaluate(question, "0.525 mol")["correct"])
        self.assertFalse(evaluate(question, "0.526 mol")["correct"])
        formula = {"type": "formula", "maximum": 1, "key": "CO"}
        self.assertFalse(evaluate(formula, "Co")["correct"])
        self.assertEqual(evaluate(formula, "Co")["reason"], "case")
        self.assertTrue(evaluate(formula, "CO")["correct"])
        self.assertEqual(evaluate(formula, " ")["rule"], "empty")

    def test_equivalent_meanings_and_truth(self):
        cards = [sample("zamek", "budowla", options={"aliases": ["forteca"], "distractors": ["urządzenie", "forteca", "karta"]}),
                 sample("zamek", "urządzenie"), sample("kartka", "papier"), sample("schody", "stopnie")]
        written = make(cards, "written")[0]
        self.assertTrue(evaluate(written, "urządzenie")["correct"])
        choice = make(cards, "choice")[0]
        self.assertFalse({"urządzenie", "forteca"} & {option["label"] for option in choice["choices"]})
        self.assertEqual(make(cards[:1], "choice")[0]["maximum"], 1)  # authored distractor
        self.assertEqual(make([sample("jeden", "1")], "choice"), [])
        self.assertEqual(len(make(cards[2:], "choice")[0]["choices"]), 2)
        truth = make(cards, "truth")
        self.assertEqual(sum(question["key"] == ["yes"] for question in truth), len(truth) // 2)
        for question in truth:
            if question["key"] == ["no"] and question["prompt"] == "zamek":
                self.assertNotIn(question["proposed"], {"forteca", "urządzenie", "budowla"})
        match = make(cards, "match")[0]
        ordered = dict(match["key"])
        twins = [option["id"] for option in match["left"] if option["label"] == "zamek"]
        ordered[twins[0]], ordered[twins[1]] = ordered[twins[1]], ordered[twins[0]]
        self.assertTrue(evaluate(match, ordered)["correct"])
        self.assertNotIn("key", public(choice, graded=True))
        self.assertNotIn("model", public(choice))

    def test_required_answers_cloze_matching_and_rubric(self):
        options = {"assessment": {"back": {"required": ["A", "B"], "required_aliases": [["Alfa"], []],
                   "choice_all": True, "cloze": {"prompt": "X {{1}} Y {{2}}", "answers": [["a", "alfa"], ["b"]]},
                   "rubric": {"sample": "Przykład", "criteria": [{"label": "Wyjaśnienie", "points": 2}]}}}}
        cards = [sample("jeden", "A i B", options=options), sample("dwa", "inna"), sample("trzy", "jeszcze inna")]
        written = make(cards, "written")[0]
        self.assertTrue(evaluate(written, ["B", "Alfa"])["correct"])
        self.assertFalse(evaluate(written, ["Alfa", "Alfa"])["correct"])
        choice = make(cards, "choice")[0]
        self.assertTrue(evaluate(choice, choice["key"])["correct"])
        self.assertFalse(evaluate(choice, choice["key"][:1])["correct"])
        cloze = make(cards, "cloze")[0]
        self.assertTrue(evaluate(cloze, ["alfa", "b"])["correct"])
        self.assertFalse(evaluate(cloze, ["b", "alfa"])["correct"])
        match = make(cards, "match")[0]
        some = dict(list(match["key"].items())[:2])
        self.assertEqual(evaluate(match, some)["points"], 2)
        self.assertEqual(evaluate(match, {})["points"], 0)
        opened = make(cards, "open")[0]
        self.assertTrue(evaluate(opened, "Oryginał")["pending"])

    def test_missing_stimuli_and_image_choices(self):
        cards = [sample("obraz 1", "zdjęcie 1", image="img1", audio="rec"), sample("obraz 2", "zdjęcie 2", image="img2")]
        self.assertEqual(make(cards, "dictation"), [])
        audio, = make(cards, "dictation", available={"rec"})
        self.assertEqual(audio["prompt"], "")
        self.assertEqual(make(cards, "image-choice", available={"img1"}), [])
        images = make(cards, "image-choice", available={"img1", "img2"})
        self.assertEqual(len(images[0]["choices"]), 2)
        self.assertTrue(all(set(option) == {"id", "image"} for option in images[0]["choices"]))
        self.assertTrue(evaluate(images[0], images[0]["key"])["correct"])
        cards[0]["options"]["media"]["back"].update(alt="Ukryty podpis", regions=[
            {"id": "p1", "shape": "point", "points": [(0.5, 0.5)], "label": "zdjęcie 1", "definition": "Treść"}])
        diagram = public(make(cards, "diagram", available={"img1"})[0])
        self.assertNotIn("alt", diagram["image"])
        self.assertNotIn("label", diagram["image"]["regions"][0])
        self.assertNotIn("definition", diagram["image"]["regions"][0])


class ExerciseTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.library = Library(Path(folder))
        self.catalog = Catalog(self.library)
        self.engine = Exercises(self.library)
        self.actor = "learner"
        self.deck = self.catalog.create("author", self.command(0), "Chemia", "", "pl")["id"]
        self.card = str(uuid4())
        draft = SetDraft(title="Chemia", rows=[{"id": self.card, "front": "Pojęcie", "back": "Klucz"}]).model_dump(mode="json")
        Editor(self.library).save(self.deck, "author", self.command(1), draft)
        self.settings = {"kind": "written", "filters": {"set_id": self.deck}, "direction": "back", "language": "pl",
                         "mode": "strict", "diacritics": True, "count": 1, "seed": 42, "graded": False}

    def command(self, revision):
        return {"operation_id": str(uuid4()), "installation_id": self.library.installation_id, "base_revision": revision}

    def test_intersection_and_preview(self):
        folder = self.catalog.structure("author", self.command(0), "folder", "Kurs", None)["id"]
        self.catalog.update("author", self.command(2), self.deck, "organize", {"folders": [folder]})
        selected = self.settings | {"filters": {"set_id": self.deck, "folder_id": folder, "selected": [self.card], "stars": True}}
        preview = self.engine.preview(selected)
        self.assertEqual(preview["remove"], ["stars"])
        self.catalog.stars("author", self.command(3), self.deck, [self.card], True)
        self.assertEqual(self.engine.preview(selected)["available"], 1)

    def test_immutable_result_correction_alias_and_recalculation(self):
        ident = self.engine.start(self.actor, self.command(0), self.settings)["id"]
        before = self.engine.view(ident, self.actor)
        self.assertNotIn("key", before["question"])
        operation = self.command(before["revision"])
        first = self.engine.submit(ident, before["question"]["id"], self.actor, operation, "  moja wersja  ")
        self.assertEqual(self.engine.submit(ident, before["question"]["id"], self.actor, operation, "  moja wersja  "), first)
        item = first["results"][0]
        self.assertEqual(item["answer"], "  moja wersja  ")
        self.assertEqual(first["summary"]["wrong"], [item["question_id"]])
        rerun = self.engine.retry_errors(ident, self.actor, self.command(first["revision"]), False)["id"]
        self.assertEqual(self.engine.view(rerun, self.actor)["total"], 1)
        corrected = self.engine.correct(ident, item["id"], self.actor, self.command(first["revision"]), True, [], False)
        self.assertEqual(corrected["summary"], {"points": 1, "maximum": 1, "streak": 1, "wrong": [], "pending": False})
        self.engine.add_alias(ident, item["id"], "teacher", self.command(corrected["revision"]))
        latest = self.engine.start(self.actor, self.command(0), self.settings)["id"]
        updated = self.engine.submit(latest, "q1", self.actor, self.command(1), "moja wersja")
        self.assertTrue(updated["results"][0]["grade"]["correct"])
        with database(self.library.path) as db:
            total, correct = db.execute("SELECT attempt_count,correct_count FROM study_progress WHERE card_id=?", (self.card,)).fetchone()
            version = db.execute("SELECT rule_version FROM attempt WHERE session_id=?", (ident,)).fetchone()[0]
        self.assertEqual((total, correct, version), (2, 2, VERSION))
        self.assertEqual(self.engine.view(ident, self.actor), corrected)

    def test_graded_reviews_are_authorized(self):
        ident = self.engine.start(self.actor, self.command(0), self.settings | {"graded": True})["id"]
        initial = self.engine.view(ident, self.actor)
        self.assertIsNone(initial["summary"])
        self.assertNotIn("model", initial["question"])
        closed = self.engine.submit(ident, "q1", self.actor, self.command(1), "zła")
        ident_attempt = closed["results"][0]["id"]
        with self.assertRaises(Conflict):
            self.engine.correct(ident, ident_attempt, self.actor, self.command(2), True, [], False)
        self.assertEqual(self.engine.correct(ident, ident_attempt, "teacher", self.command(2), True, [], True)["summary"]["points"], 1)
