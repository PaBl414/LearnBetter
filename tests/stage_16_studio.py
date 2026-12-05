from contextlib import contextmanager
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4
import wave

from server.ai_sources import sources
from server.backup import make_backup, restore_backup
from server.documents import Documents
from server.exams import Exams
from server.library import Library, Missing
from server.studio import Studio
from server.studio_content import answer, critical, validated
from server.studio_generate import synthesize
from server.studio_routes import Job
from server.studio_starter import starter


class DraftModel:
    @contextmanager
    def session(self, active, visual=False):
        yield self.complete

    def complete(self, _system, prompt, **_):
        fields = json.loads(prompt)
        shape = fields["format"]
        refs = ["S1"]
        if '"claims"' in shape:
            return {"claims": [{"text": "Dżul jest jednostką energii.", "refs": refs},
                               {"text": "Uszkodzony odnośnik.", "refs": ["brak"]}]}
        if '"terms"' in shape:
            return {"heading": "Energia", "summary": "Energię mierzymy w dżulach.",
                    "terms": [["Jednostka energii", "Dżul"]], "qa": [["Jednostka?", "Dżul"]], "refs": refs}
        if '"criteria"' in shape:
            return {"prompt": "Którą jednostką zapiszesz wynik pomiaru energii?",
                                   "answer": "Dżul", "explanation": "Dżul jest jednostką energii.",
                                   "criteria": [{"label": "Właściwa jednostka", "points": 2}],
                                   "options": ["Dżul", "Metr", "Sekunda"], "refs": refs}
        if '"turns"' in shape:
            chapter = f"Rozdział {fields['rozdział']}"
            return {"chapter": chapter, "turns": [["A", (chapter + " Czym wyrażamy energię? ") * 12],
                    ["B", ("Energię wyrażamy w dżulach. " * 15).strip()]],
                    "refs": refs}
        return {"problem": "Podaj jednostkę energii.", "hints": ["Zastanów się nad układem SI."],
                "solution": "Jednostką energii jest dżul.", "similar": "Podaj symbol jednostki energii.", "refs": refs}


class Ranked:
    def rank(self, query, records, active, limit=4):
        return records[:limit]


class StudioTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.library = Library(self.root)
        self.documents = Documents(self.library)
        self.exams = Exams(self.library)
        self.studio = Studio(self.library, self.documents, self.exams, DraftModel(), Ranked())
        self.document = self.documents.upload("editor", self.command(), "Energia.txt",
                                               BytesIO("Energię mierzymy w dżulach.".encode()))["id"]
        self.documents.work_once()

    def command(self, revision=0):
        return {"operation_id": str(uuid4()), "installation_id": self.library.installation_id, "base_revision": revision}

    def job(self, kind, **fields):
        model = Job(**self.command(), kind=kind, **fields)
        body = model.model_dump(mode="json", exclude={"kind", "operation_id", "installation_id", "base_revision"})
        ident = self.studio.submit("editor", model.envelope(), kind, body, True)["id"]
        self.studio.work_once()
        finished = next(item for item in self.studio.jobs("editor") if item["id"] == ident)
        self.assertEqual(finished["state"], "done", finished["error"])
        return finished["output"]

    def test_grounding_privacy_and_confirmation(self):
        output = self.job("assistant", sources=[self.document], prompt="W czym mierzymy energię?")
        self.assertEqual(len(output["claims"]), 1)
        self.assertIn(self.document, output["sources"][0]["url"])
        self.assertEqual(self.studio.jobs("other"), [])
        self.assertEqual(sources(self.library, [], False, whole=True), [])
        self.assertTrue(self.job("assistant", sources=[], prompt="Jakie to miasto?")["insufficient"])
        self.assertIsNotNone(critical("Wynik to 8 m.", "Wynik to 9 m."))
        self.assertIsNotNone(critical("Wynik to 8 m.", "Wynik to 8 cm."))
        self.assertIsNotNone(critical("Dźwięk rozchodzi się w próżni.", "Dźwięk nie rozchodzi się w próżni."))
        self.assertTrue(answer(DraftModel().complete, "explain", "Co?", [], False, [])["insufficient"])

    def test_podcast_pacing_updates_audio_and_transcript_together(self):
        class Media:
            def __init__(self, path):
                self.path = path

            def speech(self, *_):
                return self.path

        for seconds in (270, 376.85):
            with self.subTest(raw_duration=seconds):
                clip = self.root / "sample.wav"
                with wave.open(str(clip), "wb") as file:
                    file.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
                    file.writeframes(b"\x00\x00" * round(8000 * seconds / 2))
                destination = self.root / "episode.wav"
                cues = synthesize(Media(clip), [{"speaker": "A", "text": "Raz"}, {"speaker": "B", "text": "Dwa"}],
                                  destination, lambda: True, 5)
                with wave.open(str(destination), "rb") as file:
                    duration = file.getnframes() / file.getframerate()
                self.assertAlmostEqual(duration, 300, delta=1)
                self.assertAlmostEqual(cues[0]["end"], 150, delta=1)
                self.assertAlmostEqual(cues[-1]["end"], duration, places=5)

    def test_four_materials_revisions_exam_and_podcast_backup(self):
        ident = self.job("guide", sources=[self.document], prompt="Energia")["id"]
        guide = self.studio.item("editor", ident, True)
        self.assertTrue(guide["sources"])
        with self.assertRaises(Missing):
            self.studio.item("other", ident, True)
        proposal = self.job("regenerate", item=ident, prompt="Energia")
        self.assertEqual(proposal["index"], 0)
        guide["body"]["sections"][0]["summary"] = "Dżul zapisujemy skrótem J."
        self.studio.save("editor", self.command(guide["revision"]), "guide", guide["title"], guide["body"], ident)
        self.assertIn("skrótem", self.studio.item("editor", ident, True)["body"]["sections"][0]["summary"])
        bank_id = self.job("bank", sources=[self.document], count=1, question_types=["choice"])["id"]
        bank = self.studio.item("editor", bank_id, True)
        test = self.studio.start_exam("editor", self.command(bank["revision"]), bank_id)["id"]
        sheet = self.exams.view(test, "editor")
        self.assertNotIn("key", sheet["questions"][0])
        correct = next(option["id"] for option in sheet["questions"][0]["choices"] if option["label"] == "Dżul")
        saved = self.exams.change(test, "editor", self.command(sheet["revision"]),
                                  {"action": "save", "lease": sheet["lease"], "answers": {"q1": [correct]},
                                   "marked": {}, "position": 0}, True)
        closed = self.exams.change(test, "editor", self.command(saved["revision"]),
                                   {"action": "submit", "confirm_blank": False}, True)
        self.assertEqual(closed["summary"]["points"], 2)
        self.assertIn(self.document, closed["results"][0]["citations"][0]["url"])
        excluded = self.exams.change(test, "editor", self.command(closed["revision"]),
                                     {"action": "exclude", "question": "q1", "reason": "Błąd redakcyjny"}, True)
        self.assertEqual(excluded["summary"]["maximum"], 0)
        solution = self.job("solution", sources=[self.document], prompt="Fizyka")["id"]
        self.assertFalse(self.studio.item("editor", solution, True)["body"]["checked"])
        entries = starter()
        self.assertEqual(len(entries), 30)
        for entry in entries:
            self.assertTrue(validated("solution", entry["body"])["checked"])
        podcast = self.job("podcast", sources=[self.document], minutes=5, prompt="Energia")["id"]
        item = self.studio.item("editor", podcast, True)
        self.assertGreaterEqual(sum(len(line["text"].split()) for line in item["body"]["lines"]), 700)
        # Test WAV generation with an explicitly shortened, approved script.
        original_lines = item["body"]["lines"]
        item["body"]["lines"] = [original_lines[0] | {"text": "Czym wyrażamy energię?"},
                                 original_lines[1] | {"text": "Energię wyrażamy w dżulach."}]
        self.studio.save("editor", self.command(item["revision"]), "podcast", item["title"], item["body"], podcast)
        item = self.studio.item("editor", podcast, True)
        self.assertGreater(self.job("render", item=podcast, revision=item["revision"])["duration"], 0)
        persisted = Studio(Library(self.root), self.documents, self.exams)
        self.assertEqual(persisted.audio("editor", podcast).read_bytes()[:4], b"RIFF")
        backup = self.root / "backup.zip"
        make_backup(self.library, backup)
        restored = self.root / "restored"
        restore_backup(backup, restored)
        self.assertEqual(Studio(Library(restored), None, None).audio("editor", podcast).read_bytes()[:4], b"RIFF")
        document = self.documents.view(self.document, True)
        fragment = document["parts"][0]["id"]
        self.documents.edit("editor", self.command(document["revision"]), self.document, fragment, "Inne źródło.")
        self.assertTrue(self.studio.item("editor", ident, True)["stale"])
