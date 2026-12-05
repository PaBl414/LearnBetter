"""Private accounts and persistent, independently revocable browser sessions."""

from contextlib import closing
from hashlib import sha256
import hmac
import os
from pathlib import Path
import secrets
import shutil
from threading import RLock
import time
import unicodedata
from uuid import uuid4

from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from server.database import (
    QuotaExceeded, cipher_driver, connect, database, forget_private_database, register_private_database,
)
from server.library import DATABASE_FILE, Library
from server.windows_keys import dpapi
from server.registration_risk import RegistrationRisk


DEFAULT_QUOTA = 20_000_000
SESSION_SECONDS = 30 * 24 * 60 * 60
CONTENT = ("material", "folder", "tag", "card", "editor_draft", "source", "source_fragment",
           "document_piece", "studio_item")


def username_key(name):
    return unicodedata.normalize("NFKC", name).strip().casefold()


def password_hash(password, salt):
    return Scrypt(salt=salt, length=32, n=2**17, r=8, p=1).derive(password.encode())


def token_hash(token):
    return sha256(token.encode("ascii")).digest()


def usage(db):
    size = 0
    for table in CONTENT:
        columns = db.execute(f'PRAGMA table_info("{table}")').fetchall()
        terms = [f'coalesce(length(CAST("{column[1]}" AS BLOB)),0)' for column in columns]
        if terms:
            size += db.execute(f'SELECT coalesce(sum({"+".join(terms)}),0) FROM "{table}"').fetchone()[0]
    return size + db.execute("""
        SELECT coalesce(sum(byte_count),0) FROM media WHERE digest IN (
            SELECT digest FROM material_media UNION SELECT digest FROM card_media
            UNION SELECT digest FROM source UNION SELECT digest FROM live_media
        )
    """).fetchone()[0]


def installation_key_path(root):
    location = Path(os.environ["LOCALAPPDATA"]) / "LernBetter" / "PrivateKeys"
    location.mkdir(parents=True, exist_ok=True)
    return location / (sha256(os.path.normcase(str(root.resolve())).encode()).hexdigest() + ".dpapi")


def installation_key(root):
    path = installation_key_path(root)
    if not path.exists():
        if (root / "accounts.sqlite3").exists():
            raise RuntimeError("Brakuje klucza DPAPI do istniejącej bazy kont.")
        with path.open("xb") as file:
            file.write(dpapi(secrets.token_bytes(32), protect=True))
    return dpapi(path.read_bytes(), protect=False)


