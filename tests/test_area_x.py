"""Acceptance cases for the shared study budget."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4
from zoneinfo import ZoneInfo

from fastapi import HTTPException, Request
from pydantic import ValidationError

from server import account_transfer
from server.accounts import Accounts
from server.app import application
from server.capacity_routes import ProfilePreview, ProfileSave
from server.capacity_plan import measured_time, plan_capacity
from server.catalog import Catalog
from server.database import CURRENT_REVISION, database, migrate, revision
from server.devices import DeviceStore
from server.library import Library
from server.network import LOCAL
from server.quota import install
from server.goals import Goals
from server.lesson_planner import candidate_evidence
from server.progress import ProgressReport, millis
from server.study_capacity import CapacityCalendarError, CapacityChanged, StudyCapacity


class CapacityProfileTests(TestCase):
    def setUp(self):
        self.library = self.make_library()
        self.instant = datetime(2026, 12, 4, 12, tzinfo=timezone.utc)
        self.capacity = StudyCapacity(self.library, clock=lambda: self.instant)

    def make_library(self):
        return Library(Path(self.enterContext(TemporaryDirectory())))

    def command(self, revision=0):
        return {"operation_id": str(uuid4()), "installation_id": self.library.installation_id,
                "base_revision": revision}

    def save(self, command, enabled, minutes, preview, *args, **kwargs):
        return self.capacity.save("owner", command, enabled, minutes, preview["token"], *args, **kwargs)

    def test_template_and_preview_do_not_save(self):
        template = self.capacity.profile()
        self.assertEqual(template, {"source": "template", "enabled": False, "revision": 0,
                                    "minutes": [20, 20, 20, 20, 20, 10, 0], "combined_reminder": False})
        preview = self.capacity.preview(0, True, template["minutes"])
        self.assertEqual(preview["weekly_minutes"], 110)
        self.assertEqual(preview, self.capacity.preview(0, True, template["minutes"]))
        with database(self.library.path) as db:
            for table in ("study_capacity", "operation", "session", "change_event"):
                self.assertEqual(db.execute(f"SELECT count(*) FROM {table}").fetchone()[0], 0)

    def test_zero_week_confirmed_save_and_idempotent_retry(self):
        minutes = [0] * 7
        preview = self.capacity.preview(0, True, minutes)
        command = self.command()
        with self.assertRaises(CapacityChanged):
            self.save(command, True, [7] + minutes[1:], preview)
        first = self.save(command, True, minutes, preview)
        self.assertEqual(first, self.save(command, True, minutes, preview))
        self.assertEqual(self.capacity.profile(), {"source": "saved", "enabled": True,
                                                   "revision": 1, "minutes": minutes, "combined_reminder": False})
        self.assertEqual(self.library.changes(0)["topics"], ["study"])
        self.assertEqual(self.library.change_number(), 1)

        updated_minutes = [7] + minutes[1:]
        updated = self.capacity.preview(1, True, updated_minutes)
        self.save(self.command(1), True, updated_minutes, updated)
        disabled = self.capacity.preview(2, False, updated_minutes)
        self.save(self.command(2), False, updated_minutes, disabled)
        self.assertEqual(self.capacity.profile(), {"source": "saved", "enabled": False,
                                                   "revision": 3, "minutes": updated_minutes, "combined_reminder": False})
        with database(self.library.path) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM session").fetchone()[0], 0)

    def test_concurrent_first_writes_use_one_revision(self):
        ready = Barrier(2, timeout=5)

        def write(minutes_per_day):
            minutes = [minutes_per_day] * 7
            preview = self.capacity.preview(0, True, minutes)
            ready.wait()
            try:
                return ("saved", self.save(self.command(), True, minutes, preview)["revision"])
            except CapacityChanged as error:
                return ("conflict", error.revision)

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(pool.map(write, (7, 20)), [("saved", 1), ("conflict", 1)])
        self.assertEqual(self.library.change_number(), 1)
        self.assertIn(self.capacity.profile()["minutes"], ([7] * 7, [20] * 7))

    def test_only_private_routes_and_strict_values(self):
        store = DeviceStore(self.library.root / "access.sqlite3")
        route_path = "/api/v1/progress/capacity"
        self.assertNotIn(route_path, {route.path for route in application(store, LOCAL, self.library).routes})
        private_store = Accounts(Path(self.enterContext(TemporaryDirectory())), key=b"k" * 32)
        private = application(private_store, LOCAL, self.library, private=True)
        routes = {(route.path, method): route.endpoint
                  for route in private.routes for method in getattr(route, "methods", ())}
        anonymous = Request({"type": "http", "headers": []})
        preview = {"base_revision": 0, "enabled": True, "minutes": [7] * 7}
        save = self.command() | preview | {"token": "0" * 64}
        for path, method, args in (
            (route_path, "GET", ()),
            (route_path + "/preview", "POST", (ProfilePreview.model_validate(preview),)),
            (route_path, "POST", (ProfileSave.model_validate(save),)),
        ):
            with self.subTest(path=path, method=method), self.assertRaises(HTTPException) as error:
                routes[(path, method)](anonymous, *args)
            self.assertEqual(error.exception.status_code, 401)
        for invalid in (
            {"minutes": [7] * 6}, {"minutes": [7] * 8}, {"minutes": [True] * 7},
            {"minutes": ["7"] * 7}, {"minutes": [721] * 7}, {"minutes": [-1] * 7},
            {"enabled": "true"}, {"account_id": str(uuid4())},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValidationError):
                ProfilePreview.model_validate(preview | invalid)

    def test_archive_round_trip_and_previous_version(self):
        with database(self.library.path, write=True) as db:
            install(db)
        password = "test library transfer"
        previous_tables = tuple(table for table in account_transfer.TABLES if table not in (account_transfer.CAPACITY_TABLES | account_transfer.IMAGE_TABLES))
        with patch.multiple(account_transfer, CURRENT_REVISION="0019_contrast", TABLES=previous_tables):
            old_archive = account_transfer.export_library(self.library, password)

        goal = self.goal()
        minutes = [7, 20, 0, 20, 20, 10, 0]
        exceptions = [{"day": "2026-12-05", "minutes": 0}]
        rule = {"goal_id": goal["id"], "last_day_allowed": False}
        self.save(self.command(), True, minutes, self.capacity.preview(0, True, minutes, exceptions, rule), exceptions, rule)
        archive = account_transfer.export_library(self.library, password)
        target = self.make_library()
        account_transfer.import_library(target, archive, password)
        imported = StudyCapacity(target, clock=lambda: self.instant)
        self.assertEqual(imported.profile(), self.capacity.profile())
        self.assertEqual(imported.calendar()["exceptions"], self.capacity.calendar()["exceptions"])
        self.assertEqual(imported.calendar()["goals"], self.capacity.calendar()["goals"])
        with database(target.path) as target_db, database(self.library.path) as source_db:
            self.assertEqual(tuple(target_db.execute("SELECT * FROM study_capacity").fetchone()),
                             tuple(source_db.execute("SELECT * FROM study_capacity").fetchone()))

        old_target = self.make_library()
        account_transfer.import_library(old_target, old_archive, password)
        self.assertEqual(StudyCapacity(old_target).profile()["source"], "template")

    def test_migration_leaves_existing_library_without_profile(self):
        with TemporaryDirectory() as root:
            path = Path(root) / self.library.path.name
            migrate(path, "0019_contrast")
            library = Library(Path(root))
            self.assertEqual(StudyCapacity(library).profile()["revision"], 0)
            with database(library.path) as db:
                self.assertEqual(revision(db), CURRENT_REVISION)
                self.assertIsNone(db.execute("SELECT 1 FROM study_capacity").fetchone())

    def goal(self, title="Geografia", deadline="2026-12-07", weekdays=(0, 4)):
        existing = self.library.materials()
        if not existing:
            material = Catalog(self.library).create("owner", self.command(), "Stolice", "", None)["id"]
            with database(self.library.path, write=True) as db:
                db.executemany("INSERT INTO card(id,material_id,position,front,back) VALUES (?,?,?,?,?)",
                               ((str(uuid4()), material, index, "Pojęcie " + str(index), "Odpowiedź " + str(index))
                                for index in range(12)))
        return Goals(self.library, ProgressReport(self.library, clock=lambda: self.instant)).save(
            "owner", self.command(), None, {"title": title, "filters": {}, "direction": "back", "deadline": deadline,
                                           "weekdays": list(weekdays), "days_off": [], "minutes": 10, "reminder": True})

    def test_calendar_exceptions_exam_day_and_midnight(self):
        goal = self.goal()
        minutes = [20, 20, 20, 20, 20, 0, 0]
        saturday = {"day": "2026-12-05", "minutes": 30}
        rule = {"goal_id": goal["id"], "last_day_allowed": False}
        preview = self.capacity.preview(0, True, minutes, [saturday], rule)
        self.assertEqual(preview["goal_changes"][goal["id"]]["after"]["last_day"], "2026-12-04")
        self.assertEqual(self.capacity.calendar()["exceptions"], [])
        self.save(self.command(), True, minutes, preview, [saturday], rule)
        self.assertEqual(self.capacity.calendar()["exceptions"], [saturday | {"exact_cap_ms": None}])
        self.assertEqual(self.capacity.calendar()["goals"][goal["id"]]["last_day"], "2026-12-04")
        for days in (
            [saturday, saturday], [saturday, {"day": "2027-01-05", "minutes": 1}],
            [{"day": "2026-12-03", "minutes": 1}], [{"day": "2026-02-31", "minutes": 1}],
        ):
            with self.subTest(days=days), self.assertRaises(CapacityCalendarError):
                self.capacity.preview(1, True, minutes, days)
        removal = [saturday | {"minutes": None}]
        stale = self.capacity.preview(1, True, minutes, removal)
        self.instant += timedelta(days=1)
        with self.assertRaises(CapacityChanged):
            self.save(self.command(1), True, minutes, stale, removal)
        self.instant += timedelta(days=1)
        self.save(self.command(1), True, minutes, self.capacity.preview(1, True, minutes))
        with database(self.library.path) as db:
            self.assertIsNone(db.execute("SELECT 1 FROM study_capacity_day").fetchone())

    def test_exact_remaining_minutes_and_confirmed_start(self):
        goal = self.goal()
        other = self.goal("Historia")
        old = self.instant - timedelta(minutes=7)
        with database(self.library.path, write=True) as db:
            for name in ("first", "second"):
                db.execute("INSERT INTO progress_activity(actor,stream,session_id,start_ms,end_ms) VALUES (?,?,?,?,?)",
                           ("owner", name, name, millis(old), millis(old + timedelta(seconds=380))))
        minutes = [20] * 7
        preview = self.capacity.preview(0, True, minutes, remaining_minutes=10)
        self.assertEqual(preview["day_changes"][0]["exact_cap_ms"], 980000)
        self.save(self.command(), True, minutes, preview, remaining_minutes=10)
        with database(self.library.path, snapshot=True) as db:
            plan = self.capacity.project_capacity(db, self.instant)
        today = plan["days"][0]
        self.assertEqual(today["active_ms"], 380000)
        first = today["blocks"][0]
        self.assertGreater(first["shared_count"], 0)
        self.assertEqual(set(first["items"][0]["sources"]), {goal["id"], other["id"]})
        method = self.capacity.start
        with self.assertRaises(CapacityChanged):
            method("owner", self.command(1), first["day"], first["id"], "0" * 64)
        command = self.command(1)
        self.instant += timedelta(seconds=1)
        saved = method("owner", command, first["day"], first["id"], first["token"])
        self.assertEqual(saved, method("owner", command, first["day"], first["id"], first["token"]))
        self.assertEqual(method("owner", self.command(1), first["day"], first["id"], first["token"]),
                         {"id": saved["id"], "resumed": True})
        with database(self.library.path) as db:
            snapshot = json.loads(db.execute("SELECT snapshot_json FROM session WHERE id=?", (saved["id"],)).fetchone()[0])
        self.assertEqual([item["key"] for item in snapshot["lesson"]["items"]], [item["key"] for item in first["items"]])
        plain = self.capacity.export_calendar().decode()
        self.assertNotIn("Geografia", plain)
        self.assertNotIn("Historia", plain)

    def test_combined_reminder_once(self):
        self.goal()
        minutes = [20] * 7
        preview = self.capacity.preview(0, True, minutes, combined_reminder=True)
        self.save(self.command(), True, minutes, preview, combined_reminder=True)
        goals = Goals(self.library, ProgressReport(self.library, clock=lambda: self.instant))
        goals.notify()
        goals.notify()
        self.assertEqual(goals.panel_reminders(), ["Zaplanowana nauka"])
        with database(self.library.path) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM study_capacity_reminder").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT count(*) FROM study_reminder").fetchone()[0], 0)

    def test_goal_edit_and_forecast_share_confirmation(self):
        chosen = self.goal()
        minutes = [20] * 7
        mutation = {"goal_id": chosen["id"], "goal_revision": 1, "deadline": "2026-12-09", "minutes": 7}
        preview = self.capacity.preview(0, True, minutes, goal_edit=mutation)
        self.assertIsNotNone(preview["simulation"])
        with database(self.library.path) as db:
            self.assertEqual(Goals.require(db, chosen["id"])["revision"], 1)
        change = self.command()
        result = self.save(change, True, minutes, preview, goal_edit=mutation)
        self.assertEqual(result, self.save(change, True, minutes, preview, goal_edit=mutation))
        with database(self.library.path) as db:
            updated = Goals.require(db, chosen["id"])
        self.assertEqual((updated["revision"], updated["deadline"], updated["minutes"]), (2, "2026-12-09", 7))
        with self.assertRaises(CapacityChanged):
            self.capacity.preview(1, True, minutes, goal_edit=mutation)

    def test_calendar_export_has_stable_all_day_events(self):
        self.goal("Tytuł prywatny")
        minutes = [20] * 7
        self.save(self.command(), True, minutes, self.capacity.preview(0, True, minutes))
        neutral = self.capacity.export_calendar().decode()
        explicit = self.capacity.export_calendar(include_titles=True).decode()
        self.assertIn("DTSTART;VALUE=DATE:20261204\r\nDTEND;VALUE=DATE:20261205\r\n", neutral)
        self.assertNotIn("Tytuł prywatny", neutral)
        self.assertIn("Tytuł prywatny", explicit)
        self.assertEqual([line for line in neutral.splitlines() if line.startswith("UID:")],
                         [line for line in explicit.splitlines() if line.startswith("UID:")])

    def test_capacity_respects_correct_offline_evidence(self):
        instant = self.instant.isoformat()
        evidence = (("card", 1, "back", "offline", instant, True, "", ""), "session", False, False, {"helped": False})
        cards = {"card": {"knowledge_revision": 1}}
        with database(self.library.path) as db, patch("server.lesson_planner.attempt_evidence", return_value=[evidence]):
            self.assertEqual(candidate_evidence(db, cards, self.instant)[3], {})
            self.assertEqual(candidate_evidence(db, cards, self.instant, include_offline=True)[3],
                             {("card", 1, "back"): instant})


class CapacityAllocationTests(TestCase):
    day = date(2026, 12, 4)

    def item(self, index, sources):
        return {"key": [str(index), 1, "back"], "sources": sources, "id": str(index),
                "card_revision": 1, "earliest": self.day, "reserved": set(), "reason": "missing", "kind": "written",
                "cost": 30, "retry_cost": 30, "last": "", "until_at": None, "due_at": None}

    def test_shared_slots_and_two_goal_limits(self):
        base = {"deadline": self.day, "weekdays": {4}, "days_off": set(), "last_day_allowed": True}
        goals = {"a": base | {"minutes": 10}, "b": base | {"minutes": 10}}
        items = [self.item(index, ("a", "b") if 6 <= index < 12 else ("a",) if index < 6 else ("b",)) for index in range(16)]
        result = plan_capacity(self.day, [10] * 7, {}, goals, items)
        self.assertEqual(result["days"][0]["planned_ms"], 600000)
        self.assertEqual(result["shared_count"], 6)
        self.assertEqual(sum(result["unplaced"].values()), 0)
        goals = {key: goal | {"minutes": 5} for key, goal in goals.items()}
        items = [self.item(index, ("a",) if index < 12 else ("b",)) for index in range(24)]
        block, = plan_capacity(self.day, [10] * 7, {}, goals, items)["days"][0]["blocks"]
        self.assertEqual(sum(item["lead"] == "a" for item in block["items"]), 8)
        self.assertEqual(sum(item["lead"] == "b" for item in block["items"]), 8)
        self.assertEqual(block["reserve_seconds"], 120)

    def test_deterministic_accounting_on_100_schedules(self):
        generator = Random(147)
        for _ in range(100):
            goal = {"deadline": self.day + timedelta(days=generator.randrange(1, 10)),
                    "weekdays": set(generator.sample(range(7), 4)), "days_off": set(),
                    "minutes": generator.randrange(1, 20), "last_day_allowed": generator.choice([True, False])}
            weekly = [generator.randrange(20) for _ in range(7)]
            items = [self.item(index, generator.choice([("a",), ("b",), ("a", "b")])) for index in range(25)]
            goals = {"a": goal, "b": goal | {"deadline": self.day + timedelta(days=3)}}
            result = plan_capacity(self.day, weekly, {}, goals, items)
            other = plan_capacity(self.day, weekly, {}, dict(reversed(list(goals.items()))), list(reversed(items)))
            self.assertEqual(result["token"], other["token"])
            keys = [tuple(item["key"]) for block in result["blocks"] for item in block["items"]]
            self.assertEqual(len(keys), len(set(keys)))
            self.assertEqual(len(keys) + sum(result["unplaced"].values()), 25)
            self.assertTrue(all(0 <= day["free_ms"] <= day["cap_ms"] and day["planned_ms"] <= day["cap_ms"]
                                for day in result["days"]))

    def test_real_elapsed_time_on_both_clock_changes(self):
        zone = ZoneInfo("Europe/Warsaw")
        for day, expected in ((date(2027, 3, 28), 23), (date(2026, 10, 25), 25)):
            start = millis(datetime.combine(day, datetime.min.time(), zone))
            stop = millis(datetime.combine(day + timedelta(days=1), datetime.min.time(), zone))
            spans = {"a": [(start - 300000, stop + 300000)], "b": [(start, stop)]}
            total, goals = measured_time(spans, day, zone, {"a": {"g": 1}, "b": {"h": 1}})
            self.assertEqual(total, expected * 3600000)
            self.assertEqual(goals, {"g": total // 2, "h": total // 2})
