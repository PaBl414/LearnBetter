from io import BytesIO
from pathlib import Path
import tempfile
import unittest
from uuid import uuid4
from zipfile import ZipFile
from zlib import compress

from server.backup import make_backup, restore_backup
from server.catalog import Catalog
from server.database import database
from server.document_read import CONTENT_TYPE, DocumentError
from server.documents import Documents
from server.library import Conflict, Library, Missing


OFFICE_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
PACKAGE_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
P = "http://schemas.openxmlformats.org/presentationml/2006/main"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"


def office(kind, *, dtd=False, macro=False):
    main = "word/document.xml" if kind == "docx" else "ppt/presentation.xml"
    overrides = f'<Override PartName="/{main}" ContentType="{CONTENT_TYPE[kind]}"/>'
    rels = f'<Relationships xmlns="{PACKAGE_REL}"><Relationship Id="main" Type="{OFFICE_REL}officeDocument" Target="{main}"/></Relationships>'
    output = BytesIO()
    with ZipFile(output, "w") as archive:
        archive.writestr("[Content_Types].xml",
                         f'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">{overrides}</Types>')
        archive.writestr("_rels/.rels", rels)
        if kind == "docx":
            prefix = '<!DOCTYPE w:document [<!ENTITY nombre "nie odczytuj">]>' if dtd else ""
            archive.writestr(main, prefix + f'<w:document xmlns:w="{W}"><w:body>'
                             '<w:p><w:r><w:t>Powtórka z biologii</w:t></w:r></w:p>'
                             '<w:tbl><w:tr><w:tc><w:p><w:r><w:t>Jądro komórkowe</w:t></w:r></w:p></w:tc></w:tr></w:tbl>'
                             '</w:body></w:document>')
            if macro:
                archive.writestr("word/vbaProject.bin", b"fixture")
        else:
            archive.writestr(main, f'<p:presentation xmlns:p="{P}" xmlns:r="{OFFICE_REL[:-1]}">'
                             '<p:sldIdLst><p:sldId id="200" r:id="second"/><p:sldId id="201" r:id="first"/></p:sldIdLst></p:presentation>')
            archive.writestr("ppt/_rels/presentation.xml.rels", f'<Relationships xmlns="{PACKAGE_REL}">'
                             f'<Relationship Id="first" Type="{OFFICE_REL}slide" Target="slides/slide1.xml"/>'
                             f'<Relationship Id="second" Type="{OFFICE_REL}slide" Target="slides/slide2.xml"/>'
                             f'<Relationship Id="outside" Type="{OFFICE_REL}hyperlink" TargetMode="External" Target="https://example.invalid/"/>'
                             '</Relationships>')
            for index in (1, 2):
                archive.writestr(f"ppt/slides/slide{index}.xml",
                                 f'<p:sld xmlns:p="{P}" xmlns:a="{A}"><p:cSld><p:spTree><p:sp>'
                                 f'<p:txBody><a:p><a:r><a:t>Slajd {index} · światło</a:t></a:r></a:p></p:txBody>'
                                 '</p:sp></p:spTree></p:cSld></p:sld>')
    return output.getvalue()


def mixed_pdf(scan=None):
    def stream(data, options=b""):
        return b"<< /Length %d %s >>\nstream\n" % (len(data), options) + data + b"\nendstream"
    if scan is None:
        width, height, pixels = 8, 8, bytes(range(64))
    else:
        width, height = scan.size
        pixels = scan.convert("L").tobytes()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R 4 0 R] /Count 2 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 220 220] /Contents 5 0 R /Resources << /Font << /F1 7 0 R >> >> >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 220 220] /Contents 6 0 R /Resources << /XObject << /Scan 8 0 R >> >> >>",
        stream(b"BT /F1 18 Tf 20 180 Td (Cell core) Tj ET"),
        stream(b"q 180 0 0 180 20 20 cm /Scan Do Q"),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        stream(compress(pixels), b"/Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace /DeviceGray /BitsPerComponent 8 /Filter /FlateDecode" % (width, height)),
    ]
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = []
    for index, value in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf += b"%d 0 obj\n" % index + value + b"\nendobj\n"
    start = len(pdf)
    pdf += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    for offset in offsets:
        pdf += b"%010d 00000 n \n" % offset
    pdf += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, start)
    return bytes(pdf)


class DocumentTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.library = Library(self.root)
        self.engine = Documents(self.library)

    def command(self, revision=0):
        return {"operation_id": str(uuid4()), "base_revision": revision, "installation_id": self.library.installation_id}

    def upload(self, name, data, command=None):
        return self.engine.upload("editor", command or self.command(), name, BytesIO(data))["id"]

    def drain(self):
        for _ in range(12):
            if not self.engine.work_once():
                return
        self.fail("Queue did not settle")

    def test_document_search_unicode_offsets_and_review(self):
        ident = self.upload("Tekst.txt", "😀 Łódź i Łódź".encode())
        self.drain()
        data = self.engine.view(ident, True)
        hits = self.engine.search(ident, True, "Łódź", 1)
        self.assertEqual(hits["total"], 2)
        hit = hits["items"][0]
        self.assertEqual((hit["start"], hit["end"]), (2, 6))
        self.engine.edit("editor", self.command(data["revision"]), ident, hit["id"], "Łódź", reviewed=True)
        self.assertTrue(self.engine.fragment(ident, hit["id"], True)["reviewed"])
        self.assertEqual(self.engine.search(ident, True, "Łódź", 1)["total"], 1)

    def test_pdf_detects_scan_renders_original_and_resumes_after_restart(self):
        payload = mixed_pdf()
        ident = self.upload("Mieszany.pdf", payload)
        self.engine.work_once()
        partial = self.engine.view(ident, True)
        self.assertEqual((partial["status"], partial["next_unit"], partial["total_units"]), ("working", 1, 2))
        first = partial["parts"][0]["id"]
        self.assertEqual(self.engine.fragment(ident, first, True)["text"], "Cell core")
        with database(self.library.path, write=True) as db:
            db.execute("UPDATE document_import SET worker='stale-process'")
        self.engine = Documents(Library(self.root))
        self.engine.recover()
        self.drain()
        ready = self.engine.view(ident, True)
        self.assertEqual((ready["status"], ready["next_unit"]), ("review", 2))
        self.assertEqual([part["unit"] for part in ready["parts"]], [0, 1])
        self.assertEqual(ready["parts"][0]["id"], first)
        self.assertIn("no_text", ready["parts"][1]["flags"])
        self.assertIn("visual", ready["parts"][1]["flags"])
        scan = ready["parts"][1]["id"]
        self.assertEqual(self.engine.fragment(ident, scan, True)["text"], "")
        self.assertTrue(self.engine.preview(ident, 1, True).startswith(b"\x89PNG\r\n\x1a\n"))
        path, name = self.engine.original(ident, True)
        self.assertEqual((path.read_bytes(), name), (payload, "Mieszany.pdf"))

    def test_open_xml_order_cancellation_and_no_duplicate_fragments(self):
        ident = self.upload("Powtórka.PPTX", office("pptx"))
        self.engine.work_once()
        partial = self.engine.view(ident, True)
        cancel = self.engine.advance("editor", self.command(1), ident, "cancel")
        self.assertEqual(cancel["status"], "canceled")
        self.assertFalse(self.engine.work_once())
        self.engine.advance("editor", self.command(cancel["revision"]), ident, "resume")
        self.drain()
        ready = self.engine.view(ident, True)
        self.assertEqual(ready["status"], "review")
        self.assertEqual(ready["parts"][0]["id"], partial["parts"][0]["id"])
        self.assertEqual([self.engine.fragment(ident, row["id"], True)["text"] for row in ready["parts"]],
                         ["Slajd 2 · światło", "Slajd 1 · światło"])

    def test_edit_publish_and_create_cards_with_provenance(self):
        payload = "# Genetyka\nWariant danego genu.".encode()
        command = self.command()
        ident = self.upload("Powtórka.md", payload, command)
        self.assertEqual(self.upload("Powtórka.md", payload, command), ident)
        self.drain()
        review = self.engine.view(ident, True)
        fragment = review["parts"][0]["id"]
        with self.assertRaises(Missing):
            self.engine.fragment(ident, fragment, False)
        with self.assertRaises(Missing):
            Catalog(self.library).detail(ident, editor=False)
        self.assertEqual(self.library.materials(), [])
        changed = self.engine.edit("editor", self.command(review["revision"]), ident, fragment, "Allel\nWariant genu")
        with self.assertRaises(Conflict):
            self.engine.edit("editor", self.command(review["revision"]), ident, fragment, "Nie nadpisuj")
        result = self.engine.cards("editor", self.command(changed["revision"]), ident, "Z dokumentu",
                                   [{"front": "Allel", "back": "Wariant genu", "sources": [fragment]}])
        published = self.engine.advance("editor", self.command(changed["revision"]), ident, "publish")
        self.assertEqual(published["status"], "published")
        page = self.engine.fragment(ident, fragment, False)
        self.assertEqual((page["original_text"], page["text"]), (payload.decode(), "Allel\nWariant genu"))
        card = self.library.material(result["id"])["cards"][0]
        self.assertEqual((card["front"], card["back"]), ("Allel", "Wariant genu"))
        with database(self.library.path) as db:
            self.assertEqual(db.execute("SELECT fragment_id FROM card_source WHERE card_id=?", (card["id"],)).fetchone()[0], fragment)
        hits = Catalog(self.library).browse("wariant genu", "active", "", "", "document", "", "", "", "recent")["items"]
        self.assertEqual((hits[0]["id"], hits[0]["target"]), (ident, fragment))
        saved = self.root / "documents.zip"
        make_backup(self.library, saved)
        restored = self.root / "restored"
        restore_backup(saved, restored)
        path, _ = Documents(Library(restored)).original(ident, False)
        self.assertEqual(path.read_bytes(), payload)

    def test_corrupt_mismatched_and_macro_files_do_not_block_docx_or_text(self):
        with self.assertRaises(DocumentError):
            self.upload("fałszywy.pdf", b"not a pdf")
        with self.assertRaises(DocumentError):
            self.upload("binarny.txt", b"plain\x00")
        invalid = [self.upload("uszkodzony.pdf", b"%PDF-1.7\ntruncated"),
                   self.upload("nie-ten-format.pptx", office("docx")),
                   self.upload("makro.docx", office("docx", macro=True)),
                   self.upload("dtd.docx", office("docx", dtd=True))]
        correct = self.upload("Lekcja.docx", office("docx"))
        text = self.upload("Notatki.txt", "Zażółć gęślą jaźń".encode("utf-16"))
        self.drain()
        for ident in invalid:
            item = self.engine.view(ident, True)
            self.assertEqual(item["status"], "failed")
            self.assertTrue(item["error"])
        docx = self.engine.view(correct, True)
        self.assertEqual(docx["status"], "review")
        self.assertEqual(self.engine.fragment(correct, docx["parts"][0]["id"], True)["text"],
                         "Powtórka z biologii\nJądro komórkowe")
        self.assertIn("visual", docx["parts"][0]["flags"])
        txt = self.engine.view(text, True)
        self.assertEqual(self.engine.fragment(text, txt["parts"][0]["id"], True)["text"], "Zażółć gęślą jaźń")
