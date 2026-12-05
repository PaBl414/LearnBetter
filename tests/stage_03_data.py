"""Exercise crash recovery, idempotency, upgrade backups and verified restore."""

from hashlib import sha256
from io import BytesIO
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from uuid import uuid4
from zipfile import ZipFile

from server.backup import make_backup, restore_backup
from server.database import CURRENT_REVISION, database, migrate, now, revision
from server.library import Conflict, Library


def command(library, base=0):
    return {"operation_id": str(uuid4()), "installation_id": library.installation_id, "base_revision": base}


class DataTests(unittest.TestCase):
    def setUp(self):
        self.temp = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(self.temp) / "library"

    def test_backup_manifest_and_restore(self):
        library = Library(self.root)
        material = library.seed_demo("owner", command(library))["id"]
        payload = b"sample durable media"
        digest = library.attach_media(BytesIO(payload), material, "image")
        self.assertEqual(digest, sha256(payload).hexdigest())
        self.assertEqual(library.attach_media(BytesIO(payload), material, "image"), digest)
        with database(library.path) as db:
            self.assertEqual(db.execute("PRAGMA journal_mode").fetchone()[0], "wal")
            self.assertEqual(db.execute("PRAGMA synchronous").fetchone()[0], 2)
            self.assertEqual(db.execute("PRAGMA foreign_keys").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT count(*) FROM material_fts WHERE material_fts MATCH 'genetyka'").fetchone()[0], 1)
        archive = Path(self.temp) / "backup.zip"
        manifest = make_backup(library, archive)
        self.assertEqual(manifest["media"], [{"sha256": digest, "size": len(payload)}])
        target = Path(self.temp) / "restored"
        restore_backup(archive, target)
        restored = Library(target)
        self.assertEqual(restored.installation_id, library.installation_id)
        self.assertEqual(restored.material(material), library.material(material))
        self.assertEqual((target / "media" / digest[:2] / digest).read_bytes(), payload)
        with database(restored.path) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM material_media").fetchone()[0], 1)
        damaged = Path(self.temp) / "damaged.zip"
        with ZipFile(archive) as source, ZipFile(damaged, "w") as replacement:
            for name in source.namelist():
                data = source.read(name)
                replacement.writestr(name, bytes(len(data)) if name.startswith("media/") else data)
        rejected = Path(self.temp) / "rejected"
        with self.assertRaises(ValueError):
            restore_backup(damaged, rejected)
        self.assertFalse(rejected.exists())

    def test_attempt_atomic_and_idempotent(self):
        library = Library(self.root)
        material = library.seed_demo("device", command(library))["id"]
        card = library.material(material)["cards"][0]["id"]
        session = str(uuid4())
        with database(library.path, write=True) as db:
            db.execute("""INSERT INTO session(id, material_id, subject_id, mode, status,
                          snapshot_json, leading_device, started_at) VALUES (?, ?, 'owner', 'learn', 'active', '{}', 'device', ?)""",
                       (session, material, now()))
        operation = command(library, 1)
        arguments = dict(session_id=session, card_id=card, correct=True, direction="front", payload={}, rule_version="test1")
        first = library.submit_attempt("device", operation, **arguments)
        self.assertEqual(first, library.submit_attempt("device", operation, **arguments))
        with self.assertRaises(Conflict):
            library.submit_attempt("device", operation, **{**arguments, "correct": False})
        with database(library.path) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM attempt").fetchone()[0], 1)
            self.assertEqual(tuple(db.execute("SELECT correct_count, attempt_count FROM study_progress").fetchone()), (1, 1))
            self.assertEqual(tuple(db.execute("SELECT position, revision FROM session").fetchone()), (1, 2))

    def test_backup_ignores_uncommitted_wal_changes(self):
        library = Library(self.root)
        archive = Path(self.temp) / "snapshot.zip"
        with database(library.path, write=True) as db:
            db.execute("INSERT INTO folder(id, name) VALUES ('late', 'Not committed during backup')")
            make_backup(library, archive, reason="test")
        restored = Path(self.temp) / "snapshot"
        restore_backup(archive, restored)
        with database(restored / "library.sqlite3") as db:
            self.assertEqual(db.execute("SELECT count(*) FROM folder").fetchone()[0], 0)
        with database(library.path) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM folder").fetchone()[0], 1)

    def test_crash_rolls_back_write(self):
        library = Library(self.root)
        code = """
import os, sys
from server.database import database
with database(sys.argv[1], write=True) as db:
    db.execute("INSERT INTO folder(id, name) VALUES ('partial', 'Interrupted')")
    db.execute("INSERT INTO tag VALUES ('partial', 'Interrupted')")
    os._exit(79)
"""
        result = subprocess.run([sys.executable, "-c", code, str(library.path)], check=False, timeout=15)
        self.assertEqual(result.returncode, 79)
        with database(Library(self.root).path) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM folder").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT count(*) FROM tag").fetchone()[0], 0)

    def test_crash_rolls_back_schema_and_keeps_migration_backup(self):
        self.root.mkdir()
        path = self.root / "library.sqlite3"
        migrate(path, "0001_core")
        with database(path, write=True) as db:
            db.execute("INSERT INTO folder(id, name) VALUES ('old', 'Existing')")
        code = """
import os, sys
from unittest.mock import patch
from server.library import Library
def interrupted(config, revision):
    db = config.attributes["connection"]
    db.exec_driver_sql("CREATE TABLE partial (id INTEGER)")
    db.exec_driver_sql("DELETE FROM folder")
    os._exit(80)
with patch("server.database.command.upgrade", side_effect=interrupted):
    Library(sys.argv[1])
"""
        result = subprocess.run([sys.executable, "-c", code, str(self.root)], check=False, timeout=15)
        self.assertEqual(result.returncode, 80)
        with database(path) as db:
            self.assertEqual(revision(db), "0001_core")
            self.assertIsNone(db.execute("SELECT 1 FROM sqlite_schema WHERE name='partial'").fetchone())
            self.assertEqual(db.execute("SELECT name FROM folder").fetchone()[0], "Existing")
        backup, = (self.root / "backups").glob("*.zip")
        new = Path(self.temp) / "restore-old"
        restore_backup(backup, new)
        for folder in (self.root, new):
            with database(Library(folder).path) as db:
                self.assertEqual(revision(db), CURRENT_REVISION)
                self.assertEqual(db.execute("SELECT name FROM folder").fetchone()[0], "Existing")
