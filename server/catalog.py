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

    def import_matches(self, destination, rows):
        wanted = {}
        for row in rows:
            for front in (row["front"], row.get("front_without_number")):
                if front and front.strip() and row["back"].strip():
                    wanted.setdefault(front, set()).add(row["back"])
        matches = {}
        if wanted:
            with database(self.library.path, snapshot=True) as db:
                records = db.execute("""SELECT c.front,c.back,m.id,m.title FROM card c
                     JOIN material m ON m.id=c.material_id
                     WHERE m.id<>? AND m.kind='set' AND m.trashed_at IS NULL AND c.available=1
                       AND c.front COLLATE BINARY IN (SELECT value FROM json_each(?))
                     ORDER BY m.id,c.position""", (destination, encode(list(wanted))))
                for front, back, ident, title in records:
                    group = matches.setdefault(front, {"exact": {}, "examples": {}})
                    item = {"id": ident, "title": title}
                    if back in wanted[front]:
                        group["exact"].setdefault(back, item)
                    if len(group["examples"]) < 2:
                        group["examples"].setdefault(back, item)
        return matches

    @staticmethod
    def filters(query, view, folder, tag, kind, language, since, progress):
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
        return " AND ".join(conditions), arguments

    @staticmethod
    def card_snippet(text, query, literal):
        if literal:
            start = text.index(query)
            end = start + len(query)
        else:
            offsets, parts = [], []
            for index, character in enumerate(text):
                value = fold(character)
                parts.append(value)
                offsets.extend([index] * len(value))
            match = "".join(parts).index(query)
            start, end = offsets[match], offsets[match + len(query) - 1] + 1
            while end < len(text) and not fold(text[end]):
                end += 1
        before, after = max(0, start - 48), min(len(text), end + 72)
        return {"before": ("…" if before else "") + text[before:start],
                "match": text[start:end], "after": text[end:after] + ("…" if after < len(text) else "")}

    def card_search(self, query, view, folder, tag, kind, language, since, progress, page, literal):
        where, args = self.filters(query, view, folder, tag, kind, language, since, progress)
        if not query.strip() or not (query.strip() if literal else args["q"]):
            return {"items": [], "more": False}
        args.update(needle=query.strip() if literal else args["q"], offset=page * 24)
        indexed = len(args["q"]) >= 3 and "\0" not in args["q"]
        args["match"] = '"' + args["q"].replace('"', '""') + '"'
        sources = ("card_substring JOIN card c ON c.rowid=card_substring.rowid" if indexed else "card c")
        fts = " AND card_substring MATCH :match" if indexed else ""
        front, back = ("c.front", "c.back") if literal else ("fold(c.front)", "fold(c.back)")
        with database(self.library.path, snapshot=True) as db:
            rows = db.execute(f"""SELECT c.id,c.material_id,m.title,
                CASE WHEN instr({front},:needle)>0 THEN 'front' ELSE 'back' END AS side,
                CASE WHEN instr({front},:needle)>0 THEN c.front ELSE c.back END AS text
                FROM {sources} JOIN material m ON m.id=c.material_id
                WHERE {where} AND m.kind='set' AND c.available=1 {fts}
                    AND (instr({front},:needle)>0 OR instr({back},:needle)>0)
                ORDER BY fold(m.title),m.id,c.position,c.id LIMIT 25 OFFSET :offset""", args).fetchall()
        return {"items": [{"id": row["id"], "material_id": row["material_id"], "title": row["title"],
                            "side": row["side"], **self.card_snippet(row["text"], args["needle"], literal)}
                           for row in rows[:24]], "more": len(rows) > 24}

    def browse(self, query, view, folder, tag, kind, language, since, progress, sort, page=None):
        where, arguments = self.filters(query, view, folder, tag, kind, language, since, progress)
        ordering = {"recent": "updated_at DESC", "title": "fold(title)", "oldest": "updated_at"}[sort]
        # A quoted FTS phrase preserves the existing literal substring semantics.
        use_index = len(arguments["q"]) >= 3 and "\0" not in arguments["q"]
        arguments["match"] = '"' + arguments["q"].replace('"', '""') + '"'
        cards = "card_substring MATCH :match" if use_index else "(instr(cs.front,:q)>0 OR instr(cs.back,:q)>0)"
        fragments = "source_fragment_substring MATCH :match" if use_index else "instr(fs.text,:q)>0"
        arguments["page"] = page or 1
        tail = """SELECT * FROM numbered WHERE ordinal_page BETWEEN
            (min(:page,max(1,(total+29)/30))-1)*30+1 AND min(:page,max(1,(total+29)/30))*30
            ORDER BY ordinal_page""" if page is not None else "SELECT * FROM numbered ORDER BY ordinal_page"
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
                , numbered AS (
                    SELECT m.*, h.target, h.snippet, (SELECT count(*) FROM card WHERE available=1 AND material_id=m.id) AS card_count,
                        row_number() OVER (ORDER BY h.rank,m.pinned DESC,{ordering},m.id) AS ordinal_page,
                        count(*) OVER () AS total
                    FROM ranked h JOIN selected m ON m.id=h.material_id WHERE h.ordinal=1
                )
                {tail}
                """, arguments)
            from server.study_coach import review_status
            from server.flashcards import Flashcards
            from server.review_scheduler import utc_now

            items = as_dicts(materials)
            pagination = {}
            total = items[0]["total"] if items else 0
            for item in items:
                item.pop("total")
                item.pop("ordinal_page")
            if page is not None:
                page = min(page, max(1, (total + 29) // 30))
                pagination = {"total": total, "page": page}
                for item in items:
                    item["tags"] = [row[0] for row in db.execute("SELECT tag_id FROM material_tag WHERE material_id=?", (item["id"],))]
            review_status(db, items, utc_now(), self.library)
            return {"items": items, **pagination, "timezone": Flashcards.settings(db)["timezone"],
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
            origins = self.origins(db, material_id, editor)
            return {**dict(row), "cards": [dict(card) | {"options": json.loads(card["options_json"]),
                        "origins": origins.get(card["id"], [])} for card in cards],
                    "folders": [r[0] for r in db.execute("SELECT folder_id FROM folder_material WHERE material_id=?", (material_id,))],
                    "tags": [r[0] for r in db.execute("SELECT tag_id FROM material_tag WHERE material_id=?", (material_id,))],
                    "fragments": [] if row["kind"] == "document" else as_dicts(db.execute("""SELECT f.id,f.text FROM source_fragment f JOIN source s
                       ON s.id=f.source_id AND s.revision=f.source_revision WHERE s.material_id=? ORDER BY f.id""", (material_id,)))}

    @staticmethod
    def origins(db, material_id, editor, card_id=None):
        origins = {}
        for source in db.execute("""SELECT cs.card_id,s.material_id,coalesce(p.unit,json_extract(f.location_json,'$.unit'),0) AS unit,p.fragment_id,f.location_json,d.revision
                FROM card c JOIN card_source cs ON cs.card_id=c.id
                JOIN source_fragment f ON f.id=cs.fragment_id JOIN source s ON s.id=f.source_id
                JOIN document_import d ON d.source_id=s.id JOIN material m ON m.id=s.material_id
                LEFT JOIN document_piece p ON p.source_id=s.id AND p.fragment_id=coalesce(json_extract(f.location_json,'$.origin'),f.id)
                WHERE c.material_id=? AND (? IS NULL OR c.id=?) AND m.trashed_at IS NULL AND (? OR (d.status='published' AND p.fragment_id IS NOT NULL))
                ORDER BY p.unit,p.part,f.id""", (material_id, card_id, card_id, editor)):
            location = json.loads(source["location_json"])
            origins.setdefault(source["card_id"], []).append({
                "document": source["material_id"], "fragment": source["fragment_id"],
                **({"missing": True} if source["fragment_id"] is None else {}),
                "page": source["unit"], "revision": location.get("document_revision", source["revision"]),
                "start": location.get("start_offset"), "end": location.get("end_offset")})
        return origins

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

    def saved_views(self):
        with database(self.library.path, snapshot=True) as db:
            row = db.execute("SELECT value FROM study_setting WHERE key='catalog_views'").fetchone()
            return json.loads(row[0]) if row else []

    def save_view(self, actor, command, name, filters, remove):
        def apply(db):
            row = db.execute("SELECT value FROM study_setting WHERE key='catalog_views'").fetchone()
            views = json.loads(row[0]) if row else []
            if remove:
                views = [view for view in views if view["id"] != remove]
            else:
                if len(views) >= 12 or any(fold(view["name"]) == fold(name) for view in views):
                    raise Conflict("Limit 12 widoków lub powtórzona nazwa.")
                views.append({"id": str(uuid4()), "name": name, "filters": filters})
            db.execute("INSERT OR REPLACE INTO study_setting VALUES ('catalog_views',?)", (encode(views),))
            return views
        return self._run(actor, command, "catalog/views", [name, filters, remove], apply)

    def bulk_tags(self, actor, command, materials, add, remove):
        def apply(db):
            if not materials or len({item["id"] for item in materials}) != len(materials) or set(add) & set(remove):
                raise Conflict("Nieprawidłowy wybór.")
            for item in materials:
                row = self._material(db, item["id"])
                if row["revision"] != item["revision"]:
                    raise Conflict("Zmieniono materiał: " + item["id"])
            for tag in set(add) | set(remove):
                if not db.execute("SELECT 1 FROM tag WHERE id=?", (tag,)).fetchone():
                    raise Missing("Tag został usunięty.")
            for item in materials:
                ident = item["id"]
                db.executemany("INSERT OR IGNORE INTO material_tag(material_id,tag_id) VALUES (?,?)", [(ident, tag) for tag in add])
                db.executemany("DELETE FROM material_tag WHERE material_id=? AND tag_id=?", [(ident, tag) for tag in remove])
                db.execute("UPDATE material SET revision=revision+1,updated_at=? WHERE id=?", (now(), ident))
            return {"count": len(materials)}
        return self._run(actor, command, "catalog/bulk-tags", [materials, add, remove], apply)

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

    def study(self, actor, command, ids, folder, selected, ordered=False):
        def apply(db):
            if ordered and (len(ids) != 1 or folder or not selected or len(set(selected)) != len(selected)
                            or self._material(db, ids[0])["revision"] != command["base_revision"]):
                raise Conflict("Zakres się zmienił. Sprawdź aktualny zestaw.")
            cards = self._cards(db, ids, folder, selected)
            if ordered:
                indexed = {card["id"]: card for card in cards}
                cards = [indexed[key] for key in selected]
            if not cards:
                raise Conflict("Brak fiszek w wybranym zakresie.")
            ident = str(uuid4())
            snapshot = [{"id": row["id"], "material_id": row["material_id"], "front": row["front"],
                         "back": row["back"], "options": json.loads(row["options_json"]), "front_language": row["front_language"], "back_language": row["back_language"], "knowledge_revision": row["knowledge_revision"]} for row in cards]
            db.execute("""INSERT INTO session(id,subject_id,mode,status,snapshot_json,leading_device,started_at)
                          VALUES (?,'owner','cards','active',?,?,?)""", (ident, encode(snapshot), actor, now()))
            return {"id": ident, "count": len(cards)}
        payload = [ids, folder, selected, ordered] if ordered else [ids, folder, selected]
        return self.library._command(actor, command, "catalog/study", payload, apply)

    def session(self, ident):
        with database(self.library.path) as db:
            row = db.execute("SELECT snapshot_json FROM session WHERE id=? AND subject_id='owner' AND mode='cards'", (ident,)).fetchone()
            if row is None:
                raise Missing("Brak sesji.")
            return {"id": ident, "cards": json.loads(row[0])}

    def stars(self, actor, command, material, cards, starred, expected=None):
        def apply(db):
            if expected is None:
                self._cards(db, [material], selected=cards)
                changed = list(dict.fromkeys(cards))
            else:
                if not cards or len(cards) != len(expected) or len(cards) != len(set(cards)) or len(cards) > 100:
                    raise Conflict("Nieprawidłowa partia gwiazdek.")
                row = self._material(db, material)
                if row["revision"] != command["base_revision"]:
                    raise Conflict("Zestaw został zmieniony.")
                before = self.star_states(db, material, cards)
                if any(key not in before or before[key] != state for key, state in zip(cards, expected)):
                    raise Conflict("Stan gwiazdek lub dostępność fiszek uległy zmianie.")
                changed = [key for key, state in zip(cards, expected) if state != starred]
            for ident in changed:
                db.execute("INSERT OR IGNORE INTO card_star VALUES (?)" if starred
                           else "DELETE FROM card_star WHERE card_id=?", (ident,))
            if expected is not None and changed:
                self.library._event(db, "library", material)
            return {"count": len(changed)} if expected is None else {"count": len(changed), "changed": changed}
        if expected is None:
            return self._run(actor, command, "catalog/stars", [material, cards, starred], apply)
        return self.library._command(actor, command, "catalog/stars", [material, cards, starred, expected], apply)

    @staticmethod
    def star_states(db, material, ids):
        return {key: bool(starred) for key, starred in db.execute("""SELECT c.id,
            EXISTS(SELECT 1 FROM card_star WHERE card_id=c.id) FROM card c WHERE c.material_id=?
            AND c.available=1 AND c.id IN (SELECT value FROM json_each(?))""", (material, encode(ids)))}
