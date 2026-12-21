"""Library commands, media and preferences shared by HTTPS and the Windows panel."""

from contextlib import contextmanager
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import tempfile
from threading import RLock
import time
from uuid import uuid4

from server.change_feed import after_commit, changes_for

from server.backup import DATABASE_FILE, copy_and_hash, fingerprint, make_backup, media_key
from server.database import CURRENT_REVISION, SUPPORTED_BACKUPS, database, migrate, now, revision
from server.private_media import PrivateMedia
from server.maintenance_files import write_atomic


PREFERENCES = {
    "theme": "system", "language": "pl", "text_size": 100, "letter_spacing": 0, "line_spacing": 150,
    "reduce_motion": False, "high_contrast": False, "hide_time": False, "hide_streak": False,
    "volume": 80, "front_voice": "", "back_voice": "", "front_speed": 100, "back_speed": 100,
    "letter_shortcuts": True, "study_sounds": False,
}
DEVICE_FIELDS = frozenset({
    "text_size", "letter_spacing", "line_spacing", "reduce_motion", "high_contrast",
    "hide_time", "hide_streak", "volume", "letter_shortcuts", "study_sounds",
})
DEMO = (
    ("Allel", "Wariant danego genu."),
    ("Genotyp", "Zestaw alleli osobnika."),
    ("Fenotyp", "Obserwowalne cechy osobnika."),
    ("Homozygota", "Osobnik z dwoma jednakowymi allelami danego genu."),
    ("Heterozygota", "Osobnik z dwoma różnymi allelami danego genu."),
    ("Gen", "Odcinek DNA niosący informację potrzebną do powstania produktu funkcjonalnego."),
)
PUBLIC_MATERIAL = """(m.kind<>'document' OR EXISTS (
    SELECT 1 FROM source s JOIN document_import d ON d.source_id=s.id
    WHERE s.material_id=m.id AND d.status='published'))"""


class Conflict(Exception):
    pass


class Missing(Exception):
    pass


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


