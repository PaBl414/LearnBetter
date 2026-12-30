"""Prepared acceptance cases for Area W and its shared attempt source."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from uuid import uuid4
from zoneinfo import ZoneInfo

from server import grading
from server.catalog import Catalog
from server.contrast import Contrast, ContrastChanged, RULES, eligible_at, expire_checks, ranked_suggestions, retire_suggestions
from server.database import database
from server.exercises import Exercises
from server.library import Conflict, Library, encode
from server.study_coach import confusion_pairs, saved_attempts, sequenced_attempt_evidence


class ContrastFixture(TestCase):
    def setUp(self):
        self.library = Library(Path(self.enterContext(TemporaryDirectory())))
        self.instant = datetime(2026, 12, 21, 12, tzinfo=timezone.utc)
        command = {"operation_id": str(uuid4()), "installation_id": self.library.installation_id, "base_revision": 0}
        self.material = Catalog(self.library).create("owner", command, "Stolice", "", "pl")["id"]
        self.a, self.b = sorted((str(uuid4()), str(uuid4())))
        self.cards = {self.a: ("Słowacja", "Bratysława"), self.b: ("Słowenia", "Lublana")}
        with database(self.library.path, write=True) as db:
            db.executemany("INSERT INTO card(id,material_id,position,front,back) VALUES (?,?,?,?,?)",
                           ((key, self.material, index, *faces) for index, (key, faces) in enumerate(self.cards.items())))

    def attempt(self, ident, given, **flags):
        return ident, given, flags

    def session(self, *attempts, mode="questions", at=None, lesson=None, status="closed", graded=False):
        at = (at or self.instant-timedelta(hours=1)).isoformat()
        session_id = str(uuid4())
        sheet = []
        rows = []
        excluded = []
        for index, (ident, given, flags) in enumerate(attempts):
            direction = flags.get("direction", "back")
            model, prompt = self.cards[ident][::(-1 if direction=="back" else 1)]
            grade_key = flags.get("key", {"answers": [[model]], "all": False})
            question = {"id": f"q{index+1}", "refs": [[ident, flags.get("version", 1), direction]],
                        "type": "written", "prompt": prompt, "model": model, "key": grade_key,
                        "mode": "strict", "diacritics": flags.get("diacritics", True), "maximum": 1}
            sheet.append(question)
            grade = grading.evaluate(question, given)
            if flags.get("pending"):
                grade = grade | {"pending": True, "correct": False}
            record = {"index": index, "answer": given, "automatic": grade}
            if flags.get("helped"):
                record["helped"] = True
            if flags.get("correction"):
                record["correction"] = grade | {"rule": "manual"}
            if flags.get("excluded"):
                excluded.append(question["id"])
            rows.append((str(uuid4()), session_id, ident, flags.get("version", 1), encode(record),
                         int(grade["correct"]), grading.VERSION, at))
        snapshot = {"questions": sheet, "settings": {"graded": graded, "weights": {"written": 1}}}
        if lesson:
            snapshot["lesson"] = lesson
        with database(self.library.path, write=True) as db:
            db.execute("""INSERT INTO session(id,material_id,subject_id,mode,status,snapshot_json,started_at)
                          VALUES (?,?,'owner',?,?,?,?)""", (session_id, self.material, mode, status, encode(snapshot), at))
            db.executemany("INSERT INTO attempt VALUES (?,?,?,?,?,?,?,?)", rows)
            db.executemany("INSERT INTO exam_issue(session_id,question_id,reason,excluded) VALUES (?,?,'fixture',1)",
                           ((session_id, question_id) for question_id in excluded))
        return session_id, [row[0] for row in rows]

    def suggestions(self, instant=None):
        with database(self.library.path, snapshot=True) as db:
            return ranked_suggestions(db, instant or self.instant, self.material)


class ContrastEvidence(ContrastFixture):
    def test_requires_independent_sessions_and_tracks_both_swap_directions(self):
        self.session(self.attempt(self.a, "Lublana"), self.attempt(self.a, "Lublana"),
                     self.attempt(self.a, "Lublana"), self.attempt(self.b, "Bratysława"))
        self.assertEqual(self.suggestions(), [])

        self.session(self.attempt(self.b, "Bratysława"))
        self.session(self.attempt(self.a, "Słowenia", direction="front"))
        [pair] = self.suggestions()
        self.assertEqual((pair.key.material_id, pair.key.a_id, pair.key.b_id, pair.key.direction),
                         (self.material, self.a, self.b, "back"))
        self.assertEqual((pair.a_to_b, pair.b_to_a, pair.sessions), (1, 2, 2))
        self.assertEqual((pair.key.a_knowledge, pair.key.b_knowledge), (1, 1))

    def test_filters_first_answers_after_selecting_them(self):
        for given, flags, mode, status, graded in (
            ("Lublana", {"helped": True}, "questions", "closed", False),
            ("", {}, "exam", "closed", True),
            ("Lublana", {"correction": True}, "questions", "closed", False),
            ("Lublana", {"pending": True}, "questions", "closed", True),
            ("Lublana", {"excluded": True}, "exam", "closed", True),
            ("Lublana", {}, "offline", "closed", False),
            ("Lublana", {}, "questions", "active", True),
        ):
            self.session(self.attempt(self.a, given, **flags), self.attempt(self.a, "Lublana"),
                         mode=mode, status=status, graded=graded)
        self.session(self.attempt(self.a, "Lublana"))
        self.assertEqual(self.suggestions(), [])
        with database(self.library.path, snapshot=True) as db:
            source = list(saved_attempts(db))
            self.assertEqual(len(source), 15)
            self.assertEqual(source[2].grade["rule"], "empty")
            self.assertTrue(source[4].corrected)
            self.assertTrue(source[8].excluded)
            self.assertTrue(source[0].recorded_help)
            projected = list(sequenced_attempt_evidence(db, prepared=source))
            self.assertEqual(projected, list(sequenced_attempt_evidence(db)))
            self.assertTrue(all(len(item) == 5 for _, item in projected))
            # The pre-W game still receives the old projection and format.
            [legacy] = confusion_pairs(db, self.instant, self.material)
            self.assertEqual(set(legacy), {"set_id", "direction", "count", "cards"})

    def test_resume_and_lesson_check_share_the_original_session(self):
        root, _ = self.session(self.attempt(self.a, "Lublana", helped=True))
        continuation, _ = self.session(
            self.attempt(self.a, "Lublana"),
            lesson={"kind": "lesson", "scope": {"kind": "remaining", "session_id": root}},
        )
        self.session(self.attempt(self.a, "Lublana"), lesson={"kind": "check", "parent_session_id": continuation})
        self.session(self.attempt(self.a, "Lublana"))
        self.assertEqual(self.suggestions(), [])
        with database(self.library.path, snapshot=True) as db:
            root_ids = [entry.root_session_id for entry in saved_attempts(db)]
        self.assertEqual(root_ids[:3], [root]*3)
        self.assertNotEqual(root_ids[-1], root)

    def test_current_aliases_work_and_ambiguous_pairs_disappear(self):
        def set_options(card, options):
            with database(self.library.path, write=True) as db:
                db.execute("UPDATE card SET options_json=?,revision=revision+1 WHERE id=?", (encode(options), card))

        set_options(self.b, {"assessment": {"back": {"aliases": ["Ljubljana"]}}})
        self.session(self.attempt(self.a, "Ljubljana"))
        self.session(self.attempt(self.a, "ljubljana."))
        self.assertEqual(len(self.suggestions()), 1)
        set_options(self.a, {"aliases": ["LJUBLJANA!"]})
        self.assertEqual(self.suggestions(), [])
        set_options(self.a, {})
        self.assertEqual(len(self.suggestions()), 1)
        other = str(uuid4())
        with database(self.library.path, write=True) as db:
            db.execute("INSERT INTO card(id,material_id,position,front,back) VALUES (?,?,?,?,?)",
                       (other, self.material, 3, "Inne pojęcie", "LUBLANA."))
        self.assertEqual(self.suggestions(), [])
        with database(self.library.path, write=True) as db:
            db.execute("DELETE FROM card WHERE id=?", (other,))
            db.execute("UPDATE card SET front=? WHERE id=?", ("słowacja!", self.b))
        self.assertEqual(self.suggestions(), [])

    def test_age_both_resets_and_mastery_expire_suggestions(self):
        cutoff = self.instant-RULES.evidence_window
        self.session(self.attempt(self.a, "Lublana"), at=cutoff-timedelta(seconds=1))
        self.assertEqual(self.suggestions(), [])
        self.session(self.attempt(self.a, "Lublana"), at=cutoff)
        self.session(self.attempt(self.a, "Lublana"))
        self.assertEqual(len(self.suggestions()), 1)
        self.assertEqual(self.suggestions(self.instant+timedelta(seconds=1)), [])
        with database(self.library.path, write=True) as db:
            db.execute("INSERT INTO progress_reset(card_id,history_attempt,path_attempt) VALUES (?,2,1)", (self.a,))
        self.assertEqual(self.suggestions(), [])
        with database(self.library.path, write=True) as db:
            db.execute("UPDATE progress_reset SET history_attempt=1,path_attempt=2 WHERE card_id=?", (self.a,))
        self.assertEqual(self.suggestions(), [])
        with database(self.library.path, write=True) as db:
            db.execute("DELETE FROM progress_reset")
        # The second-granularity clock can put later correct attempts in the same second.
        self.session(self.attempt(self.a, "Bratysława"))
        self.assertEqual(len(self.suggestions()), 1)
        self.session(self.attempt(self.b, "Lublana"))
        self.assertEqual(self.suggestions(), [])

    def test_only_current_plain_text_pairs_in_the_same_active_set(self):
        self.session(self.attempt(self.a, "Lublana", version=2))
        self.session(self.attempt(self.a, "Lublana"))
        self.assertEqual(self.suggestions(), [])
        self.session(self.attempt(self.a, "Lublana"))
        self.assertEqual(len(self.suggestions()), 1)
        with database(self.library.path, write=True) as db:
            other = str(uuid4())
            at = self.instant.isoformat()
            db.execute("INSERT INTO material(id,kind,title,created_at,updated_at) VALUES (?,'set','Inny',?,?)", (other, at, at))
            db.execute("INSERT INTO card(id,material_id,position,front,back) VALUES (?,?,0,'Rumunia','Lublana')", (str(uuid4()), other))
        with database(self.library.path, snapshot=True) as db:
            self.assertEqual(len(ranked_suggestions(db, self.instant)), 1)
        with database(self.library.path, write=True) as db:
            db.execute("UPDATE card SET options_json=? WHERE id=?",
                       (encode({"assessment": {"back": {"required": ["Lublana", "Słowenia"]}}}), self.b))
        self.assertEqual(self.suggestions(), [])
        with database(self.library.path, write=True) as db:
            db.execute("UPDATE card SET options_json='{}' WHERE id=?", (self.b,))
            db.execute("UPDATE material SET archived_at=? WHERE id=?", (self.instant.isoformat(), self.material))
        self.assertEqual(self.suggestions(), [])


class ContrastLifecycle(ContrastFixture):
    def setUp(self):
        super().setUp()
        self.contrast = Contrast(self.library, clock=lambda: self.instant)
        self.exercises = Exercises(self.library, clock=lambda: self.instant)
        self.a_device, self.b_device = str(uuid4()), str(uuid4())
        self.refs = [(self.a, 1), (self.b, 1)]

    def command(self, revision=0):
        return {"operation_id": str(uuid4()), "installation_id": self.library.installation_id, "base_revision": revision}

    def save(self, origin="manual"):
        preview = self.contrast.preview(self.material, self.refs, "back")
        return self.contrast.save("owner", self.command(), self.material, self.refs, "back", preview["token"], origin)["id"]

    def action(self, pair, action, actor="owner", command=None):
        detail = self.contrast.detail(pair)
        return self.contrast.action(actor, command or self.command(detail["revision"]), pair, action,
                                    detail.get("token") if action in ("arm", "start") else None)

    def counts(self):
        with database(self.library.path) as db:
            return tuple(db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                         for table in ("attempt", "study_progress", "flashcard_schedule", "contrast_pending"))

    def begin(self, pair):
        armed = self.action(pair, "arm")
        self.instant = datetime.fromisoformat(armed["eligible_at"])
        return self.action(pair, "start", self.a_device)["session_id"]

    def question(self, session, actor):
        view = self.exercises.view(session, actor)
        prompt = view["question"]
        models = dict(self.cards.values())
        self.assertNotIn("Bratysława", encode(view))
        self.assertNotIn("Lublana", encode(view))
        self.assertEqual(set(prompt), {"id", "type", "prompt", "language", "direction"})
        return prompt["id"], models[prompt["prompt"]], self.command(view["revision"])

    def test_comparison_identity_variants_and_private_note_conflict(self):
        preview = self.contrast.preview(self.material, self.refs, "back")
        pair = self.save()
        reversed_pair = self.contrast.save("owner", self.command(), self.material, self.refs[::-1], "back", preview["token"], "manual")
        self.assertEqual(reversed_pair["id"], pair)
        self.assertEqual(self.contrast.list()["items"][0]["origin"], "manual")
        with self.assertRaises(ContrastChanged):
            self.contrast.preview(self.material, [(str(uuid4()), 1), self.refs[0]], "back")
        revision = self.contrast.note(pair)["revision"]
        self.contrast.change_note("owner", self.command(revision), pair, "A i B", False)
        with self.assertRaises(ContrastChanged):
            self.contrast.change_note("owner", self.command(revision), pair, "Inny tekst", False)
        self.assertEqual(self.contrast.note(pair)["body"], "A i B")
        self.assertNotIn("A i B", encode(self.contrast.list()))
        with database(self.library.path, write=True) as db:
            db.execute("UPDATE card SET options_json=?,revision=revision+1 WHERE id=?",
                       (encode({"aliases": ["Bratysława"]}), self.b))
        with self.assertRaises(ContrastChanged) as changed:
            self.contrast.preview(self.material, self.refs, "back")
        self.assertEqual(changed.exception.code, "contrast_ambiguous")
        self.assertTrue(self.contrast.detail(pair)["stale"])
        self.assertEqual(self.contrast.note(pair)["body"], "A i B")

    def test_break_uses_utc_elapsed_time_and_account_midnight(self):
        local = ZoneInfo("Europe/Warsaw")
        for date, expected in (
            (datetime(2026, 12, 22, 8, tzinfo=local), datetime(2026, 12, 23, 0, tzinfo=local)),
            (datetime(2026, 12, 22, 22, 30, tzinfo=local), datetime(2026, 12, 23, 10, 30, tzinfo=local)),
            (datetime(2026, 3, 28, 22, 30, tzinfo=local), datetime(2026, 3, 29, 11, 30, tzinfo=local)),
            (datetime(2026, 10, 24, 22, 30, tzinfo=local), datetime(2026, 10, 25, 9, 30, tzinfo=local)),
        ):
            self.assertEqual(eligible_at(date, local), expected)
        pair = self.save()
        cmd = self.command(self.contrast.detail(pair)["revision"])
        armed = self.action(pair, "arm", command=cmd)
        self.instant += timedelta(minutes=5)
        self.assertEqual(self.action(pair, "arm", command=cmd), armed)
        self.assertEqual(self.action(pair, "arm"), armed)
        self.assertNotIn("cards", self.contrast.list(status="waiting")["items"][0])
        self.assertNotIn("cards", self.contrast.detail(pair))
        with self.assertRaises(ContrastChanged) as changed:
            self.action(pair, "start", self.a_device)
        self.assertEqual(changed.exception.code, "contrast_early")
        self.instant = datetime.fromisoformat(armed["eligible_at"])
        self.assertEqual(self.contrast.list(status="due")["counts"]["due"], 1)

    def test_warmup_and_first_response_leave_history_untouched(self):
        pair = self.save()
        details = self.contrast.detail(pair)
        token = details["token"]
        steps = self.contrast.practice(pair, token, 3)["steps"]
        self.assertEqual([step["type"] for step in steps], ["choice", "choice", "pause", "written", "written"])
        for offset, step in enumerate(steps):
            if step["type"] == "pause":
                continue
            model = dict(self.cards.values())[step["prompt"]]
            answer = [next(choice["id"] for choice in step["choices"] if choice["label"] == model)] if step["type"] == "choice" else model
            self.assertTrue(self.contrast.practice(pair, token, 3, step=offset, answer=answer)["grade"]["correct"])
        self.assertEqual(self.counts(), (0, 0, 0, 0))
        session = self.begin(pair)
        question, answer, first = self.question(session, self.a_device)
        ack = self.exercises.submit(session, question, self.a_device, first, answer)
        self.assertEqual(ack, {"received": True, "closed": False})
        self.assertEqual(self.exercises.submit(session, question, self.a_device, first, answer), ack)
        self.assertEqual(self.counts(), (0, 0, 0, 1))
        next_question, next_answer, second = self.question(session, self.b_device)
        self.assertNotEqual(next_question, question)
        self.assertFalse(self.exercises.view(session, self.b_device)["can_answer"])
        self.exercises.takeover(session, self.b_device, second)
        _, _, second = self.question(session, self.b_device)
        with self.assertRaises(Conflict):
            self.exercises.submit(session, next_question, self.a_device, second, next_answer)
        result = self.exercises.submit(session, next_question, self.b_device, second, next_answer)
        self.assertEqual(self.exercises.submit(session, next_question, self.b_device, second, next_answer), result)
        self.assertEqual(self.counts(), (2, 2, 0, 0))
        view = self.exercises.view(session, self.b_device)
        self.assertEqual(len(view["results"]), 2)
        self.assertTrue(view["summary"]["confirmed"])
        self.assertEqual(self.contrast.list(status="passed")["confirmed"], 1)
        attempt = view["results"][0]["id"]
        reviewed = self.exercises.correct(session, attempt, self.b_device, self.command(view["revision"]), True, [], True)
        self.assertEqual(self.contrast.list(status="passed")["confirmed"], 0)
        self.exercises.correct(session, attempt, self.b_device, self.command(reviewed["revision"]), None, [], True, undo=True)
        self.assertEqual(self.contrast.list(status="passed")["confirmed"], 1)
        self.session(self.attempt(self.a, "Bratysławaa"), at=self.instant)
        self.assertEqual(self.contrast.list(status="passed")["confirmed"], 1)
        self.session(self.attempt(self.a, "Lublana"), at=self.instant)
        [reopened] = self.contrast.list(status="practice")["items"]
        self.assertTrue(reopened["reopened"])

    def test_resets_cancellation_and_expiry_do_not_restore_drafts(self):
        from server.progress_resets import Resets
        pair = self.save()
        session = self.begin(pair)
        self.exercises.submit(session, *self._submission(session))
        reset = Resets(self.library)
        payload = {"kind": "path", "filters": {"selected": [self.a]}}
        preview = reset.preview(payload)
        self.assertEqual(preview["contrast_checks"], 1)
        reset.apply("owner", self.command(), payload, preview["token"])
        self.assertTrue(self.exercises.view(session, self.a_device)["closed"])
        self.assertEqual(self.exercises.view(session, self.a_device)["results"], [])
        self.assertEqual(self.counts(), (0, 0, 0, 0))
        point = reset.undo_points()[0]["id"]
        reset.undo("owner", self.command(), point, reset.undo_preview(point)["token"])
        self.assertFalse(self.contrast.detail(pair)["locked"])
        session = self.begin(pair)
        self.exercises.submit(session, *self._submission(session))
        self.instant += RULES.active_lifetime
        expire_checks(self.library, self.instant)
        self.assertEqual(self.counts(), (0, 0, 0, 0))
        self.assertNotIn("Lublana", encode(self.exercises.view(session, self.a_device)))

    def _submission(self, session):
        question, answer, command = self.question(session, self.a_device)
        return question, self.a_device, command, answer

    def test_portable_data_restarts_open_cycle_without_draft(self):
        from server.account_transfer import export_library, import_library, read_library
        from server.quota import install
        with database(self.library.path, write=True) as db:
            install(db)
        pair = self.save()
        self.contrast.change_note("owner", self.command(self.contrast.detail(pair)["revision"]), pair, "Zapamiętaj mapę", False)
        session = self.begin(pair)
        self.exercises.submit(session, *self._submission(session))
        archive = export_library(self.library, "test transfer password")
        tables, _ = read_library(archive, "test transfer password")
        self.assertNotIn("contrast_pending", tables)
        self.assertNotIn(session, [row["id"] for row in tables["session"]])
        self.assertEqual(tables["contrast_checkpoint"][0]["status"], "armed")
        other = Library(Path(self.enterContext(TemporaryDirectory())))
        import_library(other, archive, "test transfer password")
        imported = Contrast(other, clock=lambda: self.instant)
        self.assertEqual(imported.detail(pair)["eligible_at"], self.contrast.detail(pair)["eligible_at"])
        self.assertIsNone(imported.detail(pair)["session_id"])
        self.assertEqual(self.counts(), (0, 0, 0, 1))
        self.action(pair, "reveal")
        self.assertEqual(self.contrast.note(pair)["body"], "Zapamiętaj mapę")

    def test_ignored_suggestion_reappears_and_expires_with_evidence(self):
        self.session(self.attempt(self.a, "Lublana"))
        self.session(self.attempt(self.a, "Lublana"))
        pair = self.save("suggested")
        self.action(pair, "ignore")
        self.assertEqual(self.contrast.list(status="hidden")["total"], 1)
        self.instant += timedelta(hours=2)
        self.session(self.attempt(self.b, "Bratysława"))
        self.assertEqual(self.contrast.list(status="hidden")["total"], 1)
        self.session(self.attempt(self.b, "Bratysława"))
        self.assertEqual(self.contrast.list(status="practice")["total"], 1)
        self.action(pair, "snooze")
        self.assertIsNone(self.contrast.list()["recommendation"])
        self.instant += timedelta(days=31)
        retire_suggestions(self.library, self.instant)
        self.assertEqual(self.contrast.list()["total"], 0)
