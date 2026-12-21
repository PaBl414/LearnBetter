"""HTTPS endpoints for test configuration, handover, drafts and results."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import Request
from pydantic import Field

from server.assessment import Model, QuestionType
from server.catalog_routes import handled
from server.exercise_routes import Answer, Filters
from server.library_routes import Command


QID = Annotated[str, Field(pattern=r"^q[1-9][0-9]{0,2}$")]


class Settings(Model):
    filters: Filters = Field(default_factory=Filters)
    weights: Annotated[dict[QuestionType, Annotated[int, Field(ge=1, le=100)]], Field(min_length=1, max_length=12)] = (
        Field(default_factory=lambda: {"choice": 1, "truth": 1, "match": 1, "written": 1})
    )
    direction: Literal["front", "back", "language", "alternating"] = "alternating"
    language: Literal["pl", "en"] = "pl"
    mode: Literal["literal", "strict", "tolerant", "meaning"] = "strict"
    diacritics: bool = True
    count: Annotated[int, Field(ge=1, le=100)] = 20
    minutes: Annotated[int, Field(ge=1, le=480)] | None = None
    seed: Annotated[int, Field(ge=0, le=2147483647)] = 42


class Start(Command):
    settings: Settings
    token: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]


class Save(Model):
    action: Literal["save"]
    lease: Annotated[int, Field(ge=1)]
    answers: Annotated[dict[QID, Answer], Field(max_length=100)] = Field(default_factory=dict)
    marked: Annotated[dict[QID, bool], Field(max_length=100)] = Field(default_factory=dict)
    position: Annotated[int, Field(ge=0, lt=100)] | None = None


class Submit(Model):
    action: Literal["submit"]
    confirm_blank: bool


class Correct(Model):
    action: Literal["correct"]
    attempt_id: UUID
    undo: bool = False
    decision: bool | None = None
    criteria: Annotated[list[Annotated[int, Field(ge=0, le=11)]], Field(max_length=12)] = Field(default_factory=list)


class Simple(Model):
    action: Literal["takeover", "pause", "resume", "same", "variant", "retry"]


class Issue(Model):
    action: Literal["report", "exclude"]
    question: QID
    reason: Annotated[str, Field(min_length=1, max_length=500)]


class Action(Command):
    operation: Annotated[Save | Submit | Correct | Simple | Issue, Field(discriminator="action")]


def add_exams(app, engine, device):
    @app.get("/api/v1/exams")
    def history(request: Request):
        return engine.history(device(request)["account_id"])

    @app.post("/api/v1/exams/preview")
    def preview(request: Request, body: Settings):
        device(request)
        return handled(engine.preview, body.model_dump(mode="json"))

    @app.post("/api/v1/exams")
    def start(request: Request, body: Start):
        actor = device(request)["session_id"]
        return handled(engine.start, actor, body.envelope(), body.settings.model_dump(mode="json"), body.token)

    @app.get("/api/v1/exams/{ident}")
    def view(request: Request, ident: UUID):
        return handled(engine.view, str(ident), device(request)["session_id"])

    @app.get("/api/v1/exams/{ident}/compare/{before}")
    def compare(request: Request, ident: UUID, before: UUID):
        return handled(engine.compare, str(before), str(ident), device(request)["session_id"])

    @app.post("/api/v1/exams/{ident}/action")
    def change(request: Request, ident: UUID, body: Action):
        grant = device(request)
        return handled(engine.change, str(ident), grant["session_id"], body.envelope(), body.operation.model_dump(mode="json"),
                       grant["role"] == "edit")
