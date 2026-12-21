"""Move explicitly selected sets from a locally owned shared library."""

from contextlib import contextmanager, closing
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import sqlite3
from uuid import UUID, uuid4, uuid5

from server.backup import DATABASE_FILE, media_key
from server.database import database, now, snapshot_private_database
from server.editor import SetDraft, media_refs


@contextmanager
def shared_library(path):
    source = Path(path).resolve(strict=True)
    if source.name != DATABASE_FILE or not source.is_file():
        raise ValueError("Wybierz plik library.sqlite3 starszej biblioteki.")
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("BEGIN")
        ident = UUID(db.execute("SELECT id FROM installation WHERE slot=1").fetchone()[0])
        yield db, source.parent, ident


def available_sets(path):
    with shared_library(path) as (db, _, _):
        return [dict(row) for row in db.execute("""SELECT m.id,m.title,count(c.id) AS cards
                   FROM material m LEFT JOIN card c ON c.material_id=m.id AND c.available=1
                   WHERE m.kind='set' AND m.trashed_at IS NULL
                   GROUP BY m.id ORDER BY m.title,m.id""")]


def import_plan(path, selection):
    with shared_library(path) as (db, _, source_id):
        sets, attachments = {}, {}
        for ident in sorted(set(selection)):
            legacy = db.execute("""SELECT title,description,default_language FROM material
                WHERE id=? AND kind='set' AND trashed_at IS NULL""", (ident,)).fetchone()
            if not legacy:
                raise ValueError("Wybrany zestaw nie istnieje już w starszej bibliotece.")
            rows = []
            for row in db.execute("""SELECT id,front,back,front_language,back_language,options_json FROM card
                                     WHERE material_id=? AND available=1 ORDER BY position""", (ident,)):
                card = dict(row)
                card["options"] = json.loads(card.pop("options_json"))
                rows.append(card)
            draft = SetDraft(title=legacy["title"], description=legacy["description"],
                             language=legacy["default_language"], rows=rows).model_dump(mode="json")
            for row in draft["rows"]:
                for _, _, digest in media_refs(row):
                    if digest not in attachments:
                        size = db.execute("SELECT byte_count FROM media WHERE digest=?", (digest,)).fetchone()
                        if size is None:
                            raise ValueError("W starszym zestawie brakuje załącznika.")
                        attachments[digest] = size[0]
            sets[ident] = draft
        if not sets:
            raise ValueError("Wybierz co najmniej jeden zestaw.")
        fingerprint = sha256(json.dumps([str(source_id), sets, attachments], sort_keys=True).encode()).hexdigest()
        return {"source": source_id, "sets": sets, "attachments": attachments, "fingerprint": fingerprint,
                "bytes": len(json.dumps(sets, ensure_ascii=False).encode()) + sum(attachments.values())}


def import_sets(path, selection, target, fingerprint):
    plan = import_plan(path, selection)
    if plan["fingerprint"] != fingerprint:
        raise ValueError("Starsza biblioteka zmieniła się od podglądu.")
    scope = uuid5(UUID(target.installation_id), str(plan["source"]))
    source_root = Path(path).resolve().parent
    with target.media_lock:
        created = []
        backup = None
        try:
            with database(target.path, write=True) as db:
                chosen = [(uuid5(scope, ident), draft) for ident, draft in plan["sets"].items()]
                pending = [(str(ident), draft) for ident, draft in chosen if not db.execute(
                    "SELECT 1 FROM material WHERE id=?", (str(ident),)).fetchone()]
                if not pending:
                    return {"imported": 0, "skipped": len(chosen)}
                directory = target.root / "backups"
                directory.mkdir(exist_ok=True)
                backup = directory / f"before-legacy-{uuid4().hex}.sqlite3"
                snapshot_private_database(target.path, backup)
                for ident, draft in pending:
                    timestamp = now()
                    db.execute("""INSERT INTO material(id,kind,title,description,default_language,created_at,updated_at)
                                  VALUES(?,'set',?,?,?,?,?)""",
                               (ident, draft["title"], draft["description"], draft["language"], timestamp, timestamp))
                    for position, row in enumerate(draft["rows"]):
                        card = str(uuid5(UUID(ident), row["id"]))
                        db.execute("""INSERT INTO card(id,material_id,position,front,back,front_language,back_language,options_json)
                                      VALUES(?,?,?,?,?,?,?,?)""",
                                   (card, ident, position, row["front"], row["back"], row["front_language"],
                                    row["back_language"], json.dumps(row["options"], ensure_ascii=False)))
                        for side, _, digest in media_refs(row):
                            if not db.execute("SELECT 1 FROM media WHERE digest=?", (digest,)).fetchone():
                                original = (source_root / media_key(digest)).resolve(strict=True)
                                limit = plan["attachments"][digest]
                                if not original.is_relative_to(source_root / "media") or not 0 < limit <= 12 * 1024**2:
                                    raise ValueError("Nieprawidłowy załącznik starszej biblioteki.")
                                with original.open("rb") as stream:
                                    content = stream.read(limit + 1)
                                if len(content) != limit or sha256(content).hexdigest() != digest:
                                    raise ValueError("Uszkodzony załącznik starszej biblioteki.")
                                stored = target.media_path(digest).path
                                if not stored.exists():
                                    created.append(stored)
                                target.store_media(db, BytesIO(content), digest, limit)
                            db.execute("INSERT OR IGNORE INTO card_media VALUES(?,?,?)", (card, digest, side))
                    target._event(db, "library", ident)
            return {"imported": len(pending), "skipped": len(chosen) - len(pending)}
        except BaseException:
            for stored in created:
                stored.unlink(missing_ok=True)
            if backup:
                backup.unlink(missing_ok=True)
            raise
