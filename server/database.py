"""Transactional SQLite access and migrations."""

from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
import unicodedata

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool


CURRENT_REVISION = "0016_catalog_search"
PRIVATE_DATABASES = {}


class QuotaExceeded(ValueError):
    pass


def register_private_database(path, key, check_quota=None):
    PRIVATE_DATABASES[Path(path).resolve()] = (key, check_quota)


def forget_private_database(path):
    PRIVATE_DATABASES.pop(Path(path).resolve(), None)


def cipher_driver():
    try:
        from sqlcipher3 import dbapi2
    except ImportError as error:
        raise RuntimeError("Brakuje sterownika SQLCipher (sqlcipher3). Serwer kont nie uruchomi się.") from error
    return dbapi2
SUPPORTED_BACKUPS = frozenset({"0001_core", "0002_interface", "0003_catalog", "0004_editor_media",
                               "0005_assessment", "0006_flashcards", "0007_exams", "0008_progress", "0009_games",
                               "0010_documents", "0011_document_media", "0012_studio", "0013_rooms", "0014_offline",
                               "0015_group_members", CURRENT_REVISION})


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def fold(value):
    decomposed = unicodedata.normalize("NFD", value.casefold().replace("ł", "l"))
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def connect(path):
    private = PRIVATE_DATABASES.get(Path(path).resolve())
    driver = cipher_driver() if private else sqlite3
    connection = driver.connect(str(path), timeout=8, isolation_level=None)
    if private:
        try:
            connection.execute(f"""PRAGMA key = "x'{private[0].hex()}'" """)
            if not connection.execute("PRAGMA cipher_version").fetchone():
                raise RuntimeError("Sterownik nie obsługuje szyfrowania SQLCipher.")
            connection.execute("PRAGMA temp_store = MEMORY")
            connection.execute("PRAGMA secure_delete = ON")
        except BaseException:
            connection.close()
            raise
    connection.create_function("fold", 1, fold, deterministic=True)
    connection.row_factory = driver.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA synchronous = FULL")
    return connection


@contextmanager
def database(path, *, write=False, snapshot=False, enforce_quota=True):
    connection = connect(path)
    private = PRIVATE_DATABASES.get(Path(path).resolve())
    check_quota = private[1] if write and enforce_quota and private else None
    try:
        if write or snapshot:
            connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        before = check_quota(connection) if check_quota else None
        yield connection
        if check_quota:
            check_quota(connection, before)
        connection.commit()
    except BaseException:
        connection.rollback()
        raise
    finally:
        connection.close()


def revision(db):
    if not db.execute("SELECT 1 FROM sqlite_schema WHERE name = 'alembic_version'").fetchone():
        return None
    rows = db.execute("SELECT version_num FROM alembic_version").fetchall()
    if len(rows) != 1:
        raise ValueError("Baza ma nieprawidłową historię migracji.")
    return rows[0][0]


def migrate(path, target):
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).with_name("migrations")).replace("%", "%%"))
    driver = cipher_driver() if Path(path).resolve() in PRIVATE_DATABASES else sqlite3
    engine = create_engine("sqlite://", creator=lambda: connect(path), module=driver, poolclass=NullPool)
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql("BEGIN IMMEDIATE")
            config.attributes["connection"] = connection
            command.upgrade(config, target)
    finally:
        engine.dispose()
