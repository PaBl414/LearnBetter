"""Verify that the current interpreter can create and read encrypted SQLite."""

import argparse
from contextlib import closing
import os
from pathlib import Path
import platform
import secrets
import shlex
import sqlite3
import sys
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[1]


def repair_command():
    if Path(sys.executable).resolve().parent == ROOT / "runtime":
        return "Rozpakuj ponownie podpisaną paczkę na Windows i uruchom LernBetter.cmd."
    if os.name == "nt":
        args = [str(ROOT / ".venv/Scripts/python.exe"), "-m", "pip", "--isolated", "install",
                "--only-binary=:all:", "--require-hashes", "-r", str(ROOT / "packaging/requirements-win.lock")]
        return "& " + " ".join("'" + value.replace("'", "''") + "'" for value in args)
    args = [str(ROOT / ".venv-linux/bin/python"), "-m", "pip", "--isolated", "install",
            "--only-binary=:all:", "-r", str(ROOT / "packaging/requirements-linux.txt")]
    return shlex.join(args)


def cipher_driver():
    try:
        from sqlcipher3 import dbapi2
    except ImportError as error:
        raise RuntimeError(f"Brakuje działającego sterownika SQLCipher w interpreterze:\n{sys.executable}\n\n"
                           f"Napraw środowisko projektu poleceniem:\n{repair_command()}") from error
    return dbapi2


def check_interpreter():
    supported = os.name == "nt" and sys.version_info[:2] == (3, 12) or (
        sys.platform == "linux" and (3, 12) <= sys.version_info[:2] < (3, 15))
    if sys.implementation.name != "cpython" or not supported or platform.machine().lower() not in {"amd64", "x86_64"}:
        raise RuntimeError(f"Nieobsługiwany interpreter:\n{sys.executable}\n"
                           "Wybierz CPython x64 3.12 na Windows albo 3.12–3.14 na Linuksie.")


def probe_cipher():
    check_interpreter()
    driver = cipher_driver()
    key, wrong = secrets.token_bytes(32), secrets.token_bytes(32)
    with TemporaryDirectory(prefix="lernbetter-cipher-") as directory:
        path = Path(directory) / "probe.sqlite3"

        def unlock(db, secret):
            db.execute(f"""PRAGMA key = "x'{secret.hex()}'" """)

        try:
            with closing(driver.connect(str(path))) as db:
                version = db.execute("PRAGMA cipher_version").fetchone()
                if not version or not version[0]:
                    raise RuntimeError("Sterownik nie zgłasza obsługi SQLCipher.")
                unlock(db, key)
                db.execute("CREATE VIRTUAL TABLE probe USING fts5(value)")
                db.execute("INSERT INTO probe VALUES ('encrypted')")
                db.commit()
            with closing(driver.connect(str(path))) as db:
                unlock(db, key)
                if db.execute("SELECT value FROM probe").fetchone() != ("encrypted",):
                    raise RuntimeError("Poprawny klucz nie odczytał rekordu próbnego.")
            for connection, secret, failure in ((driver, wrong, driver.DatabaseError), (sqlite3, None, sqlite3.DatabaseError)):
                with closing(connection.connect(str(path))) as db:
                    if secret is not None:
                        unlock(db, secret)
                    try:
                        db.execute("SELECT * FROM sqlite_schema").fetchall()
                    except failure:
                        continue
                    raise RuntimeError("Bazę próbną można odczytać bez poprawnego klucza.")
        except (driver.DatabaseError, RuntimeError) as error:
            raise RuntimeError(f"Test SQLCipher nie przeszedł ({sys.executable}).\n{error}\n\n"
                               f"Napraw środowisko projektu poleceniem:\n{repair_command()}") from error
    return version[0]


if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__).parse_args()
    try:
        print(f"SQLCipher {probe_cipher()} · {sys.executable}")
    except (OSError, RuntimeError) as error:
        raise SystemExit(str(error))
