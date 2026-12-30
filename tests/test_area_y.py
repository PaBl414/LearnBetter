"""Acceptance cases for image recall and its separate progress."""

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from server import account_transfer
from server.backup import DATABASE_FILE
from server.catalog import Catalog
from server.database import database, forget_private_database, register_private_database
from server.editor import Editor, SetDraft
from server.image_geometry import valid_region
from server.image_recall import ImageRecall, ImageRecallChanged
from server.library import Conflict, Library, Missing
from server.progress import ProgressReport
from server.progress_resets import Resets
from server.quota import install, totals
from tests.image_recall_fixture import command, seed_map


class ImageRecallTests(TestCase):
    def library_at(self, secret):
        root = Path(self.enterContext(TemporaryDirectory()))
        register_private_database(root / DATABASE_FILE, secret * 32)
        self.addCleanup(forget_private_database, root / DATABASE_FILE)
        return Library(root, media_secret=secret * 32)

    def setUp(self):
        self.library = self.library_at(b"a")
        with database(self.library.path, write=True) as db:
            install(db)
        self.deck = Catalog(self.library).create("author", command(self.library), "Test map", "", None)["id"]
        self.card, self.digest, self.regions = seed_map(self.library, self.deck)
        self.labels = {region["id"]: region["label"] for region in self.regions}
        self.by_definition = {region["definition"]: region for region in self.regions}
        self.recall = ImageRecall(self.library)
        self.device = "test-login"

    def spec(self, mode="name", **fields):
        return {"card_id": self.card, "side": "front", "mode": mode, "frame": "crop",
                "selection": "all", "region_ids": None, "count": None, "diacritics": True} | fields

    def start(self, spec):
        preview = self.recall.preview(spec)
        return self.recall.start(self.device, command(self.library), spec, preview["token"])["id"]

    def move(self, ident, view, action, values=None, device=None):
        return self.recall.change(ident, device or self.device, command(self.library, view["revision"]), action, values or {})

    def view(self, ident):
        return self.recall.view(ident, self.device)

    def edit(self, transform):
        editor = Editor(self.library)
        draft = editor.read(self.deck)
        version = draft.pop("revision")
        draft.pop("saved_at")
        transform(draft["rows"][0]["options"]["media"]["front"])
        return editor.save(self.deck, "author", command(self.library, version), SetDraft.model_validate(draft).model_dump(mode="json"))

    def test_three_modes_retry_spacing_and_separate_results(self):
        for mode in ("name", "locate", "description"):
            with self.subTest(mode=mode):
                ident = self.start(self.spec(mode, count=10))
                first = 0
                first_failed = []
                retries = 0
                while (view := self.view(ident))["status"] == "active":
                    if view["phase"] != "question":
                        self.move(ident, view, "next")
                        continue
                    question = view["question"]
                    if mode == "name":
                        target = question["active"]
                        self.assertNotIn(self.labels[target], json.dumps(view, ensure_ascii=False))
                        self.assertTrue(all(region["mask"] for region in view["geometry"]))
                    elif mode == "locate":
                        self.assertIsNone(question["active"])
                        self.assertIsNone(question["number"])
                        target = next(key for key, label in self.labels.items() if label == question["prompt"])
                    else:
                        self.assertNotIn("image", view)
                        self.assertNotIn("geometry", view)
                        target = self.by_definition[question["prompt"]]["id"]
                    if not view["retry"]:
                        first += 1
                        if first in (1, 4, 10):
                            first_failed.append(target)
                    else:
                        retries += 1
                        self.assertGreaterEqual(first, 3)
                    fail = (not view["retry"] and target in first_failed) or (view["retry"] and retries == 3)
                    reply = {"forgot": True} if fail else {"choice": target} if mode == "locate" else {"text": self.labels[target]}
                    self.move(ident, view, "answer", {"step": view["step"]} | reply)
                self.assertEqual(view["totals"], {"first_total": 10, "first_hits": 7,
                    "retry_total": 3, "retry_hits": 2, "needs_work": 3})
                self.assertEqual(view["step"], 13)
                difficult = self.recall.preview(self.spec(mode, selection="difficult"))
                self.assertEqual(difficult["selected_count"], 3)
        self.assertEqual(self.recall.card_summary(self.card, "front"), {"name": 3, "locate": 3, "description": 3})
        with database(self.library.path) as db:
            for table in ("attempt", "session", "flashcard_schedule", "progress_reset"):
                self.assertEqual(db.execute(f"SELECT count(*) FROM {table}").fetchone()[0], 0)

    def test_help_replayed_command_takeover_and_stale_media(self):
        spec = self.spec("locate")
        ident = self.start(spec)
        self.assertEqual(ident, self.start(spec))
        original = self.view(ident)
        self.move(ident, original, "hint")
        hinted = self.view(ident)
        self.assertEqual(len(hinted["question"]["choices"]), 2)
        self.assertTrue(hinted["question"]["help_used"])
        target = next(region["id"] for region in self.regions if region["label"] == hinted["question"]["prompt"])
        body = {"step": hinted["step"], "choice": target}
        envelope = command(self.library, hinted["revision"])
        first = self.recall.change(ident, self.device, envelope, "answer", body)
        self.assertEqual(first, self.recall.change(ident, self.device, envelope, "answer", body))
        feedback = self.view(ident)
        self.assertEqual(feedback["feedback"]["label"], self.labels[target])
        self.assertEqual(feedback["totals"]["first_hits"], 0)
        activity = ProgressReport(self.library)
        activity.ping("owner", "untrusted-stream", ident, "second-login")
        activity.ping("owner", "first-stream", ident, self.device)
        self.move(ident, feedback, "takeover", device="second-login")
        activity.ping("owner", "former-stream", ident, self.device)
        activity.ping("owner", "second-stream", ident, "second-login")
        latest = self.view(ident)
        self.assertFalse(latest["leading"])
        with self.assertRaises(ImageRecallChanged):
            self.move(ident, latest, "next")
        # A change in an additional choice invalidates the round and persists the stale flag.
        self.edit(lambda media: media["regions"][0].update(label="Different park"))
        self.assertEqual(self.view(ident)["status"], "stale")
        with database(self.library.path) as db:
            self.assertEqual(db.execute("SELECT status FROM image_recall_session").fetchone()[0], "active")
        self.assertEqual(self.move(ident, latest, "next", device="second-login"), {"stale": True})
        with database(self.library.path) as db:
            self.assertEqual(db.execute("SELECT status FROM image_recall_session").fetchone()[0], "stale")
            self.assertEqual(db.execute("SELECT sum(attempts) FROM image_recall_state").fetchone()[0], 1)
            self.assertCountEqual([row[0] for row in db.execute("SELECT stream FROM progress_activity")],
                                  ["first-stream", "second-stream"])

    def test_reset_undo_mode_versions_and_archive(self):
        region = self.regions[0]
        ident = self.start(self.spec("name", region_ids=[region["id"]], diacritics=False))
        view = self.view(ident)
        self.move(ident, view, "answer", {"step": view["step"], "text": "Zolty park"})
        self.assertTrue(self.view(ident)["feedback"]["correct"])
        reset = {"kind": "image_recall", "filters": {"set_id": self.deck}, "session": None}
        resets = Resets(self.library)
        with self.assertRaises(Conflict):
            resets.preview(reset)
        self.move(ident, self.view(ident), "next")
        preview = resets.preview(reset)
        self.assertEqual((preview["regions"], preview["affected"]), (1, 1))
        saved = resets.apply("author", command(self.library), reset, preview["token"])
        self.assertEqual(resets.preview(reset)["affected"], 0)
        point = resets.undo_points()[0]["id"]
        resets.undo("author", command(self.library), point, resets.undo_preview(point)["token"])
        self.assertEqual(resets.preview(reset)["affected"], 1)
        self.assertTrue(saved)

        open_round = self.start(self.spec("description"))
        password = "test image archive"
        archive = account_transfer.export_library(self.library, password)
        target = self.library_at(b"b")
        account_transfer.import_library(target, archive, password)
        imported = ImageRecall(target)
        self.assertFalse(imported.view(open_round, self.device)["leading"])
        self.assertEqual(imported.view(open_round, self.device)["status"], "active")
        self.assertTrue(target.media_path(self.digest).is_file())
        with database(target.path) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM image_recall_state").fetchone()[0], 1)
        with self.assertRaises(Missing):
            ImageRecall(self.library_at(b"c")).view(open_round, self.device)

        self.move(open_round, self.view(open_round), "finish")
        preview = resets.preview(reset)
        resets.apply("author", command(self.library), reset, preview["token"])
        point = resets.undo_points()[0]["id"]
        self.edit(lambda media: media["regions"][0].update(label="Inna nazwa"))
        with self.assertRaises(Conflict):
            resets.undo_preview(point)

    def test_original_file_reused_and_finished_rounds_expire(self):
        stamp = datetime(2026, 12, 4, 12, tzinfo=timezone.utc)
        self.recall = ImageRecall(self.library, clock=lambda: stamp)
        region = self.regions[0]
        original = self.library.media_path(self.digest).read_bytes()
        with database(self.library.path) as db:
            bytes_before = totals(db)["media"]
        for _ in range(20):
            ident = self.start(self.spec(region_ids=[region["id"]]))
            view = self.view(ident)
            self.move(ident, view, "answer", {"step": view["step"], "text": region["label"]})
            self.move(ident, self.view(ident), "next")
        self.assertEqual(self.library.media_path(self.digest).read_bytes(), original)
        with database(self.library.path) as db:
            self.assertEqual([row[0] for row in db.execute("SELECT digest FROM media")], [self.digest])
            self.assertEqual(totals(db)["media"], bytes_before)
        self.recall.clock = lambda: stamp + timedelta(days=8)
        self.recall.clean()
        with database(self.library.path) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM image_recall_session").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT attempts, streak FROM image_recall_state").fetchone()[:], (20, 20))

    def test_flaws_and_changed_invalid_geometry(self):
        bad_deck = Catalog(self.library).create("author", command(self.library), "Flawed map", "", None)["id"]
        card, _, _ = seed_map(self.library, bad_deck, count=12, flaws=True, tall=True)
        preview = self.recall.preview(self.spec("locate", card_id=card))
        self.assertEqual(preview["reason_counts"], {"empty_label": 1, "duplicate_label": 2, "outside_frame": 1})
        self.assertEqual(self.recall.preview(self.spec("locate", card_id=card, frame="full"))["eligible_count"], 9)
        with self.assertRaises(Conflict):
            self.edit(lambda media: media["regions"][0].update(shape="polygon", points=[[0, 0], [1, 0], [0, 1], [1, 1]]))
        self.assertFalse(valid_region("polygon", [[0, 0], [1, 0], [0, 1], [1, 1]]))
        self.assertTrue(valid_region("polygon", [[0, 0], [1, 0], [.5, .5], [1, 1], [0, 1]]))

    def test_removed_attachment_stales_round_without_counting_a_miss(self):
        ident = self.start(self.spec())
        before = self.view(ident)
        self.library.media_path(self.digest).path.unlink()
        self.assertEqual(self.view(ident)["status"], "stale")
        self.assertEqual(self.move(ident, before, "answer", {"step": before["step"], "forgot": True}), {"stale": True})
        with database(self.library.path) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM image_recall_state").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT status FROM image_recall_session").fetchone()[0], "stale")
