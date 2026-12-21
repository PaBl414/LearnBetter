"""Durable private assistant and study-material jobs."""

import json
from io import BytesIO
import logging
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from time import monotonic
from uuid import uuid4

from server.ai_runtime import AIError, Interrupted, LocalAI, ensure_running
from server.ai_sources import Retrieval, sources, verify_citations
from server.catalog import Catalog
from server.database import database, now
from server.document_read import DocumentError
from server.grading import text
from server.library import Conflict, Missing, encode
from server.media import Media
from server.studio_content import answer, critical, review, validated, verify_refs
from server.studio_generate import generate, section, synthesize

JOBS = "SELECT * FROM studio_job WHERE actor=?"
ITEMS = "SELECT * FROM studio_item WHERE actor=?"
PRIVATE_INFERENCE = Lock()


def decode_job(row):
    values = dict(row)
    values["input"] = json.loads(values.pop("input_json"))
    values["output"] = json.loads(values.pop("output_json")) if row["output_json"] else None
    values.pop("actor")
    values["input"].pop("editor", None)
    return values


def decode_item(row):
    values = dict(row)
    values["body"] = json.loads(values.pop("body_json"))
    values["sources"] = json.loads(values.pop("sources_json"))
    values.pop("actor")
    return values


class Studio:
    def __init__(self, library, documents, exams, runtime=None, retrieval=None):
        self.library = library
        self.documents = documents
        self.exams = exams
        self.runtime = runtime or LocalAI()
        self.retrieval = retrieval or Retrieval()
        self.media = Media(library)
        self.stopping = False
        self.private = library.media_secret is not None

    def recover(self):
        with database(self.library.path, write=True) as db:
            db.execute("UPDATE studio_job SET state='queued' WHERE state='working'")

    def jobs(self, actor, editor=True):
        with database(self.library.path, snapshot=True) as db:
            jobs=[decode_job(row) for row in db.execute(JOBS + " ORDER BY created_at DESC,rowid DESC LIMIT 100", (actor,))]
            for job in jobs:
                if job["output"] and "sources" in job["output"]: job["output"]["sources"]=verify_citations(db,job["output"]["sources"],editor)
            return jobs

    def submit(self, actor, command, kind, body, editor):
        if self.private and kind == "assistant":
            if not body["sources"] or body["whole"] or body["general"]:
                raise AIError("Wybierz materiały konta, na których asystent oprze odpowiedź.")
        def apply(db):
            waiting = db.execute(JOBS + " AND state IN ('queued','working') LIMIT 6", (actor,)).fetchall()
            if len(waiting) >= 6:
                raise Conflict("Kolejka asystenta dla tego urządzenia jest pełna.")
            ident = str(uuid4())
            db.execute("INSERT INTO studio_job VALUES (?,?,?,'queued',?,NULL,NULL,?)",
                       (ident, actor, kind, encode(body | {"editor": editor}), now()))
            self.library._event(db, "studio")
            return {"id": ident}
        return self.library._command(actor, command, "studio/job", [kind, body], apply)

    def change_job(self, actor, command, ident, action):
        def apply(db):
            row = db.execute(JOBS + " AND id=?", (actor, ident)).fetchone()
            if row is None:
                raise Missing("Brak zadania.")
            if action == "cancel":
                db.execute("UPDATE studio_job SET state='canceled' WHERE id=? AND state IN ('queued','working')",
                           (ident,))
            else:
                db.execute("DELETE FROM studio_job WHERE id=?", (ident,))
            return {"id": ident}
        return self.library._command(actor, command, "studio/job/" + action, [ident], apply)

    def active(self, ident):
        if self.stopping:
            return False
        with database(self.library.path, snapshot=True) as db:
            return db.execute("SELECT 1 FROM studio_job WHERE id=? AND state='working'", (ident,)).fetchone() is not None

    def items(self, actor):
        with database(self.library.path, snapshot=True) as db:
            return [dict(row) for row in db.execute("""SELECT id,kind,title,revision,updated_at
                FROM studio_item WHERE actor=? ORDER BY updated_at DESC,rowid DESC""", (actor,))]

    @staticmethod
    def require_item(db, actor, ident):
        row = db.execute(ITEMS + " AND id=?", (actor, ident)).fetchone()
        if row is None:
            raise Missing("Brak materiału w pracowni.")
        return decode_item(row)

    def item(self, actor, ident, editor):
        with database(self.library.path, snapshot=True) as db:
            item = self.require_item(db, actor, ident)
            versions = {(row["material"], row["version"]) for row in item["sources"]}
            current = {key: db.execute("SELECT revision FROM material WHERE id=? AND trashed_at IS NULL", (key,)).fetchone()
                       for key in {key for key, _ in versions}}
            item["stale"] = any(current[key] is None or current[key]["revision"] != version for key, version in versions)
            item["sources"]=verify_citations(db,item["sources"],editor)
            return item

    def write_item(self, db, actor, kind, title, payload, records, ident=None):
        if ident is None:
            ident = str(uuid4())
            db.execute("""INSERT INTO studio_item(id,actor,kind,title,body_json,sources_json,updated_at)
                          VALUES (?,?,?,?,?,?,?)""", (ident, actor, kind, title, encode(payload), encode(records), now()))
        else:
            db.execute("""UPDATE studio_item SET title=?,body_json=?,sources_json=?,revision=revision+1,updated_at=?,
                          media_digest=NULL WHERE id=?""", (title, encode(payload), encode(records), now(), ident))
        return {"id": ident}

    def save(self, actor, command, kind, title, body, ident=None, source_ids=(), editor=True):
        payload = validated(kind, body)
        extra = sources(self.library, source_ids, editor)

        def apply(db):
            item = self.require_item(db, actor, ident) if ident else None
            if item and (item["revision"] != command["base_revision"] or item["kind"] != kind):
                raise Conflict("Materiał zmienił się. Odśwież jego widok.")
            records = {row["id"]: row for row in (item["sources"] if item else [])}
            records.update({row["id"]: row for row in extra})
            selected = verify_refs(payload, list(records.values()))
            return self.write_item(db, actor, kind, title, payload, selected, ident)
        return self.library._command(actor, command, "studio/save", [kind, title, body, ident, source_ids], apply)

    def audio(self, actor, ident):
        with database(self.library.path, snapshot=True) as db:
            digest = self.require_item(db, actor, ident)["media_digest"]
        if not digest:
            raise Missing("Podcast nie ma jeszcze ścieżki audio.")
        path = self.library.media_path(digest)
        if not path.is_file():
            raise Missing("Brak zapisanego pliku podcastu.")
        return path

    def cards(self, actor, command, title, cards, document_ids, editor, item_id=None, job_id=None):
        accessible = sources(self.library, document_ids, editor)

        def apply(db):
            permitted = {row["id"]: row for row in accessible}
            if item_id:
                item=self.require_item(db, actor, item_id)
                if command["base_revision"] and item["revision"]!=command["base_revision"]: raise Conflict("Materiał zmienił się. Odśwież wybór.")
                permitted.update({row["id"]: row for row in item["sources"]})
            if job_id:
                prior = db.execute(JOBS + " AND id=? AND state='done'", (actor, job_id)).fetchone()
                if prior is None:
                    raise Missing("Brak odpowiedzi asystenta.")
                permitted.update({row["id"]: row for row in (decode_job(prior)["output"] or {}).get("sources", [])})
            permitted={row["id"]:row for row in verify_citations(db,list(permitted.values()),editor) if row["status"]!="unavailable"}
            verify_refs(cards, permitted.values())
            created = Catalog._create(db, title, "")
            for position, draft in enumerate(cards):
                card = str(uuid4())
                db.execute("INSERT INTO card(id,material_id,position,front,back) VALUES (?,?,?,?,?)",
                           (card, created, position, draft["front"], draft["back"]))
                fragments = {permitted[ref]["fragment"] for ref in draft["refs"] if permitted[ref]["kind"] == "document"}
                for fragment in fragments:
                    db.execute("""INSERT INTO card_source SELECT ?,id FROM source_fragment WHERE id=?""", (card, fragment))
            self.library._event(db, "library", created)
            return {"id": created}
        return self.library._command(actor, command, "studio/cards", [title, cards, document_ids, item_id, job_id], apply)

    def start_exam(self, actor, command, ident):
        from server.studio_exam import snapshot

        def apply(db):
            item = self.require_item(db, actor, ident)
            if item["kind"] != "bank" or item["revision"] != command["base_revision"]:
                raise Conflict("Zapisz aktualną wersję banku zadań.")
            return self.exams.insert(db, actor, snapshot(item) | {"bank_owner": actor}, self.exams.clock())
        return self.library._command(actor, command, "studio/start-exam", [ident], apply)

    def work_once(self):
        if self.private:
            if not PRIVATE_INFERENCE.acquire(blocking=False):
                return "busy"
            try:
                return False if self.stopping else self.work_job()
            finally:
                PRIVATE_INFERENCE.release()
        return self.work_job()

    def work_job(self):
        with database(self.library.path, write=True, enforce_quota=False) as db:
            row = db.execute("""SELECT * FROM studio_job WHERE state='queued' ORDER BY created_at,rowid LIMIT 1""").fetchone()
            if row is None:
                return False
            db.execute("UPDATE studio_job SET state='working' WHERE id=?", (row["id"],))
        ident, actor, kind = (row[key] for key in ("id", "actor", "kind"))
        body = json.loads(row["input_json"])
        deadline = monotonic() + 3600

        def active():
            return monotonic() < deadline and self.active(ident)

        try:
            output = self.run(actor, kind, body, active)
            ensure_running(active)
            with database(self.library.path, write=True) as db:
                if not db.execute("SELECT 1 FROM studio_job WHERE id=? AND state='working'", (ident,)).fetchone():
                    return True
                if kind in {"guide", "bank", "podcast", "solution"}:
                    output = self.write_item(db, actor, kind, output["title"], output["body"], output["sources"])
                db.execute("UPDATE studio_job SET state='done',output_json=? WHERE id=?", (encode(output), ident))
                self.library._event(db, "studio")
        except (AIError, Missing, Conflict, DocumentError, OSError, ValueError) as error:
            with database(self.library.path, write=True, enforce_quota=False) as db:
                if isinstance(error, Interrupted) and self.stopping:
                    state, message = "queued", None
                else:
                    state, message = "failed", ("Przekroczono czas zadania." if monotonic() >= deadline else str(error)[:350])
                db.execute("UPDATE studio_job SET state=?,error=? WHERE id=? AND state='working'", (state, message, ident))
        except Exception:
            logging.getLogger(__name__).exception("Studio job failed")
            with database(self.library.path, write=True, enforce_quota=False) as db:
                db.execute("UPDATE studio_job SET state='failed',error=? WHERE id=? AND state='working'",
                           ("Nie udało się dokończyć zadania lokalnego.", ident))
        return True

    def run(self, actor, kind, body, active):
        if kind == "review":
            given, sample, criteria = body["given"], body["sample"], body["criteria"]
            if text(given) == text(sample) or critical(given, sample):
                return review(None, given, sample, criteria)
            with self.runtime.session(active) as call:
                return review(call, given, sample, criteria)
        if kind == "render":
            return self.render(actor, body, active)
        if kind == "regenerate":
            with database(self.library.path, snapshot=True) as db:
                item = self.require_item(db, actor, body["item"])
            index = body["index"]
            if item["kind"] != "guide" or not 0 <= index < len(item["body"]["sections"]):
                raise AIError("Brak sekcji do ponownego opracowania.")
            old = item["body"]["sections"][index]
            latest = sources(self.library, list({row["material"] for row in item["sources"]}), body["editor"])
            selection = [row for row in latest if row["id"] in old["refs"]]
            if not selection:
                raise AIError("Fragmenty źródłowe sekcji nie są już dostępne.")
            with self.runtime.session(active) as call:
                new = section(call, selection, body["prompt"], old["summary"][:600])
            normalized = validated("guide", {"sections": [new]})["sections"][0]
            return {"index": index, "previous": old, "proposed": normalized,
                    "sources": verify_refs(normalized, selection)}
        records = sources(self.library, body["sources"], body["editor"], whole=body.get("whole", False))
        image = None
        if kind == "assistant" and body["action"] == "image":
            if len(body["sources"]) != 1:
                raise AIError("Wybierz dokładnie jeden obraz lub PDF.")
            image = self.documents.preview(body["sources"][0], body["page"], body["editor"])
            from io import BytesIO
            from PIL import Image

            with Image.open(BytesIO(image)) as picture:
                picture.thumbnail((700, 700))
                output = BytesIO()
                picture.save(output, "PNG")
                image = output.getvalue()
            records = [row for row in records if row["page"] == body["page"]]
            view = self.documents.view(body["sources"][0], body["editor"])
            if not records:
                page = next((part for part in view["parts"] if part["unit"] == body["page"]), None)
                if page:
                    records = [{"id": page["id"], "material": view["id"], "fragment": page["id"], "title": view["title"],
                                "version": view["revision"], "kind": "document", "excerpt": "Obraz wybranej strony.",
                                "url": "/documents/" + view["id"] + "#" + page["id"]}]
        if kind == "assistant":
            if not records and not body["general"]:
                return {"claims": [], "sources": [], "insufficient": True}
            ranked = (records[:4] if image else self.retrieval.rank(body["prompt"], records, active))
            history = [] if self.private else self.history_context(actor, body["thread"])
            with self.runtime.session(active, visual=bool(image)) as call:
                return answer(call, body["action"], body["prompt"], ranked, body["general"], history, image,
                              strict=self.private)
        if not records:
            raise AIError("Wybrane materiały nie zawierają tekstu do opracowania.")
        if kind != "guide" and body["prompt"]:
            ranked = self.retrieval.rank(body["prompt"], records, active, limit=20)
            rest = {row["id"] for row in ranked}
            records = ranked + [row for row in records if row["id"] not in rest]
        with self.runtime.session(active) as call:
            draft = generate(call, kind, body, records, active)
        title = (body["title"] or (draft["sections"][0]["heading"] if kind == "guide" else body["prompt"])
                 or records[0]["title"])[:160]
        return {"title": title, "body": draft, "sources": verify_refs(draft, records)}

    def history_context(self, actor, thread):
        if not thread:
            return []
        with database(self.library.path, snapshot=True) as db:
            rows = db.execute(JOBS + """ AND kind='assistant' AND state='done'
                       AND json_extract(input_json,'$.thread')=? ORDER BY rowid DESC LIMIT 2""", (actor, thread)).fetchall()
        return [{"pytanie": item["input"]["prompt"][:350],
                 "odpowiedź": " ".join(claim["text"] for claim in item["output"]["claims"])[:450]}
                for item in map(decode_job, reversed(rows))]

    def render(self, actor, body, active):
        ident, revision = body["item"], body["revision"]
        with database(self.library.path, snapshot=True) as db:
            item = self.require_item(db, actor, ident)
        if item["kind"] != "podcast" or item["revision"] != revision:
            raise Conflict("Najpierw zapisz aktualny dialog.")
        def publish(source, cues):
            with self.library.stage_media(source, limit=140 * 1024**2) as (path, digest, size):
                with database(self.library.path, write=True) as db:
                    ensure_running(active)
                    current = self.require_item(db, actor, ident)
                    if current["revision"] != revision:
                        raise Conflict("Dialog zmienił się w czasie syntezy.")
                    self.library.store_media(db, path, digest, size)
                    db.execute("""UPDATE studio_item SET media_digest=?,body_json=?,revision=revision+1,updated_at=?
                                  WHERE id=?""", (digest, encode(item["body"] | {"cues": cues}), now(), ident))
            return cues

        if self.private:
            with BytesIO() as output:
                cues = synthesize(self.media, item["body"]["lines"], output, active, item["body"]["minutes"])
                output.seek(0)
                try:
                    publish(output, cues)
                except BaseException:
                    self.library.prune_abandoned_media()
                    raise
        else:
            with TemporaryDirectory() as work:
                output = Path(work) / "podcast.wav"
                cues = synthesize(self.media, item["body"]["lines"], output, active, item["body"]["minutes"])
                with output.open("rb") as source:
                    publish(source, cues)
        return {"item": ident, "duration": cues[-1]["end"]}
