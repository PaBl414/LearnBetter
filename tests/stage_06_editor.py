from io import BytesIO
from pathlib import Path
import tempfile
import unittest
from uuid import uuid4

from fastapi import FastAPI, HTTPException
from types import SimpleNamespace
from openpyxl import Workbook
from PIL import Image

from server.catalog import Catalog
from server.database import database
from server.editor import Editor, EditorRevisionConflict, SetDraft
from server.editor_routes import CreateTextImport, TextImport, add_editor
from server.library import Conflict, Library, Missing
from server.media import Media
from server.transfer import preview, read_set, set_export, text_export


def example_png():
    output = BytesIO()
    Image.new("RGB", (4, 3), "orange").save(output, "PNG")
    return output.getvalue()


PNG = example_png()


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

    def test_quick_import_preview_and_atomic_creation(self):
        app = FastAPI()

        def device(request, *, edit=False):
            if edit and request.headers.get("x-read-only"):
                raise HTTPException(403)
            return {"account_id": self.actor}

        add_editor(app, self.library, device)
        routes = {route.path: route.endpoint for route in app.routes}
        preview_import = routes["/api/v1/editor/import-text/preview"]
        create_import = routes["/api/v1/editor/import-text/create"]
        request = SimpleNamespace(headers={})
        data = {"text": "1. term | definition\n\nother | answer", "delimiter": "|"}
        before = len(self.library.materials())
        previewed = preview_import(request, TextImport(**data))
        self.assertEqual(previewed["count"], 2)
        self.assertEqual(previewed["rows"][1]["line"], 3)
        self.assertEqual(previewed["delimiter"], "|")
        self.assertEqual(previewed["sample_total"], 2)
        partial = preview_import(request, TextImport(delimiter="|", text='term | "a | b"\nmissing |'))
        self.assertEqual(partial["count"], 1)
        self.assertEqual(partial["sample"][0]["back"], "a | b")
        self.assertEqual(partial["sample"][1]["back"], "")
        self.assertEqual(partial["sample_total"], 2)
        self.assertEqual(len(self.library.materials()), before)
        draft = CreateTextImport(**data, **self.operation(0), title="Quick import")
        with self.assertRaises(HTTPException) as denied:
            create_import(SimpleNamespace(headers={"x-read-only": "1"}), draft)
        self.assertEqual(denied.exception.status_code, 403)
        with self.assertRaises(HTTPException) as invalid:
            create_import(request, draft.model_copy(update={"text": "invalid"}))
        self.assertEqual(invalid.exception.status_code, 422)
        self.assertEqual(len(self.library.materials()), before)
        created = create_import(request, draft)
        self.assertEqual(create_import(request, draft), created)
        self.assertEqual(len(self.library.materials()), before + 1)
        rows = self.editor.read(created["id"])["rows"]
        self.assertEqual([row["front"] for row in rows], ["1. term", "other"])
        large = "\n\n".join(f"{i} | answer" for i in range(5000))
        large_preview = preview_import(request, TextImport(delimiter="|", text=large))
        self.assertEqual(large_preview["count"], 5000)
        self.assertEqual(len(large_preview["sample"]), 5)
        self.assertEqual(large_preview["sample_total"], 5000)
        rejected = preview_import(request, TextImport(delimiter="|", text=large + "\nextra | answer"))
        self.assertEqual(rejected["issues"], [{"kind": "too_many"}])

    def test_conflict_draft_and_stable_card_identity(self):
        card = {"id": str(uuid4()), "front": "Łódź", "back": "Miasto"}
        incomplete = {"id": str(uuid4()), "front": "", "back": "Tylko definicja"}
        self.assertEqual(self.save(card, incomplete)["revision"], 2)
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

    def test_numbered_list_detects_separator_and_preserves_math(self):
        questions = ['1. Co oznacza 3.14? | Przybliżenie π',
                     '2. Ile wynosi |−3|? | |−3| = 3',
                     '3. "Pytanie | z separatorem" | "Odpowiedź z ""cytatem"" | oraz kreską"']
        questions.extend(f"{number}. Pytanie {number} | Odpowiedź {number}" for number in range(4, 51))
        result = preview("\n".join(questions).encode(), "text", delimiter="auto", profile="numbered")
        self.assertEqual(result["delimiter"], "|")
        self.assertEqual(len(result["rows"]), 50)
        self.assertEqual(result["issues"], [])
        self.assertEqual(result["rows"][0]["front_without_number"], "Co oznacza 3.14?")
        self.assertEqual(result["rows"][1]["back"], "|−3| = 3")
        self.assertEqual(result["rows"][2]["front_without_number"], "Pytanie | z separatorem")
        self.assertEqual(result["rows"][2]["back"], 'Odpowiedź z "cytatem" | oraz kreską')

    def test_list_flags_ambiguous_lines_and_preserves_non_list_numbers(self):
        data = """3.14 | π
12.05.2024 | data

dwie | możliwe | kreski
"brak cudzysłowu | odpowiedź
1. Pojedynczy numer | bez serii"""
        result = preview(data.encode(), "text", delimiter="|", profile="numbered")
        self.assertEqual([row["front"] for row in result["rows"]], ["3.14", "12.05.2024", "1. Pojedynczy numer"])
        self.assertTrue(all("front_without_number" not in row for row in result["rows"]))
        self.assertEqual([(issue["line"], issue["kind"]) for issue in result["issues"]], [(4, "ambiguous"), (5, "ambiguous")])
        self.assertTrue(preview(b"a;b,c", "text", delimiter="auto", profile="numbered")["needs_delimiter"])

    def test_numbered_profile_in_workbook_respects_columns(self):
        workbook = Workbook()
        workbook.active.append(["Odpowiedź", "Pytanie"])
        workbook.active.append(["Paryż", "1) Stolica Francji"])
        workbook.active.append(["Warszawa", "2) Stolica Polski"])
        file = BytesIO()
        workbook.save(file)
        actual = preview(file.getvalue(), "xlsx", front=1, back=0, header=True, profile="numbered")
        self.assertEqual([row["front_without_number"] for row in actual["rows"]], ["Stolica Francji", "Stolica Polski"])
        self.assertEqual([row["back"] for row in actual["rows"]], ["Paryż", "Warszawa"])

    def test_import_scan_distinguishes_exact_and_different_answers(self):
        other = self.catalog.create(self.actor, self.operation(0), "Chemia", "", "pl")["id"]
        rows = [{"id": str(uuid4()), "front": front, "back": back} for front, back in (
            ("CO", "1 mg"), ("CO", "−1 mg"), ("Co", "kobalt"),
        )]
        data = SetDraft(title="Chemia", rows=rows).model_dump(mode="json")
        self.editor.save(other, self.actor, self.operation(1), data)
        self.save({"id": str(uuid4()), "front": "CO", "back": "1 g"})
        batch = [{"front": "1. CO", "front_without_number": "CO", "back": "1 mg"},
                 {"front": "CO", "back": "1 g"}, {"front": "co", "back": "kobalt"}]
        matches = self.catalog.import_matches(self.ident, batch)
        self.assertEqual(matches["CO"]["exact"], {"1 mg": {"id": other, "title": "Chemia"}})
        self.assertEqual(set(matches["CO"]["examples"]), {"1 mg", "−1 mg"})
        self.assertNotIn("co", matches)

    def test_updated_answer_preserves_identity_and_earlier_progress(self):
        card = {"id": str(uuid4()), "front": "CO", "back": "pierwsza odpowiedź"}
        self.save(card)
        with database(self.library.path, write=True) as db:
            db.execute("""INSERT INTO study_progress(subject_id,card_id,direction,knowledge_revision,correct_count)
                VALUES('owner',?,'front',1,3)""", (card["id"],))
        self.save({**card, "back": "nowa odpowiedź"}, base=2)
        with self.assertRaises(EditorRevisionConflict):
            self.save({**card, "back": "spóźniona propozycja"}, base=2)
        self.assertEqual(self.editor.read(self.ident)["rows"][0]["id"], card["id"])
        self.assertEqual(self.editor.read(self.ident)["rows"][0]["back"], "nowa odpowiedź")
        with database(self.library.path) as db:
            self.assertEqual(db.execute("SELECT correct_count FROM study_progress WHERE card_id=?",
                                        (card["id"],)).fetchone()[0], 3)

    def test_image_upload_applies_exif_orientation_and_removes_location(self):
        source = BytesIO()
        metadata = Image.Exif()
        metadata[274] = 6
        metadata[34853] = {1: "N", 2: (51.0, 0.0, 0.0)}
        Image.new("RGB", (36, 20), "red").save(source, "JPEG", exif=metadata)
        media = Media(self.library)
        digest = media.upload(self.ident, source.getvalue(), "image")
        path, mime = media.access(digest, edit=True)
        self.assertEqual(mime, "image/jpeg")
        with Image.open(BytesIO(path.read_bytes())) as image:
            self.assertEqual(image.size, (20, 36))
            self.assertFalse(image.getexif())
        with self.assertRaises(ValueError):
            media.upload(self.ident, source.getvalue()[:60], "image")
        self.assertEqual(media.gallery("image"), [digest])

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
        self.assertEqual(self.editor.save(copied, self.actor, self.operation(1), draft.model_dump(mode="json"))["revision"], 2)


if __name__ == "__main__":
    unittest.main()
