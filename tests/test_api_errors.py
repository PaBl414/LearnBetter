import errno
from http.client import HTTPConnection
import json
from dataclasses import replace
from pathlib import Path
import socket
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from server.accounts import Accounts
from server.database import QuotaExceeded
from server.editor import Editor
from server.network import LOCAL
from server.service import Service


class APIErrors(unittest.TestCase):
    def test_expired_session_storage_failures_and_idempotent_editor_save(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        store = Accounts(root, key=b"e" * 32)
        _, token = store.register("editor fixture", "local test password", "127.0.0.1", None,
                                  store.registration.browser_cookie(None), {})
        account = store.device(token)["account_id"]
        library = store.library(account)

        def command(revision=0):
            return {"operation_id": str(uuid4()), "installation_id": library.installation_id,
                    "base_revision": revision}

        material = library.seed_demo(account, command())["id"]
        with socket.socket() as reserve:
            reserve.bind(("127.0.0.1", 0))
            listener = replace(LOCAL, port=reserve.getsockname()[1])
        service = Service(store, listener)
        self.addCleanup(service.close)
        path = f"/api/v1/editor/{material}"

        def request(path, data=None, *, authenticated=True):
            conn = HTTPConnection("127.0.0.1", listener.port, timeout=15)
            try:
                headers = {"Origin": listener.url, "Content-Type": "application/json"}
                if authenticated:
                    headers["Cookie"] = "lernbetter-session=" + token
                conn.request("GET" if data is None else "POST", path,
                             None if data is None else json.dumps(data), headers)
                response = conn.getresponse()
                return response.status, json.loads(response.read())
            finally:
                conn.close()

        self.assertEqual(request(path, authenticated=False), (401, {"code": "session_expired"}))
        revision = request(path)[1]["revision"]
        data = {**command(revision), "draft": {"title": "Private content", "rows": []}}
        full = sqlite3.OperationalError("sensitive filesystem path")
        full.sqlite_errorcode = sqlite3.SQLITE_FULL
        busy = sqlite3.OperationalError("sensitive SQL statement")
        busy.sqlite_errorcode = sqlite3.SQLITE_BUSY
        for error, status, expected in (
            (full, 507, {"code": "server_disk_full"}),
            (OSError(errno.ENOSPC, "sensitive file path"), 507, {"code": "server_disk_full"}),
            (busy, 503, {"code": "server_busy"}),
            (QuotaExceeded(19), 413, {"code": "account_quota", "missing_bytes": 19}),
        ):
            with self.subTest(expected=expected), patch.object(Editor, "save", side_effect=error):
                self.assertEqual(request(path, data), (status, expected))

        first = request(path, data)
        self.assertEqual(first[0], 200)
        self.assertEqual(request(path, data), first)
        self.assertEqual(request(path)[1]["revision"], revision + 1)
        self.assertEqual(request(path, {**data, **command(revision)}), (409, {"code": "editor_revision"}))
