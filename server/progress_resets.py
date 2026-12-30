"""Preview narrowly scoped resets and back them up before committing."""

from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from server.backup import make_backup
from server.database import database, now, snapshot_private_database
from server.learning import Learning
from server.library import Conflict, Missing, encode
from server.progress import ProgressReport, millis


PRIVATE_RESET_POINTS = 5


class Resets:
    def __init__(self, library, report=None):
        self.library = library
        self.report = report or ProgressReport(library)

    def details(self, db, reset):
        kind = reset["kind"]
        when = db.execute("SELECT coalesce(max(seq),0) FROM change_event").fetchone()[0]
        if kind == "round":
            row, snapshot = Learning.load(db, reset["session"])
            if snapshot.get("lesson"):
                raise Conflict("Frozen lesson rounds cannot be reset. Start a new lesson instead.")
            if not snapshot["slots"]:
                raise Conflict("Ta sesja nie ma rundy do rozpoczęcia od nowa.")
            version = row["revision"]
            ids = sorted({slot[0] for slot in snapshot["slots"]})
            affected = len(snapshot["slots"])
        else:
            cards = self.report.exercises.cards(db, reset["filters"])
            ids = sorted(card["id"] for card in cards)
            version = when
            affected = len(ids)
            if kind == "fsrs":
                affected = db.execute("""SELECT count(*) FROM flashcard_schedule
                                         WHERE card_id IN (SELECT value FROM json_each(?))""", (json.dumps(ids),)).fetchone()[0]
        if not ids:
            raise Conflict("Brak kart w wybranym zakresie.")
        if kind == "image_recall":
            if not self.library.media_secret:
                raise Conflict("Reset obrazu wymaga prywatnego konta.")
            scope = encode(ids)
            from server.image_recall import ImageRecall
            recall = ImageRecall(self.library)
            active = db.execute("""SELECT * FROM image_recall_session WHERE status='active'
                AND card_id IN (SELECT value FROM json_each(?))""", (scope,))
            if any(recall.current(db, row, json.loads(row["plan_json"])) is not None for row in active):
                raise Conflict("Zakończ aktywne rundy nauki z obrazów.")
            rows = self.capture(db, ids, reset)["image_recall"]
            affected = len(rows)
            regions = len({(row["card_id"], row["side"], row["region_id"]) for row in rows})
            token = self.guard(db, ids, reset)
            return ids, {"kind": kind, "cards": len(ids), "affected": affected, "regions": regions,
                         "token": token, "contrast_checks": 0}
        from server.contrast import affected_cycles
        cycles = affected_cycles(db, ids) if kind in {"path", "history"} else []
        token = sha256(encode([reset, ids, version, affected, [(row["id"], row["revision"]) for row in cycles]]).encode()).hexdigest()
        return ids, {"kind": kind, "cards": len(ids), "affected": affected, "token": token, "contrast_checks": len(cycles)}

    def preview(self, reset):
        with database(self.library.path, snapshot=True) as db:
            return self.details(db, reset)[1]

    @staticmethod
    def capture(db, ids, reset):
        scope = encode(ids)
        rows = lambda table: [dict(row) for row in db.execute(
            f"SELECT * FROM {table} WHERE card_id IN (SELECT value FROM json_each(?)) ORDER BY 1,2", (scope,))]
        kind = reset["kind"]
        state = {}
        if kind == "image_recall":
            return {"image_recall": rows("image_recall_state")}
        if kind in {"path", "history"}:
            state["cutoffs"] = rows("progress_reset")
        if kind == "fsrs":
            state["schedules"] = rows("flashcard_schedule")
        if kind == "round":
            state["round"] = dict(db.execute("SELECT id,snapshot_json,status,position,revision FROM session WHERE id=?",
                                             (reset["session"],)).fetchone())
        if kind == "history" and not any(reset["filters"].values()):
            row = db.execute("SELECT history_since_ms FROM progress_config WHERE owner='owner'").fetchone()
            state["history_since"] = row[0] if row else None
        return state

    def guard(self, db, ids, reset):
        scope = encode(ids)
        evidence = []
        if reset["kind"] == "image_recall":
            for table, condition, order in (
                ("image_region_generation", "", "card_id,side,region_id,mode"),
                ("image_recall_session", "AND status='active'", "id"),
            ):
                evidence.append([tuple(row) for row in db.execute(f"""SELECT * FROM {table}
                    WHERE card_id IN (SELECT value FROM json_each(?)) {condition} ORDER BY {order}""", (scope,))])
            return sha256(encode([ids, reset, self.capture(db, ids, reset), evidence]).encode()).hexdigest()
        for table in ("attempt", "flashcard_rating", "flashcard_self", "study_progress"):
            evidence.append([tuple(row) for row in db.execute(f"""SELECT * FROM {table}
                WHERE card_id IN (SELECT value FROM json_each(?)) ORDER BY rowid""", (scope,))])
        evidence.append([tuple(row) for row in db.execute("""SELECT a.id,a.payload_json FROM attempt a
            JOIN session s ON s.id=a.session_id WHERE EXISTS (
              SELECT 1 FROM json_each(json_extract(s.snapshot_json,
                '$.questions[' || json_extract(a.payload_json,'$.index') || '].refs')) ref
              WHERE json_extract(ref.value,'$[0]') IN (SELECT value FROM json_each(?))
                AND json_array_length(json_extract(s.snapshot_json,
                '$.questions[' || json_extract(a.payload_json,'$.index') || '].refs'))>1)
            ORDER BY a.rowid""", (scope,))])
        evidence.append([tuple(row) for row in db.execute("""SELECT id,outcome FROM offline_event
            WHERE alternative IS NOT NULL AND json_extract(outcome,'$.status') IN ('recorded','kept-offline')
              AND json_extract(payload,'$.card') IN (SELECT value FROM json_each(?)) ORDER BY rowid""", (scope,))])
        wanted = set(ids)
        games = db.execute("""SELECT snapshot_json FROM session WHERE mode='game' AND subject_id='owner'
                             AND status IN ('active','closed') ORDER BY id""")
        evidence.append([item for (raw,) in games for item in json.loads(raw)["state"].get("study", ()) if item["card"] in wanted])
        return sha256(encode([self.capture(db, ids, reset), evidence]).encode()).hexdigest()

    def undo_points(self):
        with database(self.library.path) as db:
            return [dict(row) for row in db.execute("""SELECT id,kind,created_at,with_cards
                FROM progress_undo WHERE restored_at IS NULL ORDER BY rowid DESC LIMIT 10""")]

    def undo_plan(self, db, ident):
        point = db.execute("SELECT * FROM progress_undo WHERE id=? AND restored_at IS NULL", (ident,)).fetchone()
        if not point:
            raise Missing("Brak dostępnego punktu cofania resetu.")
        saved = json.loads(point["snapshot"])
        ids, reset = saved["ids"], saved["reset"]
        present = db.execute("SELECT count(*) FROM card WHERE id IN (SELECT value FROM json_each(?))",
                             (encode(ids),)).fetchone()[0]
        if present != len(ids):
            raise Conflict("Część fiszek z resetu została usunięta.")
        if reset["kind"] == "round":
            Learning.load(db, reset["session"])
        if self.guard(db, ids, reset) != point["guard"]:
            raise Conflict("Od resetu zapisano nowe oceny lub zmieniono postępy w tym zakresie.")
        return saved, {"kind": point["kind"], "cards": len(ids), "token": point["guard"]}

    def undo_preview(self, ident):
        with database(self.library.path, snapshot=True) as db:
            return self.undo_plan(db, ident)[1]

    def undo(self, actor, command, ident, token):
        def apply(db):
            data, details = self.undo_plan(db, ident)
            if token != details["token"]:
                raise Conflict("Punkt cofania się zmienił. Odśwież podgląd.")
            ids, previous = data["ids"], data["previous"]
            scope = encode(ids)
            if "cutoffs" in previous:
                db.execute("DELETE FROM progress_reset WHERE card_id IN (SELECT value FROM json_each(?))", (scope,))
                db.executemany("INSERT INTO progress_reset(card_id,path_attempt,path_at,history_attempt) VALUES (?,?,?,?)",
                               [(row["card_id"], row["path_attempt"], row["path_at"], row["history_attempt"])
                                for row in previous["cutoffs"]])
            if "schedules" in previous:
                self.reset_fsrs(db, ids)
                for schedule in previous["schedules"]:
                    from server.flashcards import Flashcards
                    Flashcards.save_memory(db, schedule["card_id"], schedule["knowledge_revision"], schedule)
            if "image_recall" in previous:
                db.executemany("""INSERT INTO image_recall_state VALUES (:card_id,:side,:image_digest,:region_id,
                    :generation,:mode,:region_version,:attempts,:hits,:streak,:needs_work,:last_result,:last_at)""",
                               previous["image_recall"])
            if "history_since" in previous:
                db.execute("""INSERT INTO progress_config(owner,history_since_ms) VALUES('owner',?)
                             ON CONFLICT(owner) DO UPDATE SET history_since_ms=excluded.history_since_ms""",
                           (previous["history_since"] or 0,))
            if "round" in previous:
                state = previous["round"]
                db.execute("UPDATE session SET snapshot_json=?,status=?,position=?,revision=revision+1 WHERE id=?",
                           (state["snapshot_json"], state["status"], state["position"], state["id"]))
            db.execute("UPDATE progress_undo SET restored_at=? WHERE id=?", (now(), ident))
            self.library._event(db, "study")
            return {"cards": len(ids)}
        return self.library._command(actor, command, "progress/undo", [ident, token], apply)

    def apply(self, actor, command, reset, token):
        payload = [reset, token]
        fingerprint = sha256(encode(["progress/reset", command["base_revision"], payload]).encode()).hexdigest()
        if command["installation_id"] != self.library.installation_id:
            raise Conflict("Inna instalacja LernBetter.")
        with self.library.media_lock:
            with database(self.library.path, snapshot=True) as db:
                previous = db.execute("SELECT actor,fingerprint,response_json FROM operation WHERE id=?",
                                      (command["operation_id"],)).fetchone()
                if previous:
                    if (previous["actor"], previous["fingerprint"]) != (actor, fingerprint):
                        raise Conflict("Identyfikator operacji ma już inne przypisanie.")
                    return json.loads(previous["response_json"])
                if self.details(db, reset)[1]["token"] != token:
                    raise Conflict("Zakres resetu się zmienił. Odśwież podgląd.")
            backup_id = uuid4()
            private = self.library.media_secret is not None
            directory = self.library.root / "backups"
            file = f"before-progress-{backup_id.hex}" + (".sqlite3" if private else ".zip")
            if not private:
                saved = make_backup(self.library, directory / file, reason="progress_reset")

            def commit(db):
                ids, details = self.details(db, reset)
                if details["token"] != token:
                    raise Conflict("Dane zmieniły się podczas tworzenia kopii. Odśwież podgląd.")
                if private:
                    # The write transaction freezes the committed state for the backup reader.
                    directory.mkdir(parents=True, exist_ok=True)
                    with TemporaryDirectory(dir=directory, prefix=".progress-") as work:
                        staged = Path(work) / "snapshot.sqlite3"
                        snapshot_private_database(self.library.path, staged)
                        staged.rename(directory / file)
                    record = str(backup_id), now()
                else:
                    record = saved["id"], saved["created_at"]
                kind = reset["kind"]
                previous = self.capture(db, ids, reset)
                if kind == "round":
                    self.reset_round(db, reset["session"])
                elif kind == "fsrs":
                    self.reset_fsrs(db, ids)
                elif kind == "image_recall":
                    db.execute("DELETE FROM image_recall_state WHERE card_id IN (SELECT value FROM json_each(?))", (encode(ids),))
                else:
                    from server.contrast import affected_cycles, cancel_cycles
                    cancel_cycles(db, affected_cycles(db, ids))
                    self.cutoff(db, ids, kind, reset["filters"])
                if private and kind != "image_recall":
                    db.execute("UPDATE offline_generation SET id=?", (str(uuid4()),))
                    db.execute("DELETE FROM offline_reservation")
                db.execute("INSERT INTO progress_undo VALUES (?,?,?,?,?,?,NULL)",
                           (str(backup_id), kind, now(), len(ids),
                            encode({"ids": ids, "reset": reset, "previous": previous}), self.guard(db, ids, reset)))
                db.execute("DELETE FROM progress_undo WHERE rowid NOT IN (SELECT rowid FROM progress_undo ORDER BY rowid DESC LIMIT 10)")
                db.execute("INSERT INTO backup_record VALUES (?,'progress_reset',?)", record)
                self.library._event(db, "study")
                return {"backup": file, "kind": kind, "affected": details["affected"], "contrast_checks": details["contrast_checks"]}

            result = self.library._command(actor, command, "progress/reset", payload, commit)
            if private:
                try:
                    points = sorted(directory.glob("before-progress-*.sqlite3"),
                                    key=lambda path: path.stat().st_mtime_ns, reverse=True)
                    for point in points[PRIVATE_RESET_POINTS:]:
                        point.unlink(missing_ok=True)
                except OSError:
                    # A housekeeping error must not report a committed reset as failed.
                    pass
            return result

    @staticmethod
    def reset_round(db, ident):
        _, snapshot = Learning.load(db, ident)
        snapshot.setdefault("skipped_rounds", []).append(snapshot["round"])
        snapshot.update(round=snapshot["round"] + 1, phase="question", helped=False, last_attempt=None)
        db.execute("""UPDATE session SET snapshot_json=?,status='active',position=0,revision=revision+1 WHERE id=?""",
                   (encode(snapshot), ident))

    @staticmethod
    def reset_fsrs(db, ids):
        scope = json.dumps(ids)
        db.execute("DELETE FROM flashcard_schedule WHERE card_id IN (SELECT value FROM json_each(?))", (scope,))
        db.execute("""UPDATE flashcard_player SET undo_json=NULL,
            state_json=json_set(state_json,'$.offer',NULL,'$.flipped',json('false')), revision=revision+1
            WHERE active=1 AND (mode='review' OR json_extract(undo_json,'$.rating_id') IS NOT NULL)
            AND EXISTS (SELECT 1 FROM json_each(cards_json) AS card
                        WHERE card.key IN (SELECT value FROM json_each(?)))""", (scope,))

    def cutoff(self, db, ids, kind, filters):
        boundary = db.execute("SELECT coalesce(max(rowid),0) FROM attempt").fetchone()[0]
        instant = self.report.clock()
        if kind == "path":
            db.executemany("""INSERT INTO progress_reset(card_id,path_attempt,path_at) VALUES (?,?,?)
                              ON CONFLICT(card_id) DO UPDATE SET path_attempt=excluded.path_attempt,path_at=excluded.path_at""",
                           ((ident, boundary, instant.isoformat()) for ident in ids))
        else:
            db.executemany("""INSERT INTO progress_reset(card_id,history_attempt) VALUES (?,?) ON CONFLICT(card_id)
                              DO UPDATE SET history_attempt=excluded.history_attempt""", ((ident, boundary) for ident in ids))
            if not any(filters.values()):
                db.execute("""INSERT INTO progress_config(owner,history_since_ms) VALUES ('owner',?) ON CONFLICT(owner)
                              DO UPDATE SET history_since_ms=excluded.history_since_ms""", (millis(instant),))
