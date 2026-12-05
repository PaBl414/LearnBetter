"""Verify acknowledged writes after a forced process stop and SQLite disk exhaustion."""

import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

from server.backup import make_backup, restore_backup
from server.catalog import Catalog
from server.database import database
from server.library import Library


ROOT = Path(__file__).resolve().parents[1]


class FinalDurability(unittest.TestCase):
    def test_acknowledged_catalog_write_survives_kill_and_backup(self):
        with TemporaryDirectory(prefix="lernbetter-durability-") as work:
            data = Path(work) / "data"
            program = """
import json, sys, time
from uuid import uuid4
from server.catalog import Catalog
from server.library import Library
lib = Library(sys.argv[1])
command = {'installation_id': lib.installation_id, 'operation_id': str(uuid4()), 'base_revision': 0}
result = Catalog(lib).create('test', command, 'Zestaw po awarii', '', 'pl')
print(json.dumps(result), flush=True)
time.sleep(60)
"""
            with subprocess.Popen([sys.executable, "-B", "-c", program, str(data)],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=ROOT, text=True) as process:
                try:
                    reply = json.loads(process.stdout.readline())
                finally:
                    process.kill()
                    process.wait(timeout=10)
            library = Library(data)
            catalog = Catalog(library)
            self.assertEqual(catalog.detail(reply["id"])["title"], "Zestaw po awarii")
            archive = Path(work) / "data.zip"
            make_backup(library, archive)
            destination = Path(work) / "restored"
            restore_backup(archive, destination)
            self.assertEqual(Catalog(Library(destination)).detail(reply["id"])["title"], "Zestaw po awarii")

    def test_sqlite_full_leaves_no_partial_operation(self):
        with TemporaryDirectory(prefix="lernbetter-full-") as work:
            library = Library(Path(work))
            marker = {"installation_id": library.installation_id, "operation_id": str(uuid4()), "base_revision": 0}

            def write(db):
                db.execute("PRAGMA max_page_count=1")
                db.execute("CREATE TABLE overflow(payload BLOB)")
                db.execute("INSERT INTO overflow VALUES (zeroblob(1048576))")
                return {"id": "should-not-exist"}

            with self.assertRaises(sqlite3.OperationalError) as failure:
                library._command("test", marker, "test/disk-full", None, write)
            self.assertEqual(failure.exception.sqlite_errorcode, sqlite3.SQLITE_FULL)
            with database(library.path) as db:
                self.assertIsNone(db.execute("SELECT id FROM operation WHERE id=?", (marker["operation_id"],)).fetchone())
                self.assertIsNone(db.execute("SELECT name FROM sqlite_schema WHERE name='overflow'").fetchone())
                self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
