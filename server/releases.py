"""Verify local releases and switch executable/data generations together."""

from contextlib import contextmanager
import json
import os
from pathlib import Path, PureWindowsPath
import re
import secrets
import shutil
import subprocess
from tempfile import TemporaryDirectory
from uuid import uuid4
from zipfile import ZipFile

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from server.backup import copy_and_hash, make_backup, restore_backup, manifest_entry
from server.account_backup import copy_account_generation
from server.account_keys import installation_key, installation_key_path, write_installation_key
from server.library import Library
from server.maintenance import temporary_target, restore_portable


MANIFEST = "release.json"
SIGNATURE = "release.sig"
IDENTIFIER = re.compile(r"[0-9a-f]{32}")
PART = re.compile(r"[^<>:\"/\\|?*\x00-\x1f]+")
REQUIRED = {"runtime/python.exe", "runtime/pythonw.exe", "desktop/panel.py", "server/database.py",
            "desktop/release_cli.py", "web/dist/index.html", "web/pair.html", "web/app.html",
            "web/portal.css", "web/portal.js", "web/public/offline-worker.js"}
ACCOUNT_REQUIRED = {"server/release_probe.py", "server/diagnostics.py", "server/account_backup.py",
                    "server/accounts.py", "web/login.html"}


def trusted_key():
    path = Path(__file__).resolve().parents[1] / "packaging" / "trusted-update.pub"
    return Ed25519PublicKey.from_public_bytes(bytes.fromhex(path.read_text(encoding="ascii").strip()))


def payload(raw, signature, key):
    try:
        key.verify(signature, raw)
    except InvalidSignature as error:
        raise ValueError("Podpis pakietu LernBetter jest nieprawidłowy.") from error
    data = json.loads(raw)
    if not isinstance(data, dict) or data.get("format") != 1 or data.get("platform") != "win-amd64" or not isinstance(data.get("files"), dict):
        raise ValueError("Nieobsługiwany format wydania.")
    files = data["files"]
    if not REQUIRED.issubset(files):
        raise ValueError("Wydanie nie zawiera wszystkich składników aplikacji.")
    if "private_accounts" in data and (data["private_accounts"] is not True or not ACCOUNT_REQUIRED.issubset(files)):
        raise ValueError("Pakiet nie ma kompletnej obsługi szyfrowanych kont.")
    lower = set()
    for path, entry in files.items():
        parts = path.split("/")
        if any(not PART.fullmatch(part) or part.endswith((".", " ")) or PureWindowsPath(part).is_reserved()
               for part in parts) or path.casefold() in lower:
            raise ValueError("Nieprawidłowa lub powielona ścieżka w wydaniu.")
        lower.add(path.casefold())
        manifest_entry(entry)
    return files


def verify_directory(source, destination, key):
    raw = (source / MANIFEST).read_bytes()
    signature = (source / SIGNATURE).read_bytes()
    for name, metadata in payload(raw, signature, key).items():
        path = source / name
        if path.resolve() != path or not path.is_file():
            raise ValueError(f"Brak zwykłego pliku wydania {name}.")
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        with path.open("rb") as readable, target.open("xb") as writable:
            if copy_and_hash(readable, writable, limit=metadata["size"]) != (metadata["sha256"], metadata["size"]):
                raise ValueError(f"Niezgodny skrót pliku {name}.")
    return json.loads(raw)


def verify_archive(source, destination, key):
    with ZipFile(source) as archive:
        if archive.getinfo(MANIFEST).file_size > 16 * 1024**2 or archive.getinfo(SIGNATURE).file_size != 64:
            raise ValueError("Nieprawidłowy rozmiar manifestu lub podpisu.")
        raw = archive.read(MANIFEST)
        files = payload(raw, archive.read(SIGNATURE), key)
        expected = set(files) | {MANIFEST, SIGNATURE}
        if set(archive.namelist()) != expected or len(archive.infolist()) != len(expected):
            raise ValueError("Pakiet zawiera brakujące, obce lub powielone pozycje.")
        for name, metadata in files.items():
            if archive.getinfo(name).file_size != metadata["size"]:
                raise ValueError(f"Niezgodny rozmiar pliku {name}.")
            target = destination / name
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(name) as readable, target.open("xb") as writable:
                if copy_and_hash(readable, writable, limit=metadata["size"]) != (metadata["sha256"], metadata["size"]):
                    raise ValueError(f"Niezgodny skrót pliku {name}.")
        return json.loads(raw)


