"""Password-encrypted transfer of one owner's learning data."""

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
TABLES = (
    "material", "folder", "tag", "folder_material", "material_tag", "media", "material_media",
    "card", "card_media", "source", "source_fragment", "document_import", "card_source", "document_piece",
    "editor_draft", "studio_item",
    "session", "attempt", "study_progress", "card_star", "assessment_correction", "flashcard_settings",
    "flashcard_player", "flashcard_schedule", "flashcard_self", "flashcard_rating", "exam_run", "exam_issue",
    "progress_reset", "progress_activity", "progress_config", "study_goal", "notification", "study_reminder",
    "game_result", "preference", "study_setting", "study_snooze", "card_workshop",
)


def portable_row(table, row):
    row = dict(row)
    if table == "session":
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
        for table in TABLES:
            query = f'SELECT * FROM "{table}"'
            if table == "preference":
                query += " WHERE scope='global'"
            elif table == "media":
                query += " WHERE digest IN (SELECT digest FROM quota_ref)"
            tables[table] = [portable_row(table, row) for row in db.execute(query)]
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
            if not table_set & additions:
                manifest["tables"].update(document_import=[], studio_item=[])
                table_set |= additions
            previous = manifest.get("schema") == "0016_catalog_search"
            if previous and table_set == set(TABLES) - {"study_setting", "study_snooze", "card_workshop"}:
                manifest["tables"].update(study_setting=[], study_snooze=[], card_workshop=[])
            elif manifest.get("schema") == "0017_study_coaching" and table_set == set(TABLES) - {"card_workshop"}:
                manifest["tables"]["card_workshop"] = []
            elif manifest.get("schema") != CURRENT_REVISION or table_set != set(TABLES):
                raise ValueError
            tables = manifest["tables"]
            if any(not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows)
                   for rows in tables.values()):
                raise ValueError
            from server.workshop_models import validate_archive_row
            for row in tables["card_workshop"]:
                validate_archive_row(row)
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
           for table in ("material", "folder", "tag", "session", "flashcard_schedule", "study_goal", "card_workshop")):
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
