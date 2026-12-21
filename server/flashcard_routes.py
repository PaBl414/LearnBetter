"""Authenticated contracts for the shared flashcard player."""

from typing import Annotated, Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import Request
from pydantic import Field, field_validator, model_validator

from server.assessment import Model
from server.catalog_routes import handled
from server.flashcards import Flashcards
from server.library_routes import Command


class Preferences(Model):
    timezone: Annotated[str, Field(min_length=1, max_length=80)]
    daily_limit: Annotated[int, Field(ge=0, le=500)]
    retention: Literal[85, 90, 95] | None = None

    @field_validator("timezone")
    @classmethod
    def validate_zone(cls, name):
        try:
            ZoneInfo(name)
        except (ValueError, ZoneInfoNotFoundError) as error:
            raise ValueError("Invalid IANA timezone") from error
        return name


class Configure(Command):
    settings: Preferences


class Scope(Model):
    mode: Literal["browse", "sort", "review"]
    set_id: UUID | None = None
    origin: UUID | None = None
    replace: UUID | None = None
    selected: Annotated[list[UUID], Field(min_length=1, max_length=100)] | None = None
    selection_token: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")] | None = None
    preview_required: bool = False
    answer_side: Literal["front", "back"] | None = None
    seed: Annotated[int, Field(ge=0, le=2147483647)]

    @model_validator(mode="after")
    def check_origin(self):
        if sum(item is not None for item in (self.set_id, self.origin, self.selected)) > 1:
            raise ValueError("Choose one scope.")
        if (self.selection_token or self.preview_required) and self.selected is None:
            raise ValueError("A preview requires selected cards.")
        return self


class SelectionPreview(Model):
    ids: Annotated[list[UUID], Field(min_length=1, max_length=100)]


class Start(Command):
    scope: Scope


class Action(Model):
    action: Literal["flip", "forecast", "next", "previous", "shuffle", "restart", "hard-only",
                    "sort", "rate", "undo", "auto", "speed", "browse"]
    rating: Literal[1, 2, 3, 4] | None = None
    outcome: Literal["known", "learning"] | None = None
    enabled: bool | None = None
    speed: Annotated[int, Field(ge=1, le=30)] | None = None

    @model_validator(mode="after")
    def validate_action(self):
        expected = {"rate": "rating", "sort": "outcome", "auto": "enabled", "speed": "speed"}
        for name in expected.values():
            if (getattr(self, name) is not None) != (expected.get(self.action) == name):
                raise ValueError("Action parameters are missing or unexpected.")
        return self


class Change(Command):
    operation: Action


def add_flashcards(app, library, device):
    engine = Flashcards(library)

    @app.get("/api/v1/flashcards")
    def home(request: Request):
        device(request)
        return engine.home()

    @app.get("/api/v1/flashcards/workload")
    def workload(request: Request):
        device(request)
        return engine.workload()

    @app.post("/api/v1/flashcards/settings")
    def settings(request: Request, body: Configure):
        actor = device(request, edit=True)["session_id"]
        return handled(engine.configure, actor, body.envelope(), body.settings.model_dump(mode="json"))

    @app.post("/api/v1/flashcards")
    def start(request: Request, body: Start):
        actor = device(request)["session_id"]
        args = body.scope.model_dump(mode="json")
        # Older retries must retain their original command fingerprint.
        if args["selection_token"] is None:
            del args["selection_token"]
        if not args["preview_required"]:
            del args["preview_required"]
        return handled(engine.start, actor, body.envelope(), args)

    @app.post("/api/v1/flashcards/selection-preview")
    def selection_preview(request: Request, body: SelectionPreview):
        device(request)
        return handled(engine.selection_preview, [str(key) for key in body.ids])

    @app.get("/api/v1/flashcards/{ident}")
    def session(request: Request, ident: UUID):
        return handled(engine.view, str(ident), device(request)["session_id"])

    @app.post("/api/v1/flashcards/{ident}/action")
    def action(request: Request, ident: UUID, body: Change):
        actor = device(request)["session_id"]
        return handled(engine.change, str(ident), actor, body.envelope(), body.operation.model_dump(mode="json"))
