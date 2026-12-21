"""Export an offline, password-protected snapshot of private accounts."""

import base64
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory
from uuid import uuid4
from zipfile import BadZipFile, ZIP_STORED, ZipFile

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from server.maintenance import key, temporary_target
from server.accounts import cleanup_account_metadata
from server.registration_risk import RegistrationRisk
import time
from server.account_keys import installation_key_path, write_installation_key
from server.database import SUPPORTED_BACKUPS, cipher_driver, connect, revision
from server.private_media import PrivateMedia


MAGIC = b"LernBetterAccounts\x01"
ACCOUNT_ID = re.compile(r"[a-f0-9]{32}")
MEDIA_ID = re.compile(r"[a-f0-9]{64}")
RESET_POINT = re.compile(r"before-progress-[a-f0-9]{32}\.sqlite3")


def copy_account_generation(source, target, master):
    """Clone an installation with the panel locked and its entire server stopped."""
    def copy(path):
        if path.is_symlink() or not path.is_file() or path.resolve() != path:
            raise ValueError(f"Nieprawidłowy plik danych przed aktualizacją: {path.name}")
        destination = target / path.relative_to(source)
        destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with path.open("rb") as readable, destination.open("xb") as writable:
            shutil.copyfileobj(readable, writable)
            writable.flush()
            os.fsync(writable.fileno())

    def database_files(path):
        copy(path)
        wal = path.with_name(path.name + "-wal")
        if wal.exists() or wal.is_symlink():
            copy(wal)

    database_files(source / "accounts.sqlite3")
    with closing(connect(target / "accounts.sqlite3", key=master)) as copied:
        active = {row[0] for row in copied.execute("SELECT id FROM account WHERE deleting=0")}
    accounts = source / "accounts"
    if accounts.is_symlink():
        raise ValueError("Katalog kont nie może być dowiązaniem.")
    if accounts.is_dir():
        for root in accounts.iterdir():
            if not ACCOUNT_ID.fullmatch(root.name) or root.name not in active:
                continue
            if root.resolve() != root or not root.is_dir():
                raise ValueError("Nieprawidłowy katalog danych konta.")
            library = root / "library.sqlite3"
            if library.is_file() or library.is_symlink():
                database_files(library)
            for blob in (root / "media").glob("*/*"):
                if MEDIA_ID.fullmatch(blob.name) and blob.parent.name == blob.name[:2]:
                    copy(blob)
            for point in (root / "backups").glob("before-progress-*.sqlite3"):
                if RESET_POINT.fullmatch(point.name):
                    copy(point)
    return inspect_accounts(target, master, None)


def export_accounts(store, destination, password):
    """Call only after the account server has stopped and drained its work."""
    destination = Path(destination)
    if destination.exists():
        raise FileExistsError(destination)
    salt, nonce = os.urandom(16), os.urandom(12)
    secret = key(password, salt)
    header = MAGIC + salt + nonce
    with closing(connect(store.path, key=store.key)) as db:
        roots = [store.root / "accounts" / row[0] for row in db.execute("SELECT id FROM account WHERE deleting=0")]
    libraries = [root for root in roots if (root / "library.sqlite3").is_file()
                 and not (root / "library.sqlite3").is_symlink()]
    with TemporaryDirectory() as work, temporary_target(destination) as target:
        archive = Path(work) / "snapshot.zip"
        with ZipFile(archive, "x", ZIP_STORED) as snapshot:
            # The intermediate archive contains only encrypted data, including the installation key.
            wrap_nonce = os.urandom(12)
            wrapped = AESGCM(secret).encrypt(wrap_nonce, store.key, b"account-installation-key")
            snapshot.writestr("manifest.json", json.dumps({
                "version": 2,
                "libraries": sorted(root.name for root in libraries),
                "key": base64.b64encode(wrap_nonce + wrapped).decode("ascii"),
            }))
            paths = [store.path, store.path.with_name("accounts.sqlite3-wal")]
            for root in libraries:
                paths.extend([root / "library.sqlite3", root / "library.sqlite3-wal", *root.glob("media/*/*")])
            for path in paths:
                if path.is_file() and not path.is_symlink() and not path.name.endswith("-shm"):
                    snapshot.write(path, path.relative_to(store.root).as_posix())
        encryptor = Cipher(algorithms.AES(secret), modes.GCM(nonce)).encryptor()
        encryptor.authenticate_additional_data(header)
        with archive.open("rb") as source, target.open("xb") as output:
            output.write(header)
            while chunk := source.read(1024**2):
                output.write(encryptor.update(chunk))
            output.write(encryptor.finalize() + encryptor.tag)


