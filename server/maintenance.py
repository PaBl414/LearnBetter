"""Local backup rotation, portable encryption and maintenance status."""

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import json
import logging
import os
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from server.ai_runtime import status as model_status
from server.backup import CHUNK, make_backup, restore_backup, fingerprint
from server.database import database


MAGIC = b"LernBetterBackup\x01"
ARCHIVES = {
    "daily": (7, r"\d{4}-\d{2}-\d{2}"),
    "weekly": (4, r"\d{4}-W\d{2}"),
    "monthly": (3, r"\d{4}-\d{2}"),
}
logger = logging.getLogger("lernbetter.maintenance")


@contextmanager
def temporary_target(target):
    target = Path(target)
    with TemporaryDirectory(prefix=".lernbetter-", dir=target.parent) as temp:
        staging = Path(temp) / "output"
        yield staging
        os.replace(staging, target)


def key(password, salt):
    if not password or len(password) > 1024:
        raise ValueError("Podaj hasło do kopii (od 1 do 1024 znaków).")
    return Scrypt(salt=salt, length=32, n=2**15, r=8, p=1).derive(password.encode())


def encrypted_backup(library, target, password):
    target = Path(target)
    if target.exists():
        raise FileExistsError(target)
    salt, nonce = os.urandom(16), os.urandom(12)
    encrypt = Cipher(algorithms.AES(key(password, salt)), modes.GCM(nonce)).encryptor()
    header = MAGIC + salt + nonce
    encrypt.authenticate_additional_data(header)
    with TemporaryDirectory(prefix=".lernbetter-", dir=library.root) as temp:
        snapshot = Path(temp) / "library.zip"
        make_backup(library, snapshot, reason="encrypted")
        with temporary_target(target) as staging, snapshot.open("rb") as source, staging.open("xb") as output:
            output.write(header)
            while chunk := source.read(CHUNK):
                output.write(encrypt.update(chunk))
            output.write(encrypt.finalize() + encrypt.tag)


def restore_portable(source, target, password=None):
    if password is None:
        return restore_backup(source, target)
    with TemporaryDirectory(prefix=".lernbetter-decrypt-", dir=Path(target).parent) as temp:
        snapshot = Path(temp) / "library.zip"
        with Path(source).open("rb") as encrypted, snapshot.open("xb") as output:
            header = encrypted.read(len(MAGIC) + 28)
            if len(header) != len(MAGIC) + 28 or not header.startswith(MAGIC):
                raise ValueError("Nieobsługiwany format zaszyfrowanej kopii.")
            tag_start = encrypted.seek(0, os.SEEK_END) - 16
            if tag_start <= len(header):
                raise ValueError("Zaszyfrowana kopia jest ucięta.")
            encrypted.seek(tag_start)
            tag = encrypted.read(16)
            decrypt = Cipher(algorithms.AES(key(password, header[len(MAGIC):-12])),
                             modes.GCM(header[-12:], tag)).decryptor()
            decrypt.authenticate_additional_data(header)
            encrypted.seek(len(header))
            while encrypted.tell() < tag_start:
                chunk = encrypted.read(min(CHUNK, tag_start - encrypted.tell()))
                if not chunk:
                    raise ValueError("Zaszyfrowana kopia jest ucięta.")
                output.write(decrypt.update(chunk))
            try:
                output.write(decrypt.finalize())
            except InvalidTag as error:
                raise ValueError("Nieprawidłowe hasło lub uszkodzona kopia.") from error
        return restore_backup(snapshot, target)


def checked_copy(source, target):
    with temporary_target(target) as staging:
        shutil.copyfile(source, staging)
        if fingerprint(source) != fingerprint(staging):
            raise OSError("Kopia na drugim nośniku ma niezgodny skrót.")


class Maintenance:
    def __init__(self, library, settings_root=None):
        self.library = library
        self.primary = (settings_root or library.root) / "backups"
        self.settings = (settings_root or library.root) / "maintenance.json"

    def second(self):
        if not self.settings.exists():
            return None
        return Path(json.loads(self.settings.read_text(encoding="utf-8"))["backup_destination"])

    def configure(self, folder):
        directory = Path(folder).resolve(strict=True)
        if not directory.is_dir() or directory.is_relative_to(self.library.root):
            raise ValueError("Wybierz folder na innym nośniku.")
        if directory.stat().st_dev == self.library.root.stat().st_dev:
            raise ValueError("Folder znajduje się na tym samym nośniku.")
        with temporary_target(self.settings) as staging:
            staging.write_text(json.dumps({"backup_destination": str(directory)}), encoding="utf-8")

    @staticmethod
    def archives(location, period):
        pattern = re.compile(ARCHIVES[period][1] + r"\.zip")
        return sorted(path for path in (location / period).glob("*.zip")
                      if pattern.fullmatch(path.name) and not path.is_symlink() and path.is_file())

    def scheduled(self, moment=None):
        moment = moment or datetime.now().astimezone()
        day = (moment - timedelta(days=moment.hour < 20)).date()
        year, week, _ = day.isocalendar()
        keys = {"daily": day.isoformat(), "weekly": f"{year:04d}-W{week:02d}", "monthly": day.strftime("%Y-%m")}
        with self.library.media_lock:
            paths = {period: self.primary / period / (name + ".zip") for period, name in keys.items()}
            daily = paths["daily"]
            fresh = not daily.is_file()
            if fresh:
                make_backup(self.library, daily, reason="daily")
            for path in (paths["weekly"], paths["monthly"]):
                if not path.exists():
                    path.parent.mkdir(parents=True, exist_ok=True)
                    checked_copy(daily, path)
            second = self.second()
            locations = [self.primary]
            if second and second.is_dir() and second.stat().st_dev != self.library.root.stat().st_dev:
                locations.append(second / "LernBetter" / self.library.installation_id)
                for period in ARCHIVES:
                    for source in self.archives(self.primary, period)[-ARCHIVES[period][0]:]:
                        target = locations[-1] / period / source.name
                        if not target.is_file() or source.stat().st_size != target.stat().st_size:
                            target.parent.mkdir(parents=True, exist_ok=True)
                            checked_copy(source, target)
            for location in locations:
                for period, (keep, _) in ARCHIVES.items():
                    for old in self.archives(location, period)[:-keep]:
                        old.unlink()
            cutoff = moment.astimezone(timezone.utc) - timedelta(days=30)
            with database(self.library.path, write=True) as db:
                removed = db.execute("DELETE FROM material WHERE trashed_at<=?",
                                     (cutoff.isoformat(timespec="seconds"),)).rowcount
                if removed:
                    self.library._event(db, "all")
            return fresh

    def report(self):
        daily = self.archives(self.primary, "daily")
        second = self.second()
        second_ready = second and second.is_dir() and second.stat().st_dev != self.library.root.stat().st_dev
        with database(self.library.path) as db:
            media = db.execute("SELECT coalesce(sum(byte_count),0) FROM media").fetchone()[0]
            jobs = db.execute("SELECT count(*) FROM studio_job WHERE state IN ('queued','running')").fetchone()[0]
        size = self.library.path.stat().st_size + media
        models = ", ".join(name for name, available in model_status().items() if available)
        latest = datetime.fromtimestamp(daily[-1].stat().st_mtime).strftime("%Y-%m-%d %H:%M") if daily else "brak"
        return f"Biblioteka {size / 1024**2:.1f} MiB · Zadania {jobs} · Modele {models or 'brak'}\nOstatnia kopia {latest} · Drugi nośnik {'dostępny' if second_ready else 'niedostępny'}"