class Accounts:
    def __init__(self, root, *, key=None):
        self.root = Path(root).resolve()
        self.path = self.root / "accounts.sqlite3"
        cipher_driver()
        self.key = key if key is not None else installation_key(self.root)
        self.lock = RLock()
        self.libraries = {}
        self.delays = {}
        register_private_database(self.path, self.key)
        self.registration = RegistrationRisk(self.path, self.key)
        with closing(connect(self.path)) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS account (
                    id TEXT PRIMARY KEY, login BLOB NOT NULL UNIQUE, salt BLOB NOT NULL,
                    password BLOB NOT NULL, db_key BLOB NOT NULL, media_key BLOB NOT NULL,
                    quota INTEGER NOT NULL, deleting INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS browser_session (
                    id TEXT PRIMARY KEY, account TEXT NOT NULL REFERENCES account ON DELETE CASCADE,
                    digest BLOB NOT NULL UNIQUE, ip TEXT NOT NULL, mac TEXT,
                    started INTEGER NOT NULL, seen INTEGER NOT NULL, expires INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS login_history (
                    account TEXT NOT NULL REFERENCES account ON DELETE CASCADE,
                    ip TEXT NOT NULL, at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            """)
            self.registration.install(db)
            for row in db.execute("SELECT id FROM account WHERE deleting=1").fetchall():
                self.delete(row["id"])

    def get_port(self):
        with database(self.path) as db:
            row = db.execute("SELECT value FROM settings WHERE key='port'").fetchone()
        return int(row[0]) if row else 8443

    def set_port(self, port):
        with database(self.path, write=True) as db:
            db.execute("INSERT OR REPLACE INTO settings VALUES ('port', ?)", (str(port),))

    def login_key(self, name):
        normalized = username_key(name)
        if not normalized or not normalized.isprintable() or not 1 <= len(normalized) <= 64:
            return None
        return hmac.digest(self.key, b"username\0" + normalized.encode(), "sha256")

    def create_session(self, db, ident, ip, mac, now):
        token = secrets.token_urlsafe(32)
        db.execute("DELETE FROM browser_session WHERE expires<=?", (now,))
        db.execute("INSERT INTO browser_session VALUES (?,?,?,?,?,?,?,?)", (
            uuid4().hex, ident, token_hash(token), ip, mac, now, now, now + SESSION_SECONDS,
        ))
        db.execute("DELETE FROM login_history WHERE at<?", (now - 30 * 86400,))
        db.execute("INSERT INTO login_history VALUES (?,?,?)", (ident, ip, now))
        return token

    def authenticate(self, name, password, ip, mac):
        lookup = self.login_key(name)
        if lookup is None:
            return None
        # Serialize the memory-hard operation and bound the login rate limiter.
        with self.lock:
            now = int(time.time())
            self.delays = {key: value for key, value in self.delays.items() if value > now}
            if ip in self.delays or len(self.delays) >= 512:
                raise TimeoutError
            self.delays[ip] = now + 2
            with database(self.path, write=True) as db:
                row = db.execute("SELECT id,salt,password FROM account WHERE login=? AND deleting=0", (lookup,)).fetchone()
                candidate = password_hash(password, row["salt"] if row else bytes(16))
                if row is None or not hmac.compare_digest(row["password"], candidate):
                    return None
                return self.create_session(db, row["id"], ip, mac, now)

    def register(self, name, password, ip, mac, browser, fingerprint, case=None, captcha=None,
                 nonce=None, code=None):
        lookup = self.login_key(name)
        if lookup is None:
            return {"ok": False, "status": "invalid_name"}, None
        signals = self.registration.signals(ip, mac, browser, fingerprint)

        def create(db, now):
            if db.execute("SELECT 1 FROM account WHERE login=?", (lookup,)).fetchone():
                return None, None
            ident = uuid4().hex
            salt = secrets.token_bytes(16)
            db.execute("INSERT INTO account VALUES (?,?,?,?,?,?,?,0)", (
                ident, lookup, salt, password_hash(password, salt), secrets.token_bytes(32),
                secrets.token_bytes(32), DEFAULT_QUOTA,
            ))
            return ident, self.create_session(db, ident, ip, mac, now)

        with self.lock, database(self.path, write=True) as db:
            return self.registration.apply(db, signals, case, captcha, nonce, code, create)

    def device(self, token, ip=None, mac=None):
        if not token:
            return None
        now = int(time.time())
        with database(self.path) as db:
            row = db.execute("""
                SELECT s.* FROM browser_session s JOIN account a ON a.id=s.account
                WHERE s.digest=? AND s.expires>? AND a.deleting=0
            """, (token_hash(token), now)).fetchone()
        if not row:
            return None
        if ip and (ip != row["ip"] or row["seen"] < now - 30):
            with database(self.path, write=True) as db:
                db.execute("UPDATE browser_session SET seen=?, ip=?, mac=? WHERE id=?",
                           (now, ip, mac or (row["mac"] if ip == row["ip"] else None), row["id"]))
        return {"id": row["account"], "session": row["id"], "name": "Moje konto", "role": "edit"}

    def revoke(self, session):
        with database(self.path, write=True) as db:
            db.execute("DELETE FROM browser_session WHERE id=?", (session,))

    def logout(self, token):
        if token:
            with database(self.path, write=True) as db:
                db.execute("DELETE FROM browser_session WHERE digest=?", (token_hash(token),))

    def set_quota(self, ident, quota):
        with database(self.path, write=True) as db:
            db.execute("UPDATE account SET quota=? WHERE id=? AND deleting=0", (quota, ident))

    def library(self, ident):
        with self.lock:
            with database(self.path) as db:
                row = db.execute("SELECT db_key,media_key FROM account WHERE id=? AND deleting=0", (ident,)).fetchone()
            if row is None:
                raise KeyError(ident)
            if ident not in self.libraries:
                root = self.root / "accounts" / ident
                path = root / DATABASE_FILE
                register_private_database(path, row["db_key"])
                library = Library(root, media_secret=row["media_key"])

                def check(db, before=None):
                    size = usage(db)
                    if before is not None and size > before:
                        with database(self.path) as accounts:
                            limit = accounts.execute("SELECT quota FROM account WHERE id=? AND deleting=0",
                                                     (ident,)).fetchone()
                        if limit is None or size > limit[0]:
                            raise QuotaExceeded("Przekroczono limit miejsca na koncie.")
                    return size

                register_private_database(path, row["db_key"], check)
                self.libraries[ident] = library
            return self.libraries[ident]

    def overview(self):
        now = int(time.time())
        with database(self.path, snapshot=True) as db:
            accounts = db.execute("SELECT id,quota FROM account WHERE deleting=0 ORDER BY id").fetchall()
            sessions = db.execute("SELECT id,account,ip,mac,seen FROM browser_session WHERE expires>? ORDER BY seen DESC",
                                  (now,)).fetchall()
        return accounts, sessions

    def delete(self, ident):
        with self.lock:
            with database(self.path, write=True) as db:
                if not db.execute("UPDATE account SET deleting=1 WHERE id=?", (ident,)).rowcount:
                    return
                db.execute("DELETE FROM browser_session WHERE account=?", (ident,))
            root = self.root / "accounts" / ident
            if root.exists():
                shutil.rmtree(root)
            self.libraries.pop(ident, None)
            forget_private_database(root / DATABASE_FILE)
            with database(self.path, write=True) as db:
                db.execute("DELETE FROM account WHERE id=?", (ident,))
