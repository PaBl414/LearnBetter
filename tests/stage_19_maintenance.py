from datetime import datetime, timedelta, timezone
from dataclasses import replace
from hashlib import sha256
from http.client import HTTPConnection
from io import BytesIO
import json
import os
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4
from zipfile import ZipFile

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from websockets.sync.client import connect as websocket_connect

from desktop.panel import Panel
from server.backup import make_backup
from server.account_backup import check_accounts_backup
from server.account_app import SESSION
from server.accounts import Accounts
from server.database import database
from server.diagnostics import probe_cipher
from server.learning import Learning
from server.learning_routes import Settings as LearningSettings
from server.library import Library
from server.maintenance import AccountBackupSchedule, Maintenance, encrypted_backup, restore_portable
from server.network import LOCAL
from server.release_probe import check as release_check
from server.releases import ACCOUNT_REQUIRED, MANIFEST, REQUIRED, SIGNATURE, Releases, data_path, restore_library
from server.service import switch_listener
from server.windows_keys import dpapi


class Stage19(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()
        self.library = Library(self.root / "current")

    def generation(self, path):
        with database(path / "library.sqlite3") as db:
            return db.execute("SELECT id FROM offline_generation").fetchone()[0]

    def private_root(self):
        private = self.root / "private"
        private.mkdir()
        self.enterContext(patch("server.account_keys.default_data_dir", return_value=self.root / "host"))
        self.enterContext(patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.root / "host")}))
        if os.name == "nt":
            try:
                dpapi(bytes(32), protect=True)
            except OSError:
                # Windows automation may run without a loaded user DPAPI profile.
                profile = AESGCM(AESGCM.generate_key(bit_length=256))

                def test_protection(value, protect):
                    if protect:
                        nonce = os.urandom(12)
                        return nonce + profile.encrypt(nonce, value, None)
                    return profile.decrypt(value[:12], value[12:], None)

                self.enterContext(patch("server.account_keys.dpapi", side_effect=test_protection))
        return private

    def test_cipher_probe_and_invalid_key_do_not_reinitialize_database(self):
        self.assertTrue(probe_cipher())
        root = self.private_root()
        store = Accounts(root, key=b"x" * 32)
        store.set_port(8131)
        original = store.path.read_bytes()
        with self.assertRaisesRegex(ValueError, "klucz"):
            Accounts(root, key=b"y" * 32)
        self.assertEqual(store.path.read_bytes(), original)
        self.assertEqual(store.get_port(), 8131)

    def test_listener_keeps_previous_socket_and_port_on_failed_switch(self):
        store = Accounts(self.private_root(), key=b"x" * 32)
        _, token = store.register("network fixture", "local test password", "127.0.0.1", None,
                                  store.registration.browser_cookie(None), {})
        with socket.socket() as test:
            test.bind(("127.0.0.1", 0))
            first = test.getsockname()[1]
        old = switch_listener(store, replace(LOCAL, port=first))
        self.addCleanup(old.close)
        with socket.socket() as busy:
            busy.bind(("127.0.0.1", 0))
            busy.listen()
            with self.assertRaises(OSError):
                switch_listener(store, replace(LOCAL, port=busy.getsockname()[1]))
            self.assertEqual(store.get_port(), first)
        probe = HTTPConnection("127.0.0.1", first, timeout=5)
        self.addCleanup(probe.close)
        probe.request("GET", "/api/v1/capabilities")
        self.assertEqual(probe.getresponse().status, 200)
        with socket.socket() as test:
            test.bind(("127.0.0.1", 0))
            new = test.getsockname()[1]
        with patch("server.service.available_listener", side_effect=[True, False]):
            with self.assertRaisesRegex(ValueError, "odłączony"):
                switch_listener(store, replace(LOCAL, port=new))
        self.assertEqual(store.get_port(), first)
        latest = switch_listener(store, replace(LOCAL, port=new))
        self.addCleanup(latest.close)
        self.assertEqual((store.listener_address(), store.get_port()), ("127.0.0.1", new))
        with websocket_connect(f"ws://127.0.0.1:{first}/api/v1/connection", origin=old.listener.url,
                               additional_headers={"Cookie": SESSION + "=" + token}, open_timeout=10) as client:
            old.announce_address(latest.listener.url)
            self.assertEqual(json.loads(client.recv(timeout=5))["address_change"], latest.listener.url)

    def test_account_panel_filter_and_http_actions_keep_their_identity(self):
        panel = Panel.__new__(Panel)
        panel.root, panel.address, panel.qr_label, panel.notice = Mock(), Mock(), Mock(), Mock()
        panel.service = SimpleNamespace(listener=replace(LOCAL, port=8843))
        url = panel.service.listener.url
        with patch("desktop.panel.tk.PhotoImage", return_value=object()), patch(
                "desktop.panel.segno.make_qr", wraps=__import__("segno").make_qr) as make_qr, patch("desktop.panel.webbrowser.open") as browser:
            panel.show_address()
            panel.copy_address()
            panel.open_browser()
        for action in (panel.address.set, panel.root.clipboard_append, make_qr, browser):
            action.assert_called_once_with(url)

        rows = {}
        panel.devices = Mock()
        panel.devices.exists.side_effect = lambda key: key in rows
        panel.devices.insert.side_effect = lambda parent, _position, iid, **fields: rows.update({iid: (parent, fields)})
        panel.devices.item.side_effect = lambda key, **fields: rows.update({key: (rows[key][0], fields)})
        panel.devices.get_children.side_effect = lambda parent="": tuple(key for key, row in rows.items() if row[0] == parent)
        panel.devices.delete.side_effect = lambda key: rows.pop(key)
        panel.devices.parent.side_effect = lambda key: rows[key][0]
        accounts = [{"id": f"{number:032x}", "quota": 10} for number in range(100)]
        chosen = accounts[-1]["id"]
        session = {"id": "session", "account": chosen, "active": True, "mac": None, "seen": 123,
                   "ip": "192.168.10.8"}
        recent = session | {"id": "seen/" + chosen + "/192.168.10.9", "active": False, "ip": "192.168.10.9"}
        panel.device_data = accounts, [session, recent]
        panel.usage_cache = {chosen: 20}
        panel.account_filter, panel.over_limit = Mock(), Mock()
        panel.account_filter.get.return_value = ""
        panel.over_limit.get.return_value = False
        panel.devices.selection.return_value = ("session",)
        panel.render_devices()
        self.assertEqual(len(panel.devices.get_children()), 100)
        self.assertEqual(panel.selected_account(), chosen)
        panel.account_filter.get.return_value = "192.168.10.8"
        panel.over_limit.get.return_value = True
        panel.render_devices()
        self.assertEqual(panel.devices.get_children(), (chosen,))
        self.assertEqual(panel.selected_account(), chosen)
        self.assertEqual(rows["session"][1]["values"][3].split(" · ")[0], "Sesja ważna")
        self.assertEqual(rows[recent["id"]][1]["values"][3].split(" · ")[0], "Ostatnio widziane")

    def test_panel_reports_a_failed_background_operation(self):
        panel = Panel.__new__(Panel)
        panel.root, panel.notice, finished = Mock(), Mock(), Mock()
        work = Mock(side_effect=OSError("disk unavailable"))
        with patch("desktop.panel.messagebox.showerror") as show:
            with self.assertLogs("desktop.panel", level="ERROR"):
                panel.run_maintenance(work, "running", "done", finished)
                panel.maintenance.join(timeout=3)
            panel.root.after.call_args.args[1]()
        self.assertIsNone(panel.maintenance)
        finished.assert_called_once_with(False)
        self.assertIn("disk unavailable", show.call_args.args[1])

    def test_scheduled_accounts_backup_requires_verification_before_replacing_history(self):
        store = Accounts(self.private_root(), key=b"x" * 32)
        schedule = AccountBackupSchedule(store)
        disk = self.root / "disk"
        disk.mkdir()
        recovery = self.root / "recovery.txt"
        schedule.configure(disk, 20, recovery)
        at = datetime(2026, 12, 8, 8, tzinfo=timezone.utc)
        self.assertTrue(schedule.due(at))
        first = schedule.run(at)
        self.assertFalse(schedule.due(at))
        self.assertEqual(check_accounts_backup(first, recovery.read_text().strip())["accounts"], 0)
        config = schedule.config()
        self.assertNotIn(recovery.read_text().strip(), json.dumps(config))
        with patch("server.account_backup.check_accounts_backup", side_effect=ValueError("broken archive")):
            with self.assertRaises(ValueError):
                schedule.run(at + timedelta(days=1))
        with patch("server.account_backup.export_accounts", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                schedule.run(at + timedelta(days=1))
        moved = disk.with_name("disconnected")
        disk.rename(moved)
        with self.assertRaises(OSError):
            schedule.run(at + timedelta(days=1))
        self.assertTrue((moved / first.parent.name / first.name).is_file())
        self.assertEqual(schedule.config(), config)

    def test_account_release_keeps_original_available_on_failure_and_rollback(self):
        self.private_root()
        key = Ed25519PrivateKey.generate()
        manager = Releases(self.root / "installation", key.public_key())
        sources = {name: name.encode() for name in REQUIRED | ACCOUNT_REQUIRED}
        manifest = {"format": 1, "platform": "win-amd64", "private_accounts": True, "files": {
            name: {"sha256": sha256(contents).hexdigest(), "size": len(contents)}
            for name, contents in sources.items()}}
        raw = json.dumps(manifest).encode()

        def artifact(name, signature):
            path = self.root / name
            with ZipFile(path, "w") as archive:
                archive.writestr(MANIFEST, raw)
                archive.writestr(SIGNATURE, signature)
                for path_name, contents in sources.items():
                    archive.writestr(path_name, contents)
            return path

        update = artifact("account.zip", key.sign(raw))
        bad = artifact("bad-account.zip", bytes(64))
        probe = lambda _app, path, secret: release_check(path, secret)
        manager.install(update, migrate_accounts=probe)
        original = manager.current()
        store = Accounts(manager.account_path(original))
        _, token = store.register("fixture", "example strong password", "127.0.0.1", None, store.registration.browser_cookie(None), {})
        account = store.device(token)["account_id"]
        library = store.library(account)
        options = {"operation_id": str(uuid4()), "installation_id": library.installation_id, "base_revision": 0}
        deck = library.seed_demo(account, options)["id"]
        session = Learning(library).new(account, options | {"operation_id": str(uuid4())},
            LearningSettings(mode="write", filters={"set_id": deck}).model_dump(mode="json"))["id"]
        store.set_port(8555)
        digest = library.attach_media(BytesIO(b"encrypted media fixture"), deck, "editor-image")
        with self.assertRaises(ValueError):
            manager.install(bad, migrate_accounts=probe)

        def interrupt(app, candidate, secret):
            Accounts(candidate, key=secret).set_port(9999)
            raise RuntimeError("interrupted")

        with self.assertRaisesRegex(RuntimeError, "interrupted"):
            manager.install(update, migrate_accounts=interrupt)
        self.assertEqual(manager.current(), original)
        self.assertEqual(store.get_port(), 8555)
        manager.install(update, migrate_accounts=probe)
        after = Accounts(manager.account_path(manager.current()))
        self.assertEqual(after.device(token)["account_id"], account)
        self.assertEqual(after.library(account).media_path(digest).read_bytes(), b"encrypted media fixture")
        self.assertEqual(Learning(after.library(account)).view(session)["phase"], "question")
        self.assertEqual(after.get_port(), 8555)
        after.set_port(8560)
        manager.rollback()
        self.assertEqual(manager.current(), original)
        self.assertEqual(Accounts(manager.account_path(original)).get_port(), 8555)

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
