"""Exercise the actual HTTPS listener, browser grants and live revocation on Windows."""

from contextlib import ExitStack
from http.client import HTTPSConnection
from http.cookies import SimpleCookie
import json
from pathlib import Path
import socket
import ssl
import tempfile
import time
import unittest
from unittest.mock import patch
from uuid import uuid4

from cryptography.hazmat.primitives import serialization
from wsproto import ConnectionType, WSConnection
from wsproto.events import AcceptConnection, CloseConnection, Request, TextMessage

from server.app import PAIR, SESSION
from server.database import database
from server.devices import DeviceStore
from server.network import LOCAL, private_interfaces
from server.service import Service


class Browser:
    def __init__(self, listener, context):
        self.listener = listener
        self.context = context
        self.cookies = SimpleCookie()

    def request(self, path, *, data=None, headers=None, raw=None):
        with_connection = HTTPSConnection(str(self.listener.address), 8443, context=self.context, timeout=3)
        common = {"Cookie": "; ".join(f"{key}={item.value}" for key, item in self.cookies.items())}
        body = raw
        if data is not None:
            common.update({"Origin": self.listener.url, "Content-Type": "application/json"})
            body = json.dumps(data).encode()
        common.update(headers or {})
        try:
            with_connection.request("POST" if body is not None else "GET", path, body=body, headers=common)
            response = with_connection.getresponse()
            for key, value in response.getheaders():
                if key.lower() == "set-cookie":
                    self.cookies.load(value)
            return response.status, response.read()
        finally:
            with_connection.close()

    def websocket(self, resources):
        tcp = resources.enter_context(socket.create_connection((str(self.listener.address), 8443), timeout=3))
        channel = resources.enter_context(self.context.wrap_socket(tcp, server_hostname=str(self.listener.address)))
        handshake = WSConnection(ConnectionType.CLIENT)
        channel.sendall(handshake.send(Request(
            host=self.listener.authority,
            target="/api/v1/connection",
            extra_headers=[
                (b"origin", self.listener.url.encode()),
                (b"cookie", f"{SESSION}={self.cookies[SESSION].value}".encode())
            ],
        )))
        return channel, handshake


def next_event(channel, websocket):
    while True:
        for event in websocket.events():
            return event
        data = channel.recv(8192)
        if not data:
            raise ConnectionError("Server closed the transport without a WebSocket close frame")
        websocket.receive_data(data)