@contextmanager
def application_lock(root):
    with (root / "panel.lock").open("a+b") as lock:
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise RuntimeError("Zamknij panel LernBetter przed operacją.") from error
        yield


def read_pointer(path):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def write_pointer(path, value):
    with temporary_target(path) as output, output.open("x", encoding="utf-8") as file:
        json.dump(value, file)
        file.flush()
        os.fsync(file.fileno())


def data_path(root, identifier=None):
    if identifier is None:
        identifier = read_pointer(root / "library-active.json").get("data")
    if identifier is None:
        return root
    if not isinstance(identifier, str) or not IDENTIFIER.fullmatch(identifier):
        raise ValueError("Nieprawidłowy identyfikator biblioteki.")
    path = root / "libraries" / identifier
    if not (path / "library.sqlite3").is_file() or path.resolve() != path:
        raise ValueError("Brak wskazanej biblioteki.")
    return path


def restore_library(library, base, archive, password=None, install=None):
    identifier = uuid4().hex
    parent = base / "libraries"
    parent.mkdir(exist_ok=True)
    target = parent / identifier
    with TemporaryDirectory(prefix=".restore-", dir=parent) as temp:
        candidate = Path(temp) / "library"
        restore_portable(archive, candidate, password)
        Library(candidate)
        make_backup(library, base / "backups" / f"before-restore-{identifier}.zip", reason="restore")
        candidate.rename(target)
    if install is None:
        write_pointer(base / "library-active.json", {"data": identifier})
    else:
        pointer = install / "active.json"
        state = read_pointer(pointer)
        state["current"]["data"] = identifier
        write_pointer(pointer, state)
    return target


