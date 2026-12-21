"""Document imports with recoverable unit checkpoints and frozen originals."""

import json
from contextlib import suppress
from pathlib import Path
import shutil
import subprocess
import sys
from threading import BoundedSemaphore
from time import monotonic
from uuid import uuid4

from server.catalog import Catalog
import psutil

from server.database import QuotaExceeded, database, now, fold
from server.document_read import DocumentError, MAX_UPLOAD, MAX_UNITS, PART_LENGTH, validate_header
from server.document_media import Audio
from server.library import Conflict, Missing, encode
from server.private_media import PrivateMedia


ROOT = Path(__file__).resolve().parents[1]
MAX_EXTRACTED = 8 * 1024 * 1024
PRIVATE_FORMATS = frozenset({"text", "markdown", "pdf", "image"})
READERS = BoundedSemaphore(2)
TRANSITIONS = {"cancel": ({"queued", "working"}, "canceled"), "resume": ({"canceled", "failed"}, "queued"),
               "publish": ({"review"}, "published")}
BASE = """SELECT m.id,m.title,m.updated_at,m.trashed_at,s.digest,s.id AS source_id,s.revision AS source_revision,d.filename,
                 d.kind,d.status,d.next_unit,d.total_units,d.chars,d.revision,d.worker,d.error,d.language,d.scan_json,v.byte_count
          FROM document_import d JOIN source s ON s.id=d.source_id JOIN material m ON m.id=s.material_id
          JOIN media v ON v.digest=s.digest"""


