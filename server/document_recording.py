"""Idempotent microphone chunks and atomic registration of the original."""

from tempfile import SpooledTemporaryFile
from io import BytesIO

from server.database import database, now
from server.document_read import DocumentError, MAX_UPLOAD, validate_header
from server.library import Conflict, Missing

MAX_CHUNK = 1024**2
MAX_CHUNKS = 4096


class Recordings:
    def __init__(self, documents):
        self.documents = documents
        self.library = documents.library

    @staticmethod
    def require(db, actor, ident):
        row = db.execute("SELECT * FROM recording_upload WHERE id=? AND actor=?", (ident, actor)).fetchone()
        if row is None:
            raise Missing("Brak nagrania.")
        return row

    @staticmethod
    def progress(db, ident):
        return db.execute("""SELECT count(*) AS next, coalesce(sum(length(content)),0) AS size
                             FROM recording_chunk WHERE recording_id=?""", (ident,)).fetchone()

    def start(self, actor, ident, extension, language):
        self.documents.check_space()
        with database(self.library.path, write=True) as db:
            existing = db.execute("SELECT * FROM recording_upload WHERE id=?", (ident,)).fetchone()
            if existing is not None:
                if (existing["actor"], existing["extension"], existing["language"]) != (actor, extension, language):
                    raise Conflict("Identyfikator nagrania ma inne przypisanie.")
                return {"id": existing["document_id"], "next": self.progress(db, ident)["next"]}
            db.execute("INSERT INTO recording_upload VALUES (?,?,?,?,NULL,?)", (ident, actor, extension, language, now()))
            return {"id": None, "next": 0}

    def append(self, actor, ident, sequence, content):
        if not content or len(content) > MAX_CHUNK or not 0 <= sequence < MAX_CHUNKS:
            raise DocumentError("Nieprawidłowa partia nagrania.")
        self.documents.check_space()
        with database(self.library.path, write=True) as db:
            row = self.require(db, actor, ident)
            if row["document_id"]:
                return {"id": row["document_id"]}
            progress = self.progress(db, ident)
            if sequence < progress["next"]:
                previous = db.execute("SELECT content FROM recording_chunk WHERE recording_id=? AND sequence=?",
                                      (ident, sequence)).fetchone()
                if previous["content"] != content:
                    raise Conflict("Ta partia zawiera inne dane.")
                return {"next": progress["next"]}
            if sequence != progress["next"]:
                raise Conflict("Brakuje wcześniejszej partii nagrania.")
            if progress["size"] + len(content) > MAX_UPLOAD:
                raise DocumentError("Nagranie przekracza 32 MiB.")
            db.execute("INSERT INTO recording_chunk VALUES (?,?,?)", (ident, sequence, content))
            db.execute("UPDATE recording_upload SET updated_at=? WHERE id=?", (now(), ident))
            return {"next": sequence + 1}

    def finish(self, actor, ident, count):
        self.documents.check_space()
        with (BytesIO() if self.documents.private else SpooledTemporaryFile(max_size=MAX_CHUNK)) as incoming:
            with database(self.library.path, snapshot=True) as db:
                row = self.require(db, actor, ident)
                if row["document_id"]:
                    return {"id": row["document_id"]}
                if self.progress(db, ident)["next"] != count:
                    raise Conflict("Liczba zapisanych partii się zmieniła.")
                for chunk in db.execute("SELECT content FROM recording_chunk WHERE recording_id=? ORDER BY sequence", (ident,)):
                    incoming.write(chunk["content"])
                filename = f"Nagranie {row['updated_at'][:10]} {ident[:8]}.{row['extension']}"
            incoming.seek(0)
            with self.library.stage_media(incoming, limit=MAX_UPLOAD) as (file, digest, size):
                kind = validate_header(filename, file, size)
                try:
                    with database(self.library.path, write=True) as db:
                        row = self.require(db, actor, ident)
                        if row["document_id"]:
                            return {"id": row["document_id"]}
                        if self.progress(db, ident)["next"] != count:
                            raise Conflict("Liczba zapisanych partii się zmieniła.")
                        result = self.documents.register(db, filename, kind, file, digest, size, row["language"])
                        db.execute("UPDATE recording_upload SET document_id=?,updated_at=? WHERE id=?",
                                   (result["id"], now(), ident))
                        db.execute("DELETE FROM recording_chunk WHERE recording_id=?", (ident,))
                        return result
                except BaseException:
                    if self.documents.private:
                        self.library.prune_abandoned_media()
                    raise
