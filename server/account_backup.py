"""Export an offline, password-protected snapshot of private accounts."""

import base64
import json
import os
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory
from uuid import uuid4
from zipfile import ZIP_STORED, ZipFile

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from server.maintenance import key, temporary_target
from server.accounts import Accounts, installation_key_path
from server.database import database, forget_private_database
from server.windows_keys import dpapi


MAGIC = b"LernBetterAccounts\x01"


def export_accounts(store, destination, password):
    """Call only after the account server has stopped and drained its work."""
    destination = Path(destination)
    if destination.exists():
        raise FileExistsError(destination)
    salt, nonce = os.urandom(16), os.urandom(12)
    secret = key(password, salt)
    header = MAGIC + salt + nonce
    with TemporaryDirectory() as work, temporary_target(destination) as target:
        archive = Path(work) / "snapshot.zip"
        with ZipFile(archive, "x", ZIP_STORED) as snapshot:
            # The intermediate archive contains only encrypted data, including the installation key.
            wrap_nonce = os.urandom(12)
            wrapped = AESGCM(secret).encrypt(wrap_nonce, store.key, b"account-installation-key")
            snapshot.writestr("manifest.json", json.dumps({
                "version": 1, "key": base64.b64encode(wrap_nonce + wrapped).decode("ascii"),
            }))
            for path in [store.path, *store.root.glob("accounts/*/library.sqlite3"),
                         *store.root.glob("accounts/*/library.sqlite3-wal"),
                         *store.root.glob("accounts/*/media/*/*"), *store.root.glob("accounts.sqlite3-wal")]:
                if path.is_file() and not path.is_symlink() and not path.name.endswith("-shm"):
                    snapshot.write(path, path.relative_to(store.root).as_posix())
        encryptor = Cipher(algorithms.AES(secret), modes.GCM(nonce)).encryptor()
        encryptor.authenticate_additional_data(header)
        with archive.open("rb") as source, target.open("xb") as output:
            output.write(header)
            while chunk := source.read(1024**2):
                output.write(encryptor.update(chunk))
            output.write(encryptor.finalize() + encryptor.tag)


def restore_accounts(source, parent, password):
    """Restore to a fresh data root and revoke the backup's old browser sessions."""
    parent = Path(parent).resolve()
    target = parent / ("LernBetter-odzyskane-" + uuid4().hex[:12])
    key_path = installation_key_path(target)
    with TemporaryDirectory(dir=parent) as work:
        archive = Path(work) / "snapshot.zip"
        data = Path(work) / "data"
        data.mkdir()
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
            if manifest.get("version") != 1 or "accounts.sqlite3" not in snapshot.namelist():
                raise ValueError("Nieobsługiwana kopia kont.")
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
        db_path = data / "accounts.sqlite3"
        try:
            recovered = Accounts(data, key=master)
            with database(recovered.path, write=True) as db:
                db.execute("DELETE FROM browser_session")
        finally:
            forget_private_database(db_path)
        with key_path.open("xb") as output:
            output.write(dpapi(master, protect=True))
        try:
            data.rename(target)
        except OSError:
            key_path.unlink(missing_ok=True)
            raise
    return target
