"""Coherent SQLite snapshots with verified content-addressed media."""

from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3
import tempfile
from uuid import uuid4
from zipfile import ZipFile

from server.database import SUPPORTED_BACKUPS, database, now, revision


DIGEST = re.compile(r"[0-9a-f]{64}")
DATABASE_FILE = "library.sqlite3"
MANIFEST_FILE = "manifest.json"
CHUNK = 1024 * 1024
MEDIA_QUERY = """
    SELECT digest, byte_count FROM media WHERE
    EXISTS (SELECT 1 FROM material_media WHERE material_media.digest = media.digest) OR
    EXISTS (SELECT 1 FROM card_media WHERE card_media.digest = media.digest) OR
    EXISTS (SELECT 1 FROM source WHERE source.digest = media.digest)
    ORDER BY digest
"""


def copy_and_hash(readable, writable=None, *, limit=None):
    digest = sha256()
    size = 0
    while chunk := readable.read(CHUNK):
        size += len(chunk)
        if limit is not None and size > limit:
            raise ValueError("Plik przekracza rozmiar z manifestu.")
        digest.update(chunk)
        if writable is not None:
            writable.write(chunk)
    return digest.hexdigest(), size


def fingerprint(path):
    with path.open("rb") as stream:
        return copy_and_hash(stream)


def media_key(digest):
    if not isinstance(digest, str) or not DIGEST.fullmatch(digest):
        raise ValueError("Nieprawidłowy klucz SHA-256.")
    return f"media/{digest[:2]}/{digest}"


def inspect_database(path):
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA query_only = ON")
        db.execute("PRAGMA trusted_schema = OFF")
        if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)] or db.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("Baza kopii nie przechodzi kontroli integralności.")
        version = revision(db)
        if version not in SUPPORTED_BACKUPS:
            raise ValueError("Nieobsługiwana wersja schematu w kopii.")
        query = MEDIA_QUERY
        if db.execute("SELECT 1 FROM sqlite_schema WHERE name='studio_item' AND type='table'").fetchone():
            query = query.replace("ORDER BY digest", "OR EXISTS (SELECT 1 FROM studio_item WHERE media_digest=media.digest) ORDER BY digest")
        if db.execute("SELECT 1 FROM sqlite_schema WHERE name='live_media' AND type='table'").fetchone():
            query = query.replace("ORDER BY digest", "OR EXISTS (SELECT 1 FROM live_media WHERE live_media.digest=media.digest) ORDER BY digest")
        media = [{"sha256": digest, "size": size} for digest, size in db.execute(query)]
        return version, media


def make_backup(library, destination, *, reason="manual"):
    if getattr(library, "media_secret", None):
        raise ValueError("Bibliotekę prywatną można zapisać tylko w zaszyfrowanej kopii kont.")
    target = Path(destination).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        raise FileExistsError(target)
    backup_id = str(uuid4())
    created_at = now()
    with library.media_lock, tempfile.TemporaryDirectory(prefix=".lernbetter-backup-", dir=target.parent) as temp:
        staging = Path(temp)
        copied_db = staging / DATABASE_FILE
        with database(library.path) as source, closing(sqlite3.connect(copied_db)) as copied:
            source.backup(copied)
            copied.execute("PRAGMA journal_mode = DELETE")
        version, media = inspect_database(copied_db)
        db_hash, db_size = fingerprint(copied_db)
        manifest = {
            "format": 1, "id": backup_id, "created_at": created_at, "schema": version,
            "database": {"sha256": db_hash, "size": db_size}, "media": media,
        }
        with ZipFile(staging / "snapshot.zip", "w") as archive:
            archive.write(copied_db, DATABASE_FILE)
            for item in media:
                entry = media_key(item["sha256"])
                with (library.root / entry).open("rb") as source, archive.open(entry, "w", force_zip64=True) as copied:
                    if copy_and_hash(source, copied, limit=item["size"]) != (item["sha256"], item["size"]):
                        raise ValueError(f"Zmieniona zawartość pliku {item['sha256']}.")
            archive.writestr(MANIFEST_FILE, json.dumps(manifest, ensure_ascii=False, indent=2))
        (staging / "snapshot.zip").rename(target)
    # A published backup remains usable even if writing its local registry fails.
    if reason == "manual" and version == library.current_revision:
        with database(library.path, write=True) as db:
            db.execute("INSERT INTO backup_record VALUES (?, ?, ?)", (backup_id, reason, created_at))
            db.execute("INSERT INTO notification VALUES (?, 'backup_created', ?)", (backup_id, created_at))
            db.execute("INSERT INTO change_event(topic, entity_id, created_at) VALUES ('notifications', NULL, ?)", (created_at,))
    return manifest


def manifest_entry(item):
    if not isinstance(item, dict) or set(item) != {"sha256", "size"}:
        raise ValueError("Nieprawidłowa pozycja manifestu.")
    media_key(item["sha256"])
    if type(item["size"]) is not int or item["size"] < 0:
        raise ValueError("Nieprawidłowy rozmiar pliku w manifeście.")
    return item


def restore_backup(source, destination):
    target = Path(destination).resolve()
    if target.exists() or not target.parent.is_dir():
        raise ValueError("Wybierz nazwę nowego katalogu w istniejącym folderze.")
    with tempfile.TemporaryDirectory(prefix=".lernbetter-restore-", dir=target.parent) as temp:
        staging = Path(temp) / "restored"
        staging.mkdir()
        with ZipFile(source) as archive:
            if archive.getinfo(MANIFEST_FILE).file_size > 16 * CHUNK:
                raise ValueError("Manifest kopii jest zbyt duży.")
            manifest = json.loads(archive.read(MANIFEST_FILE))
            if not isinstance(manifest, dict) or manifest.get("format") != 1 or not isinstance(manifest.get("media"), list):
                raise ValueError("Nieobsługiwany format kopii.")
            files = {
                DATABASE_FILE: manifest_entry(manifest.get("database")),
                **{media_key(manifest_entry(item)["sha256"]): item for item in manifest["media"]},
            }
            names = archive.namelist()
            if len(names) != len(files) + 1 or len(files) != len(manifest["media"]) + 1 or set(names) != set(files) | {MANIFEST_FILE}:
                raise ValueError("Archiwum zawiera brakujące, obce lub powielone pozycje.")
            for entry, metadata in files.items():
                target_file = staging / entry
                target_file.parent.mkdir(parents=True, exist_ok=True)
                if archive.getinfo(entry).file_size != metadata["size"]:
                    raise ValueError(f"Niezgodny rozmiar pliku {entry}.")
                with archive.open(entry) as readable, target_file.open("xb") as writable:
                    if copy_and_hash(readable, writable, limit=metadata["size"]) != (metadata["sha256"], metadata["size"]):
                        raise ValueError(f"Niezgodny skrót pliku {entry}.")
        version, media = inspect_database(staging / DATABASE_FILE)
        if version != manifest.get("schema") or media != manifest["media"]:
            raise ValueError("Manifest nie odpowiada odtworzonej bazie.")
        with database(staging / DATABASE_FILE, write=True) as restored:
            if restored.execute("SELECT 1 FROM sqlite_schema WHERE name='offline_generation'").fetchone():
                restored.execute("UPDATE offline_generation SET id=?", (str(uuid4()),))
        staging.rename(target)
    return manifest
