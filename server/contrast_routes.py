"""Private-account endpoints for contrast study."""

from typing import Annotated, Literal
from unicodedata import normalize
from uuid import UUID

from fastapi import Query, Request
from pydantic import Field, field_validator, model_validator

from server.api_errors import api_error
from server.assessment import Model
from server.catalog_routes import handled
from server.contrast import Contrast, ContrastChanged
from server.library_routes import Command


Token = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]


class CardRef(Model):
    id: UUID
    revision: Annotated[int, Field(ge=1)]


class PairInput(Model):
    set_id: UUID
    cards: Annotated[list[CardRef], Field(min_length=2, max_length=2)]
    direction: Literal["front", "back"]

    @model_validator(mode="after")
    def unique_cards(self):
        if self.cards[0].id == self.cards[1].id:
            raise ValueError("Choose two distinct cards.")
        return self

    def references(self):
        return [(str(card.id), card.revision) for card in self.cards]


class PairSave(Command, PairInput):
    token: Token
    origin: Literal["manual", "suggested"] = "manual"


class PairAction(Command):
    token: Token | None = None


class Note(Command):
    body: Annotated[str, Field(max_length=400)]
    clear: bool = False

    @field_validator("body", mode="before")
    @classmethod
    def normalized_body(cls, value):
        return normalize("NFC", value.replace("\r\n", "\n").replace("\r", "\n")).strip() if isinstance(value, str) else value


class Practice(Model):
    pair_id: UUID
    token: Token
    seed: Annotated[int, Field(ge=0, le=2147483647)]


class PracticeCheck(Practice):
    step: Annotated[int, Field(ge=0, le=5)]
    answer: Annotated[str, Field(max_length=4000)] | Annotated[list[Annotated[str, Field(max_length=48)]], Field(min_length=1, max_length=1)]


def contrast_call(function, *args, **kwargs):
    def call():
        try:
            return function(*args, **kwargs)
        except ContrastChanged as error:
            return api_error(409, error.code, **error.details)
    return handled(call)


def add_contrast(app, library, device):
    contrast = Contrast(library)

    @app.get("/api/v1/contrast/pairs")
    def pairs(request: Request, set_id: UUID | None = None,
              status: Literal["due", "practice", "waiting", "passed", "hidden"] = "practice",
              page: Annotated[int, Query(ge=1)] = 1):
        device(request)
        return contrast_call(contrast.list, str(set_id) if set_id else None, status, page)

    @app.post("/api/v1/contrast/preview")
    def preview(request: Request, body: PairInput):
        device(request)
        return contrast_call(contrast.preview, str(body.set_id), body.references(), body.direction)

    @app.post("/api/v1/contrast/pairs")
    def save(request: Request, body: PairSave):
        return contrast_call(contrast.save, device(request)["account_id"], body.envelope(), str(body.set_id),
                             body.references(), body.direction, body.token, body.origin)

    @app.get("/api/v1/contrast/pairs/{ident}")
    def detail(request: Request, ident: UUID):
        device(request)
        return contrast_call(contrast.detail, str(ident))

    @app.get("/api/v1/contrast/pairs/{ident}/note")
    def note(request: Request, ident: UUID):
        device(request)
        return contrast_call(contrast.note, str(ident))

    @app.post("/api/v1/contrast/pairs/{ident}/note")
    def save_note(request: Request, ident: UUID, body: Note):
        return contrast_call(contrast.change_note, device(request)["account_id"], body.envelope(), str(ident), body.body, body.clear)

    @app.get("/api/v1/contrast/pairs/{ident}/delete")
    def delete_preview(request: Request, ident: UUID):
        device(request)
        return contrast_call(contrast.delete_preview, str(ident))

    @app.post("/api/v1/contrast/pairs/{ident}/{action}")
    def pair_action(request: Request, ident: UUID, body: PairAction,
                    action: Literal["arm", "start", "reveal", "snooze", "ignore", "restore", "delete"]):
        grant = device(request)
        actor = grant["session_id"] if action == "start" else grant["account_id"]
        return contrast_call(contrast.action, actor, body.envelope(), str(ident), action, body.token)

    @app.post("/api/v1/contrast/practice")
    def practice(request: Request, body: Practice):
        device(request)
        return contrast_call(contrast.practice, str(body.pair_id), body.token, body.seed)

    @app.post("/api/v1/contrast/practice/check")
    def practice_check(request: Request, body: PracticeCheck):
        device(request)
        return contrast_call(contrast.practice, str(body.pair_id), body.token, body.seed, step=body.step, answer=body.answer)
