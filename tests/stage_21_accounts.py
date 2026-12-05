"""Windows integration check for HTTP accounts and encrypted storage."""

from dataclasses import replace
from http.client import HTTPConnection
from http.cookies import SimpleCookie
from io import BytesIO
import json
from pathlib import Path
import secrets
import socket
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

from server.accounts import Accounts, DEFAULT_QUOTA, usage
from server.account_app import BROWSER, SESSION
from server.database import QuotaExceeded, database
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

            def request(path, body=None, cookie=None, origin=listener.url):
                client = HTTPConnection(str(listener.address), listener.port, timeout=15)
                self.addCleanup(client.close)
                headers = {"Origin": origin}
                if cookie:
                    headers["Cookie"] = cookie
                if body is not None:
                    headers["Content-Type"] = "application/json"
                client.request("GET" if body is None else "POST", path,
                               None if body is None else json.dumps(body), headers)
                response = client.getresponse()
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
                accounts, sessions = store.overview()
                self.assertEqual(len(accounts), 2)
                self.assertTrue(all(row["quota"] == DEFAULT_QUOTA for row in accounts))
                first_grant = store.device(first.removeprefix(SESSION + "="))
                ident = first_grant["id"]
                library = store.library(ident)
                material = uuid4().hex
                with database(library.path, write=True) as db:
                    db.execute("INSERT INTO material(id,kind,title,created_at,updated_at) VALUES (?,'set',?,'0','0')",
                               (material, "Treść prywatna"))
                self.assertIn(b"prywatna", request("/api/v1/library", cookie=first)[2])
                self.assertNotIn(b"prywatna", request("/api/v1/library", cookie=second)[2])
                audio = b"private test attachment"
                digest = library.attach_media(BytesIO(audio), material, "editor-audio")
                blob = library.media_path(digest)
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
                store.revoke(first_grant["session"])
                self.assertEqual(request("/api/v1/library", cookie=first)[0], 401)
                self.assertEqual(request("/api/v1/auth/logout", {}, cookie=second)[0], 204)
                self.assertEqual(request("/api/v1/library", cookie=second)[0], 401)
                self.assertFalse(store.path.read_bytes().startswith(b"SQLite format 3"))
                self.assertFalse(library.path.read_bytes().startswith(b"SQLite format 3"))
            finally:
                service.close()


if __name__ == "__main__":
    unittest.main()
