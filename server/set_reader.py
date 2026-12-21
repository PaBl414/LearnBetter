"""Bounded read-only views of a material, independent of the study snapshot."""

import json
import unicodedata
from hashlib import sha256
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, field_validator, model_validator

from server.assessment import Model
from server.catalog import Catalog, as_dicts
from server.database import database, fold
from server.library import Missing, Conflict, PUBLIC_MATERIAL, encode

PAGE_SIZE = 40
SNIPPET_SIZE = 160
SELECTION_SIZE = 500


class SetViewChanged(Conflict):
    pass


class ViewFilters(Model):
    """Reserved for the explicitly supported filters in the next reader stage."""


class ViewCriteria(Model):
    revision: Annotated[int, Field(ge=1)] | None = None
    view_token: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")] | None = None
    q: Annotated[str, Field(max_length=100)] = ""
    side: Literal["both", "front", "back"] = "both"
    match: Literal["loose", "literal"] = "loose"
    filters: ViewFilters = Field(default_factory=ViewFilters)
    sort: Literal["original", "name"] = "original"
    direction: Literal["front", "back"] = "front"

    @field_validator("q", mode="before")
    @classmethod
    def normalize_query(cls, value):
        if isinstance(value, str) and len(value) <= 8192:
            return " ".join(unicodedata.normalize("NFC", value).split())
        return value


class RowsQuery(ViewCriteria):
    page: Annotated[int, Field(ge=1, strict=True)] | None = None
    anchor_id: UUID | None = None

    @model_validator(mode="after")
    def one_target(self):
        if self.page is not None and self.anchor_id is not None:
            raise ValueError("Choose either page or anchor_id")
        return self


class SelectionQuery(ViewCriteria):
    from_id: UUID | None = None
    to_id: UUID | None = None
    offset: Annotated[int, Field(ge=0, strict=True)] = 0

    @model_validator(mode="after")
    def complete_range(self):
        if (self.from_id is None) != (self.to_id is None) or self.view_token is None:
            raise ValueError("Selection requires a view token and either both endpoints or neither")
        return self


def normalized(value, literal):
    return unicodedata.normalize("NFC", value.casefold()) if literal else fold(value)


def searchable(value, literal, *, offsets=False):
    """Map each folded code point back to its original base and combining marks."""
    if not offsets:
        return normalized(value, literal)
    parts, positions = [], []
    start = 0
    while start < len(value):
        end = start + 1
        while end < len(value) and unicodedata.category(value[end]).startswith("M"):
            end += 1
        part = normalized(value[start:end], literal)
        parts.append(part)
        positions.extend([(start, end)] * len(part))
        start = end
    return "".join(parts), positions


def snippet(value, needles=(), literal=False):
    ranges = []
    if needles:
        folded, positions = searchable(value, literal, offsets=True)
        for needle in needles:
            if not needle:
                continue
            start = folded.find(needle)
            while start != -1:
                ranges.append((positions[start][0], positions[start + len(needle) - 1][1]))
                start = folded.find(needle, start + len(needle))
    merged = []
    for start, end in sorted(ranges):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    first = merged[0][0] if merged else 0
    begin = max(0, first - 40)
    # Reserve room for ellipses, even if a very long grapheme crosses the window.
    finish = min(len(value), begin + SNIPPET_SIZE - bool(begin))
    if finish < len(value):
        finish -= 1
    segments = []

    def append(text, hit=False):
        if not text:
            return
        if segments and segments[-1]["hit"] == hit:
            segments[-1]["text"] += text
        else:
            segments.append({"text": text, "hit": hit})

    if begin:
        append("…")
    cursor = begin
    for start, end in merged:
        if end <= begin:
            continue
        if start >= finish:
            break
        start, end = max(begin, start), min(finish, end)
        append(value[cursor:start])
        append(value[start:end], True)
        cursor = end
    append(value[cursor:finish])
    if finish < len(value):
        append("…")
    return segments


