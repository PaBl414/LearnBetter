import json
from pathlib import Path
import socket
from dataclasses import replace
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

from websockets.exceptions import ConnectionClosedError
from websockets.sync.client import connect

from server.account_app import SESSION
from server.accounts import Accounts
from server.database import database
from server.network import LOCAL
from server.service import Service


class SharedNotifications(unittest.TestCase):
    def test_idle_rollback_single_read_and_immediate_revocation(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        store = Accounts(root, key=b"x" * 32)
        _, token = store.register("feed fixture", "local test password", "127.0.0.1", None,
                                  store.registration.browser_cookie(None), {})
        device = store.device(token)
        library = store.library(device["account_id"])
        with socket.socket() as reserve:
            reserve.bind(("127.0.0.1", 0))
            listener = replace(LOCAL, port=reserve.getsockname()[1])
        service = Service(store, listener)
        self.addCleanup(service.close)
        address = f"ws://127.0.0.1:{listener.port}/api/v1/connection"
        clients = [self.enterContext(connect(address, origin=listener.url,
                   additional_headers={"Cookie": SESSION + "=" + token}, open_timeout=10)) for _ in range(20)]
        for client in clients:
            self.addCleanup(client.close)

        with (
            patch.object(library, "changes", wraps=library.changes) as reads,
            patch.object(store, "device", wraps=store.device) as grants,
        ):
            time.sleep(.6)
            self.assertEqual((reads.call_count, grants.call_count), (0, 0))
            with self.assertRaises(RuntimeError):
                with database(library.path, write=True) as db:
                    library._event(db, "study")
                    raise RuntimeError("Rollback")
            with self.assertRaises(TimeoutError):
                clients[0].recv(timeout=.3)
            self.assertEqual(reads.call_count, 0)

            with database(library.path, write=True) as db:
                library._event(db, "study")
                library._event(db, "library")
            for client in clients:
                self.assertEqual(json.loads(client.recv(timeout=1))["topics"], ["library", "study"])
            self.assertEqual(reads.call_count, 1)

            store.revoke(device["session_id"])
            with database(library.path, write=True) as db:
                library._event(db, "unseen")
            for client in clients:
                with self.assertRaises(ConnectionClosedError) as closed:
                    client.recv(timeout=1)
                self.assertEqual(closed.exception.rcvd.code, 1008)
