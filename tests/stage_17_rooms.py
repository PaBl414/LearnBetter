from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from uuid import uuid4

from server.database import database
from server.library import Library, Missing
from server.rooms import Rooms


class SharedRooms(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.library = Library(root)
        self.instant = 10_000
        self.rooms = Rooms(self.library, clock=lambda: self.instant)
        self.deck = self.library.seed_demo("host", self.command())["id"]

    def command(self):
        return {"operation_id": str(uuid4()), "base_revision": 0, "installation_id": self.library.installation_id}

    def host(self, code, kind, **values):
        return self.rooms.host_action("host", self.command(), code, {"type": kind, **values})

    def room(self, mode, count, **values):
        code = self.rooms.create("host", self.command(), {"set_id": self.deck, "title": "", "mode": mode,
                                                         "teams": ["A", "B"], **values})["code"]
        players = [self.rooms.join(code, f"Player {index}", device=f"device-{index}") for index in range(count)]
        for index, row in enumerate(self.rooms.view(code, actor="host")["members"]):
            self.host(code, "accept", member=row["id"])
            if mode == "teams":
                self.host(code, "team", member=row["id"], team="A" if index < 2 else "B")
        self.host(code, "start")
        return code, players

    def test_simultaneous_team_turn_reconnection_and_isolation(self):
        code, players = self.room("teams", 4)
        views = [self.rooms.view(code, token=token) for token in players]
        with database(self.library.path) as db:
            question = json.loads(self.rooms.require(db, code)["snapshot"])["questions"][0]
        self.assertEqual(sum(question["key"][0] in item["allowed"] for item in views), 1)
        self.assertNotIn("key", views[0]["question"])
        available = [(token, item["allowed"][0]) for token, item in zip(players, views) if item["allowed"]]
        gate = Barrier(2)

        def play(value):
            gate.wait(timeout=5)
            return self.rooms.play(code, value[0], str(uuid4()), {"type": "answer", "turn": 0, "answer": [value[1]]})

        with ThreadPoolExecutor(2) as pool:
            outcomes = list(pool.map(play, available[:2]))
        self.assertEqual(sum(item["accepted"] for item in outcomes), 1)
        self.assertEqual(self.rooms.view(code, actor="host")["turn"], 1)
        self.assertEqual(sum(len(self.rooms.report(code, token=token)) for token in players), 1)
        with self.assertRaises(Missing):
            self.rooms.media(code, players[0], "0" * 64)
        with self.assertRaises(Missing):
            self.rooms.view(code, actor="unrelated")
        self.instant += 10
        self.rooms.view(code, token=players[0])
        self.assertEqual(self.rooms.view(code, actor="host")["status"], "paused")
        for token in players:
            self.rooms.view(code, token=token)
        self.host(code, "resume")
        self.assertEqual(self.rooms.view(code, actor="host")["status"], "active")
        self.rooms.recover()
        self.assertEqual(self.rooms.view(code, actor="host")["status"], "paused")
        with database(self.library.path) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM study_progress").fetchone()[0], 0)

    def test_transfer_and_read_only_group_invitation(self):
        group = self.rooms.group_action("host", self.command(), {"type": "create", "name": "Kurs", "coauthor": True})["id"]
        self.rooms.group_action("host", self.command(), {"type": "share", "group": group, "set_id": self.deck, "folder": None})
        invite = self.rooms.group_action("host", self.command(), {"type": "invite", "group": group, "hours": 1})["invitation"]
        self.assertTrue(self.rooms.invitation(invite)["sets"][0]["cards"])
        code, players = self.room("flashcards", 1, group_id=group)
        original = self.rooms.view(code, token=players[0])["me"]
        transfer = self.rooms.play(code, players[0], str(uuid4()), {"type": "transfer"})["transfer"]
        replacement = self.rooms.join(code, "Nowe urządzenie", transfer=transfer, device="new-device")
        pending = next(row for row in self.rooms.view(code, actor="host")["members"] if row["membership"] == "pending")
        self.host(code, "accept", member=pending["id"])
        self.assertEqual(self.rooms.view(code, token=replacement)["me"], original)
        with self.assertRaises(Missing):
            self.rooms.view(code, token=players[0])
        next_code = self.rooms.create("host", self.command(), {"set_id": self.deck, "title": "Drugie zadanie",
            "mode": "flashcards", "teams": ["A", "B"], "group_id": group})["code"]
        self.rooms.join(next_code, "Nowe urządzenie", device="new-device")
        self.host(next_code, "accept", member=self.rooms.view(next_code, actor="host")["members"][0]["id"])
        activities = self.rooms.group_report("host", group)["activities"]
        self.assertEqual(len(activities), 2)
        self.assertEqual(activities[0]["participant"], activities[1]["participant"])
        with self.assertRaises(Missing):
            self.rooms.group_report("unrelated", group)
        self.rooms.contribute(code, replacement, str(uuid4()), "Pojęcie", "Definicja")
        self.assertTrue(any(row["front"] == "Pojęcie" for row in self.rooms.invitation(invite)["sets"][0]["cards"]))
        self.instant += 3601
        with self.assertRaises(Missing):
            self.rooms.invitation(invite)