class SetReader:
    def __init__(self, library):
        self.library = library

    @staticmethod
    def material(db, ident, editor, *, content=False):
        row = Catalog._material(db, ident, include_trash=not content)
        if not editor and (row["trashed_at"] is not None or not db.execute(
                f"SELECT 1 FROM material m WHERE m.id=? AND {PUBLIC_MATERIAL}", (ident,)).fetchone()):
            raise Missing("Brak dostępnego materiału.")
        return row

    def overview(self, ident, editor):
        with database(self.library.path, snapshot=True) as db:
            row = self.material(db, ident, editor)
            total = db.execute("SELECT count(*) FROM card WHERE material_id=? AND available=1", (ident,)).fetchone()[0]
            first = None if row["trashed_at"] else db.execute("""SELECT id FROM card WHERE material_id=?
                AND available=1 ORDER BY position,id LIMIT 1""", (ident,)).fetchone()
            fragments = 0 if row["kind"] == "document" or row["trashed_at"] else db.execute("""SELECT count(*)
                FROM source_fragment f JOIN source s ON s.id=f.source_id AND s.revision=f.source_revision
                WHERE s.material_id=?""", (ident,)).fetchone()[0]
            actions = (["restore", "delete"] if editor else []) if row["trashed_at"] else (
                ["browse", "export"] + (["study", "stars"] if total else []) +
                (["edit", "organize", "unpin" if row["pinned"] else "pin",
                  "unarchive" if row["archived_at"] else "archive", "trash"] if editor else []))
            return {key: row[key] for key in ("id", "kind", "title", "description", "default_language", "revision",
                                             "pinned", "archived_at", "trashed_at")} | {
                "folders": [r[0] for r in db.execute("SELECT folder_id FROM folder_material WHERE material_id=?", (ident,))],
                "tags": [r[0] for r in db.execute("SELECT tag_id FROM material_tag WHERE material_id=?", (ident,))],
                "card_count": total, "first_card_id": first[0] if first else None,
                "fragment_count": fragments, "actions": actions}

    def _view(self, db, ident, editor, query):
        material = self.material(db, ident, editor, content=True)
        revision = material["revision"]
        if query.revision is not None and query.revision != revision:
            raise SetViewChanged()
        literal = query.match == "literal"
        needles = tuple(dict.fromkeys(normalized(token, literal) for token in query.q.split()))
        # Only read full text for filtering or sorting; the default ordered scan is metadata-only.
        projection = ",c.front,c.back" if needles or query.sort == "name" else ""
        all_rows = as_dicts(db.execute(f"""SELECT c.id,c.position,c.revision,c.knowledge_revision,
            EXISTS(SELECT 1 FROM card_star WHERE card_id=c.id) starred,
            json_extract(c.options_json,'$.media.front.image') IS NOT NULL OR
                json_extract(c.options_json,'$.media.back.image') IS NOT NULL has_image,
            json_extract(c.options_json,'$.media.front.audio.digest') IS NOT NULL OR
                json_extract(c.options_json,'$.media.back.audio.digest') IS NOT NULL has_audio
            {projection} FROM card c WHERE c.material_id=? AND c.available=1 ORDER BY c.position,c.id""", (ident,)))
        sides = ("front", "back") if query.side == "both" else (query.side,)
        matched = []
        for number, row in enumerate(all_rows, 1):
            row["number"] = number
            if needles:
                values = [searchable(row[side], literal) for side in sides]
                if not all(token and any(token in text for text in values) for token in needles):
                    continue
            matched.append(row)
        if query.sort == "name":
            matched.sort(key=lambda row: (fold(row["front"]), row["position"], row["id"]))
        criteria = query.model_dump(mode="json", include={"q", "side", "match", "filters", "sort", "direction"})
        token = sha256(encode([ident, revision, criteria,
            [(r["id"], r["revision"], r["knowledge_revision"], r["starred"]) for r in matched]]).encode("utf-8")).hexdigest()
        if query.view_token is not None and token != query.view_token:
            raise SetViewChanged()
        return revision, token, all_rows, matched, needles

    def rows(self, ident, editor, query):
        with database(self.library.path, snapshot=True) as db:
            revision, token, all_rows, matched, needles = self._view(db, ident, editor, query)
            page_count = (len(matched) + PAGE_SIZE - 1) // PAGE_SIZE
            page, anchor_status = min(query.page or 1, max(1, page_count)), None
            if query.anchor_id is not None:
                anchor = str(query.anchor_id)
                index = next((i for i, row in enumerate(matched) if row["id"] == anchor), None)
                if index is not None:
                    page, anchor_status = index // PAGE_SIZE + 1, "found"
                else:
                    anchor_status = "outside_filter" if any(r["id"] == anchor for r in all_rows) else "unavailable"
            offset = (page - 1) * PAGE_SIZE
            window = matched[offset:offset + PAGE_SIZE]
            if window and "front" not in window[0]:
                values = {row["id"]: row for row in db.execute("""SELECT id,substr(front,1,161) front,substr(back,1,161) back
                    FROM card WHERE material_id=? AND id IN (SELECT value FROM json_each(?))""",
                    (ident, encode([r["id"] for r in window])))}
                for row in window:
                    row.update(dict(values[row["id"]]))
            items = [{"id": row["id"], "number": row["number"], "result_position": offset + index + 1,
                      "position": row["position"], "starred": bool(row["starred"]), "has_image": bool(row["has_image"]),
                      "has_audio": bool(row["has_audio"]),
                      **{side: snippet(row[side], needles if query.side in ("both", side) else (), query.match == "literal")
                         for side in ("front", "back")}} for index, row in enumerate(window)]
            return {"revision": revision, "view_token": token, "total": len(all_rows), "matched": len(matched),
                    "page": page, "page_count": page_count, "items": items, "anchor_status": anchor_status,
                    "facets": {k: sum(bool(r[k]) for r in all_rows) for k in ("starred", "has_image", "has_audio")}}

    def selection(self, ident, editor, query):
        with database(self.library.path, snapshot=True) as db:
            _, token, _, matched, _ = self._view(db, ident, editor, query)
            ids = [row["id"] for row in matched]
            if query.from_id is not None:
                try:
                    a, b = sorted((ids.index(str(query.from_id)), ids.index(str(query.to_id))))
                except ValueError:
                    raise SetViewChanged() from None
                ids = ids[a:b + 1]
            end = min(query.offset + SELECTION_SIZE, len(ids))
            return {"ids": ids[query.offset:end], "total": len(ids),
                    "next_offset": end if end < len(ids) else None, "view_token": token}

    def card(self, ident, card_id, editor):
        with database(self.library.path, snapshot=True) as db:
            material = self.material(db, ident, editor, content=True)
            row = db.execute("""SELECT c.id,c.front,c.back,c.front_language,c.back_language,c.options_json,
                c.revision,c.knowledge_revision,EXISTS(SELECT 1 FROM card_star WHERE card_id=c.id) starred
                FROM card c WHERE c.material_id=? AND c.id=? AND c.available=1""", (ident, card_id)).fetchone()
            if row is None:
                raise Missing("Brak dostępnej fiszki.")
            card = dict(row)
            card["options"] = json.loads(card.pop("options_json"))
            card["origins"] = Catalog.origins(db, ident, editor, card_id).get(card_id, [])
            return {"revision": material["revision"], "card": card}

    def fragments(self, ident, editor, page, anchor):
        with database(self.library.path, snapshot=True) as db:
            material = self.material(db, ident, editor, content=True)
            if material["kind"] == "document":
                raise Missing("Brak dostępnego materiału.")
            ids = [r[0] for r in db.execute("""SELECT f.id FROM source_fragment f JOIN source s
                ON s.id=f.source_id AND s.revision=f.source_revision WHERE s.material_id=? ORDER BY f.id""", (ident,))]
            count = (len(ids) + PAGE_SIZE - 1) // PAGE_SIZE
            if anchor and anchor in ids:
                page = ids.index(anchor) // PAGE_SIZE + 1
            page = min(page, max(1, count))
            window = ids[(page - 1) * PAGE_SIZE:page * PAGE_SIZE]
            items = as_dicts(db.execute("""SELECT f.id,f.text FROM source_fragment f JOIN source s
                ON s.id=f.source_id AND s.revision=f.source_revision WHERE s.material_id=?
                AND f.id IN (SELECT value FROM json_each(?)) ORDER BY f.id""", (ident, encode(window))))
            return {"page": page, "page_count": count, "items": items}