def private_read(args, payload, active, *, seconds=30, memory=384):
    with READERS:
        if active and not active():
            raise DocumentError("Odczyt dokumentu przerwano.")
        with subprocess.Popen(args, cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as process:
            deadline = monotonic() + seconds
            try:
                while True:
                    try:
                        output, error = process.communicate(payload, timeout=.25)
                        return process.returncode, output, error
                    except subprocess.TimeoutExpired:
                        payload = None
                        if monotonic() >= deadline or (active and not active()):
                            raise DocumentError("Odczyt dokumentu przerwano lub przekroczył limit czasu.")
                        with suppress(psutil.NoSuchProcess):
                            if psutil.Process(process.pid).memory_info().rss > memory * 1024**2:
                                raise DocumentError("Dokument przekracza limit pamięci odczytu.")
            finally:
                if process.poll() is None:
                    process.kill()
                process.communicate()


def extract(path, kind, index, *, preview=False, options=None, active=None):
    private = isinstance(path, PrivateMedia)
    args = [sys.executable, "-X", "utf8", "-m", "server.document_read",
            "preview" if preview else "read", kind, "-" if private else str(path), str(index), json.dumps(options or {})]
    try:
        if private:
            code, stdout, stderr = private_read(args, path.read_bytes(), active)
        else:
            result = subprocess.run(args, cwd=ROOT, stdin=subprocess.DEVNULL, capture_output=True, timeout=30,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=False)
            code, stdout, stderr = result.returncode, result.stdout, result.stderr
    except subprocess.TimeoutExpired as error:
        raise DocumentError("Przekroczono czas odczytu tej części dokumentu.") from error
    except OSError as error:
        raise DocumentError("Nie można uruchomić czytnika dokumentów.") from error
    if code:
        explanation = stderr.decode("utf-8", errors="replace").strip()
        if code == 2 and explanation and "\n" not in explanation and len(explanation) <= 250:
            raise DocumentError(explanation)
        raise DocumentError("Czytnik nie mógł odczytać tego dokumentu.")
    if preview:
        if len(stdout) > 20 * 1024**2 or not stdout.startswith(b"\x89PNG\r\n\x1a\n"):
            raise DocumentError("Podgląd strony jest nieprawidłowy.")
        return stdout
    try:
        payload = json.loads(stdout)
        total, parts = payload["total"], payload["parts"]
        if not index < total <= MAX_UNITS or not parts or any(len(part["text"]) > PART_LENGTH for part in parts):
            raise ValueError()
        return total, parts
    except (ValueError, KeyError, TypeError) as error:
        raise DocumentError("Czytnik zwrócił nieprawidłową część dokumentu.") from error


class Documents:
    def __init__(self, library, reader=extract):
        self.library = library
        self.reader = reader
        self.private = library.media_secret is not None
        if self.private:
            from server.private_audio import PrivateAudio

            self.audio = PrivateAudio(private_read)
        else:
            self.audio = Audio(library.root)
        self.stopping = False

    @staticmethod
    def require(db, ident, allowed=True):
        row = db.execute(BASE + " WHERE m.id=? AND m.trashed_at IS NULL", (ident,)).fetchone()
        if row is None or (not allowed and row["status"] != "published"):
            raise Missing("Brak dostępnego dokumentu.")
        return row

    @staticmethod
    def public(row):
        return {key: row[key] for key in ("id", "title", "filename", "kind", "status", "next_unit",
                                         "total_units", "revision", "source_revision", "error", "byte_count", "updated_at", "language")}

    def list(self, editor):
        conditions = "" if editor else " AND d.status='published'"
        with database(self.library.path, snapshot=True) as db:
            return [self.public(row) for row in db.execute(BASE + " WHERE m.trashed_at IS NULL" + conditions +
                                                            " ORDER BY m.updated_at DESC,m.id")]

    def view(self, ident, editor):
        with database(self.library.path, snapshot=True) as db:
            row = self.require(db, ident, editor)
            pieces = db.execute("""SELECT p.fragment_id,p.unit,p.part,f.location_json,f.text FROM document_piece p
                           JOIN source_fragment f ON f.id=p.fragment_id WHERE p.source_id=?
                           ORDER BY p.unit,p.part""", (row["source_id"],))
            return self.public(row) | {"parts": [{"id": piece["fragment_id"], "unit": piece["unit"], "part": piece["part"],
                                         **json.loads(piece["location_json"]), **({"transcript":piece["text"]} if row["kind"]=="audio" else {})} for piece in pieces]}

    @staticmethod
    def piece(db, row, fragment):
        part = db.execute("""SELECT p.fragment_id AS id,p.unit,p.part,p.original_text,f.text,f.location_json
                             FROM document_piece p JOIN source_fragment f ON f.id=p.fragment_id
                             WHERE p.source_id=? AND p.fragment_id=?""", (row["source_id"], fragment)).fetchone()
        if not part:
            raise Missing("Brak fragmentu dokumentu.")
        data = dict(part)
        return data | json.loads(data.pop("location_json"))

    def fragment(self, ident, fragment, editor):
        with database(self.library.path, snapshot=True) as db:
            return self.piece(db, self.require(db, ident, editor), fragment)

    def search(self, ident, editor, query, page):
        needle = fold(query.strip())
        with database(self.library.path, snapshot=True) as db:
            row = self.require(db, ident, editor)
            if not needle: return {"items": [], "total": 0, "revision": row["revision"]}
            indexed = len(needle) >= 3 and "\0" not in needle
            condition = "AND source_fragment_substring MATCH :match" if indexed else ""
            args = {"source":row["source_id"],"match":'"'+needle.replace('"','""')+'"',"needle":needle}
            results=[]; total=0
            for part in db.execute(f"""SELECT f.id,f.text,p.unit,p.part FROM source_fragment_substring fs
                JOIN source_fragment f ON f.rowid=fs.rowid JOIN document_piece p ON p.fragment_id=f.id
                JOIN source s ON s.id=f.source_id AND s.revision=f.source_revision
                WHERE p.source_id=:source AND instr(fold(f.text),:needle)>0 {condition} ORDER BY p.unit,p.part""",args):
                raw=part["text"]; offsets=[]; normalized=[]
                for i,char in enumerate(raw):
                    value=fold(char); normalized.append(value);offsets.extend([i]*len(value))
                value="".join(normalized); at=0
                while (match:=value.find(needle,at))>=0:
                    start,end=offsets[match],offsets[match+len(needle)-1]+1
                    while end<len(raw) and not fold(raw[end]): end+=1
                    if (page-1)*25<=total<page*25:
                        results.append({"id":part["id"],"unit":part["unit"],"part":part["part"],"start":start,"end":end,"context":raw[max(0,start-48):min(len(raw),end+72)]})
                    total+=1; at=match+len(needle)
            return {"items":results,"total":total,"revision":row["revision"]}

    def check_space(self):
        if shutil.disk_usage(self.library.root).free < MAX_UPLOAD + 64 * 1024**2:
            raise DocumentError("Za mało wolnego miejsca na import.")

    def upload(self, actor, command, filename, stream, language="auto"):
        self.check_space()
        with self.library.stage_media(stream, limit=MAX_UPLOAD) as (file, digest, size):
            kind = validate_header(filename, file, size)
            if self.private and kind not in PRIVATE_FORMATS | {"audio"}:
                raise DocumentError("Na koncie można importować TXT, Markdown, PDF, obrazy i pliki audio.")
            payload = [filename, digest, size]
            if language != "auto":
                payload.append(language)
            try:
                return self.library._command(actor, command, "document/upload", payload,
                    lambda db: self.register(db, filename, kind, file, digest, size, language))
            except BaseException:
                if self.private:
                    with database(self.library.path) as db:
                        if not db.execute("SELECT 1 FROM media WHERE digest=?", (digest,)).fetchone():
                            self.library.media_path(digest).path.unlink(missing_ok=True)
                raise

    def register(self, db, filename, kind, file, digest, size, language):
        if self.private and db.execute("SELECT count(*) FROM document_import WHERE status IN ('queued','working')").fetchone()[0] >= 5:
            raise Conflict("Kolejka dokumentów na tym koncie jest pełna.")
        material, source, timestamp = str(uuid4()), str(uuid4()), now()
        self.library.store_media(db, file, digest, size)
        db.execute("""INSERT INTO material(id,kind,title,description,created_at,updated_at)
                      VALUES (?,'document',?,'',?,?)""",
                   (material, (Path(filename).stem.strip() or filename)[:120], timestamp, timestamp))
        db.execute("INSERT INTO source(id,material_id,digest) VALUES (?,?,?)", (source, material, digest))
        db.execute("""INSERT INTO document_import(source_id,filename,kind,status,updated_at,language)
                      VALUES (?,?,?,'queued',?,?)""", (source, filename, kind, timestamp, language))
        self.library._event(db, "documents", material)
        return {"id": material}

    def original(self, ident, editor):
        with database(self.library.path, snapshot=True) as db:
            row = self.require(db, ident, editor)
            file = self.library.media_path(row["digest"])
            if not file.is_file():
                raise Missing("Brak oryginału dokumentu.")
            return file, row["filename"]

    def preview(self, ident, index, editor, options=None, original=False):
        with database(self.library.path, snapshot=True) as db:
            row = self.require(db, ident, editor)
            if row["kind"] not in {"pdf", "image"} or not 0 <= index < row["next_unit"]:
                raise Missing("Brak podglądu tej strony.")
            path = self.library.media_path(row["digest"])
            if options is None and not original:
                piece = db.execute("""SELECT f.location_json FROM document_piece p JOIN source_fragment f
                                      ON f.id=p.fragment_id WHERE p.source_id=? AND p.unit=? AND p.part=0""",
                                   (row["source_id"], index)).fetchone()
                options = json.loads(piece["location_json"]) if piece else {}
        return self.reader(path, row["kind"], index, preview=True, options=options)

    def audio_file(self, ident, editor):
        with database(self.library.path, snapshot=True) as db:
            row = self.require(db, ident, editor)
            if row["kind"] != "audio":
                raise Missing("Brak ścieżki audio.")
            path = self.library.media_path(row["digest"])
        return self.audio.decoded(path, row["filename"])

    def scan(self, actor, command, ident, index, options):
        def apply(db):
            row = self.require(db, ident)
            if row["kind"] not in {"image", "pdf"} or not 0 <= index < row["next_unit"]:
                raise Missing("Brak strony do odczytu.")
            if row["status"] not in {"review", "published"} or row["revision"] != command["base_revision"]:
                raise Conflict("Stan dokumentu się zmienił. Odśwież widok.")
            db.execute("UPDATE document_import SET scan_json=? WHERE source_id=?",
                       (encode(options | {"index": index, "previous": row["status"], "rescan": True}), row["source_id"]))
            self.update(db, row, "queued")
            return self.public(self.require(db, ident))
        return self.library._command(actor, command, "document/scan", [ident, index, options], apply)

    def advance(self, actor, command, ident, action):
        def apply(db):
            row = self.require(db, ident)
            allowed, next_status = TRANSITIONS[action]
            if row["status"] not in allowed or (action != "cancel" and row["revision"] != command["base_revision"]):
                raise Conflict("Stan dokumentu się zmienił. Odśwież widok.")
            self.update(db, row, next_status, worker=None, error=None)
            return self.public(self.require(db, ident))
        return self.library._command(actor, command, "document/status", [ident, action], apply)

    def edit(self, actor, command, ident, fragment, text, reviewed=False):
        def apply(db):
            row = self.require(db, ident)
            if row["revision"] != command["base_revision"] or row["status"] not in {"review", "published"}:
                raise Conflict("Dokument zmienił się na innym urządzeniu.")
            self.piece(db, row, fragment)
            location=json.loads(db.execute("SELECT location_json FROM source_fragment WHERE id=?",(fragment,)).fetchone()[0])
            if reviewed: location["reviewed"]=True
            else: location.pop("reviewed",None)
            db.execute("UPDATE source_fragment SET text=?,location_json=? WHERE id=?", (text,encode(location),fragment))
            self.update(db, row, row["status"])
            return self.public(self.require(db, ident))
        return self.library._command(actor, command, "document/edit", [ident, fragment, text] + ([True] if reviewed else []), apply)

    def cards(self, actor, command, ident, title, cards):
        def apply(db):
            row = self.require(db, ident)
            if row["revision"] != command["base_revision"] or row["status"] not in {"review", "published"}:
                raise Conflict("Najpierw zapisz zmiany we fragmencie dokumentu.")
            for fragment in {key for card in cards for key in card["sources"]}:
                self.piece(db, row, fragment)
            new_set = Catalog._create(db, title, f"Dokument źródłowy · {row['title']}")
            for index, card in enumerate(cards):
                new_card = str(uuid4())
                db.execute("INSERT INTO card(id,material_id,position,front,back) VALUES (?,?,?,?,?)",
                           (new_card, new_set, index, card["front"], card["back"]))
                origins = []
                for selected in card.get("selections", []):
                    fragment = selected["fragment"]
                    if fragment not in card["sources"]:
                        raise Conflict("Zaznaczenie nie należy do źródeł fiszki.")
                    piece = self.piece(db, row, fragment)
                    start, end = selected["start"], selected["end"]
                    if not 0 <= start < end <= len(piece["text"]):
                        raise Conflict("Zaznaczenie zmieniło się po edycji fragmentu.")
                    origin = str(uuid4())
                    location = {"origin": fragment, "unit": piece["unit"], "start_offset": start, "end_offset": end,
                                "document_revision": row["revision"]}
                    db.execute("INSERT INTO source_fragment VALUES (?,?,?,?,?)",
                               (origin, row["source_id"], row["source_revision"], encode(location), piece["text"][start:end]))
                    origins.append(origin)
                db.executemany("INSERT INTO card_source VALUES (?,?)",
                               ((new_card, fragment) for fragment in origins or set(card["sources"])))
            self.library._event(db, "library", new_set)
            return {"id": new_set, "count": len(cards)}
        return self.library._command(actor, command, "document/cards", [ident, title, cards], apply)

    def update(self, db, row, status, *, worker=None, error=None, unit=None, total=None, chars=None):
        timestamp = now()
        db.execute("""UPDATE document_import SET status=?,worker=?,error=?,next_unit=coalesce(?,next_unit),
                   total_units=coalesce(?,total_units),chars=coalesce(?,chars),revision=revision+1,updated_at=? WHERE source_id=?""",
                   (status, worker, error, unit, total, chars, timestamp, row["source_id"]))
        db.execute("UPDATE material SET updated_at=?,revision=revision+1 WHERE id=?", (timestamp, row["id"]))
        self.library._event(db, "documents", row["id"])
        if status == "published":
            self.library._event(db, "library", row["id"])

    def recover(self):
        with database(self.library.path, write=True) as db:
            db.execute("UPDATE document_import SET worker=NULL WHERE status='working'")

    def work_once(self):
        with database(self.library.path, snapshot=True) as db:
            pending = db.execute(BASE + """ WHERE d.status IN ('queued','working') AND d.worker IS NULL
                    AND m.trashed_at IS NULL ORDER BY d.updated_at,m.id LIMIT 1""").fetchone()
        if not pending:
            return False
        worker = str(uuid4())
        with database(self.library.path, write=True) as db:
            try:
                row = self.require(db, pending["id"])
            except Missing:
                return True
            if row["worker"] or row["status"] not in {"queued", "working"}:
                return True
            if row["status"] == "queued":
                self.update(db, row, "working", worker=worker)
            else:
                db.execute("UPDATE document_import SET worker=? WHERE source_id=?", (worker, row["source_id"]))
        scan = json.loads(row["scan_json"]) if row["scan_json"] else None
        index = scan["index"] if scan else row["next_unit"]
        try:
            path = self.library.media_path(row["digest"])
            if row["kind"] == "audio":
                total, chunks = self.audio.read(path, row["filename"], index, row["language"],
                                               lambda: not self.stopping and self.is_active(row["id"], worker))
            elif self.private and self.reader is extract:
                options = scan or {"language": row["language"]}
                total, chunks = self.reader(path, row["kind"], index, options=options,
                                            active=lambda: not self.stopping and self.is_active(row["id"], worker))
            elif scan or row["language"] != "auto":
                total, chunks = self.reader(path, row["kind"], index, options=scan or {"language": row["language"]})
            else:
                total, chunks = self.reader(path, row["kind"], index)
            self.finish_unit(row, worker, index, total, chunks, scan)
        except (DocumentError, QuotaExceeded) as error:
            with database(self.library.path, write=True, enforce_quota=False) as db:
                current = self.claimed(db, row["id"], worker)
                if current is not None and not self.stopping:
                    if scan:
                        db.execute("UPDATE document_import SET scan_json=NULL WHERE source_id=?", (row["source_id"],))
                        self.update(db, current, scan["previous"], error=str(error))
                        return True
                    self.update(db, current, "failed", error=str(error))
            return True
        return True

    def is_active(self, ident, worker):
        with database(self.library.path, snapshot=True) as db:
            return self.claimed(db, ident, worker) is not None

    def finish_unit(self, row, worker, index, total, chunks, scan):
        with database(self.library.path, write=True) as db:
            current = self.claimed(db, row["id"], worker)
            if current is None:
                return
            previous = []
            if scan:
                previous = db.execute("""SELECT p.fragment_id,p.original_text,f.text FROM document_piece p
                                         JOIN source_fragment f ON f.id=p.fragment_id
                                         WHERE p.source_id=? AND p.unit=? ORDER BY p.part""",
                                      (row["source_id"], index)).fetchall()
            size = row["chars"] + sum(len(chunk["text"].encode("utf-8")) for chunk in chunks)
            size -= sum(len(part["original_text"].encode("utf-8")) for part in previous)
            if size > MAX_EXTRACTED:
                raise DocumentError("Tekst wydobyty z dokumentu przekracza 8 MiB.")
            for position, chunk in enumerate(chunks):
                location = encode({key: value for key, value in chunk.items() if key != "text"} |
                                  {"unit": index, "part": position})
                if position < len(previous):
                    former = previous[position]
                    fragment = former["fragment_id"]
                    corrected = former["text"] != former["original_text"]
                    text = former["text"] if corrected else chunk["text"]
                    db.execute("UPDATE source_fragment SET location_json=?,text=? WHERE id=?",
                               (location, text, fragment))
                    db.execute("UPDATE document_piece SET original_text=? WHERE fragment_id=?", (chunk["text"], fragment))
                    continue
                fragment = str(uuid4())
                db.execute("INSERT INTO source_fragment VALUES (?,?,?,?,?)", (fragment, current["source_id"],
                           current["source_revision"], location, chunk["text"]))
                db.execute("INSERT INTO document_piece VALUES (?,?,?,?,?)",
                           (fragment, current["source_id"], index, position, chunk["text"]))
            if scan:
                for part in previous[len(chunks):]:
                    fragment = part["fragment_id"]
                    if part["text"] != part["original_text"]:
                        size += len(part["original_text"].encode("utf-8"))
                        continue
                    db.execute("DELETE FROM document_piece WHERE fragment_id=?", (fragment,))
                    db.execute("""DELETE FROM source_fragment WHERE id=?
                                  AND NOT EXISTS(SELECT 1 FROM card_source WHERE fragment_id=?)""", (fragment, fragment))
                db.execute("UPDATE document_import SET scan_json=NULL WHERE source_id=?", (row["source_id"],))
                self.update(db, current, scan["previous"], chars=size)
            else:
                self.update(db, current, "review" if index + 1 == total else "working",
                            unit=index + 1, total=total, chars=size)

    def claimed(self, db, ident, worker):
        row = db.execute(BASE + " WHERE m.id=? AND m.trashed_at IS NULL", (ident,)).fetchone()
        return row if row and row["worker"] == worker and row["status"] == "working" else None
