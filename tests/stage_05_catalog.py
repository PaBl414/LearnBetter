import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

from server.catalog import Catalog
from server.database import database
from server.library import Conflict, Library, Missing


class CatalogTests(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.library = Library(Path(temp))
        self.catalog = Catalog(self.library)
        self.actor = "paired-device"

    def operation(self, base=0):
        return {"operation_id": str(uuid4()), "installation_id": self.library.installation_id, "base_revision": base}

    def create(self, title, back=None):
        ident = self.catalog.create(self.actor, self.operation(), title, "", "pl")["id"]
        card = str(uuid4())
        if back:
            with database(self.library.path, write=True) as db:
                db.execute("INSERT INTO card(id,material_id,position,front,back) VALUES (?,?,0,?,?)",
                           (card, ident, "Termin", back))
        return ident, card

    def browse(self, query="", **changes):
        options = dict(query=query, view="active", folder="", tag="", kind="", language="", since="", progress="", sort="recent")
        return self.catalog.browse(**(options | changes))["items"]

    def test_search_rank_and_fragment(self):
        title, _ = self.create("Łódź")
        prefix, _ = self.create("Łódź i okolice")
        content, hit_card = self.create("Miasta", "ŁÓDŹ w Polsce")
        source, fragment = str(uuid4()), str(uuid4())
        with database(self.library.path, write=True) as db:
            db.execute("INSERT INTO media VALUES (?,0,'now')", ("a" * 64,))
            db.execute("INSERT INTO source VALUES (?,?,?,1)", (source, content, "a" * 64))
            db.execute("INSERT INTO source_fragment VALUES (?,?,1,'{}',?)", (fragment, source, "Zażółć gęślą jaźń"))
        result = self.browse("lodz", language="pl")
        self.assertEqual([item["id"] for item in result], [title, prefix, content])
        self.assertEqual(result[-1]["target"], hit_card)
        self.assertEqual(self.browse("gesla")[0]["target"], fragment)

    def test_card_search_paginates_and_highlights_original_text(self):
        material, _ = self.create("Wzory")
        trash, _ = self.create("Ukryty", "ŁÓDŹ")
        folder = self.catalog.structure(self.actor, self.operation(), "folder", "Chemia", None)["id"]
        tag = self.catalog.structure(self.actor, self.operation(), "tag", "Ćwiczenia", None)["id"]
        self.catalog.update(self.actor, self.operation(1), material, "organize", {"folders": [folder], "tags": [tag]})
        self.catalog.update(self.actor, self.operation(1), trash, "trash", {})
        precise = str(uuid4())
        with database(self.library.path, write=True) as db:
            db.executemany("INSERT INTO card(id,material_id,position,front,back) VALUES (?,?,?,?,?)",
                           [(str(uuid4()), material, index, "Pytanie", "ŁÓDŹ " + str(index)) for index in range(4999)]
                           + [(precise, material, 4999, "Łódź i |−3|", "Wzór")])
        query = {"query": "lodz", "view": "active", "folder": folder, "tag": tag, "kind": "",
                 "language": "", "since": "", "progress": "", "literal": False}
        first = self.catalog.card_search(**query, page=0)
        self.assertTrue(first["more"])
        self.assertEqual(len(first["items"]), 24)
        self.assertEqual((first["items"][0]["side"], first["items"][0]["match"]), ("back", "ŁÓDŹ"))
        last = self.catalog.card_search(**query, page=208)
        self.assertFalse(last["more"])
        self.assertEqual(last["items"][-1]["id"], precise)
        exact = self.catalog.card_search(**(query | {"query": "|−3|", "literal": True}), page=0)
        self.assertEqual([item["id"] for item in exact["items"]], [precise])
        self.assertFalse(self.catalog.card_search(**(query | {"query": "|-3|", "literal": True}), page=0)["items"])
        unfiltered = self.catalog.card_search(**(query | {"folder": "", "tag": ""}), page=0)
        self.assertTrue(all(item["material_id"] == material for item in unfiltered["items"]))

    def test_folder_removal_and_session_identity(self):
        material, card = self.create("Zestaw", "Treść")
        a = self.catalog.structure(self.actor, self.operation(), "folder", "A", None)["id"]
        b = self.catalog.structure(self.actor, self.operation(), "course", "B", None)["id"]
        self.catalog.update(self.actor, self.operation(1), material, "organize", {"folders": [a, b]})
        study = self.catalog.study(self.actor, self.operation(), [material, material], a, None)
        self.assertEqual(study["count"], 1)
        self.assertEqual(self.catalog.session(study["id"])["cards"][0]["id"], card)
        self.catalog.structure(self.actor, self.operation(), "folder", None, a)
        self.assertEqual(self.catalog.detail(material)["folders"], [b])
        self.assertEqual(self.browse(folder=b)[0]["id"], material)

    def test_copy_merge_and_lifecycle(self):
        a, card = self.create("Pierwszy", "Znaczenie pierwsze")
        b, _ = self.create("Drugi", "Znaczenie drugie")
        c, _ = self.create("Trzeci", "Znaczenie pierwsze")
        op = self.operation()
        merged = self.catalog.combine(self.actor, op, [a, b, c], "Nowy", False)
        self.assertEqual(self.catalog.combine(self.actor, op, [a, b, c], "Nowy", False), merged)
        cards = self.catalog.detail(merged["id"])["cards"]
        self.assertEqual([item["back"] for item in cards], ["Znaczenie pierwsze", "Znaczenie drugie"])
        self.assertNotEqual(cards[0]["id"], card)
        self.catalog.stars(self.actor, self.operation(), a, [card], True)
        self.assertEqual(self.catalog.detail(a)["cards"][0]["starred"], 1)
        self.assertEqual(cards[0]["starred"], 0)
        self.catalog.update(self.actor, self.operation(1), a, "archive", {})
        with self.assertRaises(Conflict):
            self.catalog.update(self.actor, self.operation(1), a, "pin", {})
        self.assertEqual(self.browse(view="archive")[0]["id"], a)
        self.catalog.update(self.actor, self.operation(2), a, "trash", {})
        with self.assertRaises(Missing):
            self.catalog.study(self.actor, self.operation(), [a], None, None)
        self.assertEqual(self.browse(view="trash")[0]["id"], a)
        self.catalog.update(self.actor, self.operation(3), a, "restore", {})
        self.assertEqual(self.browse(view="archive")[0]["id"], a)
