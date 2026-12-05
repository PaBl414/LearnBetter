from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

from server.backup import make_backup, restore_backup
from server.database import database
from server.flashcards import Flashcards
from server.library import Conflict, Library, Missing, encode
from server.offline import Offline
from server.review_scheduler import utc_now


class OfflineTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.library = Library(root)
        self.offline = Offline(self.library)
        self.set = self.library.seed_demo("owner", self.command())["id"]

    def command(self):
        return {"operation_id": str(uuid4()), "base_revision": 0, "installation_id": self.library.installation_id}

    def pack(self, actor="device"):
        ident = self.offline.download(actor, self.command(), self.set)["id"]
        return self.offline.descriptor(actor, ident)

    def test_exactly_thirty_attempts_after_replayed_batches(self):
        pack = self.pack()
        key, question = next((key, value) for key, value in pack["questions"].items() if key.startswith("choice:"))
        events = [{"id": str(uuid4()), "sequence": sequence, "elapsed": sequence, "kind": "answer", "question": key,
                   "answer": question["key"]} for sequence in range(1, 31)]
        for _ in range(2):
            self.offline.sync("device", pack["id"], pack["generation"], events[:20])
            self.offline.sync("device", pack["id"], pack["generation"], events[20:])
        with database(self.library.path) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM offline_event").fetchone()[0], 30)
            self.assertEqual(db.execute("SELECT count(*) FROM attempt WHERE session_id=?", (pack["id"],)).fetchone()[0], 30)
        with self.assertRaises(Missing):
            self.offline.descriptor("unpaired", pack["id"])
        self.assertEqual(self.offline.handshake("device", pack["id"])["next"], 31)

    def test_reservations_competing_rating_and_restored_generation(self):
        pack = self.pack()
        card = pack["cards"][0]
        self.assertIn(card["id"], pack["reserved"])
        self.assertNotIn(card["id"], self.pack("other")["reserved"])
        fresh = {"card": card["id"], "elapsed": 0, "id": str(uuid4()), "sequence": 1, "kind": "rating", "rating": 3}
        result = self.offline.sync("device", pack["id"], pack["generation"], [fresh])["items"]
        self.assertEqual(result[0]["status"], "recorded")
        # Another session changes the schedule established by the first offline review.
        with database(self.library.path, write=True) as db:
            schedule = dict(db.execute("SELECT * FROM flashcard_schedule WHERE card_id=?", (card["id"],)).fetchone())
            Flashcards.save_memory(db, card["id"], card["knowledge_revision"], schedule | {"due_at": utc_now().isoformat()})
        twice = fresh | {"id": str(uuid4()), "sequence": 2, "rating": 4}
        self.assertEqual(self.offline.sync("device", pack["id"], pack["generation"], [twice])["items"][0]["status"], "conflict")
        self.assertEqual(self.offline.resolve("device", pack["id"], twice["id"], "offline")["status"], "kept-offline")
        with database(self.library.path, write=True) as db:
            db.execute("UPDATE material SET revision=revision+1 WHERE id=?", (self.set,))
            db.execute("UPDATE card SET knowledge_revision=knowledge_revision+1 WHERE id=?", (card["id"],))
        draft = fresh | {"kind": "draft", "id": str(uuid4()), "sequence": 3,
                         "draft": {"front": "Propozycja", "back": "Stara wersja"}}
        self.assertEqual(self.offline.sync("device", pack["id"], pack["generation"], [draft])["items"][0]["status"], "changed")
        archive = self.library.root / "backup.zip"
        make_backup(self.library, archive)
        destination = self.library.root / "restored"
        restore_backup(archive, destination)
        restored = Offline(Library(destination))
        self.assertNotEqual(restored.handshake("device", pack["id"])["generation"], pack["generation"])
        with self.assertRaises(Conflict):
            restored.sync("device", pack["id"], pack["generation"], [])
