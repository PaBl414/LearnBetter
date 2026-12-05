"""Preview narrowly scoped resets and back them up before committing."""

from hashlib import sha256
import json
from uuid import uuid4

from server.backup import make_backup
from server.database import database
from server.learning import Learning
from server.library import Conflict, encode
from server.progress import ProgressReport, millis


class Resets:
    def __init__(self, library, report=None):
        self.library = library
        self.report = report or ProgressReport(library)

    def details(self, db, reset):
        kind = reset["kind"]
        when = db.execute("SELECT coalesce(max(seq),0) FROM change_event").fetchone()[0]
        if kind == "round":
            row, snapshot = Learning.load(db, reset["session"])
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
        token = sha256(encode([reset, ids, version, affected]).encode()).hexdigest()
        return ids, {"kind": kind, "cards": len(ids), "affected": affected, "token": token}

    def preview(self, reset):
        with database(self.library.path, snapshot=True) as db:
            return self.details(db, reset)[1]

    def apply(self, actor, command, reset, token):
        if self.library.media_secret:
            raise Conflict("Reset postępów wymaga kopii. Użyj trybu, który obsługuje odtwarzanie kopii kont.")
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
            file = "before-progress-" + uuid4().hex + ".zip"
            saved = make_backup(self.library, self.library.root / "backups" / file, reason="progress_reset")

            def commit(db):
                ids, details = self.details(db, reset)
                if details["token"] != token:
                    raise Conflict("Dane zmieniły się podczas tworzenia kopii. Odśwież podgląd.")
                kind = reset["kind"]
                if kind == "round":
                    self.reset_round(db, reset["session"])
                elif kind == "fsrs":
                    self.reset_fsrs(db, ids)
                else:
                    self.cutoff(db, ids, kind, reset["filters"])
                db.execute("INSERT INTO backup_record VALUES (?,'progress_reset',?)", (saved["id"], saved["created_at"]))
                self.library._event(db, "study")
                return {"backup": file, "kind": kind, "affected": details["affected"]}

            return self.library._command(actor, command, "progress/reset", payload, commit)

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
