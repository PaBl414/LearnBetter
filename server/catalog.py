"""Catalog workflows built on the library transaction and operation journal."""

import json
from uuid import uuid4

from server.database import database, fold, now
from server.library import Conflict, Missing, PUBLIC_MATERIAL, encode


def as_dicts(rows):
    return [dict(row) for row in rows]


class Catalog:
    def __init__(self, library):
        self.library = library

    def browse(self, query, view, folder, tag, kind, language, since, progress, sort):
        conditions = [{
            "active": "m.trashed_at IS NULL AND m.archived_at IS NULL",
            "archive": "m.trashed_at IS NULL AND m.archived_at IS NOT NULL",
            "trash": "m.trashed_at IS NOT NULL",
        }[view]]
        if view != "trash":
            conditions.append(PUBLIC_MATERIAL)
        arguments = {"q": fold(query.strip()), "folder": folder, "tag": tag, "kind": kind, "lang": language, "since": since}
        if folder:
            conditions.append("EXISTS (SELECT 1 FROM folder_material WHERE material_id=m.id AND folder_id=:folder)")
        if tag:
            conditions.append("EXISTS (SELECT 1 FROM material_tag WHERE material_id=m.id AND tag_id=:tag)")
        if kind:
            conditions.append("m.kind=:kind")
        if language:
            conditions.append("(EXISTS (SELECT 1 FROM card WHERE material_id=m.id AND available=1 AND :lang IN (front_language, back_language)) OR m.default_language=:lang)")
        if since:
            conditions.append("m.updated_at>=:since")
        if progress:
            learned = """EXISTS (SELECT 1 FROM study_progress p JOIN card c ON c.id=p.card_id
                WHERE c.material_id=m.id AND c.available=1 AND p.subject_id='owner' AND p.attempt_count>0
                AND p.knowledge_revision=c.knowledge_revision)"""
            conditions.append(learned if progress == "started" else f"NOT {learned}")
        ordering = {"recent": "updated_at DESC", "title": "fold(title)", "oldest": "updated_at"}[sort]
        where = " AND ".join(conditions)
        # A quoted FTS phrase preserves the existing literal substring semantics.
        use_index = len(arguments["q"]) >= 3 and "\0" not in arguments["q"]
        arguments["match"] = '"' + arguments["q"].replace('"', '""') + '"'
        cards = "card_substring MATCH :match" if use_index else "(instr(cs.front,:q)>0 OR instr(cs.back,:q)>0)"
        fragments = "source_fragment_substring MATCH :match" if use_index else "instr(fs.text,:q)>0"
        with database(self.library.path, snapshot=True) as db:
            materials = db.execute(f"""
                WITH selected AS (SELECT m.* FROM material m WHERE {where}),
                hits AS (
                    SELECT id AS material_id, NULL AS target, description AS snippet,
                        CASE WHEN :q='' OR fold(title)=:q THEN 0
                             WHEN instr(fold(title),:q)=1 THEN 1
                             WHEN instr(fold(title),:q)>0 THEN 2 ELSE 3 END AS rank, 0 AS position
                    FROM selected WHERE :q='' OR instr(fold(title),:q)>0 OR instr(fold(description),:q)>0
                    UNION ALL
                    SELECT c.material_id, c.id, CASE WHEN instr(cs.front,:q)>0 THEN c.front ELSE c.back END, 4, c.position
                    FROM card_substring cs JOIN card c ON cs.rowid=c.rowid JOIN selected m ON m.id=c.material_id
                    WHERE c.available=1 AND :q<>'' AND {cards}
                    UNION ALL
                    SELECT s.material_id, f.id, f.text, 5, 0 FROM source_fragment_substring fs
                    JOIN source_fragment f ON fs.rowid=f.rowid
                    JOIN source s ON s.id=f.source_id AND s.revision=f.source_revision JOIN selected m ON m.id=s.material_id
                    WHERE :q<>'' AND {fragments}
                ), ranked AS (
                    SELECT *, row_number() OVER (PARTITION BY material_id ORDER BY rank, position, target) AS ordinal FROM hits
                )
                SELECT m.*, h.target, h.snippet, (SELECT count(*) FROM card WHERE available=1 AND material_id=m.id) AS card_count
                FROM ranked h JOIN selected m ON m.id=h.material_id WHERE h.ordinal=1
                ORDER BY h.rank, m.pinned DESC, {ordering}, m.id
                """, arguments)
            return {"items": as_dicts(materials),
                    "folders": as_dicts(db.execute("SELECT id,name,kind FROM folder ORDER BY fold(name),id")),
                    "tags": as_dicts(db.execute("SELECT id,name FROM tag ORDER BY fold(name),id"))}

    def detail(self, material_id, editor=True):
        with database(self.library.path, snapshot=True) as db:
            row = self._material(db, material_id, include_trash=True)
            if not editor and not db.execute(f"SELECT 1 FROM material m WHERE m.id=? AND {PUBLIC_MATERIAL}",
                                            (material_id,)).fetchone():
                raise Missing("Brak dostępnego materiału.")
            cards = db.execute("""SELECT c.id, front, back, front_language, back_language, options_json, EXISTS(SELECT 1 FROM card_star WHERE card_id=c.id) AS starred
                FROM card c WHERE material_id=? AND available=1 ORDER BY position""", (material_id,))
            return {**dict(row), "cards": [dict(card) | {"options": json.loads(card["options_json"])} for card in cards],
                    "folders": [r[0] for r in db.execute("SELECT folder_id FROM folder_material WHERE material_id=?", (material_id,))],
                    "tags": [r[0] for r in db.execute("SELECT tag_id FROM material_tag WHERE material_id=?", (material_id,))],
                    "fragments": [] if row["kind"] == "document" else as_dicts(db.execute("""SELECT f.id,f.text FROM source_fragment f JOIN source s
                       ON s.id=f.source_id AND s.revision=f.source_revision WHERE s.material_id=? ORDER BY f.id""", (material_id,)))}

    @staticmethod
    def _material(db, ident, include_trash=False):
        row = db.execute("SELECT * FROM material WHERE id=?", (ident,)).fetchone()
        if row is None or (row["trashed_at"] and not include_trash):
            raise Missing("Brak dostępnego zestawu.")
        return row

    def _run(self, actor, command, name, payload, apply):
        def write(db):
            result = apply(db)
            self.library._event(db, "library")
            return result
        return self.library._command(actor, command, name, payload, write)

    @staticmethod
    def _create(db, title, description):
        ident, timestamp = str(uuid4()), now()
        db.execute("""INSERT INTO material(id,kind,title,description,created_at,updated_at)
                   VALUES (?,'set',?,?,?,?)""", (ident, title, description, timestamp, timestamp))
        return ident

    def create(self, actor, command, title, description, language):
        def apply(db):
            ident = self._create(db, title, description)
            if language:
                db.execute("UPDATE material SET default_language=? WHERE id=?", (language, ident))
            return {"id": ident}
        return self._run(actor, command, "catalog/create", [title, description, language], apply)

    def structure(self, actor, command, kind, name, ident):
        table = "tag" if kind == "tag" else "folder"
        def apply(db):
            if ident:
                if not db.execute(f"DELETE FROM {table} WHERE id=?", (ident,)).rowcount:
                    raise Missing("Brak folderu lub tagu.")
                return {"id": ident}
            key = str(uuid4())
            same = next((r for r in db.execute(f"SELECT id,name FROM {table}") if fold(r["name"]) == fold(name)), None)
            if same:
                if kind == "tag" or db.execute("SELECT kind FROM folder WHERE id=?", (same["id"],)).fetchone()[0] == kind:
                    return {"id": same["id"]}
                raise Conflict("Ta nazwa jest już używana.")
            if kind == "tag":
                db.execute("INSERT INTO tag VALUES (?,?)", (key, name))
            else:
                db.execute("INSERT INTO folder(id,name,kind) VALUES (?,?,?)", (key, name, kind))
            return {"id": key}
        return self._run(actor, command, "catalog/structure", [kind, name, ident], apply)

    def update(self, actor, command, ident, action, values):
        changes = {
            "pin": ("pinned", 1), "unpin": ("pinned", 0), "archive": ("archived_at", now()),
            "unarchive": ("archived_at", None), "trash": ("trashed_at", now()), "restore": ("trashed_at", None),
        }
        def apply(db):
            row = self._material(db, ident, include_trash=action in {"restore", "delete"})
            if row["revision"] != command["base_revision"]:
                raise Conflict("Zestaw zmienił się na innym urządzeniu.")
            if action == "delete":
                if not row["trashed_at"]:
                    raise Conflict("Najpierw przenieś zestaw do kosza.")
                db.execute("DELETE FROM material WHERE id=?", (ident,))
                return {"id": ident, "deleted": True}
            if action in changes:
                column, value = changes[action]
                db.execute(f"UPDATE material SET {column}=? WHERE id=?", (value, ident))
            else:
                for key, table, column, entity in (("folders", "folder_material", "folder_id", "folder"),
                                                    ("tags", "material_tag", "tag_id", "tag")):
                    if key not in values:
                        continue
                    db.execute(f"DELETE FROM {table} WHERE material_id=?", (ident,))
                    for target in dict.fromkeys(values[key]):
                        if not db.execute(f"SELECT 1 FROM {entity} WHERE id=?", (target,)).fetchone():
                            raise Missing("Folder lub tag został usunięty.")
                        db.execute(f"INSERT INTO {table}(material_id,{column}) VALUES (?,?)", (ident, target))
            db.execute("UPDATE material SET revision=revision+1,updated_at=? WHERE id=?", (now(), ident))
            return {"id": ident, "revision": row["revision"] + 1}
        result = self._run(actor, command, "catalog/update", [ident, action, values], apply)
        if action == "delete":
            self.library.remove_unreferenced_media()
        return result

    def _cards(self, db, ids, folder=None, selected=None):
        materials = list(dict.fromkeys(ids))
        if folder:
            materials.extend(r[0] for r in db.execute("""SELECT fm.material_id FROM folder_material fm JOIN material m
                ON m.id=fm.material_id WHERE fm.folder_id=? AND m.trashed_at IS NULL AND m.archived_at IS NULL
                ORDER BY m.title,m.id""", (folder,)))
        cards = []
        for ident in dict.fromkeys(materials):
            self._material(db, ident)
            cards.extend(db.execute("SELECT * FROM card WHERE material_id=? AND available=1 ORDER BY position", (ident,)))
        if selected is not None:
            selection = set(selected)
            cards = [card for card in cards if card["id"] in selection]
            if len(cards) != len(selection):
                raise Missing("Część zaznaczonych fiszek jest niedostępna.")
        return cards

    def combine(self, actor, command, ids, title, keep_duplicates):
        def apply(db):
            sources = [self._material(db, ident) for ident in dict.fromkeys(ids)]
            if not sources:
                raise Conflict("Wybierz przynajmniej jeden zestaw.")
            ident = self._create(db, title, sources[0]["description"] if len(sources) == 1 else "")
            if len(sources) == 1:
                db.execute("UPDATE material SET default_language=? WHERE id=?", (sources[0]["default_language"], ident))
            seen = set()
            count = 0
            for card in self._cards(db, ids):
                pair = (fold(card["front"].strip()), fold(card["back"].strip()),
                        card["front_language"], card["back_language"])
                if pair in seen and not keep_duplicates:
                    continue
                seen.add(pair)
                card_id = str(uuid4())
                db.execute("""INSERT INTO card(id,material_id,position,front,back,front_language,back_language,options_json)
                              VALUES (?,?,?,?,?,?,?,?)""",
                           (card_id, ident, count, card["front"], card["back"], card["front_language"],
                            card["back_language"], card["options_json"]))
                db.execute("INSERT INTO card_media SELECT ?,digest,side FROM card_media WHERE card_id=?", (card_id, card["id"]))
                db.execute("""INSERT OR IGNORE INTO material_media(material_id,digest,purpose)
                              SELECT ?,mm.digest,mm.purpose FROM material_media mm JOIN card_media cm ON cm.digest=mm.digest
                              WHERE mm.material_id=? AND cm.card_id=? AND mm.purpose IN ('editor-image','editor-audio')""",
                           (ident, card["material_id"], card["id"]))
                count += 1
            if len(sources) == 1:
                db.execute("INSERT OR IGNORE INTO material_media SELECT ?,digest,purpose FROM material_media WHERE material_id=?",
                           (ident, sources[0]["id"]))
            return {"id": ident, "count": count}
        return self._run(actor, command, "catalog/combine", [ids, title, keep_duplicates], apply)

    def study(self, actor, command, ids, folder, selected):
        def apply(db):
            cards = self._cards(db, ids, folder, selected)
            if not cards:
                raise Conflict("Brak fiszek w wybranym zakresie.")
            ident = str(uuid4())
            snapshot = [{"id": row["id"], "material_id": row["material_id"], "front": row["front"],
                         "back": row["back"], "options": json.loads(row["options_json"]), "front_language": row["front_language"], "back_language": row["back_language"], "knowledge_revision": row["knowledge_revision"]} for row in cards]
            db.execute("""INSERT INTO session(id,subject_id,mode,status,snapshot_json,leading_device,started_at)
                          VALUES (?,'owner','cards','active',?,?,?)""", (ident, encode(snapshot), actor, now()))
            return {"id": ident, "count": len(cards)}
        return self.library._command(actor, command, "catalog/study", [ids, folder, selected], apply)

    def session(self, ident):
        with database(self.library.path) as db:
            row = db.execute("SELECT snapshot_json FROM session WHERE id=? AND subject_id='owner' AND mode='cards'", (ident,)).fetchone()
            if row is None:
                raise Missing("Brak sesji.")
            return {"id": ident, "cards": json.loads(row[0])}

    def stars(self, actor, command, material, cards, starred):
        def apply(db):
            self._cards(db, [material], selected=cards)
            for ident in dict.fromkeys(cards):
                db.execute("INSERT OR IGNORE INTO card_star VALUES (?)" if starred
                           else "DELETE FROM card_star WHERE card_id=?", (ident,))
            return {"count": len(set(cards))}
        return self._run(actor, command, "catalog/stars", [material, cards, starred], apply)
