from hashlib import sha256
from dataclasses import dataclass, replace
from http.client import HTTPConnection
from http.cookies import SimpleCookie
from io import BytesIO
import json
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest
from uuid import uuid4

from server.account_app import SESSION
from server.accounts import Accounts
from server.catalog import Catalog
from server.database import database
from server.documents import Documents
from server.legacy_import import import_plan, import_sets
from server.library import Library
from server.network import LOCAL
from server.rooms import Rooms
from server.service import Service
from server.studio_content import answer
from tests.stage_14a_documents import mixed_pdf


def command(library, revision=0):
    return {"operation_id": str(uuid4()), "installation_id": library.installation_id, "base_revision": revision}


@dataclass
class Reply:
    status_code: int
    content: bytes
    cookies: dict

    @property
    def text(self):
        return self.content.decode(errors="replace")

    def json(self):
        return json.loads(self.content)


class PrivateModules(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.store = Accounts(self.root, key=b"x" * 32)
        self.owner, self.reader, self.stranger = [self.account(index) for index in range(1, 4)]
        with socket.socket() as reserve:
            reserve.bind(("127.0.0.1", 0))
            self.listener = replace(LOCAL, port=reserve.getsockname()[1])
        service = Service(self.store, self.listener)
        self.addCleanup(service.close)

    def account(self, index):
        _, token = self.store.register(f"private fixture {index}", "test password for fixture",
                                       f"127.0.0.{index}", None, self.store.registration.browser_cookie(None), {})
        actor = self.store.device(token)["account_id"]
        return actor, token, self.store.library(actor)

    def request(self, account, path, body=None, *, content=None, headers=None, guest_cookie=""):
        cookie = SESSION + "=" + account[1] + ("; " + guest_cookie if guest_cookie else "")
        headers = {"Origin": self.listener.url, "Cookie": cookie, **(headers or {})}
        if body is not None:
            content = json.dumps(body)
            headers["Content-Type"] = "application/json"
        http = HTTPConnection("127.0.0.1", self.listener.port, timeout=20)
        try:
            http.request("GET" if content is None else "POST", "/api/v1/" + path, body=content, headers=headers)
            response = http.getresponse()
            cookies = SimpleCookie()
            for name, value in response.getheaders():
                if name.lower() == "set-cookie":
                    cookies.load(value)
            return Reply(response.status, response.read(), {name: item.value for name, item in cookies.items()})
        finally:
            http.close()

    def ok(self, path, body=None, account=None, **options):
        result = self.request(account or self.owner, path, body, **options)
        self.assertEqual(result.status_code, 200, result.text[:300])
        return result.json()

    def document(self, data, filename):
        info = command(self.owner[2])
        response = self.ok(f"documents/upload?filename={filename}&operation_id={info['operation_id']}"
                           f"&installation_id={info['installation_id']}", content=data,
                           headers={"Content-Type": "application/octet-stream"})
        path = "documents/" + response["id"]
        end = monotonic() + 30
        while monotonic() < end:
            doc = self.ok(path)
            if doc["status"] in {"review", "failed"}:
                self.assertEqual(doc["status"], "review", doc)
                return path, doc
            sleep(.12)
        self.fail("Document worker did not finish")

    def test_encrypted_original_pdf_and_card_origin(self):
        self.ok("preferences")
        raw = "Ładunek jądra. Tekst próbny.".encode()
        path, item = self.document(raw, "source.txt")
        digest = sha256(raw).hexdigest()
        self.assertNotIn(raw, self.owner[2].media_path(digest).path.read_bytes())
        self.assertEqual(self.request(self.owner, path + "/original").content, raw)
        self.assertEqual(self.request(self.reader, path + "/original").status_code, 404)
        fragment = item["parts"][0]["id"]
        self.assertEqual(self.request(self.reader, path + "/fragments/" + fragment).status_code, 404)
        result = self.ok(path + "/cards", command(self.owner[2], item["revision"]) | {"title": "Source cards", "cards": [
            {"front": "Question", "back": "Answer", "sources": [fragment],
             "selections": [{"fragment": fragment, "start": 0, "end": 7}]},
        ]})
        origins = self.ok("catalog/set/" + result["id"])["cards"][0]["origins"]
        self.assertEqual(origins[0]["fragment"], fragment)
        self.assertEqual((origins[0]["start"], origins[0]["end"]), (0, 7))
        pdf, _ = self.document(mixed_pdf(), "source.pdf")
        self.assertTrue(self.request(self.owner, pdf + "/pages/0").content.startswith(b"\x89PNG"))
        with database(self.owner[2].path, write=True) as db:
            db.execute("DELETE FROM material WHERE id=?", (item["id"],))
        self.assertEqual(self.ok("catalog/set/" + result["id"])["cards"][0]["back"], "Answer")

    def test_guest_binding_media_and_revocation(self):
        actor, _, library = self.owner
        deck = library.seed_demo(actor, command(library))["id"]
        digest = library.attach_media(BytesIO(b"\x89PNG\r\n\x1a\nroom only"), deck, "image")
        with database(library.path, write=True) as db:
            db.execute("""UPDATE card SET options_json=json_set(options_json,'$.media.front.image',?)
                          WHERE material_id=? AND position=0""", (digest, deck))
        room = self.ok("rooms", command(library) | {"mode": "flashcards", "set_id": deck})["code"]
        path = "rooms/" + room
        self.assertEqual(self.request(self.stranger, path + "/guest").status_code, 404)
        response = self.request(self.reader, path + "/join", {"name": "Pseudonim"})
        self.assertEqual(response.status_code, 200)
        name, value = next(iter(response.cookies.items()))
        cookie = name + "=" + value
        self.assertEqual(self.request(self.stranger, path + "/guest", guest_cookie=cookie).status_code, 404)
        member = self.ok(path + "/host")["members"][0]["id"]
        self.assertEqual(self.request(self.reader, path + "/media/" + digest, guest_cookie=cookie).status_code, 404)
        self.ok(path + "/host", command(library) | {"type": "accept", "member": member})
        self.ok(path + "/host", command(library) | {"type": "start"})
        self.assertEqual(self.request(self.reader, path + "/media/" + digest, guest_cookie=cookie).status_code, 200)
        self.assertEqual(self.request(self.reader, "catalog/set/" + deck).status_code, 404)
        self.ok(path + "/host", command(library) | {"type": "remove", "member": member})
        self.assertEqual(self.request(self.reader, path + "/media/" + digest, guest_cookie=cookie).status_code, 404)

    def test_group_consent_at_five_and_withdrawal(self):
        actor, _, library = self.owner
        deck = library.seed_demo(actor, command(library))["id"]
        engine = Rooms(library)
        group = engine.group_action(actor, command(library), {"type": "create", "name": "Class", "coauthor": False})["id"]
        engine.group_action(actor, command(library), {"type": "share", "group": group, "set_id": deck, "folder": None})
        code = engine.create(actor, command(library), {"mode": "flashcards", "title": "", "set_id": deck,
                                                     "teams": ["A", "B"], "group_id": group})["code"]
        tokens = [engine.join(code, f"Nickname {index}", device=str(index)) for index in range(5)]
        for member in engine.view(code, actor=actor)["members"]:
            engine.host_action(actor, command(library), code, {"type": "accept", "member": member["id"]})
        engine.host_action(actor, command(library), code, {"type": "start"})
        for token in tokens:
            engine.play(code, token, str(uuid4()), {"type": "answer", "turn": 0, "answer": True})
        for token in tokens[:4]:
            engine.membership(code, token, "share")
        self.assertIsNone(engine.group_report(actor, group)["summary"])
        engine.membership(code, tokens[4], "share")
        report = engine.group_report(actor, group)
        self.assertEqual(report["summary"]["participants"], 5)
        self.assertFalse(report["activities"])
        engine.membership(code, tokens[4], "withdraw")
        self.assertIsNone(engine.group_report(actor, group)["summary"])

    def test_offline_device_and_generation(self):
        actor, _, library = self.owner
        deck = library.seed_demo(actor, command(library))["id"]
        device = {"X-LernBetter-Offline-Device": str(uuid4())}
        pack = self.ok("offline", command(library) | {"material": deck}, headers=device)["id"]
        path = "offline/" + pack
        frozen = self.ok(path, headers=device)
        self.assertEqual(self.request(self.owner, path).status_code, 403)
        self.assertEqual(self.request(self.reader, path, headers=device).status_code, 404)
        event = {"id": str(uuid4()), "kind": "rating", "card": frozen["reserved"][0], "rating": 3, "sequence": 1, "elapsed": 0}
        payload = {"generation": frozen["generation"], "events": [event]}
        first = self.ok(path + "/sync", payload, headers=device)
        for _ in range(3):
            self.assertEqual(first, self.ok(path + "/sync", payload, headers=device))
        reset = {"kind": "fsrs", "filters": {"set_id": deck}}
        token = self.ok("progress/reset/preview", reset)["token"]
        self.ok("progress/reset", command(library) | {"reset": reset, "token": token})
        self.assertEqual(self.request(self.owner, path + "/sync", payload, headers=device).status_code, 409)

    def test_legacy_import_keeps_scope_and_is_idempotent(self):
        root = self.root / "shared"
        root.mkdir()
        source = Library(root)
        selected = source.seed_demo("host", command(source))["id"]
        skipped = Catalog(source).create("host", command(source), "Unselected", "", None)["id"]
        before = source.path.read_bytes()
        target = self.owner[2]
        plan = import_plan(source.path, [selected])
        self.assertEqual(import_sets(source.path, [selected], target, plan["fingerprint"])["imported"], 1)
        self.assertEqual(import_sets(source.path, [selected], target, plan["fingerprint"])["skipped"], 1)
        self.assertEqual(len(target.materials()), 1)
        self.assertNotIn(skipped, [item["id"] for item in target.materials()])
        self.assertEqual(source.path.read_bytes(), before)
        backup = next((target.root / "backups").glob("before-legacy-*.sqlite3"))
        self.assertNotEqual(backup.read_bytes()[:16], b"SQLite format 3\0")

    def test_asst_only_returns_verifiable_text(self):
        records = [{"id": "test.0", "excerpt": "Opis źródłowy.", "title": "Source"}]
        def fake(*args, **kwargs):
            return {"claims": [{"text": "Dopisane", "quote": "Fałszywy cytat.", "refs": ["S1"]},
                               {"text": "Parafraza", "quote": "Opis źródłowy.", "refs": ["S1"]},
                               {"text": "Fikcja", "quote": "Opis źródłowy.", "refs": ["S2"]}]}
        result = answer(fake, "explain", "Co wynika z tekstu?", records, False, [], strict=True)
        self.assertEqual(result["claims"], [{"text": "Opis źródłowy.", "refs": ["test.0"]}])