class Library:
    current_revision = CURRENT_REVISION

    def __init__(self, root, *, media_secret=None):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.path = self.root / DATABASE_FILE
        self.media_lock = RLock()
        self.media_secret = media_secret
        with database(self.path) as db:
            previous = revision(db)
            has_tables = db.execute("SELECT 1 FROM sqlite_schema WHERE type='table'").fetchone()
            if (previous is None and has_tables) or (previous is not None and previous not in SUPPORTED_BACKUPS):
                raise ValueError("Nieznany schemat bazy. Użyj właściwej wersji LernBetter.")
            db.execute("PRAGMA journal_mode = WAL")
        saved = None
        if previous != CURRENT_REVISION:
            if previous is not None and not self.media_secret:
                saved = make_backup(self, self.root / "backups" / f"before-{previous}-{uuid4().hex}.zip", reason="migration")
            migrate(self.path, CURRENT_REVISION)
        with database(self.path, write=True) as db:
            db.execute("INSERT OR IGNORE INTO installation(slot, id) VALUES (1, ?)", (str(uuid4()),))
            if saved:
                db.execute("INSERT INTO backup_record VALUES (?, 'migration', ?)", (saved["id"], saved["created_at"]))
            self.installation_id = db.execute("SELECT id FROM installation WHERE slot=1").fetchone()[0]
        self.prune_abandoned_media()

    def _command(self, actor, command, kind, payload, apply):
        if command["installation_id"] != self.installation_id:
            raise Conflict("Inna instalacja LernBetter.")
        digest = sha256(encode([kind, command["base_revision"], payload]).encode()).hexdigest()
        with database(self.path, write=True) as db:
            prior = db.execute("SELECT actor, fingerprint, response_json FROM operation WHERE id=?",
                               (command["operation_id"],)).fetchone()
            if prior:
                if (prior["actor"], prior["fingerprint"]) != (actor, digest):
                    raise Conflict("Identyfikator operacji ma już inne przypisanie.")
                return json.loads(prior["response_json"])
            result = apply(db)
            db.execute("INSERT INTO operation VALUES (?, ?, ?, ?, ?)",
                       (command["operation_id"], actor, digest, json.dumps(result, ensure_ascii=False), now()))
            return result

    def _event(self, db, topic, entity=None):
        db.execute("INSERT INTO change_event(topic, entity_id, created_at) VALUES (?, ?, ?)", (topic, entity, now()))
        after_commit(db, changes_for(self.path.resolve()).emit)

    def change_number(self):
        with database(self.path) as db:
            return db.execute("SELECT coalesce(max(seq), 0) FROM change_event").fetchone()[0]

    def changes(self, after):
        with database(self.path, snapshot=True) as db:
            entries = db.execute("SELECT seq, topic FROM change_event WHERE seq > ? ORDER BY seq LIMIT 101",
                                 (after,)).fetchall()
            newest = db.execute("SELECT coalesce(max(seq), 0) FROM change_event").fetchone()[0]
        if after > newest or len(entries) > 100 or (entries and entries[0]["seq"] != after + 1):
            return {"seq": newest, "topics": ["all"]}
        return {"seq": newest, "topics": sorted({row["topic"] for row in entries})}

    def materials(self):
        with database(self.path) as db:
            return [dict(row) for row in db.execute(
                f"""SELECT m.id, m.title, m.description, m.kind, m.updated_at, count(card.id) AS card_count
                   FROM material m LEFT JOIN card ON card.material_id=m.id AND card.available=1
                   WHERE m.trashed_at IS NULL AND m.archived_at IS NULL AND {PUBLIC_MATERIAL}
                   GROUP BY m.id ORDER BY m.updated_at DESC, m.title, m.id"""
            )]

    def recent_materials(self):
        from server.study_coach import review_status
        from server.review_scheduler import utc_now

        with database(self.path, snapshot=True) as db:
            items = [dict(row) for row in db.execute("""SELECT m.id,m.title,m.description,m.kind,m.updated_at,
                count(c.id) AS card_count FROM material m LEFT JOIN card c ON c.material_id=m.id AND c.available=1
                WHERE m.kind='set' AND m.trashed_at IS NULL AND m.archived_at IS NULL GROUP BY m.id""")]
            review_status(db, items, utc_now(), self)
            items.sort(key=lambda item: (item["last_studied_at"] or "", item["updated_at"], item["id"]), reverse=True)
            return items[:5]

    def material(self, material_id):
        with database(self.path, snapshot=True) as db:
            row = db.execute(f"SELECT * FROM material m WHERE m.id=? AND trashed_at IS NULL AND {PUBLIC_MATERIAL}",
                             (material_id,)).fetchone()
            if row is None:
                raise Missing("Brak materiału.")
            cards = db.execute("SELECT id, front, back FROM card WHERE material_id=? AND available=1 ORDER BY position",
                               (material_id,)).fetchall()
            return {**dict(row), "cards": [dict(card) for card in cards]}

    def seed_demo(self, actor, command):
        def apply(db):
            material_id = db.execute("SELECT demo_id FROM installation WHERE slot=1").fetchone()[0]
            if material_id:
                return {"id": material_id}
            material_id = str(uuid4())
            timestamp = now()
            db.execute("""INSERT INTO material(id, kind, title, description, created_at, updated_at)
                          VALUES (?, 'set', 'Genetyka · podstawy', 'Przykładowy zestaw sześciu fiszek.', ?, ?)""",
                       (material_id, timestamp, timestamp))
            db.executemany("INSERT INTO card(id, material_id, position, front, back) VALUES (?, ?, ?, ?, ?)", (
                (str(uuid4()), material_id, i, front, back) for i, (front, back) in enumerate(DEMO)
            ))
            db.execute("UPDATE installation SET demo_id=? WHERE slot=1", (material_id,))
            db.execute("INSERT INTO notification VALUES (?, 'demo_created', ?)", (material_id, timestamp))
            self._event(db, "library", material_id)
            self._event(db, "notifications")
            return {"id": material_id}
        return self._command(actor, command, "demo", {}, apply)

    def preferences(self, device_id, fallback=None):
        with database(self.path, snapshot=True) as db:
            return self._preferences(db, device_id, fallback)

    @staticmethod
    def _preferences(db, device_id, fallback=None):
        rows = {row["scope"]: row for row in db.execute(
            "SELECT * FROM preference WHERE scope IN ('global', ?, ?)", (device_id, fallback)
        )}
        global_row = rows.get("global")
        local_row = rows.get(device_id) or rows.get(fallback)
        return {
            "global": {**PREFERENCES, **(json.loads(global_row["values_json"]) if global_row else {})},
            "local": json.loads(local_row["values_json"]) if local_row else {},
            "global_revision": global_row["revision"] if global_row else 0,
            "local_revision": local_row["revision"] if local_row else 0,
        }

    def set_preferences(self, actor, command, mode, values, fallback=None):
        scope = "global" if mode == "global" else actor
        def apply(db):
            row = db.execute("SELECT revision, values_json FROM preference WHERE scope=?", (scope,)).fetchone()
            if row is None and mode == "local" and fallback is not None:
                row = db.execute("SELECT revision, values_json FROM preference WHERE scope=?", (fallback,)).fetchone()
            current = row["revision"] if row else 0
            if current != command["base_revision"]:
                raise Conflict("Preferencje zmieniły się na innym urządzeniu.")
            merged = json.loads(row["values_json"]) if row else {}
            for key, value in values.items():
                if value is None:
                    merged.pop(key, None)
                else:
                    merged[key] = value
            db.execute("""INSERT INTO preference VALUES (?, ?, ?) ON CONFLICT(scope)
                          DO UPDATE SET revision=excluded.revision, values_json=excluded.values_json""",
                       (scope, current + 1, encode(merged)))
            self._event(db, "preferences")
            return self._preferences(db, actor, fallback)
        return self._command(actor, command, f"preferences/{mode}", values, apply)

    def notifications(self, actor):
        with database(self.path) as db:
            return [dict(row) for row in db.execute(
                """SELECT notification.id, kind, notification.created_at, notification_read.read_at IS NOT NULL AS read,
                   study_goal.title
                   FROM notification LEFT JOIN notification_read
                   ON notification_read.notification_id=notification.id AND device_id=?
                   LEFT JOIN study_reminder ON study_reminder.notice_id=notification.id
                   LEFT JOIN study_goal ON study_goal.id=study_reminder.goal_id
                   ORDER BY notification.created_at DESC, notification.id LIMIT 100""", (actor,)
            )]

    def read_notifications(self, actor, command, ids):
        def apply(db):
            db.executemany("""INSERT OR IGNORE INTO notification_read
                           SELECT ?, id, ? FROM notification WHERE id=?""",
                           ((actor, now(), item) for item in ids))
            self._event(db, "notifications")
            return {"ok": True}
        return self._command(actor, command, "notifications/read", ids, apply)

    def submit_attempt(self, actor, command, *, session_id, card_id, correct, direction, payload, rule_version):
        def apply(db):
            session = db.execute("SELECT * FROM session WHERE id=?", (session_id,)).fetchone()
            card = db.execute("SELECT material_id, knowledge_revision FROM card WHERE id=?", (card_id,)).fetchone()
            if session is None or card is None or session["material_id"] != card["material_id"]:
                raise Missing("Brak sesji lub karty.")
            if (session["status"] != "active" or session["revision"] != command["base_revision"]
                    or session["leading_device"] != actor):
                raise Conflict("Sesja została zmieniona.")
            attempt_id = str(uuid4())
            knowledge = card["knowledge_revision"]
            db.execute("INSERT INTO attempt VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                       (attempt_id, session_id, card_id, knowledge, encode(payload), int(correct), rule_version, now()))
            db.execute("UPDATE session SET position=position+1, revision=revision+1 WHERE id=?", (session_id,))
            db.execute("""INSERT INTO study_progress(subject_id, card_id, direction, knowledge_revision,
                          correct_count, attempt_count) VALUES (?, ?, ?, ?, ?, 1)
                          ON CONFLICT(subject_id, card_id, direction, knowledge_revision) DO UPDATE SET
                          correct_count=correct_count+excluded.correct_count, attempt_count=attempt_count+1""",
                       (session["subject_id"], card_id, direction, knowledge, int(correct)))
            self._event(db, "study", session_id)
            return {"attempt_id": attempt_id, "revision": session["revision"] + 1}
        return self._command(actor, command, "attempt", [session_id, card_id, correct, direction, payload, rule_version], apply)

    @contextmanager
    def stage_media(self, source, *, limit=None):
        if self.media_secret:
            with self.media_lock:
                output = BytesIO()
                digest, size = copy_and_hash(source, output, limit=limit or 12 * 1024**2)
                yield output, digest, size
            return
        staging = self.root / "media"
        staging.mkdir(exist_ok=True)
        with self.media_lock, tempfile.TemporaryDirectory(prefix=".incoming-", dir=staging) as folder:
            temp = Path(folder) / "blob"
            with temp.open("xb") as output:
                digest, size = copy_and_hash(source, output, limit=limit)
                output.flush()
                os.fsync(output.fileno())
            if fingerprint(temp) != (digest, size):
                raise OSError("Zapis pliku nie zgadza się z oryginałem.")
            yield temp, digest, size

    def store_media(self, db, temp, digest, size):
        final = self.root / media_key(digest)
        final.parent.mkdir(parents=True, exist_ok=True)
        if self.media_secret:
            blob = self.media_path(digest)
            if not final.exists():
                write_atomic(final, blob.seal(temp.getvalue()))
            elif sha256(blob.read_bytes()).hexdigest() != digest:
                raise OSError("Załącznik o tym skrócie jest uszkodzony.")
        elif final.exists():
            if fingerprint(final) != (digest, size):
                raise OSError("Plik o tym skrócie jest uszkodzony.")
        else:
            temp.rename(final)
        db.execute("INSERT OR IGNORE INTO media VALUES (?, ?, ?)", (digest, size, now()))

    def attach_media(self, source, material_id, purpose):
        with self.stage_media(source) as (temp, digest, size):
            try:
                with database(self.path, write=True) as db:
                    self.store_media(db, temp, digest, size)
                    db.execute("INSERT OR IGNORE INTO material_media VALUES (?, ?, ?)", (material_id, digest, purpose))
            except BaseException:
                if self.media_secret:
                    with database(self.path) as db:
                        if not db.execute("SELECT 1 FROM media WHERE digest=?", (digest,)).fetchone():
                            (self.root / media_key(digest)).unlink(missing_ok=True)
                raise
            return digest

    def media_path(self, digest):
        path = self.root / media_key(digest)
        return PrivateMedia(path, self.media_secret) if self.media_secret else path

    def remove_unreferenced_media(self):
        if not self.media_secret:
            return
        with self.media_lock:
            with database(self.path, write=True) as db:
                # Derive references from the schema so foreign-key relations added in
                # future migrations are also respected.
                references = []
                for (name,) in db.execute("SELECT name FROM pragma_table_list WHERE type='table'"):
                    table = '"' + name.replace('"', '""') + '"'
                    for fk in db.execute(f"PRAGMA foreign_key_list({table})"):
                        if fk["table"] == "media":
                            column = '"' + fk["from"].replace('"', '""') + '"'
                            references.append(f"NOT EXISTS (SELECT 1 FROM {table} WHERE {column}=media.digest)")
                if not references:
                    return
                removed = db.execute("DELETE FROM media WHERE " + " AND ".join(references) + " RETURNING digest").fetchall()
            for (digest,) in removed:
                (self.root / media_key(digest)).unlink(missing_ok=True)

    def prune_abandoned_media(self):
        cutoff = time.time() - 7 * 86400
        with self.media_lock, database(self.path) as db:
            recorded = {row[0] for row in db.execute("SELECT digest FROM media")}
            for path in (self.root / "media").glob("[0-9a-f][0-9a-f]/*"):
                if path.name in recorded or not path.is_file() or path.is_symlink() or path.parent.is_symlink():
                    continue
                try:
                    expected = self.root / media_key(path.name)
                except ValueError:
                    continue
                if path == expected and path.stat().st_mtime < cutoff:
                    path.unlink()