class Stage02(unittest.TestCase):
    def setUp(self):
        self.resources = self.enterContext(ExitStack())
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="lernbetter-stage02-")))
        # The managed runner has no initialized DPAPI user profile. This test double
        # only handles disposable test keys. No production path uses it.
        self.enterContext(patch("server.tls.dpapi", side_effect=lambda data, **_: data))
        self.store = DeviceStore(self.folder / "access.sqlite3")
        self.listener = LOCAL
        self.start()

    def start(self):
        self.service = Service(self.store, self.listener)
        service = self.service

        def finish():
            service.close()
            self.assertIsNone(service.failure)

        self.addCleanup(finish)
        ca_pem = self.service.ca.public_bytes(serialization.Encoding.PEM).decode()
        self.context = ssl.create_default_context(cadata=ca_pem)
        self.browser = Browser(self.listener, self.context)

    def approve(self, browser, name, role):
        status, response = browser.request("/api/v1/pair", data={"name": name})
        self.assertEqual(status, 200)
        code = json.loads(response)["code"]
        self.assertRegex(code, r"^[0-9]{6}$")
        self.assertEqual(browser.request("/api/v1/pair/status", data={}), (200, b'{"state":"waiting"}'))
        request_id, pending_code, pending_name, address = self.store.requests()[0]
        self.assertEqual((pending_code, pending_name), (code, name))
        self.assertIn(address, (str(self.listener.address), "127.0.0.1"))
        self.assertTrue(self.store.decide(request_id, role))
        self.assertEqual(browser.request("/api/v1/pair/status", data={}), (200, b'{"state":"approved"}'))
        self.assertEqual(browser.request("/api/v1/pair/status", data={}), (200, b'{"state":"expired"}'))
        cookie = browser.cookies[SESSION]
        self.assertTrue(cookie["secure"] and cookie["httponly"])
        self.assertEqual((cookie["samesite"], cookie["domain"], cookie["path"]), ("strict", "", "/"))

    def test_pairing_roles_and_revocation(self):
        self.assertIn("Połącz urządzenie".encode(), self.browser.request("/")[1])
        for path in ("/prototype/", "/prototype/index.html", "/prototype/prototype.js", "/api/v1/device"):
            self.assertEqual(self.browser.request(path)[0], 401)
        self.assertEqual(self.browser.request("/assets/prototype.js")[0], 404)

        self.approve(self.browser, "Telefon", "study")
        self.assertIn("Twoja nauka".encode(), self.browser.request("/")[1])
        self.assertEqual(self.browser.request("/prototype/index.html")[0], 200)
        self.assertEqual(self.browser.request("/api/v1/edit/permission", data={})[0], 403)

        editor = Browser(self.listener, self.context)
        self.approve(editor, "Tablet", "edit")
        self.assertEqual(editor.request("/api/v1/edit/permission", data={})[0], 204)
        channel, websocket = self.browser.websocket(self.resources)
        self.assertIsInstance(next_event(channel, websocket), AcceptConnection)
        device = next(row for row in self.store.devices() if row["name"] == "Telefon")
        started = time.monotonic()
        self.assertTrue(self.store.revoke(device["id"]))
        event = next_event(channel, websocket)
        self.assertIsInstance(event, CloseConnection)
        self.assertEqual(event.code, 1008)
        channel.sendall(websocket.send(event.response()))
        self.assertLess(time.monotonic() - started, 2)
        self.assertEqual(self.browser.request("/prototype/styles.css")[0], 401)
        self.assertEqual(editor.request("/prototype/styles.css")[0], 200)

    def test_request_boundary_and_port_conflict(self):
        self.assertEqual(self.browser.request("/", headers={"Host": "invalid.local:8443"})[0], 403)
        self.assertEqual(self.browser.request("/api/v1/pair", data={"name": "Telefon"},
                                              headers={"Origin": "https://invalid.local"})[0], 403)
        self.assertEqual(self.browser.request("/api/v1/pair/status", raw=b"{}")[0], 403)
        self.assertEqual(self.browser.request("/api/v1/pair", data={"name": "x" * 1500})[0], 413)
        self.assertEqual(self.browser.request("/api/v1/device",
                                              headers={"X-Forwarded-For": "127.0.0.1"})[0], 401)
        with self.assertRaises(OSError):
            Service(self.store, self.listener)
        with self.assertRaises(ssl.SSLCertVerificationError):
            Browser(self.listener, ssl.create_default_context()).request("/")

    def test_interface_preferences_across_devices(self):
        self.approve(self.browser, "Komputer", "edit")
        phone = Browser(self.listener, self.context)
        self.approve(phone, "Telefon", "study")
        settings = json.loads(self.browser.request("/api/v1/preferences")[1])
        installation_id = settings["installation_id"]

        def command(revision, **fields):
            return {"operation_id": str(uuid4()), "installation_id": installation_id,
                    "base_revision": revision, **fields}

        channel, websocket = phone.websocket(self.resources)
        self.assertIsInstance(next_event(channel, websocket), AcceptConnection)
        update = command(0, values={"theme": "dark", "language": "en"})
        first = self.browser.request("/api/v1/preferences/global", data=update)
        self.assertEqual(first[0], 200)
        self.assertEqual(self.browser.request("/api/v1/preferences/global", data=update), first)
        event = next_event(channel, websocket)
        self.assertIsInstance(event, TextMessage)
        self.assertIn("preferences", json.loads(event.data)["topics"])
        self.assertEqual(json.loads(phone.request("/api/v1/preferences")[1])["global"]["theme"], "dark")
        self.assertEqual(phone.request("/api/v1/preferences/global", data=command(1, values={"theme": "light"}))[0], 403)
        self.assertEqual(phone.request("/api/v1/preferences/local", data=command(0, values={"theme": "light"}))[0], 422)
        self.assertEqual(phone.request("/api/v1/preferences/local", data=command(0, values={"text_size": 200}))[0], 200)
        self.assertEqual(json.loads(self.browser.request("/api/v1/preferences")[1])["local"], {})
        self.assertEqual(self.browser.request("/api/v1/preferences/global", data=command(0, values={"theme": "light"}))[0], 409)

        demo = self.browser.request("/api/v1/demo", data=command(0))
        self.assertEqual(demo[0], 200)
        material = json.loads(demo[1])["id"]
        self.assertEqual(len(json.loads(phone.request("/api/v1/library/" + material)[1])["cards"]), 6)
        self.assertEqual(phone.request("/material/" + material)[0], 200)
        unknown = Browser(self.listener, self.context)
        self.assertEqual(unknown.request("/api/v1/library/" + material)[0], 401)
        self.assertEqual(phone.request("/api/v1/notifications/read", data=command(0, ids=[material]))[0], 200)
        self.assertTrue(json.loads(phone.request("/api/v1/notifications")[1])[0]["read"])
        self.assertFalse(json.loads(self.browser.request("/api/v1/notifications")[1])[0]["read"])
        channel.sendall(websocket.send(CloseConnection(code=1000)))

    def test_restart_and_private_listener(self):
        self.approve(self.browser, "Komputer", "edit")
        old_browser = self.browser
        self.service.close()
        self.start()
        self.assertEqual(old_browser.request("/api/v1/device")[0], 200)
        interfaces = list(private_interfaces())
        if not interfaces:
            self.skipTest("No active RFC 1918 IPv4 interface")
        self.service.close()
        self.listener = interfaces[0]
        self.start()
        self.assertEqual(self.browser.request("/")[0], 200)
        self.assertEqual(self.browser.request("/prototype/index.html")[0], 401)
        with self.assertRaises(OSError):
            old_browser.request("/")

    def test_timed_exam_handover_and_expiry_on_service_restart(self):
        computer = self.browser
        self.approve(computer, "Komputer", "edit")
        phone = Browser(self.listener, self.context)
        self.approve(phone, "Telefon", "study")
        installation_id = json.loads(computer.request("/api/v1/preferences")[1])["installation_id"]

        def command(revision, **fields):
            return {"operation_id": str(uuid4()), "installation_id": installation_id,
                    "base_revision": revision, **fields}

        def get(browser, path, data=None, status=200):
            actual, result = browser.request(path, data=data)
            self.assertEqual(actual, status, result)
            return json.loads(result)

        demo = get(computer, "/api/v1/demo", command(0))
        config = {"filters": {"set_id": demo["id"]}, "weights": {"written": 1}, "count": 2, "minutes": 1}
        preview = get(phone, "/api/v1/exams/preview", config)
        ident = get(phone, "/api/v1/exams", command(0, settings=config, token=preview["token"]))["id"]
        path = "/api/v1/exams/" + ident
        state = get(phone, path)
        self.assertNotIn("key", state["questions"][0])
        self.assertEqual(state["results"], [])
        saved = get(phone, path + "/action", command(state["revision"], operation={
            "action": "save", "lease": state["lease"], "answers": {"q1": "potwierdzona"}, "position": 1}))
        viewed = get(computer, path)
        self.assertFalse(viewed["can_write"])
        self.assertEqual(viewed["answers"], saved["answers"])
        taken = get(computer, path + "/action", command(viewed["revision"], operation={"action": "takeover"}))
        self.assertTrue(taken["can_write"])
        self.assertEqual(taken["position"], 1)
        self.assertNotEqual(taken["lease"], saved["lease"])
        database_path = self.service.library.path
        self.service.close()
        with database(database_path, write=True) as db:
            db.execute("UPDATE exam_run SET deadline_ms=? WHERE session_id=?", (time.time_ns() // 1_000_000 - 1, ident))
        self.start()
        with database(database_path) as db:
            self.assertEqual(db.execute("SELECT closed_by FROM exam_run WHERE session_id=?", (ident,)).fetchone()[0], "timeout")
        result = get(computer, path)
        self.assertEqual(len(result["results"]), 2)
        self.assertEqual(result["answers"], saved["answers"])
        self.assertEqual(result["closed_by"], "timeout")
        self.assertTrue(result["results"][0]["model"])
        submitted = get(computer, path + "/action", command(taken["revision"], operation={"action": "submit", "confirm_blank": True}))
        self.assertEqual(submitted["results"], result["results"])


if __name__ == "__main__":
    unittest.main()
