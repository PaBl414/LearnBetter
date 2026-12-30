"""Password-encrypted transfer of one owner's learning data."""

from bisect import bisect_right
from hashlib import sha256
from io import BytesIO
import json
import re
import secrets
from zipfile import ZIP_STORED, BadZipFile, ZipFile

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from server.database import CURRENT_REVISION, database
from server.library import Conflict
from server.maintenance import key


MAGIC = b"LernBetterLibrary\x01"
MAX_ARCHIVE = 64 * 1024**2
CONTRAST_TABLES = frozenset({"contrast_pair", "contrast_note", "contrast_checkpoint"})
CAPACITY_TABLES = frozenset({"study_capacity", "study_capacity_day", "study_capacity_goal", "study_capacity_reminder"})
IMAGE_TABLES = frozenset({"image_region_generation", "image_recall_state", "image_recall_session"})
TABLES = (
    "material", "folder", "tag", "folder_material", "material_tag", "media", "material_media",
    "card", "card_media", "source", "source_fragment", "document_import", "card_source", "document_piece",
    "editor_draft", "studio_item",
    "session", "attempt", "study_progress", "card_star", "assessment_correction", "flashcard_settings",
    "flashcard_player", "flashcard_schedule", "flashcard_self", "flashcard_rating", "exam_run", "exam_issue",
    "progress_reset", "progress_activity", "progress_config", "study_goal", "notification", "study_reminder",
    "game_result", "preference", "study_setting", "study_snooze", "card_workshop",
    "contrast_pair", "contrast_note", "contrast_checkpoint", "study_capacity", "study_capacity_day",
    "study_capacity_goal", "study_capacity_reminder", "image_region_generation", "image_recall_state", "image_recall_session",
)


def portable_row(table, row):
    row = dict(row)
    if table in {"session", "image_recall_session"}:
        row["leading_device"] = None
    elif table == "document_import":
        row["worker"] = None
    if "actor" in row:
        row["actor"] = "portable-owner"
    if table == "flashcard_player":
        state = json.loads(row["state_json"])
        state["auto_owner"] = None
        row["state_json"] = json.dumps(state, ensure_ascii=False, separators=(",", ":"))
        row["undo_json"] = None
    return row


def export_library(library, password):
    archive = BytesIO()
    with library.media_lock, database(library.path, snapshot=True) as db, ZipFile(archive, "w", ZIP_STORED) as out:
        tables = {}
        sizes = dict(db.execute("SELECT digest,bytes FROM quota_ref WHERE bytes>0"))
        if sum(sizes.values()) > MAX_ARCHIVE:
            raise ValueError("Biblioteka przekracza rozmiar pojedynczego archiwum.")
        detached = {row[0] for row in db.execute("""SELECT id FROM session WHERE
            json_extract(snapshot_json,'$.contrast_checkpoint_id') IS NOT NULL AND position<2""")}
        attempt_order = [row[0] for row in db.execute("SELECT rowid FROM attempt ORDER BY rowid")]
        for table in TABLES:
            query = f'SELECT * FROM "{table}"'
            if table == "preference":
                query += " WHERE scope='global'"
            elif table == "media":
                query += " WHERE digest IN (SELECT digest FROM quota_ref)"
            elif table == "attempt":
                query += " ORDER BY rowid"
            elif table == "contrast_checkpoint":
                query += " WHERE status<>'cancelled'"
            rows = [portable_row(table, row) for row in db.execute(query)]
            if table == "session":
                rows = [row for row in rows if row["id"] not in detached]
            elif table == "contrast_checkpoint":
                rows = [row | {"status": "armed", "session_id": None} if row["status"] == "active" else row for row in rows]
            elif table == "progress_reset":
                for row in rows:
                    for field in ("path_attempt", "history_attempt"):
                        row[field] = bisect_right(attempt_order, row[field])
            tables[table] = rows
        manifest = json.dumps({"schema": CURRENT_REVISION, "tables": tables}, ensure_ascii=False,
                              separators=(",", ":")).encode()
        if len(manifest) + sum(sizes.values()) > MAX_ARCHIVE - 65536:
            raise ValueError("Biblioteka przekracza rozmiar pojedynczego archiwum.")
        out.writestr("library.json", manifest)
        for digest, size in sizes.items():
            raw = library.media_path(digest).read_bytes()
            if len(raw) != size or sha256(raw).hexdigest() != digest:
                raise ValueError("W bibliotece jest uszkodzony załącznik.")
            out.writestr("media/" + digest, raw)
    salt, nonce = secrets.token_bytes(16), secrets.token_bytes(12)
    header = MAGIC + salt + nonce
    encrypted = header + AESGCM(key(password, salt)).encrypt(nonce, archive.getvalue(), header)
    if len(encrypted) > MAX_ARCHIVE:
        raise ValueError("Biblioteka przekracza rozmiar pojedynczego archiwum.")
    return encrypted


