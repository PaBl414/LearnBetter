"""Integration check for HTTP accounts and encrypted storage."""

from dataclasses import replace
from contextlib import closing
from base64 import b64encode
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from http.cookies import SimpleCookie
from io import BytesIO
import json
from random import Random
import time
from pathlib import Path
import secrets
import socket
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch
from uuid import uuid4
import wave

from websockets.exceptions import ConnectionClosed, InvalidStatus
from websockets.sync.client import connect as websocket_connect

from server.accounts import Accounts, DEFAULT_QUOTA, LOGIN_HISTORY_SECONDS, usage
from server.account_app import BROWSER, SESSION
from server.account_backup import check_accounts_backup, export_accounts, restore_accounts
from server.editor import Editor
from server.account_transfer import export_library, import_library, read_library
from server.quota import measure, totals
from server.private_media import PrivateMedia
from server.library import Conflict
from server.database import QuotaExceeded, connect, database
from server.network import LOCAL
from server.service import Service


class PrivateAccounts(unittest.TestCase):
    def test_isolation_port_revocation_and_quota(self):
        root = Path.cwd()
        with TemporaryDirectory(dir=root) as folder:
            store = Accounts(Path(folder), key=secrets.token_bytes(32))
            with socket.socket() as reservation:
                reservation.bind(("127.0.0.1", 0))
                listener = replace(LOCAL, port=reservation.getsockname()[1])
            service = Service(store, listener)
            self.addCleanup(service.close)

            def request(path, body=None, cookie=None, origin=listener.url, context=None):
                client = HTTPConnection(str(listener.address), listener.port, timeout=15)
                self.addCleanup(client.close)
                headers = {"Origin": origin}
                if context is not None:
                    headers["X-LernBetter-Context"] = context
                if cookie:
                    headers["Cookie"] = cookie
                if body is not None:
                    headers["Content-Type"] = "application/json"
                client.request("GET" if body is None else "POST", path,
                               None if body is None else json.dumps(body), headers)
                response = client.getresponse()
                if path == "/api/v1/auth/logout" and response.status == 204:
                    self.assertNotIn("storage", response.getheader("Clear-Site-Data", ""))
                    self.assertEqual(response.getheader("Cache-Control"), "no-store")
                cookies = SimpleCookie()
                for key, value in response.getheaders():
                    if key.lower() == "set-cookie":
                        cookies.load(value)
                return response.status, cookies, response.read()

            try:
                self.assertIn(b"Zaloguj", request("/")[2])
                self.assertEqual(request("/api/v1/library")[0], 401)
                self.assertEqual(request("/api/v1/auth/register", {}, origin="http://example.test")[0], 403)
                def register(name):
                    data = {"name": name, "password": "unrelated strong password"}
                    status, cookies, raw = request("/api/v1/auth/register", data)
                    self.assertEqual(status, 200)
                    result = json.loads(raw)
                    if result.get("status") == "captcha":
                        browser = BROWSER + "=" + cookies[BROWSER].value
                        image = "/api/v1/auth/captcha/" + result["captcha"]
                        self.assertEqual(request(image)[0], 404)
                        self.assertTrue(request(image, cookie=browser)[2].startswith(b"\x89PNG\r\n\x1a\n"))
                        status, cookies, raw = request("/api/v1/auth/register", data | {
                            "case": result["case"], "nonce": result["captcha"],
                            "captcha": store.registration.captcha_answer(result["captcha"]),
                        }, cookie=browser)
                        self.assertEqual(status, 200)
                        result = json.loads(raw)
                    self.assertTrue(result["ok"])
                    self.assertTrue(cookies[SESSION]["httponly"])
                    return SESSION + "=" + cookies[SESSION].value
                first = register("konto jeden")
                second = register("konto dwa")
                status, cookies, _ = request("/api/v1/auth/login", {
                    "name": "konto jeden", "password": "unrelated strong password",
                })
                self.assertEqual(status, 200)
                other_device = SESSION + "=" + cookies[SESSION].value
                websocket_url = listener.url.replace("http://", "ws://", 1) + "/api/v1/connection"

                def open_socket(session_cookie):
                    return websocket_connect(websocket_url, origin=listener.url,
                                             additional_headers={"Cookie": session_cookie}, open_timeout=5,
                                             close_timeout=2, proxy=None)

                accounts, sessions = store.overview()
                self.assertEqual(len(accounts), 2)
                self.assertTrue(all(row["quota"] == DEFAULT_QUOTA for row in accounts))
                first_grant = store.device(first.removeprefix(SESSION + "="))
                ident = first_grant["account_id"]
                other_grant = store.device(other_device.removeprefix(SESSION + "="))
                self.assertEqual(other_grant["account_id"], ident)
                self.assertNotEqual(other_grant["session_id"], first_grant["session_id"])
                library = store.library(ident)
                material = uuid4().hex
                with database(library.path, write=True) as db:
                    db.execute("INSERT INTO material(id,kind,title,created_at,updated_at) VALUES (?,'set',?,'0','0')",
                               (material, "Treść prywatna"))
                self.assertIn(b"prywatna", request("/api/v1/library", cookie=first)[2])
                self.assertNotIn(b"prywatna", request("/api/v1/library", cookie=second)[2])
                buffer = BytesIO()
                with wave.open(buffer, "wb") as recording:
                    recording.setparams((1, 2, 22050, 0, "NONE", "not compressed"))
                    recording.writeframes(b"\x00\x00" * 30)
                audio = buffer.getvalue()
                digest = library.attach_media(BytesIO(audio), material, "editor-audio")
                blob = library.media_path(digest)
                blob_url = f"/api/v1/media/blob/{digest}"
                self.assertEqual(request(blob_url, cookie=first)[2], audio)
                self.assertEqual(request(blob_url, cookie=second)[0], 404)
                self.assertEqual(blob.read_bytes(), audio)
                self.assertNotIn(audio, blob.path.read_bytes())
                with database(library.path) as db:
                    current = usage(db)
                self.assertGreater(current, len(audio))
                store.set_quota(ident, 0)
                with self.assertRaises(QuotaExceeded):
                    library.attach_media(BytesIO(b"different attachment"), material, "editor-audio")
                with database(library.path, write=True) as db:
                    db.execute("DELETE FROM material WHERE id=?", (material,))
                with database(library.path) as db:
                    self.assertEqual(usage(db), 0)

                def command():
                    return {"operation_id": str(uuid4()), "installation_id": library.installation_id,
                            "base_revision": 0}

                store.set_quota(ident, DEFAULT_QUOTA)
                deck = library.seed_demo(ident, command())["id"]
                def payload(path, body=None, cookie=first):
                    status, _, raw = request("/api/v1/" + path, body, cookie=cookie)
                    self.assertEqual(status, 200, raw)
                    return json.loads(raw)

                capabilities = payload("preferences")["capabilities"]
                self.assertEqual(capabilities, payload("capabilities", cookie=None))
                self.assertEqual(capabilities["version"], 1)
                for feature in ("rooms", "offline", "documents", "assistant", "studio"):
                    self.assertTrue(capabilities["features"][feature]["available"])
                for route in ("rooms", "documents", "studio"):
                    self.assertEqual(request("/api/v1/" + route, cookie=first)[0], 200)
                    self.assertEqual(request("/api/v1/" + route)[0], 401)

                with database(library.path, write=True) as db:
                    db.execute("INSERT INTO preference VALUES (?, 1, ?)", (ident, '{"volume":30}'))
                self.assertEqual(payload("preferences", cookie=other_device)["local"], {"volume": 30})
                saved = payload("preferences/local", command() | {"base_revision": 1, "values": {"volume": 15}})
                self.assertEqual(saved["capabilities"], capabilities)
                self.assertEqual(payload("preferences")["local"], {"volume": 15})
                self.assertEqual(payload("preferences", cookie=other_device)["local"], {"volume": 30})
                self.assertEqual(payload("preferences", cookie=second)["local"], {})
                self.assertEqual(payload("preferences")["session_context"], first_grant["session_id"])
                self.assertEqual(request("/api/v1/preferences", cookie=second, context=first_grant["session_id"])[0], 401)
                self.assertEqual(request("/api/v1/auth/logout", {}, cookie=second, context=first_grant["session_id"])[0], 401)
                self.assertEqual(request("/api/v1/preferences", cookie=second)[0], 200)
                own_context = first_grant["session_id"]
                session_url = "/api/v1/auth/sessions"
                active_sessions = json.loads(request(session_url, cookie=first, context=own_context)[2])
                self.assertEqual(len(active_sessions["sessions"]), 2)
                second_session = store.device(second.removeprefix(SESSION + "="))["session_id"]
                self.assertEqual(request(session_url, {"action": "revoke", "target": second_session},
                                         cookie=first, context=own_context)[0], 404)
                self.assertEqual(request(session_url, {"action": "label", "target": own_context, "label": "Laptop"},
                                         cookie=first, context=own_context)[0], 200)
                self.assertEqual(json.loads(request(session_url, cookie=first, context=own_context)[2])["sessions"][0]["label"], "Laptop")
                self.assertEqual(request("/api/v1/account/storage", cookie=first)[0], 200)

                initial = payload(f"editor/{deck}")
                editor_command = command() | {"base_revision": initial["revision"], "draft": {
                    "title": initial["title"], "rows": [*initial["rows"], {
                        "id": str(uuid4()), "front": "Nieukończona karta", "back": "",
                    }],
                }}
                saved = payload(f"editor/{deck}", editor_command)
                self.assertEqual(saved, payload(f"editor/{deck}", editor_command))
                # Reopen through a fresh library object to verify persistence of incomplete cards.
                self.assertEqual(Editor(store.library(ident)).read(deck)["rows"][-1]["front"], "Nieukończona karta")
                self.assertEqual(payload(f"editor/{deck}")["saved_at"], saved["saved_at"])

                for path in (f"catalog/set/{deck}", f"editor/{deck}", f"editor/{deck}/export/csv"):
                    with self.subTest(path=path):
                        self.assertEqual(request("/api/v1/" + path, cookie=first)[0], 200)
                        self.assertEqual(request("/api/v1/" + path, cookie=second)[0], 404)
                foreign_draft = payload(f"editor/{deck}")
                own_b = payload("preferences", cookie=second)["installation_id"]
                foreign = command() | {"installation_id": own_b}
                status, _, _ = request(f"/api/v1/editor/{deck}",
                                       foreign | {"draft": {"title": "Foreign edit", "rows": []}}, cookie=second)
                self.assertEqual(status, 404)
                self.assertEqual(payload(f"editor/{deck}"), foreign_draft)
                self.assertIn(request("/api/v1/learning", foreign | {
                    "settings": {"mode": "dictation", "filters": {"set_id": deck}},
                }, cookie=second)[0], (404, 409))

                exam_settings = {"filters": {"set_id": deck}, "count": 2}
                preview = payload("exams/preview", exam_settings)
                exam = payload("exams", command() | {"settings": exam_settings, "token": preview["token"]})
                exam_path = "exams/" + exam["id"]
                self.assertEqual(request("/api/v1/" + exam_path, cookie=second)[0], 404)
                # Reproduce sessions saved before the split, when the account owned the lease.
                with database(library.path, write=True) as db:
                    db.execute("UPDATE session SET leading_device=? WHERE id=?", (ident, exam["id"]))
                legacy = payload(exam_path)
                self.assertFalse(legacy["can_write"])
                before = payload(exam_path + "/action", command() | {"base_revision": legacy["revision"],
                                 "operation": {"action": "takeover"}})
                self.assertTrue(before["can_write"])
                self.assertEqual(before["lease"], legacy["lease"] + 1)
                self.assertFalse(payload(exam_path, cookie=other_device)["can_write"])
                active = payload(exam_path + "/action", command() | {"base_revision": before["revision"],
                                 "operation": {"action": "takeover"}}, cookie=other_device)
                self.assertTrue(active["can_write"])
                self.assertEqual(active["lease"], before["lease"] + 1)
                self.assertFalse(payload(exam_path)["can_write"])
                self.assertEqual(request("/api/v1/" + exam_path + "/action", command() | {
                    "base_revision": active["revision"], "operation": {"action": "save", "lease": before["lease"]},
                }, cookie=first)[0], 409)
                batch = command() | {"base_revision": active["revision"],
                    "operation": {"action": "save", "lease": active["lease"], "position": 1}}
                acknowledgement = payload(exam_path + "/action", batch, cookie=other_device)
                # Retrying the same batch after a lost response must replay its original acknowledgement.
                self.assertEqual(payload(exam_path + "/action", batch, cookie=other_device), acknowledgement)
                self.assertEqual(payload(exam_path)["position"], 1)
                first_progress = payload("progress")
                second_progress = payload("progress", cookie=other_device)
                # The refresh delay is relative to each request, not stored account data.
                first_delay = first_progress.pop("refresh_after_ms")
                second_delay = second_progress.pop("refresh_after_ms")
                self.assertGreater(first_delay, 0)
                self.assertGreater(second_delay, 0)
                self.assertLess(abs(first_delay - second_delay), 10_000)
                self.assertEqual(first_progress, second_progress)

                exercise = payload("exercises", command() | {"settings": {
                    "kind": "written", "filters": {"set_id": deck}, "count": 2,
                }})
                exercise_path = "exercises/" + exercise["id"]
                follow = payload(exercise_path, cookie=other_device)
                self.assertFalse(follow["can_answer"])
                taken = payload(exercise_path + "/takeover", command() | {
                    "base_revision": follow["revision"],
                }, cookie=other_device)
                self.assertTrue(taken["can_answer"])
                self.assertFalse(payload(exercise_path)["can_answer"])
                self.assertEqual(request("/api/v1/" + exercise_path + "/answer", command() | {
                    "base_revision": taken["revision"], "question_id": taken["question"]["id"], "answer": "test",
                }, cookie=first)[0], 409)

                reset = {"kind": "path", "filters": {"set_id": deck}}
                status, _, raw = request("/api/v1/progress/reset/preview", reset, cookie=first)
                self.assertEqual(status, 200)
                confirmation = command() | {"reset": reset, "token": json.loads(raw)["token"]}
                self.assertEqual(request("/api/v1/progress/reset", confirmation | {"token": "0" * 64}, cookie=first)[0], 409)
                self.assertEqual(request("/api/v1/progress/reset", confirmation, cookie=second)[0], 409)
                with patch("server.progress_resets.snapshot_private_database", side_effect=OSError("test I/O failure")):
                    self.assertEqual(request("/api/v1/progress/reset", confirmation, cookie=first)[0], 503)
                with database(library.path) as db:
                    self.assertEqual(db.execute("SELECT count(*) FROM progress_reset").fetchone()[0], 0)
                status, _, raw = request("/api/v1/progress/reset", confirmation, cookie=first)
                self.assertEqual(status, 200)
                point = library.root / "backups" / json.loads(raw)["backup"]
                self.assertFalse(point.read_bytes().startswith(b"SQLite format 3"))
                with database(store.path) as db:
                    key = db.execute("SELECT db_key FROM account WHERE id=?", (ident,)).fetchone()[0]
                with closing(connect(point, key=key)) as db:
                    self.assertEqual(db.execute("SELECT count(*) FROM progress_reset").fetchone()[0], 0)
                with database(library.path) as db:
                    self.assertGreater(db.execute("SELECT count(*) FROM progress_reset").fetchone()[0], 0)
                self.assertEqual(request("/api/v1/progress/reset", confirmation, cookie=first)[2], raw)
                self.assertEqual(list(point.parent.glob("*.sqlite3")), [point])

                class Voice:
                    def synthesize_wav(self, text, wav, *, syn_config):
                        wav.setparams((1, 2, 22050, 0, "NONE", "not compressed"))
                        wav.writeframes(b"\x00\x00" * 30)

                voices = library.root / "voices"
                voices.mkdir()
                (voices / "pl_PL-test.onnx").touch()
                (voices / "pl_PL-test.onnx.json").touch()
                with patch("server.media.load_voice", return_value=Voice()):
                    settings = {"mode": "dictation", "filters": {"set_id": deck}}
                    status, _, raw = request("/api/v1/learning", command() | {"settings": settings}, cookie=first)
                    self.assertEqual(status, 200)
                    session = json.loads(raw)["id"]
                    item = json.loads(request(f"/api/v1/learning/{session}", cookie=first)[2])["question"]
                    self.assertEqual(item["prompt"], "")
                    path = f"/api/v1/learning/{session}/audio/{item['id']}"
                    status, _, wav = request(path, cookie=first)
                    self.assertEqual(status, 200)
                    with wave.open(BytesIO(wav), "rb") as sound:
                        self.assertEqual(sound.getnframes(), 30)
                    self.assertEqual(request(path, cookie=second)[0], 404)
                    status, _, clip = request("/api/v1/media/speech",
                                              {"text": "Test", "language": "pl", "voice": "pl_PL-test"},
                                              cookie=first)
                    self.assertEqual(status, 200)
                    self.assertTrue(clip.startswith(b"RIFF"))
                self.assertFalse((library.root / "speech-cache").exists())
                with open_socket(first) as first_socket, open_socket(second) as second_socket:
                    with database(library.path, write=True) as db:
                        library._event(db, "study", exam["id"])
                    self.assertIn("study", json.loads(first_socket.recv(timeout=5))["topics"])
                    with self.assertRaises(TimeoutError):
                        second_socket.recv(timeout=0.6)
                    store.revoke(first_grant["session_id"])
                    with self.assertRaises(ConnectionClosed) as closed:
                        first_socket.recv(timeout=5)
                    self.assertEqual(closed.exception.rcvd.code, 1008)
                with self.assertRaises(InvalidStatus):
                    open_socket(first)
                self.assertEqual(request("/api/v1/library", cookie=other_device)[0], 200)
                self.assertEqual(request("/api/v1/library", cookie=first)[0], 401)
                self.assertFalse(store.path.read_bytes().startswith(b"SQLite format 3"))
                self.assertFalse(library.path.read_bytes().startswith(b"SQLite format 3"))
                archive_status, _, portable = request("/api/v1/account/export", {"password": "portable test password"},
                    cookie=other_device, context=other_grant["session_id"])
                self.assertEqual(archive_status, 200)
                entered, release = Event(), Event()
                original_save = Editor.save

                def delayed_save(editor, *arguments):
                    entered.set()
                    if not release.wait(10):
                        raise RuntimeError("Test did not release editor save")
                    return original_save(editor, *arguments)

                latest = payload(f"editor/{deck}", cookie=other_device)
                update = command() | {"base_revision": latest["revision"], "draft": {
                    "title": latest["title"], "rows": latest["rows"],
                }}
                with open_socket(other_device) as live_socket, ThreadPoolExecutor(2) as threads, \
                        patch.object(Editor, "save", delayed_save):
                    pending = threads.submit(request, f"/api/v1/editor/{deck}", update, other_device)
                    try:
                        self.assertTrue(entered.wait(5))
                        removing = threads.submit(service.delete_account, ident)
                        with self.assertRaises(ConnectionClosed):
                            live_socket.recv(timeout=5)
                        self.assertFalse(removing.done())
                        self.assertTrue(library.path.exists())
                        self.assertEqual(request("/api/v1/library", cookie=other_device)[0], 401)
                        self.assertEqual(request("/api/v1/library", cookie=second)[0], 200)
                    finally:
                        release.set()
                    self.assertEqual(pending.result(timeout=5)[0], 200)
                    removing.result(timeout=5)
                self.assertFalse(library.root.exists())
                imported, _, _ = request("/api/v1/account/import", {
                    "password": "portable test password", "content": b64encode(portable).decode(),
                }, cookie=second, context=second_session)
                self.assertEqual(imported, 200)
                self.assertEqual(request("/api/v1/library", cookie=second)[0], 401)
                self.assertEqual(request("/api/v1/auth/logout", {}, cookie=second)[0], 204)
                self.assertEqual(request("/api/v1/library", cookie=second)[0], 401)
            finally:
                service.close()


    def test_backup_verification_and_restore(self):
        with TemporaryDirectory(dir=Path.cwd()) as temp:
            root = Path(temp)
            source = root / "source"
            source.mkdir()
            store = Accounts(source, key=secrets.token_bytes(32))
            _, token = store.register("Test", "test password for login", "127.0.0.1", None,
                                      store.registration.browser_cookie(None), {})
            ident = store.device(token)["account_id"]
            library = store.library(ident)
            draft = {"operation_id": str(uuid4()), "installation_id": library.installation_id, "base_revision": 0}
            deck = library.seed_demo(ident, draft)["id"]
            digest = library.attach_media(BytesIO(b"encrypted attachment"), deck, "editor-audio")
            password = "test archive password"
            archive = root / "valid.lbaccounts"
            with database(store.path, write=True) as db:
                db.execute("INSERT INTO account_recovery VALUES(?,?,?)",
                           (ident, bytes(32), int(time.time()) + 9999))
                db.execute("INSERT INTO registration_network(ip,at) VALUES(?,?)", ("expired", 0))
            export_accounts(store, archive, password)
            with patch("server.account_backup.installation_key_path", side_effect=AssertionError("check creates key")):
                report = check_accounts_backup(archive, password)
            self.assertEqual((report["accounts"], report["libraries"], report["attachments"]), (1, 1, 1))
            self.assertEqual(report["bytes"], archive.stat().st_size)
            with self.assertRaises(ValueError):
                check_accounts_backup(archive, "wrong password")
            truncated = root / "truncated.lbaccounts"
            truncated.write_bytes(archive.read_bytes()[:-24])
            with self.assertRaises(ValueError):
                check_accounts_backup(truncated, password)
            with patch("server.account_backup.shutil.copyfileobj", side_effect=OSError("test disk full")):
                with self.assertRaisesRegex(OSError, "test disk full"):
                    restore_accounts(archive, root, password)
            self.assertEqual(list(root.glob("LernBetter-odzyskane-*")), [])

            key_path = root / "restored.key"
            with patch("server.account_backup.installation_key_path", return_value=key_path), \
                    patch("server.account_keys.dpapi", side_effect=lambda data, **_: data):
                restored = restore_accounts(archive, root, password)
            recovered = Accounts(restored, key=store.key)
            self.assertIsNone(recovered.device(token))
            with database(recovered.path) as db:
                self.assertFalse(db.execute("SELECT 1 FROM account_recovery").fetchone())
                self.assertFalse(db.execute("SELECT 1 FROM registration_network WHERE ip='expired'").fetchone())
            self.assertEqual(recovered.library(ident).media_path(digest).read_bytes(), b"encrypted attachment")

            blob = library.media_path(digest).path
            blob.write_bytes(b"corrupted")
            damaged = root / "damaged.lbaccounts"
            export_accounts(store, damaged, password)
            with self.assertRaises(OSError):
                check_accounts_backup(damaged, password)
            blob.unlink()
            missing = root / "missing.lbaccounts"
            export_accounts(store, missing, password)
            with self.assertRaises(ValueError):
                check_accounts_backup(missing, password)
            self.assertTrue(store.device(token))


    def test_password_change_one_use_recovery_and_metadata_cleanup(self):
        with TemporaryDirectory(dir=Path.cwd()) as temp:
            root = Path(temp)
            store = Accounts(root, key=secrets.token_bytes(32))
            old, changed, recovered = "old credential test", "changed test password", "recovered test password"
            now = int(time.time())
            _, token = store.register("Nazwa", old, "127.0.0.1", None, store.registration.browser_cookie(None), {})
            grant = store.device(token)
            session, account = grant["session_id"], grant["account_id"]
            original = store.library(account).installation_id
            other = store.authenticate("Nazwa", old, "127.0.0.2", None)
            self.assertTrue(store.manage_session(session, "others", None, ""))
            self.assertIsNone(store.device(other))
            self.assertTrue(store.device(token))
            self.assertIsNone(store.change_credentials(session, "invalid password", "127.0.0.3", changed))
            issued = store.change_credentials(session, old, "127.0.0.4")
            self.assertGreaterEqual(len(bytes.fromhex(issued["code"].replace("-", ""))), 16)
            self.assertTrue(store.change_credentials(session, old, "127.0.0.5", changed)["ok"])
            self.assertIsNone(store.device(token))
            self.assertIsNone(store.authenticate("Nazwa", old, "127.0.0.6", None))
            self.assertFalse(store.recover("Nazwa", issued["code"], recovered, "127.0.0.7"))
            token = store.authenticate("Nazwa", changed, "127.0.0.8", None)
            grant = store.device(token)
            self.assertEqual(grant["account_id"], account)
            self.assertEqual(store.library(account).installation_id, original)
            issued = store.change_credentials(grant["session_id"], changed, "127.0.0.9")
            with ThreadPoolExecutor(2) as pool:
                results = list(pool.map(lambda ip: store.recover("Nazwa", issued["code"], recovered, ip),
                                        ("127.0.0.10", "127.0.0.11")))
            self.assertEqual(sorted(results), [False, True])
            self.assertIsNone(store.device(token))
            replacement = store.authenticate("Nazwa", recovered, "127.0.0.12", None)
            self.assertTrue(store.device(replacement))
            with database(store.path, write=True) as db:
                db.execute("INSERT INTO login_history VALUES(?,?,?)", (account, "10.0.0.1", now - LOGIN_HISTORY_SECONDS))
                db.execute("UPDATE browser_session SET expires=?", (now,))
                db.execute("INSERT INTO account_recovery VALUES(?,?,?)", (account, bytes(32), now))
                db.execute("INSERT INTO registration_network(ip,at) VALUES(?,?)",
                           ("old", now - store.registration.policy.ip_ttl))
            store.purge_metadata(now)
            with database(store.path) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM browser_session").fetchone()[0], 0)
                self.assertEqual(db.execute("SELECT count(*) FROM account_recovery").fetchone()[0], 0)
                self.assertIsNone(db.execute("SELECT 1 FROM login_history WHERE ip='10.0.0.1'").fetchone())
                self.assertIsNone(db.execute("SELECT 1 FROM registration_network WHERE ip='old'").fetchone())

    def test_transactional_quota_counter_and_portable_library(self):
        with TemporaryDirectory(dir=Path.cwd()) as temp:
            root = Path(temp)
            store = Accounts(root, key=secrets.token_bytes(32))
            def register(name, ip):
                _, token = store.register(name, "local test password", ip, None,
                                          store.registration.browser_cookie(None), {})
                ident = store.device(token)["account_id"]
                return ident, store.library(ident)
            source_id, source = register("source", "127.0.0.1")
            target_id, target = register("target", "127.0.0.2")
            outsider_id, outsider = register("outsider", "127.0.0.3")
            command = lambda library: {"operation_id": str(uuid4()), "base_revision": 0,
                                       "installation_id": library.installation_id}
            deck = source.seed_demo(source_id, command(source))["id"]
            digest = source.attach_media(BytesIO(b"portable recording"), deck, "editor-audio")
            outsider.seed_demo(outsider_id, command(outsider))
            rng = Random(31)
            tag_ids = []
            with database(source.path, write=True) as db:
                members = [row[0] for row in db.execute("SELECT id FROM card WHERE material_id=? LIMIT 3", (deck,))]
                study_card = members[0]
                for card_id in members:
                    db.execute("INSERT INTO card_media VALUES (?,?,'front')", (card_id, digest))
                with closing(connect(source.path)) as conn:
                    self.assertEqual(conn.execute("SELECT refs FROM quota_ref WHERE digest=?", (digest,)).fetchone()[0], 1)
                self.assertEqual(totals(db)["media"], len(b"portable recording"))
                self.assertEqual(db.execute("SELECT refs FROM quota_ref WHERE digest=?", (digest,)).fetchone()[0], 4)
                db.execute("DELETE FROM card_media WHERE card_id=?", (members[1],))
                self.assertEqual(totals(db)["media"], len(b"portable recording"))
                db.execute("""INSERT INTO flashcard_schedule(card_id,knowledge_revision,state_json,due_at,introduced_at,algorithm)
                    VALUES(?,1,'{}','2026-12-10T00:00:00+00:00','2026-12-07T00:00:00+00:00','test')""", (study_card,))
                for index in range(1000):
                    if tag_ids and rng.randrange(3) == 1:
                        tag_id = tag_ids.pop(rng.randrange(len(tag_ids)))
                        db.execute("DELETE FROM tag WHERE id=?", (tag_id,))
                    else:
                        tag_id = str(uuid4())
                        tag_ids.append(tag_id)
                        db.execute("INSERT INTO tag VALUES (?,?)", (tag_id, "ż" * rng.randrange(1, 21) + str(index)))
                    if index % 20 == 0:
                        self.assertEqual(totals(db), measure(db))
            with self.assertRaises(RuntimeError):
                with database(source.path, write=True) as db:
                    db.execute("DELETE FROM tag")
                    raise RuntimeError("rollback")
            reopened = Accounts(root, key=store.key)
            with database(reopened.library(source_id).path) as db:
                self.assertEqual(totals(db), measure(db))
                self.assertEqual(usage(db), sum(measure(db).values()))

            # Reload the destination through the same instance that owns its quota guard.
            target = reopened.library(target_id)
            reopened.set_quota(target_id, 160)
            def add_tag(index):
                try:
                    with database(target.path, write=True) as db:
                        db.execute("INSERT INTO tag VALUES (?,?)", (str(uuid4()), str(index) * 90))
                    return True
                except QuotaExceeded:
                    return False
            with ThreadPoolExecutor(2) as pool:
                self.assertEqual(sorted(pool.map(add_tag, (1, 2))), [False, True])
            with database(target.path, write=True) as db:
                db.execute("DELETE FROM tag")
            archive = export_library(source, "test portable archive")
            self.assertNotIn(b"portable recording", archive)
            manifest, _ = read_library(archive, "test portable archive")
            self.assertNotIn("browser_session", manifest)
            self.assertNotIn("operation", manifest)
            with self.assertRaises(ValueError):
                read_library(archive, "incorrect archive")
            reopened.set_quota(target_id, 0)
            with self.assertRaises(QuotaExceeded):
                import_library(target, archive, "test portable archive")
            self.assertFalse(target.materials())
            self.assertFalse(target.media_path(digest).path.exists())
            reopened.set_quota(target_id, DEFAULT_QUOTA)
            import_library(target, archive, "test portable archive")
            self.assertEqual(target.materials(), source.materials())
            self.assertEqual(target.media_path(digest).read_bytes(), b"portable recording")
            with self.assertRaises(OSError):
                PrivateMedia(target.media_path(digest).path, source.media_secret).read_bytes()
            with database(target.path) as db:
                self.assertEqual(db.execute("SELECT due_at FROM flashcard_schedule").fetchone()[0], "2026-12-10T00:00:00+00:00")
                self.assertEqual(totals(db), measure(db))
            self.assertFalse(reopened.remove_unused_attachment(target, digest))
            with self.assertRaises(Conflict):
                import_library(target, archive, "test portable archive")


if __name__ == "__main__":
    unittest.main()
