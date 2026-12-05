from io import BytesIO
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

from imageio_ffmpeg import get_ffmpeg_exe
from PIL import Image, ImageDraw, ImageFont

from server.document_read import DocumentError
from server.document_recording import Recordings
from server.documents import Documents
from server.library import Conflict, Library, Missing
from server.media import Media
from tests.stage_14a_documents import mixed_pdf


class DocumentMediaTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.library = Library(self.root)
        self.documents = Documents(self.library)

    def command(self, revision=0):
        return {"operation_id": str(uuid4()), "base_revision": revision, "installation_id": self.library.installation_id}

    def add(self, name, data):
        return self.documents.upload("editor", self.command(), name, BytesIO(data), "pl")["id"]

    def part(self, ident, position=0):
        view = self.documents.view(ident, True)
        return self.documents.fragment(ident, view["parts"][position]["id"], True)

    def test_scanned_polish_page_rotation_crop_and_original(self):
        square = Image.new("RGB", (550, 550), "white")
        font = ImageFont.truetype("arial.ttf", 46)
        ImageDraw.Draw(square).text((25, 115), "Polska szkoła.\nFizyka i matematyka.", font=font, fill="black")
        document = self.add("Mieszany.pdf", mixed_pdf(square))
        rotated = BytesIO()
        square.rotate(90).save(rotated, format="PNG")
        picture = self.add("Zdjęcie.png", rotated.getvalue())
        with self.assertRaises(DocumentError):
            self.add("Fałszywy.webp", rotated.getvalue())
        while self.documents.work_once():
            pass
        self.assertEqual(self.part(document)["text"], "Cell core")
        scanned = self.part(document, 1)
        self.assertIn("szkoła", scanned["text"].lower())
        self.assertIn("no_text", scanned["flags"])
        self.assertGreater(scanned["confidence"], 65)
        revision = self.documents.view(picture, True)["revision"]
        self.documents.scan("editor", self.command(revision), picture, 0,
                            {"rotation": 90, "crop": [0, 0, 100, 84], "language": "pl"})
        self.documents.work_once()
        self.assertIn("szkoła", self.part(picture)["text"].lower())
        self.assertEqual(self.part(picture)["crop"], [0, 0, 100, 84])
        with Image.open(BytesIO(self.documents.preview(picture, 0, True))) as crop:
            self.assertEqual(crop.size, (462, 550))
        with Image.open(BytesIO(self.documents.preview(picture, 0, True, original=True))) as original:
            self.assertEqual(original.size, (550, 550))
        self.assertEqual(self.documents.original(picture, True)[0].read_bytes(), rotated.getvalue())

    def test_polish_recording_retry_original_timing_and_broken_audio(self):
        utterance = Media(self.library).speech("Polska szkoła. Dzisiaj uczymy się matematyki.", "pl", None, 100)
        webm = self.root / "test.webm"
        subprocess.run([get_ffmpeg_exe(), "-v", "error", "-i", str(utterance), "-c:a", "libopus", str(webm)],
                       check=True, timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        raw = webm.read_bytes()
        invalid = self.add("Złe nagranie.webm", raw[:64])
        recording = str(uuid4())
        authority = Recordings(self.documents)
        midpoint = len(raw) // 2
        self.assertEqual(authority.start("editor", recording, "webm", "pl")["next"], 0)
        with self.assertRaises(Missing):
            authority.append("other", recording, 0, raw[:midpoint])
        self.assertEqual(authority.append("editor", recording, 0, raw[:midpoint])["next"], 1)
        self.documents = Documents(Library(self.root))
        authority = Recordings(self.documents)
        self.assertEqual(authority.start("editor", recording, "webm", "pl")["next"], 1)
        self.assertEqual(authority.append("editor", recording, 0, raw[:midpoint])["next"], 1)
        with self.assertRaises(Conflict):
            authority.append("editor", recording, 0, b"different")
        authority.append("editor", recording, 1, raw[midpoint:])
        ident = authority.finish("editor", recording, 2)["id"]
        self.assertEqual(authority.finish("editor", recording, 2)["id"], ident)
        while self.documents.work_once():
            pass
        self.assertEqual(self.documents.view(invalid, True)["status"], "failed")
        view = self.documents.view(ident, True)
        self.assertEqual((view["status"], view["total_units"]), ("review", 1), view["error"])
        part = self.part(ident)
        self.assertIn("polska", part["text"].lower())
        self.assertGreater(part["end"], part["start"])
        self.assertEqual(self.documents.original(ident, True)[0].read_bytes(), raw)
        self.assertEqual(self.documents.audio_file(ident, True).read_bytes()[:4], b"RIFF")
        changed = self.documents.edit("editor", self.command(view["revision"]), ident, part["id"], "Poprawiony tekst")
        self.documents.advance("editor", self.command(changed["revision"]), ident, "publish")
        self.assertEqual(self.documents.fragment(ident, part["id"], False)["text"], "Poprawiony tekst")
