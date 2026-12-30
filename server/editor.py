"""Revision-aware set editor and validated card metadata."""

import json
from typing import Annotated, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from server.database import database, now
from server.assessment import Assessment
from server.image_recall import update_generations, validate_changed_geometry
from server.library import Conflict, Missing, encode


Side = Literal["front", "back"]
Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
Text = Annotated[str, Field(max_length=4000)]
Short = Annotated[str, Field(max_length=512)]
Coordinate = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Region(Model):
    id: UUID
    shape: Literal["point", "rect", "polygon"]
    points: Annotated[list[tuple[Coordinate, Coordinate]], Field(max_length=64)]
    label: Short = ""
    definition: Short = ""
    mask: bool = True

    @model_validator(mode="after")
    def check_points(self):
        if ((self.shape == "point" and len(self.points) != 1)
                or (self.shape == "rect" and (len(self.points) != 2 or any(
                    self.points[0][axis] == self.points[1][axis] for axis in (0, 1)
                )))
                or (self.shape == "polygon" and len(set(self.points)) < 3)):
            raise ValueError("Invalid region coordinates")
        return self


class Clip(Model):
    digest: Digest
    start: Annotated[float, Field(ge=0, le=86400, allow_inf_nan=False)] = 0
    end: Annotated[float, Field(gt=0, le=86400, allow_inf_nan=False)] | None = None

    @model_validator(mode="after")
    def check_limits(self):
        if self.end is not None and self.end <= self.start:
            raise ValueError("Audio end must follow the start")
        return self


class SideMedia(Model):
    image: Digest | None = None
    alt: Short = ""
    crop: tuple[Coordinate, Coordinate, Coordinate, Coordinate] | None = None
    audio: Clip | None = None
    regions: Annotated[list[Region], Field(max_length=80)] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_media(self):
        if self.crop and not (self.crop[0] < self.crop[2] and self.crop[1] < self.crop[3]):
            raise ValueError("Invalid crop")
        if (self.regions or self.crop) and not self.image:
            raise ValueError("Diagram or crop requires an image")
        if len({item.id for item in self.regions}) != len(self.regions):
            raise ValueError("Duplicate region identifiers")
        return self


class CardOptions(Model):
    aliases: Annotated[list[Short], Field(max_length=40)] = Field(default_factory=list)
    distractors: Annotated[list[Short], Field(max_length=20)] = Field(default_factory=list)
    hint: Text = ""
    explanation: Text = ""
    media: dict[Side, SideMedia] = Field(default_factory=dict)
    assessment: dict[Side, Assessment] = Field(default_factory=dict)


class CardRow(Model):
    id: UUID
    front: Text
    back: Text
    front_language: Literal["pl", "en"] | None = None
    back_language: Literal["pl", "en"] | None = None
    options: CardOptions = Field(default_factory=CardOptions)


class SetDraft(Model):
    title: Annotated[str, StringConstraints(min_length=1, max_length=120, strip_whitespace=True)]
    description: Annotated[str, Field(max_length=1000)] = ""
    language: Literal["pl", "en"] | None = None
    rows: Annotated[list[CardRow], Field(max_length=5000)]

    @model_validator(mode="after")
    def unique_cards(self):
        if len({row.id for row in self.rows}) != len(self.rows):
            raise ValueError("Duplicate card identifiers")
        return self


def completed(row):
    return bool(row["front"].strip() and row["back"].strip())


def media_refs(row):
    for side, media in row.get("options", {}).get("media", {}).items():
        if media.get("image"):
            yield side, "image", media["image"]
        if media.get("audio"):
            yield side, "audio", media["audio"]["digest"]


class EditorRevisionConflict(Conflict):
    pass


