"""Private accounts and persistent, independently revocable browser sessions."""

from contextlib import closing
from hashlib import sha256
import hmac
from pathlib import Path
import secrets
import shutil
from threading import BoundedSemaphore, RLock
import time
import unicodedata
from uuid import uuid4

from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from server.account_keys import installation_key
from server.change_feed import Signal, after_commit
from server.database import (
    QuotaExceeded, cipher_driver, connect, database, forget_private_database, register_private_database,
)
from server.library import DATABASE_FILE, Library
from server.registration_risk import RegistrationRisk
from server.quota import REFERENCES, install as install_quota, measure, totals
from server.library import Conflict


DEFAULT_QUOTA = 20_000_000
SESSION_SECONDS = 30 * 86400
LOGIN_HISTORY_SECONDS = 30 * 86400
RECOVERY_SECONDS = 365 * 86400


def cleanup_account_metadata(db, now):
    db.execute("DELETE FROM browser_session WHERE expires<=?", (now,))
    db.execute("DELETE FROM login_history WHERE at<=?", (now - LOGIN_HISTORY_SECONDS,))
    db.execute("DELETE FROM account_recovery WHERE expires<=?", (now,))



def username_key(name):
    return unicodedata.normalize("NFKC", name).strip().casefold()


def password_hash(password, salt):
    return Scrypt(salt=salt, length=32, n=2**17, r=8, p=1).derive(password.encode())


def token_hash(token):
    return sha256(token.encode("ascii")).digest()


def usage(db):
    if db.execute("SELECT 1 FROM sqlite_schema WHERE name='quota_usage'").fetchone():
        return db.execute("SELECT coalesce(sum(bytes),0) FROM quota_usage").fetchone()[0]
    return sum(measure(db).values())


