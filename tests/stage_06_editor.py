import base64
from io import BytesIO
from pathlib import Path
import tempfile
import unittest
from uuid import uuid4

from openpyxl import Workbook

from server.catalog import Catalog
from server.database import database
from server.editor import Editor, SetDraft
from server.library import Conflict, Library, Missing
from server.media import Media
from server.transfer import preview, read_set, set_export, text_export


PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Y9ZQmcAAAAASUVORK5CYII=")


class EditorTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.library = Library(Path(directory))
        self.actor = "paired-device"
        self.catalog = Catalog(self.library)
        self.ident = self.catalog.create(self.actor, self.operation(0), "Żółty", "Opis", "pl")["id"]
        self.editor = Editor(self.library)

    def operation(self, base):
        return {"operation_id": str(uuid4()), "installation_id": self.library.installation_id, "base_revision": base}

    def save(self, *rows, base=1):
        content = SetDraft(title="Zestaw", description="", language="pl", rows=rows).model_dump(mode="json")
        return self.editor.save(self.ident, self.actor, self.operation(base), content)

    def test_conflict_draft_and_stable_card_identity(self):
        card = {"id": str(uuid4()), "front": "Łódź", "back": "Miasto"}
        incomplete = {"id": str(uuid4()), "front": "", "back": "Tylko definicja"}
        self.assertEqual(self.save(card, incomplete), {"revision": 2})
        self.assertEqual(len(self.editor.read(self.ident)["rows"]), 2)
        self.assertEqual(len(self.catalog.detail(self.ident)["cards"]), 1)
        with self.assertRaises(Conflict):
            self.save({**card, "back": "Konflikt"})
        self.catalog.stars(self.actor, self.operation(2), self.ident, [card["id"]], True)
        version = 2
        for _ in range(65):
            version = self.save({**card, "back": ""}, base=version)["revision"]
        self.assertEqual(self.catalog.detail(self.ident)["cards"], [])
        self.save(card, base=version)
        saved = self.catalog.detail(self.ident)["cards"][0]
        self.assertEqual(saved["id"], card["id"])
        self.assertTrue(saved["starred"])
        with database(self.library.path) as db:
            self.assertEqual(db.execute("SELECT knowledge_revision FROM card WHERE id=?", (card["id"],)).fetchone()[0], 1)

    def test_thousand_delimited_rows_and_text_roundtrip(self):
        expected = [{"front": f'Pojęcie {index}, "Łódź"', "back": "" if index % 20 == 0 else "pierwsza\ndwa"}
                    for index in range(1000)]
        result = preview(text_export(expected, ","), "text", delimiter=",")
        self.assertEqual([{key: row[key] for key in ("front", "back")} for row in result["rows"]], expected)
        self.assertEqual(len(result["issues"]), 50)
        self.assertEqual(preview('a;"z##y"##c;d'.encode(), "text", delimiter=";", records="##")["rows"][0]["back"], "z##y")

    def test_worksheet_mapping_and_header(self):
        workbook = Workbook()
        workbook.active.title = "Inny"
        other = workbook.create_sheet("Nauka")
        other.append(["Definicja", "Uwagi", "Pojęcie"])
        other.append(["Odpowiedź", 25, "Pytanie"])
        file = BytesIO()
        workbook.save(file)
        actual = preview(file.getvalue(), "xlsx", sheet="Nauka", front=2, back=0, header=True)
        self.assertEqual(actual["sheets"], ["Inny", "Nauka"])
        self.assertEqual(actual["rows"], [{"line": 2, "front": "Pytanie", "back": "Odpowiedź"}])

    def test_portable_package_carries_regions_and_visual_media(self):
        media = Media(self.library)
        digest = media.upload(self.ident, PNG, "image")
        with self.assertRaises(Missing):
            media.access(digest, edit=False)
        row = {"id": str(uuid4()), "front": "**Pojęcie**", "back": "Definicja", "options": {
            "media": {"back": {"image": digest, "alt": "Tekst autora", "crop": [0.1, 0.1, 0.8, 0.9],
              "regions": [{"id": str(uuid4()), "shape": "rect", "points": [(0.2, 0.25), (0.7, 0.5)],
                           "label": "Schemat", "definition": "Obszar badany"}]}}}}
        self.save(row)
        path, mime = media.access(digest, edit=False)
        self.assertEqual((path.read_bytes(), mime), (PNG, "image/png"))
        content = self.editor.read(self.ident)
        restored, files = read_set(set_export(self.library, content))
        self.assertEqual(restored["rows"], content["rows"])
        self.assertEqual(files[digest], ("image", PNG))
        copied = self.catalog.combine(self.actor, self.operation(0), [self.ident], "Kopia", True)["id"]
        new_set = self.editor.read(copied)
        draft = SetDraft.model_validate({key: new_set[key] for key in ("title", "description", "language", "rows")})
        self.assertEqual(self.editor.save(copied, self.actor, self.operation(1), draft.model_dump(mode="json")), {"revision": 2})


if __name__ == "__main__":
    unittest.main()