def migrate_release(release, path):
    subprocess.run([str(release / "runtime/python.exe"), "-E", "-s", "-B", "-c",
                    "from server.library import Library; import sys; Library(sys.argv[1])", str(path)],
                   cwd=release, check=True, timeout=600, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def migrate_account_release(release, path, key):
    subprocess.run([str(release / "runtime/python.exe"), "-E", "-s", "-B", "-m", "server.release_probe", str(path)],
                   cwd=release, input=key, check=True, timeout=600, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


class Releases:
    def __init__(self, path, key=None):
        self.root = Path(path).resolve()
        self.pointer = self.root / "active.json"
        self.key = key or trusted_key()

    def current(self):
        return read_pointer(self.pointer).get("current")

    def paths(self, current):
        release = current["release"]
        if not isinstance(release, str) or not IDENTIFIER.fullmatch(release):
            raise ValueError("Nieprawidłowy identyfikator wydania.")
        app = self.root / "releases" / release
        if app.resolve() != app or not (app / "runtime/python.exe").is_file():
            raise ValueError("Brak aktywnego wydania.")
        base = self.root / "data"
        if current.get("account_data"):
            return app, self.account_path(current)
        return app, data_path(base, current["data"])

    def account_path(self, current):
        base = self.root / "data"
        identifier = (current or {}).get("account_data")
        if identifier is None:
            return base
        if not isinstance(identifier, str) or not IDENTIFIER.fullmatch(identifier):
            raise ValueError("Nieprawidłowa generacja prywatnych danych.")
        path = base / "account-generations" / identifier
        if path.resolve() != path or not (path / "accounts.sqlite3").is_file():
            raise ValueError("Brak bazy kont aktywnego wydania.")
        return path

    def install(self, source, migrate=migrate_release, prepare=None, *, migrate_accounts=migrate_account_release):
        source = Path(source).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        if source.is_dir() and self.root.is_relative_to(source):
            raise ValueError("Wybierz folder instalacji poza pakietem przenośnym.")
        base = self.root / "data"
        apps = self.root / "releases"
        libraries = base / "libraries"
        apps.mkdir(exist_ok=True)
        libraries.mkdir(parents=True, exist_ok=True)
        with application_lock(base):
            previous = self.current()
            next_release = {"release": None, "data": None}
            identifier = uuid4().hex
            next_release["release"] = identifier
            with TemporaryDirectory(prefix=".update-", dir=self.root) as temp:
                stage = Path(temp)
                app = stage / "application"
                app.mkdir()
                verifier = verify_directory if source.is_dir() else verify_archive
                info = verifier(source, app, self.key)
                candidate = stage / "library"
                if info.get("private_accounts"):
                    destination = base / "account-generations" / identifier
                    destination.parent.mkdir(mode=0o700, exist_ok=True)
                    candidate.mkdir(mode=0o700)
                    source_data = self.account_path(previous)
                    key = secrets.token_bytes(32)
                    if (source_data / "accounts.sqlite3").exists():
                        key = installation_key(source_data)
                        copy_account_generation(source_data, candidate, key)
                    migrate_accounts(app, candidate, key)
                    if not (candidate / "accounts.sqlite3").is_file():
                        raise ValueError("Migracja nie przygotowała bazy kont.")
                    next_release.update(data=(previous or {}).get("data"), account_data=identifier)
                elif previous and (previous.get("account_data") or (base / "accounts.sqlite3").exists()):
                    raise ValueError("Pakiet nie zapewnia aktualizacji prywatnych kont.")
                else:
                    destination = libraries / identifier
                    next_release["data"] = identifier
                if not info.get("private_accounts") and previous:
                    old = self.paths(previous)[1]
                    archive = base / "backups" / f"before-update-{identifier}.zip"
                    make_backup(Library(old), archive, reason="update")
                    restore_backup(archive, candidate)
                if not info.get("private_accounts"):
                    migrate(app, candidate)
                    if not (candidate / "library.sqlite3").is_file():
                        raise ValueError("Migracja nie przygotowała biblioteki.")
                if prepare:
                    prepare(app)
                installed_app = apps / identifier
                key_path = installation_key_path(destination) if info.get("private_accounts") else None
                key_written = False
                try:
                    candidate.rename(destination)
                    app.rename(installed_app)
                    if key_path:
                        write_installation_key(key_path, key)
                        key_written = True
                    write_pointer(self.pointer, {"current": next_release, "previous": previous})
                except BaseException:
                    if self.current() != next_release:
                        if key_written:
                            key_path.unlink(missing_ok=True)
                        if installed_app.exists():
                            installed_app.rename(app)
                        if destination.exists():
                            destination.rename(candidate)
                    raise

    def rollback(self):
        with application_lock(self.root / "data"):
            state = read_pointer(self.pointer)
            if not state.get("previous"):
                raise ValueError("Brak wcześniejszego wydania.")
            self.paths(state["previous"])
            write_pointer(self.pointer, {"current": state["previous"], "previous": state["current"]})

    def launch(self):
        app, _ = self.paths(self.current())
        base = self.root / "data"
        subprocess.Popen([str(app / "runtime/pythonw.exe"), "-E", "-s", "-B", "-m", "desktop.panel",
                          "--data-dir", str(base), "--install-dir", str(self.root)], cwd=app)

    def uninstall(self):
        if not self.pointer.is_file():
            raise ValueError("Brak instalacji LernBetter w tym katalogu.")
        with application_lock(self.root / "data"):
            self.paths(self.current())
            directory = self.root / "releases"
            if directory.resolve() != directory:
                raise ValueError("Nieprawidłowy katalog wydań.")
            retired = self.root / (".uninstalled-" + uuid4().hex)
            directory.rename(retired)
            try:
                self.pointer.unlink()
            except OSError:
                retired.rename(directory)
                raise
            shutil.rmtree(retired)