class Accounts:
    def __init__(self, root, *, key=None):
        self.root = Path(root).resolve()
        self.path = self.root / "accounts.sqlite3"
        driver = cipher_driver()
        self.key = key if key is not None else installation_key(self.root)
        if self.path.is_file():
            try:
                with closing(connect(self.path, key=self.key)) as probe:
                    probe.execute("SELECT name FROM sqlite_schema LIMIT 1").fetchone()
            except driver.DatabaseError as error:
                if getattr(error, "sqlite_errorcode", None) in {10, 13, 14}:
                    raise OSError("Nie można odczytać bazy kont. Sprawdź dostęp do katalogu i wolne miejsce.") from error
                raise ValueError("Nie można odczytać istniejącej bazy kont. Możliwy zły klucz lub uszkodzenie pliku.") from error
        self.lock = RLock()
        self.quota_lock = RLock()
        self.transfer_slot = BoundedSemaphore(1)
        self.libraries = {}
        self.delays = {}
        self.room_attempts = {}
        self.revocations = Signal()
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
                CREATE TABLE IF NOT EXISTS room_directory (
                    digest BLOB PRIMARY KEY, host TEXT NOT NULL REFERENCES account ON DELETE CASCADE
                );
            """)
            if "label" not in {row["name"] for row in db.execute("PRAGMA table_info(browser_session)")}:
                db.execute("ALTER TABLE browser_session ADD COLUMN label TEXT NOT NULL DEFAULT ''")
            db.execute("""CREATE TABLE IF NOT EXISTS account_recovery (
                account TEXT PRIMARY KEY REFERENCES account ON DELETE CASCADE,
                digest BLOB NOT NULL, expires INTEGER NOT NULL
            )""")
            self.registration.install(db)
            self.purge_metadata()
            for row in db.execute("SELECT id FROM account WHERE deleting=1").fetchall():
                self.delete(row["id"])

    def get_port(self):
        with database(self.path) as db:
            row = db.execute("SELECT value FROM settings WHERE key='port'").fetchone()
        return int(row[0]) if row else 8443

    def set_port(self, port):
        if not isinstance(port, int) or not 1 <= port <= 65535:
            raise ValueError("Port musi być w zakresie 1–65535.")
        with database(self.path, write=True) as db:
            db.execute("INSERT OR REPLACE INTO settings VALUES ('port', ?)", (str(port),))

    def listener_address(self):
        return self.setting("listener_address")

    def room_key(self, code):
        return hmac.digest(self.key, b"room-code\0" + code.encode("ascii"), "sha256")

    def locate_room(self, code):
        with database(self.path) as db:
            row = db.execute("SELECT host FROM room_directory WHERE digest=?", (self.room_key(code),)).fetchone()
            return row[0] if row else None

    def list_room(self, code, host):
        with database(self.path, write=True) as db:
            db.execute("INSERT OR IGNORE INTO room_directory VALUES (?,?)", (self.room_key(code), host))
            if db.execute("SELECT host FROM room_directory WHERE digest=?", (self.room_key(code),)).fetchone()[0] != host:
                raise ValueError("Kod pokoju jest już zajęty.")

    def room_cookie_key(self, code, account, token):
        return hmac.digest(self.key, b"room-session\0" + (code + ":" + account + ":" + token).encode("ascii"),
                           "sha256").hex()

    def setting(self, name):
        with database(self.path) as db:
            row = db.execute("SELECT value FROM settings WHERE key=?", (name,)).fetchone()
        return row[0] if row else None

    def save_setting(self, name, value):
        with database(self.path, write=True) as db:
            db.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (name, value))

    def set_listener(self, listener):
        with database(self.path, write=True) as db:
            db.executemany("INSERT OR REPLACE INTO settings VALUES (?,?)",
                           [("port", str(listener.port)), ("listener_address", str(listener.address))])

    def login_key(self, name):
        normalized = username_key(name)
        if not normalized or not normalized.isprintable() or not 1 <= len(normalized) <= 64:
            return None
        return hmac.digest(self.key, b"username\0" + normalized.encode(), "sha256")

    def create_session(self, db, ident, ip, mac, now):
        token = secrets.token_urlsafe(32)
        db.execute("DELETE FROM browser_session WHERE expires<=?", (now,))
        db.execute("""INSERT INTO browser_session(id,account,digest,ip,mac,started,seen,expires)
                   VALUES (?,?,?,?,?,?,?,?)""", (
            uuid4().hex, ident, token_hash(token), ip, mac, now, now, now + SESSION_SECONDS,
        ))
        db.execute("DELETE FROM login_history WHERE at<=?", (now - LOGIN_HISTORY_SECONDS,))
        db.execute("INSERT INTO login_history VALUES (?,?,?)", (ident, ip, now))
        return token

    def authenticate(self, name, password, ip, mac):
        lookup = self.login_key(name)
        if lookup is None:
            return None
        # Serialize the memory-hard operation and bound the login rate limiter.
        with self.lock:
            now = int(time.time())
            self.credential_delay("login", ip, now)
            with database(self.path, write=True) as db:
                row = db.execute("SELECT id,salt,password FROM account WHERE login=? AND deleting=0", (lookup,)).fetchone()
                candidate = password_hash(password, row["salt"] if row else bytes(16))
                if row is None or not hmac.compare_digest(row["password"], candidate):
                    return None
                return self.create_session(db, row["id"], ip, mac, now)

    def register(self, name, password, ip, mac, browser, fingerprint, case=None, captcha=None,
                 nonce=None, code=None, *, assistance=False):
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
            return self.registration.apply(db, signals, case, captcha, nonce, code, create, assistance=assistance)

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
        return {"account_id": row["account"], "session_id": row["id"], "expires": row["expires"], "name": "Moje konto", "role": "edit"}

    def remove_sessions(self, db, condition, parameters):
        ids = frozenset(row[0] for row in db.execute(
            "DELETE FROM browser_session WHERE " + condition + " RETURNING id", parameters))
        if ids:
            after_commit(db, lambda: self.revocations.emit(ids))
        return bool(ids)

    def revoke(self, session):
        with database(self.path, write=True) as db:
            self.remove_sessions(db, "id=?", (session,))

    def logout(self, token):
        if token:
            with database(self.path, write=True) as db:
                self.remove_sessions(db, "digest=?", (token_hash(token),))

    def purge_metadata(self, now=None):
        with database(self.path, write=True) as db:
            instant = int(time.time()) if now is None else now
            cleanup_account_metadata(db, instant)
            self.registration.cleanup(db, int(self.registration.clock()) if now is None else now)

    @staticmethod
    def session_account(db, session, now):
        return db.execute("""SELECT a.* FROM account a JOIN browser_session s ON s.account=a.id
            WHERE s.id=? AND s.expires>? AND a.deleting=0""", (session, now)).fetchone()

    def credential_delay(self, scope, ip, now):
        self.delays = {key: value for key, value in self.delays.items() if value > now}
        key = (scope, ip)
        if key in self.delays or len(self.delays) >= 512:
            raise TimeoutError
        self.delays[key] = now + 2

    def recovery_digest(self, ident, code):
        return hmac.digest(self.key, b"account-recovery\0" + ident.encode() + b"\0" + code.encode(), "sha256")

    def change_credentials(self, session, current, ip, new_password=None):
        with self.lock:
            now = int(time.time())
            self.credential_delay("reauthenticate", ip, now)
            with database(self.path, write=True) as db:
                row = self.session_account(db, session, now)
                if row is None or not hmac.compare_digest(row["password"], password_hash(current, row["salt"])):
                    return None
                if new_password is not None:
                    self.replace_password(db, row["id"], new_password)
                    return {"ok": True}
                code = secrets.token_hex(20).upper()
                expires = now + RECOVERY_SECONDS
                db.execute("INSERT OR REPLACE INTO account_recovery VALUES (?,?,?)",
                           (row["id"], self.recovery_digest(row["id"], code), expires))
                return {"code": "-".join(code[i:i + 5] for i in range(0, len(code), 5)), "expires": expires}

    def replace_password(self, db, ident, password):
        salt = secrets.token_bytes(16)
        db.execute("UPDATE account SET salt=?,password=? WHERE id=?", (salt, password_hash(password, salt), ident))
        db.execute("DELETE FROM account_recovery WHERE account=?", (ident,))
        self.remove_sessions(db, "account=?", (ident,))

    def authorize_local_import(self, ident, password):
        with self.lock:
            self.credential_delay("local-import", "panel", int(time.time()))
            with database(self.path) as db:
                row = db.execute("SELECT salt,password FROM account WHERE id=? AND deleting=0", (ident,)).fetchone()
            if row is None or not hmac.compare_digest(row["password"], password_hash(password, row["salt"])):
                raise PermissionError("Właściciel konta nie potwierdził hasła.")

    def recover(self, name, code, new_password, ip):
        lookup = self.login_key(name)
        code = code.strip().upper().replace("-", "")
        with self.lock:
            now = int(time.time())
            self.credential_delay("recover", ip, now)
            with database(self.path, write=True) as db:
                row = db.execute("""SELECT a.id,r.digest FROM account a JOIN account_recovery r ON r.account=a.id
                    WHERE a.login=? AND a.deleting=0 AND r.expires>?""", (lookup, now)).fetchone()
                expected = row["digest"] if row else bytes(32)
                candidate = self.recovery_digest(row["id"] if row else "missing", code)
                if not hmac.compare_digest(candidate, expected) or row is None:
                    return False
                self.replace_password(db, row["id"], new_password)
                return True

    def session_list(self, session):
        now = int(time.time())
        with database(self.path, snapshot=True) as db:
            row = self.session_account(db, session, now)
            if row is None:
                return None
            sessions = db.execute("""SELECT id,label,seen,expires FROM browser_session
                WHERE account=? AND expires>? ORDER BY id<>?,seen DESC""", (row["id"], now, session))
            recovery = db.execute("SELECT expires FROM account_recovery WHERE account=? AND expires>?",
                                  (row["id"], now)).fetchone()
            return {"sessions": [dict(item) | {"current": item["id"] == session} for item in sessions],
                    "recovery_expires": recovery[0] if recovery else None}

    def login_history(self, session):
        now = int(time.time())
        with database(self.path, snapshot=True) as db:
            owner = self.session_account(db, session, now)
            if owner is None:
                return None
            return [dict(row) for row in db.execute("""
                SELECT ip, at/86400 AS day, count(*) AS count, max(at) AS last
                FROM login_history WHERE account=? AND at>? AND at<=?
                GROUP BY day,ip ORDER BY last DESC
            """, (owner["id"], now - LOGIN_HISTORY_SECONDS, now))]

    def manage_session(self, session, action, target, label):
        now = int(time.time())
        with database(self.path, write=True) as db:
            owner = self.session_account(db, session, now)
            if owner is None:
                return False
            if action == "others":
                self.remove_sessions(db, "account=? AND id<>?", (owner["id"], session))
                return True
            if action == "label":
                return bool(db.execute("""UPDATE browser_session SET label=?
                    WHERE account=? AND id=? AND expires>?""", (label, owner["id"], target, now)).rowcount)
            return self.remove_sessions(db, "account=? AND id=? AND id<>?", (owner["id"], target, session))

    def set_quota(self, ident, quota):
        with self.quota_lock, database(self.path, write=True) as db:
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
                with database(path, write=True) as db:
                    install_quota(db)
                    db.execute("""CREATE TABLE IF NOT EXISTS group_consent (
                        member TEXT PRIMARY KEY REFERENCES group_member(id) ON DELETE CASCADE, report INTEGER NOT NULL
                    )""")

                def check(db, before=None):
                    size = usage(db)
                    if before is not None and size > before:
                        with database(self.path) as accounts:
                            limit = accounts.execute("SELECT quota FROM account WHERE id=? AND deleting=0",
                                                     (ident,)).fetchone()
                        if limit is None or size > limit[0]:
                            raise QuotaExceeded(size - (limit[0] if limit else 0))
                    return size

                check.guard = self.quota_lock
                register_private_database(path, row["db_key"], check)
                self.libraries[ident] = library
            return self.libraries[ident]

    def storage(self, ident, library):
        with database(library.path, snapshot=True) as db:
            categories = totals(db)
            attachments = [dict(row) for row in db.execute("""
                SELECT q.digest,q.bytes,q.refs,(
                    SELECT count(*) FROM card_media WHERE digest=q.digest
                ) AS cards,(
                    SELECT material_id FROM material_media WHERE digest=q.digest LIMIT 1
                ) AS material_id FROM quota_ref q ORDER BY q.bytes DESC,q.digest LIMIT 12
            """)]
        with database(self.path) as db:
            row = db.execute("SELECT quota FROM account WHERE id=? AND deleting=0", (ident,)).fetchone()
        if row is None:
            raise KeyError(ident)
        return {"used": sum(categories.values()), "limit": row[0],
                "categories": {"media": categories["media"], "content": sum(categories.values()) - categories["media"]},
                "attachments": attachments}

    def revoke_account_sessions(self, ident):
        with database(self.path, write=True) as db:
            self.remove_sessions(db, "account=?", (ident,))

    @staticmethod
    def attachment_blocks(db):
        blocked = {}
        for table, field in REFERENCES.items():
            if table == "material_media":
                continue
            for (digest,) in db.execute(f'SELECT DISTINCT "{field}" FROM "{table}" WHERE "{field}" IS NOT NULL'):
                blocked[digest] = table
        for table, field, condition in (
            ("editor_draft", "rows_json", "1"),
            ("session", "snapshot_json", "status IN ('active','paused')"),
            ("flashcard_player", "cards_json", "active=1"),
            ("studio_item", "body_json", "1"),
            ("studio_job", "input_json", "state IN ('queued','working')"),
            ("studio_job", "output_json", "1"),
            ("offline_pack", "snapshot", "1"),
        ):
            for (digest,) in db.execute(f"""SELECT DISTINCT CASE WHEN q.digest IS NOT NULL THEN q.digest ELSE k.digest END
                FROM "{table}",json_tree("{table}"."{field}")
                LEFT JOIN quota_ref q ON q.digest=json_tree.value
                LEFT JOIN quota_ref k ON k.digest=json_tree.key
                WHERE {condition} AND (q.digest IS NOT NULL OR k.digest IS NOT NULL)"""):
                blocked.setdefault(digest, table)
        return blocked

    @staticmethod
    def attachment_rows(db):
        blocked = Accounts.attachment_blocks(db)
        rows = db.execute("""SELECT q.digest,q.bytes,q.refs,
            CASE WHEN EXISTS(SELECT 1 FROM material_media WHERE digest=q.digest AND purpose='editor-audio') THEN 'audio'
                 WHEN EXISTS(SELECT 1 FROM material_media WHERE digest=q.digest AND purpose='editor-image') THEN 'image'
                 WHEN EXISTS(SELECT 1 FROM source WHERE digest=q.digest) THEN 'document'
                 ELSE 'other' END AS kind
            FROM quota_ref q ORDER BY q.bytes DESC,q.digest""")
        return [dict(row) | {"blocked": blocked.get(row["digest"])} for row in rows]

    def attachments(self, library, kind, minimum, removable, page):
        with database(library.path, snapshot=True) as db:
            rows = [r for r in self.attachment_rows(db)
                    if (kind == "all" or r["kind"] == kind) and r["bytes"] >= minimum
                    and (not removable or not r["blocked"])]
            return {"items": rows[(page-1)*25:page*25], "total": len(rows)}

    @staticmethod
    def release_preview(db, digests):
        selected = set(digests)
        rows = [r for r in Accounts.attachment_rows(db) if r["digest"] in selected]
        if len(rows) != len(selected) or any(row["blocked"] for row in rows):
            raise Conflict("Wybrane pliki są używane lub już nie istnieją.")
        used = sum(totals(db).values())
        released = sum(row["bytes"] for row in rows)
        # Bind the confirmation to all accounting data, not just the total.
        links = sorted(tuple(row) for row in db.execute("SELECT digest,material_id,purpose FROM material_media")
                       if row["digest"] in selected)
        token = sha256(repr((used, sorted((r["digest"],r["bytes"],r["refs"]) for r in rows),links)).encode()).hexdigest()
        return {"count":len(rows), "before":used, "after":used-released, "released":released, "token":token}

    @staticmethod
    def release_attachments(library, digests, token=None):
        if not digests or len(digests)>50:
            raise Conflict("Wybierz od 1 do 50 plików.")
        if token is None:
            with database(library.path, snapshot=True) as db:
                return Accounts.release_preview(db, digests)
        with library.media_lock:
            with database(library.path, write=True) as db:
                preview = Accounts.release_preview(db,digests)
                if preview["token"] != token:
                    raise Conflict("Zużycie lub odwołania zmieniły się. Odśwież podgląd.")
                for digest in set(digests):
                    db.execute("DELETE FROM material_media WHERE digest=?", (digest,))
                    db.execute("DELETE FROM media WHERE digest=?", (digest,))
                library._event(db, "library")
            for digest in set(digests):
                # Deletion is committed; a failed disk cleanup is retried by maintenance.
                try:
                    library.media_path(digest).path.unlink(missing_ok=True)
                except OSError:
                    pass
        return preview

    @staticmethod
    def remove_unused_attachment(library, digest):
        try:
            preview = Accounts.release_attachments(library,[digest])
            Accounts.release_attachments(library,[digest],preview["token"])
            return True
        except Conflict:
            return False

    def overview(self, *, recent=False):
        now = int(time.time())
        with database(self.path, snapshot=True) as db:
            accounts = db.execute("SELECT id,quota FROM account WHERE deleting=0 ORDER BY id").fetchall()
            sessions = db.execute("SELECT id,account,ip,mac,seen FROM browser_session WHERE expires>? ORDER BY seen DESC",
                                  (now,)).fetchall()
            if recent:
                history = db.execute("""SELECT h.account,h.ip,max(h.at) AS seen FROM login_history h
                    JOIN account a ON a.id=h.account AND a.deleting=0 WHERE h.at>?
                    AND NOT EXISTS (SELECT 1 FROM browser_session s WHERE s.account=h.account AND s.ip=h.ip AND s.expires>?)
                    GROUP BY h.account,h.ip ORDER BY seen DESC""", (now - LOGIN_HISTORY_SECONDS, now))
                sessions = [dict(row) | {"active": True} for row in sessions] + [
                    dict(row) | {"id": f"seen/{row['account']}/{row['ip']}", "mac": None, "active": False}
                    for row in history]
        return accounts, sessions

    def account_device_count(self, ident):
        with database(self.path) as db:
            return db.execute("""SELECT
                (SELECT count(*) FROM browser_session WHERE account=a.id AND expires>?) FROM account a
                WHERE a.id=? AND a.deleting=0""", (int(time.time()), ident)).fetchone()

    def begin_delete(self, ident):
        with self.lock, database(self.path, write=True) as db:
            if not db.execute("UPDATE account SET deleting=1 WHERE id=?", (ident,)).rowcount:
                return False
            self.remove_sessions(db, "account=?", (ident,))
            return True

    def finish_delete(self, ident):
        with self.lock:
            with database(self.path) as db:
                if not db.execute("SELECT 1 FROM account WHERE id=? AND deleting=1", (ident,)).fetchone():
                    return
            root = self.root / "accounts" / ident
            if root.exists():
                shutil.rmtree(root)
            self.libraries.pop(ident, None)
            forget_private_database(root / DATABASE_FILE)
            with database(self.path, write=True) as db:
                db.execute("DELETE FROM account WHERE id=?", (ident,))

    def delete(self, ident):
        if self.begin_delete(ident):
            self.finish_delete(ident)

    def initialized_accounts(self):
        with database(self.path) as db:
            return [row[0] for row in db.execute("SELECT id FROM account WHERE deleting=0")
                    if (self.root / "accounts" / row[0] / DATABASE_FILE).is_file()]