def read_library(data, password):
    offset = len(MAGIC)
    if len(data) > MAX_ARCHIVE or not data.startswith(MAGIC) or len(data) <= offset + 44:
        raise ValueError("Nieobsługiwane archiwum biblioteki.")
    salt, nonce = data[offset:offset+16], data[offset+16:offset+28]
    header = data[:offset+28]
    try:
        raw = AESGCM(key(password, salt)).decrypt(nonce, data[len(header):], header)
        with ZipFile(BytesIO(raw)) as archive:
            entries = archive.infolist()
            if (sum(entry.file_size for entry in entries) > MAX_ARCHIVE or
                    len({entry.filename for entry in entries}) != len(entries) or
                    any(entry.compress_type != ZIP_STORED for entry in entries)):
                raise ValueError
            manifest = json.loads(archive.read("library.json"))
            if not isinstance(manifest, dict) or not isinstance(manifest.get("tables"), dict):
                raise ValueError
            table_set = set(manifest["tables"])
            additions = {"document_import", "studio_item"}
            schema = manifest.get("schema")
            missing = {
                "0016_catalog_search": IMAGE_TABLES | CAPACITY_TABLES | CONTRAST_TABLES | {"study_setting", "study_snooze", "card_workshop"},
                "0017_study_coaching": IMAGE_TABLES | CAPACITY_TABLES | CONTRAST_TABLES | {"card_workshop"},
                "0018_card_workshop": IMAGE_TABLES | CAPACITY_TABLES | CONTRAST_TABLES,
                "0019_contrast": IMAGE_TABLES | CAPACITY_TABLES,
                "0020_study_capacity": IMAGE_TABLES,
                CURRENT_REVISION: set(),
            }.get(schema)
            if missing is None:
                raise ValueError
            expected = set(TABLES) - missing
            if schema in ("0016_catalog_search", "0017_study_coaching", "0018_card_workshop") and not table_set & additions:
                expected -= additions
            if table_set != expected:
                raise ValueError
            manifest["tables"].update({table: [] for table in set(TABLES) - expected})
            tables = manifest["tables"]
            if any(not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows)
                   for rows in tables.values()):
                raise ValueError
            from server.workshop_models import validate_archive_row
            for row in tables["card_workshop"]:
                validate_archive_row(row)
            validate_contrast(tables)
            from server.study_capacity import validate_archive_capacity
            validate_archive_capacity(tables)
            from server.image_recall import validate_archive
            validate_archive(tables)
            blobs = {}
            for row in tables["media"]:
                digest, size = row["digest"], row["byte_count"]
                if not re.fullmatch(r"[a-f0-9]{64}", digest) or digest in blobs:
                    raise ValueError
                path = "media/" + digest
                if archive.getinfo(path).file_size != size:
                    raise ValueError
                blob = archive.read(path)
                if sha256(blob).hexdigest() != digest:
                    raise ValueError
                blobs[digest] = blob
            if set(archive.namelist()) != {"library.json", *("media/" + digest for digest in blobs)}:
                raise ValueError
            return tables, blobs
    except (InvalidTag, BadZipFile, IndexError, KeyError, TypeError, ValueError, UnicodeError) as error:
        raise ValueError("Nieprawidłowe hasło, uszkodzone archiwum lub niezgodna wersja biblioteki.") from error


