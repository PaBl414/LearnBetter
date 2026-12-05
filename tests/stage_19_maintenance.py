from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from server.backup import make_backup
from server.database import database
from server.library import Library
from server.maintenance import Maintenance, encrypted_backup, restore_portable
from server.releases import MANIFEST, REQUIRED, SIGNATURE, Releases, data_path, restore_library


class Stage19(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()
        self.library = Library(self.root / "current")

    def generation(self, path):
        with database(path / "library.sqlite3") as db:
            return db.execute("SELECT id FROM offline_generation").fetchone()[0]

    def test_encrypted_restore_and_corruption(self):
        (self.library.root / "access.sqlite3").write_bytes(b"local device secret")
        backup = self.root / "library.lbk"
        encrypted_backup(self.library, backup, "hasło")
        self.assertNotIn(b"local device secret", backup.read_bytes())
        with self.assertRaisesRegex(ValueError, "Nieprawidłowe hasło"):
            restore_portable(backup, self.root / "bad", "złe")
        altered = bytearray(backup.read_bytes())
        altered[len(altered)//2] ^= 1
        bad = self.root / "corrupt.lbk"
        bad.write_bytes(altered)
        with self.assertRaisesRegex(ValueError, "uszkodzona"):
            restore_library(self.library, self.library.root, bad, "hasło")
        self.assertFalse((self.root / "bad").exists())
        self.assertEqual(data_path(self.library.root), self.library.root)
        restored = restore_library(self.library, self.library.root, backup, "hasło")
        self.assertEqual(data_path(self.library.root), restored)
        self.assertNotEqual(self.generation(self.library.root), self.generation(restored))
        self.assertFalse((restored / "access.sqlite3").exists())
        self.assertEqual(len(list((self.library.root / "backups").glob("before-restore-*.zip"))), 1)

    def test_scheduler_uses_local_cutoff_and_rotates(self):
        maintenance = Maintenance(self.library)
        now = datetime(2026, 12, 5, 19, 59, tzinfo=timezone(timedelta(hours=1)))
        for period, labels in {
            "daily": [f"2026-11-{day:02d}" for day in range(1, 13)],
            "weekly": [f"2026-W{week:02d}" for week in range(40, 47)],
            "monthly": [f"2026-{month:02d}" for month in range(3, 10)],
        }.items():
            path = maintenance.primary / period
            path.mkdir(parents=True, exist_ok=True)
            for label in labels:
                (path / (label + ".zip")).touch()
        self.assertTrue(maintenance.scheduled(now))
        self.assertTrue((maintenance.primary / "daily/2026-12-04.zip").is_file())
        self.assertFalse(maintenance.scheduled(now))
        self.assertTrue(maintenance.scheduled(now + timedelta(minutes=1)))
        self.assertTrue((maintenance.primary / "daily/2026-12-05.zip").is_file())
        self.assertEqual([len(maintenance.archives(maintenance.primary, period)) for period in
                          ("daily", "weekly", "monthly")], [7, 4, 3])
        self.assertIn("Drugi nośnik niedostępny", maintenance.report())

    @unittest.skipUnless(__import__("os").name == "nt", "Windows installer lock")
    def test_signed_update_failed_migration_and_rollback(self):
        key = Ed25519PrivateKey.generate()
        manager = Releases(self.root / "installation", key.public_key())
        sources = {name: name.encode() for name in REQUIRED}
        manifest = {"format": 1, "platform": "win-amd64", "files": {
            name: {"sha256": sha256(contents).hexdigest(), "size": len(contents)}
            for name, contents in sources.items()}}
        raw = json.dumps(manifest).encode()

        def artifact(path, signature, corrupt=False):
            with ZipFile(path, "w") as archive:
                archive.writestr(MANIFEST, raw)
                archive.writestr(SIGNATURE, signature)
                for name, contents in sources.items():
                    archive.writestr(name, b"bad" if corrupt and name == "desktop/panel.py" else contents)
            return path

        source = artifact(self.root / "source.zip", key.sign(raw))
        invalid = artifact(self.root / "invalid.zip", bytes(64))
        corrupt = artifact(self.root / "corrupt.zip", key.sign(raw), corrupt=True)
        migrate = lambda app, candidate: Library(candidate)
        manager.install(source, migrate)
        original = manager.current()
        with self.assertRaises(ValueError):
            manager.install(invalid, migrate)
        with self.assertRaises(ValueError):
            manager.install(corrupt, migrate)

        def interrupted(app, candidate):
            migrate(app, candidate)
            raise RuntimeError("interrupted")

        with self.assertRaisesRegex(RuntimeError, "interrupted"):
            manager.install(source, interrupted)
        self.assertEqual(manager.current(), original)
        manager.install(source, migrate)
        successor = manager.current()
        self.assertNotEqual(successor, original)
        self.assertNotEqual(self.generation(manager.paths(original)[1]), self.generation(manager.paths(successor)[1]))
        manager.rollback()
        self.assertEqual(manager.current(), original)
        manager.uninstall()
        self.assertFalse(manager.pointer.exists())
        self.assertTrue((manager.root / "data/backups").is_dir())


if __name__ == "__main__":
    unittest.main()
