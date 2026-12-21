"""Versioned, bounded payloads for private workshop drafts."""
from datetime import datetime
import json
from typing import Annotated, Literal
from uuid import UUID
from pydantic import Field, StringConstraints, model_validator
from server.assessment import Model
from server.editor import CardOptions
from server.library import encode

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Revision = Annotated[int, Field(ge=1)]
Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
Text = Annotated[str, Field(max_length=4000)]

class NewTarget(Model):
    kind: Literal["new"] = "new"
    title: Title

class ExistingTarget(Model):
    kind: Literal["existing"]
    set_id: UUID
    revision: Revision

class Selection(Model):
    document_id: UUID
    fragment_id: UUID
    document_revision: Revision
    source_revision: Revision
    start: Annotated[int, Field(ge=0)]
    end: Annotated[int, Field(gt=0)]

    @model_validator(mode="after")
    def bounds(self):
        if self.end <= self.start or self.end - self.start > 4000:
            raise ValueError("Invalid source range")
        return self

class Reference(Selection):
    digest: Digest

class Note(Model):
    id: UUID
    text: Annotated[str, Field(max_length=100000)]

class Resolution(Model):
    action: Literal["add", "skip", "attach_only", "update"]
    match_id: UUID
    match_revision: Revision | None = None
    fingerprint: Digest
    fields: Annotated[list[Literal["front", "back", "front_language", "back_language", "hint", "explanation", "aliases", "distractors", "assessment"]], Field(max_length=9)] = Field(default_factory=list)
    rules: Literal["keep", "replace"] | None = None

class Item(Model):
    draft_item_id: UUID
    front: Text = ""
    back: Text = ""
    front_language: Literal["pl", "en"] | None = None
    back_language: Literal["pl", "en"] | None = None
    options: CardOptions = Field(default_factory=CardOptions)
    references: Annotated[list[Reference], Field(max_length=2)] = Field(default_factory=list)
    decision: Literal["pending", "include", "skip"] = "pending"
    resolution: Resolution | None = None

    @model_validator(mode="after")
    def no_media(self):
        if self.options.media:
            raise ValueError("Workshop cannot modify media")
        return self

class WorkshopPayloadV1(Model):
    v: Literal[1] = 1
    target: Annotated[NewTarget | ExistingTarget, Field(discriminator="kind")]
    sources: Annotated[list[Note], Field(max_length=10)] = Field(default_factory=list)
    items: Annotated[list[Item], Field(max_length=50)] = Field(default_factory=list)
    active_item_id: UUID | None = None

    @model_validator(mode="after")
    def limits(self):
        ids = {x.draft_item_id for x in self.items}
        if len(ids) != len(self.items) or self.active_item_id is not None and self.active_item_id not in ids:
            raise ValueError("Invalid draft item identifiers")
        if len({r.document_id for x in self.items for r in x.references}) > 10:
            raise ValueError("Too many documents")
        if len({n.id for n in self.sources}) != len(self.sources):
            raise ValueError("Duplicate note identifiers")
        if len(encode(self.model_dump(mode="json")).encode("utf-8")) > 1024**2:
            raise ValueError("Draft exceeds 1 MiB")
        return self

def validate_archive_row(row):
    if not isinstance(row.get("id"),str) or not isinstance(row.get("payload_json"),str) or any(not isinstance(row.get(k),str) for k in ("created_at","updated_at")):
        raise ValueError("Invalid workshop data")
    UUID(row["id"])
    if type(row["revision"]) is not int or row["revision"] < 1:
        raise ValueError("Invalid workshop revision")
    if not isinstance(row["title"], str) or not 1 <= len(row["title"].strip()) <= 120:
        raise ValueError("Invalid workshop title")
    if len(row["payload_json"].encode("utf-8")) > 1024**2:
        raise ValueError("Invalid workshop size")
    WorkshopPayloadV1.model_validate_json(row["payload_json"])
    for key in ("created_at", "updated_at"):
        if datetime.fromisoformat(row[key]).tzinfo is None:
            raise ValueError("Invalid workshop timestamp")