def populate(library, db, tables, blobs, account, created=None):
    if any(db.execute(f'SELECT 1 FROM "{table}" LIMIT 1').fetchone()
           for table in ("material", "folder", "tag", "session", "flashcard_schedule", "study_goal", "card_workshop",
                         "study_capacity")):
        raise Conflict("Biblioteka docelowa musi być pusta.")
    db.execute("PRAGMA defer_foreign_keys=ON")
    for table in ("preference", "progress_config", "flashcard_settings", "notification", "notification_read",
                  "operation", "change_event", "progress_activity", "study_setting", "study_snooze", "progress_undo"):
        db.execute(f'DELETE FROM "{table}"')
    for table in TABLES:
        columns = [row[1] for row in db.execute(f'PRAGMA table_info("{table}")')]
        fields = ",".join(f'"{column}"' for column in columns)
        params = ",".join("?" for _ in columns)
        rows = tables[table]
        if any(set(row) != set(columns) for row in rows):
            raise ValueError("Archiwum zawiera niezgodne dane biblioteki.")
        if table == "media" and created is not None:
            for row in rows:
                digest = row["digest"]
                path = library.media_path(digest).path
                if not path.exists():
                    created.append(path)
                library.store_media(db, BytesIO(blobs[digest]), digest, len(blobs[digest]))
            continue
        if table == "studio_item" and account:
            rows = [portable_row(table, row) | {"actor": account} for row in rows]
            db.executemany(f'INSERT INTO "{table}" ({fields}) VALUES ({params})',
                           (tuple(row[column] for column in columns) for row in rows))
            continue
        db.executemany(f'INSERT {"OR IGNORE " if table=="media" else ""}INTO "{table}" ({fields}) VALUES ({params})',
                       (tuple(portable_row(table, row)[column] for column in columns) for row in rows))
    if db.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("Archiwum zawiera niekompletne odwołania.")


def validate_contrast(tables):
    from server.contrast import instant_utc
    cards = {row["id"]: row["material_id"] for row in tables["card"]}
    sessions = {row["id"]: row for row in tables["session"]}
    for pair in tables["contrast_pair"]:
        if cards.get(pair["a_id"]) != pair["material_id"] or cards.get(pair["b_id"]) != pair["material_id"]:
            raise ValueError("Para fiszek należy do innego zestawu.")
        instant_utc(pair["created_at"])
        if pair["snoozed_until"]:
            instant_utc(pair["snoozed_until"])
        if pair["ignored_through"]:
            boundary = json.loads(pair["ignored_through"])
            instant_utc(boundary["at"])
            if not isinstance(boundary["id"], str):
                raise ValueError("Nieprawidłowa granica pomyłek.")
    for cycle in tables["contrast_checkpoint"]:
        instant_utc(cycle["armed_at"])
        instant_utc(cycle["eligible_at"])
        if cycle["status"] == "armed" and cycle["session_id"] is None:
            continue
        session = sessions.get(cycle["session_id"])
        snapshot = json.loads(session["snapshot_json"]) if session else None
        if (cycle["status"] != "completed" or not isinstance(snapshot, dict) or session["mode"] != "questions" or
                session["status"] != "closed" or session["position"] != 2 or
                snapshot.get("contrast_checkpoint_id") != cycle["id"]):
            raise ValueError("Archiwum zawiera nieprawidłowy cykl sprawdzenia.")


class PreviewRollback(Exception):
    pass


def preview_library(library, data, password, limit, account=None):
    from server.quota import totals
    tables, blobs = read_library(data,password)
    # Simulate SQL and counters in a rolled-back transaction. Never write media or emit events.
    with library.media_lock:
        try:
            with database(library.path, write=True, enforce_quota=False) as db:
                populate(library,db,tables,blobs,account)
                projected = sum(totals(db).values())
                report = {"sets":sum(row.get("kind")=="set" for row in tables["material"]),
                          "cards":len(tables["card"]), "documents":len(tables["document_import"]),
                          "attempts":len(tables["attempt"]), "media":len(blobs), "workshops":len(tables["card_workshop"]),
                          "projected":projected,"limit":limit,"fits":projected<=limit}
                raise PreviewRollback
        except PreviewRollback:
            return report


def import_library(library, data, password, account=None):
    tables, blobs = read_library(data,password)
    with library.media_lock:
        created = []
        try:
            with database(library.path,write=True) as db:
                populate(library,db,tables,blobs,account,created)
                library._event(db,"all")
        except BaseException:
            for path in created:
                path.unlink(missing_ok=True)
            raise