class Editor:
    def __init__(self, library):
        self.library = library

    @staticmethod
    def load(db, ident):
        material = db.execute("SELECT * FROM material WHERE id=? AND kind='set' AND trashed_at IS NULL", (ident,)).fetchone()
        if material is None:
            raise Missing("Brak dostępnego zestawu.")
        saved = db.execute("SELECT rows_json FROM editor_draft WHERE material_id=?", (ident,)).fetchone()
        rows = [dict(row) for row in db.execute("""SELECT id,front,back,front_language,back_language,options_json
                        FROM card WHERE material_id=? AND available=1 ORDER BY position""", (ident,))]
        for row in rows:
            row["options"] = json.loads(row.pop("options_json"))
        if saved:
            pending = json.loads(saved[0])
            rows_by_id = {row["id"]: row for row in rows}
            ordered = []
            for item in pending:
                if isinstance(item, str):
                    if item in rows_by_id:
                        ordered.append(rows_by_id.pop(item))
                else:
                    ordered.append(item)
            rows = ordered + list(rows_by_id.values())
        return {"title": material["title"], "description": material["description"], "language": material["default_language"],
                "revision": material["revision"], "saved_at": material["updated_at"], "rows": rows}

    def read(self, ident):
        with database(self.library.path, snapshot=True) as db:
            return self.load(db, ident)

    def save(self, ident, actor, command, draft):
        return self.library._command(actor, command, "editor/" + ident, draft,
                                     lambda db: self._save(db, ident, command["base_revision"], draft))

    def _save(self, db, ident, base_revision, draft, *, preserve_unchanged=False):
        previous = self.load(db, ident)
        if previous["revision"] != base_revision:
            raise EditorRevisionConflict("Zestaw zmienił się na innym urządzeniu.")
        known = {row["id"]: row for row in db.execute("SELECT * FROM card WHERE material_id=?", (ident,))}
        prior_drafts = {row["id"]: row["options"] for row in previous["rows"]}
        for row in draft["rows"]:
            if not preserve_unchanged:
                validate_changed_geometry(prior_drafts.get(row["id"], {}), row["options"])
            if row["id"] not in known and db.execute("SELECT 1 FROM card WHERE id=?", (row["id"],)).fetchone():
                raise Conflict("Karta należy do innego zestawu.")
            for _, kind, digest in media_refs(row):
                if not db.execute("SELECT 1 FROM material_media WHERE material_id=? AND digest=? AND purpose=?",
                                  (ident, digest, "editor-" + kind)).fetchone():
                    raise Missing("Brak załącznika.")
        wanted = {row["id"] for row in draft["rows"] if completed(row)}

        offset = max((row["position"] for row in known.values()), default=0) + len(wanted) + 1
        db.execute("UPDATE card SET position=position+?, available=0 WHERE material_id=?", (offset, ident))
        draft_rows = []
        position = 0
        for row in draft["rows"]:
            if not completed(row):
                draft_rows.append(row)
                continue
            card_id = row["id"]
            previous_card = known.get(card_id)
            content = (row["front"], row["back"], row["front_language"], row["back_language"], encode(row["options"]))
            if preserve_unchanged and previous_card is not None and json.loads(previous_card["options_json"]) == row["options"]:
                content = (*content[:4], previous_card["options_json"])
            changes = previous_card is not None and tuple(previous_card[name] for name in
                ("front", "back", "front_language", "back_language", "options_json")) != content
            meaning = previous_card is not None and (previous_card["front"], previous_card["back"]) != content[:2]
            if previous_card is None:
                db.execute("""INSERT INTO card(id,material_id,position,front,back,front_language,back_language,options_json)
                    VALUES (?,?,?,?,?,?,?,?)""", (card_id, ident, position, *content))
            else:
                db.execute("""UPDATE card SET position=?,available=1,front=?,back=?,front_language=?,back_language=?,options_json=?,
                    revision=revision+?,knowledge_revision=knowledge_revision+? WHERE id=?""",
                           (position, *content, int(changes), int(meaning), card_id))
            if self.library.media_secret:
                prior_options = json.loads(previous_card["options_json"]) if previous_card and previous_card["available"] else {}
                update_generations(db, card_id, prior_options, row["options"])
            db.execute("DELETE FROM card_media WHERE card_id=?", (card_id,))
            for side, _, digest in media_refs(row):
                db.execute("INSERT OR IGNORE INTO card_media VALUES (?,?,?)", (card_id, digest, side))
            draft_rows.append(card_id)
            position += 1
        for card_id in known.keys() - wanted:
            if self.library.media_secret and known[card_id]["available"]:
                update_generations(db, card_id, json.loads(known[card_id]["options_json"]), {})
            db.execute("UPDATE card SET position=? WHERE id=?", (position, card_id))
            position += 1
        db.execute("""INSERT INTO editor_draft VALUES (?,?) ON CONFLICT(material_id)
                      DO UPDATE SET rows_json=excluded.rows_json""", (ident, encode(draft_rows)))
        saved_at = now()
        db.execute("""UPDATE material SET title=?,description=?,default_language=?,updated_at=?,revision=revision+1
                      WHERE id=?""", (draft["title"], draft["description"], draft["language"], saved_at, ident))
        self.library._event(db, "library", ident)
        return {"revision": previous["revision"] + 1, "saved_at": saved_at}

    def create_import(self, actor, command, title, rows):
        from server.catalog import Catalog

        def apply(db):
            ident = Catalog._create(db, title, "")
            draft = SetDraft(title=title, rows=[{"id": uuid4(), "front": row["front"], "back": row["back"]}
                                              for row in rows]).model_dump(mode="json")
            self._save(db, ident, 1, draft)
            return {"id": ident}

        return self.library._command(actor, command, "editor/import-text/create", [title, rows], apply)