def check_accounts_backup(source, password):
    """Verify an archive in temporary storage without registering an installation key."""
    return unpack_accounts(source, password)


def restore_accounts(source, parent, password):
    """Verify, then restore to a fresh data root and revoke old sessions."""
    return unpack_accounts(source, password, Path(parent).resolve())


def inspect_accounts(data, master, expected):
    def integrity(db):
        if [row[0] for row in db.execute("PRAGMA integrity_check")] != ["ok"] or db.execute(
            "PRAGMA foreign_key_check"
        ).fetchone():
            raise ValueError("Baza w kopii nie przechodzi kontroli integralności.")

    with closing(connect(data / "accounts.sqlite3", key=master)) as db:
        integrity(db)
        accounts = {row["id"]: (row["db_key"], row["media_key"])
                    for row in db.execute("SELECT id, db_key, media_key FROM account WHERE deleting=0")}
        db.execute("SELECT digest, account, expires FROM browser_session LIMIT 0")
        db.execute("SELECT key, value FROM settings LIMIT 0")
    if any(len(db_key) != 32 or len(media_key) != 32 for db_key, media_key in accounts.values()):
        raise ValueError("Kopia zawiera nieprawidłowe klucze kont.")
    folder = data / "accounts"
    available = {path.name for path in folder.iterdir()} if folder.is_dir() else set()
    if not available <= accounts.keys() or (expected is not None and set(expected) != available):
        raise ValueError("Kopia ma brakujące lub nadmiarowe katalogi kont.")
    attachments = 0
    for ident in available:
        root = folder / ident
        path = root / "library.sqlite3"
        db_key, media_key = accounts[ident]
        if not path.is_file():
            raise ValueError("Kopia nie zawiera kompletnej bazy lub kluczy konta.")
        with closing(connect(path, key=db_key)) as db:
            integrity(db)
            if revision(db) not in SUPPORTED_BACKUPS:
                raise ValueError("Kopia ma nieobsługiwaną wersję bazy biblioteki.")
            tables = {row[0] for row in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
            required = set()
            for table in ("material_media", "card_media", "source", "live_media"):
                if table in tables:
                    required.update(row[0] for row in db.execute(f"SELECT DISTINCT digest FROM {table} WHERE digest IS NOT NULL"))
            if "studio_item" in tables:
                required.update(row[0] for row in db.execute("SELECT media_digest FROM studio_item WHERE media_digest IS NOT NULL"))
            sizes = dict(db.execute("SELECT digest, byte_count FROM media"))
        archived = set()
        for blob in (root / "media").glob("*/*"):
            digest = blob.name
            if blob.parent.name != digest[:2]:
                raise ValueError("Kopia zawiera nieprawidłowy adres załącznika.")
            content = PrivateMedia(blob, media_key).read_bytes()
            if sha256(content).hexdigest() != digest or (digest in sizes and sizes[digest] != len(content)):
                raise ValueError("Kopia zawiera uszkodzony załącznik.")
            archived.add(digest)
        missing = required - archived
        if missing:
            raise ValueError(f"W kopii brakuje załączników: {len(missing)}.")
        attachments += len(archived)
    return {"accounts": len(accounts), "libraries": len(available), "attachments": attachments}


def check_account_startup(source,password):
    return unpack_accounts(source,password,startup=True)


def unpack_accounts(source, password, parent=None, *, startup=False):
    try:
        return _unpack_accounts(source, password, parent,startup=startup)
    except (BadZipFile, InvalidTag, KeyError, TypeError, cipher_driver().DatabaseError) as error:
        raise ValueError("Kopia jest uszkodzona lub ma nieobsługiwany format.") from error


def _unpack_accounts(source, password, parent, *, startup=False):
    with TemporaryDirectory(prefix="lernbetter-check-", dir=parent) as work:
        archive = Path(work) / "snapshot.zip"
        data = Path(work) / "data"
        data.mkdir(mode=0o700)
        with Path(source).open("rb") as stream, archive.open("xb") as output:
            header = stream.read(len(MAGIC) + 28)
            if not header.startswith(MAGIC) or len(header) != len(MAGIC) + 28:
                raise ValueError("To nie jest kopia kont LernBetter.")
            secret = key(password, header[len(MAGIC):-12])
            end = stream.seek(0, os.SEEK_END) - 16
            if end <= len(header):
                raise ValueError("Niepełna kopia kont.")
            stream.seek(end)
            decryptor = Cipher(algorithms.AES(secret), modes.GCM(header[-12:], stream.read(16))).decryptor()
            decryptor.authenticate_additional_data(header)
            stream.seek(len(header))
            while stream.tell() < end:
                chunk = stream.read(min(1024**2, end - stream.tell()))
                if not chunk:
                    raise ValueError("Niepełna kopia kont.")
                output.write(decryptor.update(chunk))
            try:
                output.write(decryptor.finalize())
            except InvalidTag as error:
                raise ValueError("Nieprawidłowe hasło lub uszkodzona kopia.") from error
        pattern = re.compile(r"(?:accounts\.sqlite3(?:-wal)?|accounts/[a-f0-9]{32}/"
                             r"(?:library\.sqlite3(?:-wal)?|media/[a-f0-9]{2}/[a-f0-9]{64}))")
        with ZipFile(archive) as snapshot:
            manifest = json.loads(snapshot.read("manifest.json"))
            if (not isinstance(manifest, dict) or manifest.get("version") not in (1, 2)
                    or "accounts.sqlite3" not in snapshot.namelist()):
                raise ValueError("Nieobsługiwana kopia kont.")
            expected = manifest.get("libraries") if manifest["version"] == 2 else None
            if manifest["version"] == 2 and (not isinstance(expected, list) or
                    any(not isinstance(ident, str) or not re.fullmatch(r"[a-f0-9]{32}", ident) for ident in expected)):
                raise ValueError("Kopia ma nieprawidłową listę bibliotek.")
            names = snapshot.namelist()
            if len(names) != len(set(names)):
                raise ValueError("Kopia zawiera powtórzone pliki.")
            wrapped = base64.b64decode(manifest["key"], validate=True)
            master = AESGCM(secret).decrypt(wrapped[:12], wrapped[12:], b"account-installation-key")
            for entry in snapshot.infolist():
                if entry.filename == "manifest.json":
                    continue
                if not pattern.fullmatch(entry.filename):
                    raise ValueError("Nieobsługiwany plik w kopii kont.")
                path = data / entry.filename
                path.parent.mkdir(parents=True, exist_ok=True)
                with snapshot.open(entry) as incoming, path.open("xb") as out:
                    shutil.copyfileobj(incoming, out)
        report = inspect_accounts(data, master, expected)
        if startup:
            from server.release_probe import check_libraries
            report.update(check_libraries(data,master))
        if parent is None:
            return {**report, "bytes": Path(source).stat().st_size, "format": manifest["version"]}

        target = parent / ("LernBetter-odzyskane-" + uuid4().hex[:12])
        key_path = installation_key_path(target)
        with closing(connect(data / "accounts.sqlite3", key=master)) as db:
            RegistrationRisk.install(db)
            db.execute("""CREATE TABLE IF NOT EXISTS account_recovery (
                account TEXT PRIMARY KEY REFERENCES account ON DELETE CASCADE,
                digest BLOB NOT NULL, expires INTEGER NOT NULL
            )""")
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM browser_session")
            db.execute("DELETE FROM account_recovery")
            now = int(time.time())
            cleanup_account_metadata(db, now)
            RegistrationRisk(data / "accounts.sqlite3", master).cleanup(db, now)
            db.commit()
            db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        write_installation_key(key_path, master)
        try:
            data.rename(target)
        except OSError:
            key_path.unlink(missing_ok=True)
            raise
        return target
