"""Regression cases for daily study, mistake ranges and catalog batches."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from server.catalog import Catalog
from server.database import database, now
from server.flashcards import Flashcards
from server.library import Conflict, Library
from server.study_coach import agenda, latest_activity, mistakes, practice_queue


class StudyRoadmapTests(unittest.TestCase):
    def setUp(self):
        self.library = Library(Path(self.enterContext(TemporaryDirectory())))
        self.catalog = Catalog(self.library)
        self.actor = "owner"
        self.instant = datetime.now(timezone.utc)

    def command(self):
        return {"operation_id": str(uuid4()), "installation_id": self.library.installation_id,
                "base_revision": 0}

    def create(self, title):
        return self.catalog.create(self.actor, self.command(), title, "", "")["id"]

    def browse(self, page):
        return self.catalog.browse("", "active", "", "", "", "", "", "", "title", page)

    def test_pagination_view_and_atomic_tags(self):
        ids = [self.create(f"Set {index:02}") for index in range(61)]
        pages = [self.browse(page) for page in (1, 2, 3)]
        self.assertEqual([len(page["items"]) for page in pages], [30, 30, 1])
        self.assertEqual([page["total"] for page in pages], [61, 61, 61])
        self.assertEqual([item["id"] for page in pages for item in page["items"]], ids)
        tag = self.catalog.structure(self.actor, self.command(), "tag", "English", None)["id"]
        rows = [{"id": ids[0], "revision": 1}, {"id": ids[-1], "revision": 99}]
        with self.assertRaises(Conflict):
            self.catalog.bulk_tags(self.actor, self.command(), rows, [tag], [])
        self.assertEqual(self.catalog.detail(ids[0])["tags"], [])
        rows[-1]["revision"] = 1
        command = self.command()
        self.catalog.bulk_tags(self.actor, command, rows, [tag], [])
        self.catalog.bulk_tags(self.actor, command, rows, [tag], [])
        self.assertEqual(self.catalog.detail(ids[0])["tags"], [tag])
        self.catalog.save_view(self.actor, self.command(), "English", {"tag": tag}, None)
        self.assertEqual(self.catalog.saved_views()[0]["filters"], {"tag": tag})

    def test_full_mistakes_partitions_and_cache(self):
        deck = self.create("Mistakes")
        cards = [str(uuid4()) for _ in range(237)]
        with database(self.library.path, write=True) as db:
            db.executemany("INSERT INTO card(id,material_id,position,front,back) VALUES (?,?,?,?,?)",
                           [(ident, deck, i, f"Term {i}", f"Answer {i}") for i, ident in enumerate(cards)])
        evidence = [(ident, 1, "front", "questions", self.instant.isoformat(), False, "wrong", "right")
                    for ident in cards]
        prepared = [(item, "session", True, True, {"helped":False,"corrected":False}) for item in evidence]
        with patch("server.study_coach.attempt_evidence", side_effect=lambda db: iter(prepared)):
            with database(self.library.path, snapshot=True) as db:
                page = mistakes(db, self.instant, listing="errors", page=10, status="open")
                self.assertEqual((page["total"], len(page["items"])), (237, 12))
            result = practice_queue(self.library, self.actor, self.command(), deck, "errors", "open", "front")
        engine = Flashcards(self.library)
        counts = []
        origin, replace = result["origin"], None
        while origin:
            ident = engine.start(self.actor, self.command(), {"mode":"browse", "set_id":None,
                "origin":origin, "replace":replace, "selected":None, "answer_side":"front", "seed":1})["id"]
            state = engine.view(ident, self.actor)
            counts.append(state["total"])
            origin, replace = state["scope"]["batch"]["next"], ident
        self.assertEqual(counts, [100, 100, 37])
        with database(self.library.path, snapshot=True) as db:
            with patch("server.study_coach.graded_evidence", return_value=iter(evidence)) as call:
                self.assertEqual(len(latest_activity(db, self.library)), 237)
                self.assertEqual(len(latest_activity(db, self.library)), 237)
                call.assert_called_once()

    def test_recent_excludes_archived_and_limits_results(self):
        ids = [self.create(f"Deck {index}") for index in range(7)]
        with database(self.library.path, write=True) as db:
            db.execute("UPDATE material SET archived_at=? WHERE id=?", (now(), ids[0]))
        result = self.library.recent_materials()
        self.assertEqual(len(result), 5)
        self.assertNotIn(ids[0], [item["id"] for item in result])

