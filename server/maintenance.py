"""Local backup rotation, portable encryption and maintenance status."""

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import json
import errno
from threading import Lock
import logging
import os
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory
from uuid import uuid4
from zoneinfo import ZoneInfo

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from server.ai_runtime import status as model_status
from server.backup import CHUNK, make_backup, restore_backup, fingerprint
from server.database import database
from server.account_keys import installation_key_path, read_protected_key, write_installation_key


MAGIC = b"LernBetterBackup\x01"
ARCHIVES = {
    "daily": (7, r"\d{4}-\d{2}-\d{2}"),
    "weekly": (4, r"\d{4}-W\d{2}"),
    "monthly": (3, r"\d{4}-\d{2}"),
}
logger = logging.getLogger("lernbetter.maintenance")
PANEL_ZONE = ZoneInfo("Europe/Warsaw")


class AccountBackupSchedule:
    setting = "private_backup_schedule"

    def __init__(self, store, security_root=None):
        self.store = store
        self.security_root = security_root or store.root
        self.running = Lock()

    def config(self):
        return json.loads(self.store.setting(self.setting) or "{}")

    def attempt_status(self):
        return json.loads(self.store.setting(self.setting+"_status") or "{}")

    def record_status(self, info):
        self.store.save_setting(self.setting+"_status",json.dumps(info))

    def configure(self, folder, hour, recovery):
        directory = Path(folder).resolve(strict=True)
        if not directory.is_dir() or directory.is_relative_to(self.security_root):
            raise ValueError("Wybierz istniejący folder kopii poza katalogiem danych.")
        recovery = Path(recovery)
        if recovery.resolve().is_relative_to(directory) or recovery.resolve().is_relative_to(self.security_root):
            raise ValueError("Zapisz klucz odzyskiwania osobno, poza folderem danych i kopii.")
        if not 0 <= hour <= 23:
            raise ValueError("Godzina musi być w zakresie 0–23.")
        current = self.config()
        key_path = installation_key_path(self.security_root, "scheduled-backup")
        if current.get("destination") and not key_path.exists():
            raise RuntimeError("Brak lokalnego klucza kopii automatycznych. Dotychczasowe kopie otworzysz kluczem odzyskiwania.")
        if not key_path.exists():
            write_installation_key(key_path, os.urandom(32))
        # The recovery text is intentionally portable. Create it only at the owner's chosen path.
        with os.fdopen(os.open(recovery, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="ascii") as output:
            output.write(read_protected_key(key_path).hex() + "\n")
            output.flush()
            os.fsync(output.fileno())
        ident = current.get("id") or uuid4().hex
        location = directory / ("LernBetter-" + ident)
        location.mkdir(exist_ok=True)
        if location.is_symlink() or location.resolve() != location:
            raise ValueError("Katalog kopii musi być zwykłym katalogiem.")
        same = current.get("destination") == str(location)
        self.store.save_setting(self.setting, json.dumps({"id": ident, "destination": str(location), "hour": hour,
            "device": location.stat().st_dev, "enabled": True, "verified": current.get("verified") if same else None}))
        self.record_status({})

    def disable(self):
        current = self.config()
        if current:
            self.store.save_setting(self.setting, json.dumps(current | {"enabled": False}))

    @staticmethod
    def instant(moment=None):
        return (moment or datetime.now(timezone.utc)).astimezone(PANEL_ZONE)

    def due(self, moment=None):
        current = self.config()
        if not current.get("enabled"):
            return False
        at = self.instant(moment)
        retry = self.attempt_status().get("retry")
        if retry:
            return at >= datetime.fromisoformat(retry)
        slot = (at - timedelta(days=at.hour < current["hour"])).replace(hour=current["hour"], minute=0, second=0, microsecond=0)
        return not current.get("verified") or datetime.fromisoformat(current["verified"]) < slot

    def run(self,moment=None):
        if not self.config().get("enabled") or not self.running.acquire(blocking=False):
            return
        try:
            at=self.instant(moment)
            info=self.attempt_status()
            info["attempt"]=at.isoformat()
            self.record_status(info)
            try:
                result=self._run(moment)
            except Exception as error:
                count=info.get("failures",0)+1
                code=("missing_device" if not Path(self.config()["destination"]).is_dir() or str(error)=="Nośnik kopii jest niedostępny." else
                      "no_space" if isinstance(error,OSError) and error.errno==errno.ENOSPC else
                      "denied" if isinstance(error,PermissionError) else
                      "verification" if isinstance(error,ValueError) else "backup_failed")
                info.update(failures=count,error=code,retry=(at+timedelta(minutes=(5,15,60)[min(count-1,2)])).isoformat())
                self.record_status(info)
                raise
            self.record_status({"attempt":at.isoformat(),"success":at.isoformat(),"failures":0})
            return result
        finally:
            self.running.release()

    def _run(self, moment=None):
        """Create and verify a single catch-up snapshot with the account service stopped."""
        from server.account_backup import check_accounts_backup, export_accounts

        current = self.config()
        if not current.get("enabled"):
            return
        location = Path(current["destination"])
        if location.is_symlink() or not location.is_dir() or location.stat().st_dev != current["device"]:
            raise OSError("Nośnik kopii jest niedostępny.")
        password = read_protected_key(installation_key_path(self.security_root, "scheduled-backup")).hex()
        at = self.instant(moment)
        name = f"accounts-{at:%Y%m%d-%H%M%S}-{uuid4().hex[:8]}.lbaccounts"
        with TemporaryDirectory(prefix=".verify-", dir=location) as staging:
            candidate = Path(staging) / name
            export_accounts(self.store, candidate, password)
            check_accounts_backup(candidate, password)
            candidate.rename(location / name)
        self.store.save_setting(self.setting, json.dumps(current | {"verified": at.isoformat()}))
        pattern = re.compile(r"accounts-\d{8}-\d{6}-[a-f0-9]{8}\.lbaccounts")
        previous = sorted(path for path in location.iterdir()
                          if path.name != name and pattern.fullmatch(path.name) and not path.is_symlink() and path.is_file())
        for path in previous[:-6]:
            try:
                path.unlink()
            except OSError:
                logger.warning('Nie można usunąć starszej zweryfikowanej kopii.')
        return location / name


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
