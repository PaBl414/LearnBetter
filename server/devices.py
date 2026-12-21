"""Persistent device grants and short-lived requests for the local owner."""

from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
import secrets
import sqlite3
from threading import RLock
import time


PAIR_SECONDS = 180
SESSION_SECONDS = 30 * 24 * 60 * 60
MAX_REQUESTS = 24


@dataclass
class Pending:
    code: str
    name: str
    address: str
    expires: float
    role: str | None = None


def token_digest(token):
    return sha256(token.encode("ascii")).hexdigest()


class DeviceStore:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.lock = RLock()
        self.pending = {}
        from server.change_feed import Signal
        self.revocations = Signal()
        with self.database() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS device (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    role TEXT NOT NULL CHECK (role IN ('study', 'edit')),
                    digest TEXT NOT NULL UNIQUE,
                    expires INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS certificate_authority (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    certificate BLOB NOT NULL,
                    protected_key BLOB NOT NULL
                );
            """)
            db.execute("DELETE FROM device WHERE expires <= ?", (int(time.time()),))

    @contextmanager
    def database(self):
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def expire_requests(self):
        now = time.monotonic()
        for digest in [key for key, entry in self.pending.items() if entry.expires <= now]:
            del self.pending[digest]

    def request(self, name, address, previous_token=None):
        with self.lock:
            self.expire_requests()
            if previous_token:
                self.pending.pop(token_digest(previous_token), None)
            if len(self.pending) >= MAX_REQUESTS:
                return None
            if sum(item.address == address for item in self.pending.values()) >= 4:
                return None
            existing_codes = {item.code for item in self.pending.values()}
            while True:
                code = f"{secrets.randbelow(1_000_000):06d}"
                if code not in existing_codes:
                    break
            token = secrets.token_urlsafe(32)
            self.pending[token_digest(token)] = Pending(
                code, name, address, time.monotonic() + PAIR_SECONDS
            )
            return token, code

    def requests(self):
        with self.lock:
            self.expire_requests()
            return [
                (digest, item.code, item.name, item.address)
                for digest, item in self.pending.items() if item.role is None
            ]

    def decide(self, request_id, role):
        if role not in (None, "study", "edit"):
            raise ValueError("Invalid device permission")
        with self.lock:
            self.expire_requests()
            item = self.pending.get(request_id)
            if item is None or item.role is not None:
                return False
            if role is None:
                del self.pending[request_id]
            else:
                item.role = role
            return True

    def claim(self, request_token):
        if not request_token:
            return ("expired", None)
        with self.lock:
            self.expire_requests()
            digest = token_digest(request_token)
            item = self.pending.get(digest)
            if item is None:
                return ("expired", None)
            if item.role is None:
                return ("waiting", None)
            token = secrets.token_urlsafe(32)
            with self.database() as db:
                db.execute("DELETE FROM device WHERE expires <= ?", (int(time.time()),))
                db.execute(
                    "INSERT INTO device VALUES (?, ?, ?, ?, ?)",
                    (secrets.token_urlsafe(18), item.name, item.role, token_digest(token),
                     int(time.time()) + SESSION_SECONDS),
                )
            del self.pending[digest]
            return ("approved", token)

    def device(self, token):
        if not token:
            return None
        with self.database() as db:
            return db.execute(
                "SELECT id, name, role, expires FROM device WHERE digest = ? AND expires > ?",
                (token_digest(token), int(time.time())),
            ).fetchone()

    def devices(self):
        with self.database() as db:
            return db.execute(
                "SELECT id, name, role FROM device WHERE expires > ? ORDER BY name, id", (int(time.time()),)
            ).fetchall()

    def revoke(self, device_id):
        with self.database() as db:
            deleted = db.execute("DELETE FROM device WHERE id = ?", (device_id,)).rowcount == 1
        if deleted:
            self.revocations.emit({device_id})
        return deleted

    def clear_requests(self):
        with self.lock:
            self.pending.clear()
