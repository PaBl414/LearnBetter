"""Routes for adaptive learning, writing and dictation."""

from datetime import date
from subprocess import SubprocessError
from typing import Annotated, Literal
from uuid import UUID

from fastapi import HTTPException, Request
from pydantic import Field, model_validator

from server.private_media import media_response
from server.assessment import Model
from server.catalog_routes import handled
from server.exercise_routes import Answer, Filters
from server.learning import Learning
from server.library import Missing
from server.library_routes import Command


Kind = Literal["choice", "truth", "written", "cloze", "number", "formula", "image", "image-choice", "diagram"]
Token = Annotated[str, Field(pattern=r"^[1-9][0-9]{0,8}-[1-7]$")]


class Options(Model):
    goal: Literal["quick", "mastery", "deadline"] = "mastery"
    familiarity: Literal["new", "good"] = "new"
    direction: Literal["front", "back", "both"] = "front"
    types: Annotated[list[Kind], Field(min_length=1, max_length=9)] = Field(default_factory=lambda: ["choice", "written"])
    deadline: date | None = None
    retry_later: bool = False

    @model_validator(mode="after")
    def valid_options(self):
        if self.goal == "deadline" and self.deadline is None:
            raise ValueError("Wybierz datę sprawdzianu.")
        if len(set(self.types)) != len(self.types):
            raise ValueError("Typy pytań muszą być różne.")
        return self


class Settings(Model):
    mode: Literal["learn", "write", "dictation"]
    filters: Filters = Field(default_factory=Filters)
    options: Options = Field(default_factory=Options)
    minutes: Literal[5, 10, 20] | None = None
    seed: Annotated[int, Field(ge=0, le=2147483647)] = 42


class Start(Command):
    settings: Settings


class SimpleAction(Model):
    action: Literal["resume", "pause", "correct", "defer", "next", "extend", "finish"]
    active_ms: Annotated[int, Field(ge=0, le=1200000)] = 0


class HintAction(Model):
    action: Literal["help"]
    question_id: Token


class AnswerAction(Model):
    action: Literal["answer"]
    question_id: Token
    answer: Answer
    active_ms: Annotated[int, Field(ge=0, le=1200000)] = 0


class CopyAction(Model):
    action: Literal["copy"]
    copied_text: Annotated[str, Field(min_length=1, max_length=10000)]


class OptionsAction(Model):
    action: Literal["options"]
    options: Options


class Change(Command):
    operation: Annotated[SimpleAction | HintAction | AnswerAction | CopyAction | OptionsAction, Field(discriminator="action")]


def add_learning(app, library, device):
    engine = Learning(library)

    @app.get("/api/v1/learning/estimates")
    def estimates(request: Request):
        device(request)
        from server.database import database
        from server.study_coach import estimates as calculate
        with database(library.path, snapshot=True) as db:
            return calculate(db)

    @app.get("/api/v1/learning")
    def recent(request: Request):
        device(request)
        return engine.recent()

    @app.post("/api/v1/learning")
    def start(request: Request, body: Start):
        actor = device(request)["account_id"]
        return handled(engine.new, actor, body.envelope(), body.settings.model_dump(mode="json"))

    @app.get("/api/v1/learning/{ident}")
    def view(request: Request, ident: UUID):
        device(request)
        return handled(engine.view, str(ident))

    @app.post("/api/v1/learning/{ident}/action")
    def change(request: Request, ident: UUID, body: Change):
        actor = device(request)["account_id"]
        return handled(engine.change, str(ident), actor, body.envelope(), body.operation.model_dump(mode="json"))

    @app.get("/api/v1/learning/{ident}/audio/{token}")
    def audio(request: Request, ident: UUID, token: Token):
        grant = device(request)
        preferences = library.preferences(grant["session_id"], grant["account_id"])
        try:
            path, mime = engine.audio(str(ident), token, preferences["global"] | preferences["local"])
        except Missing as error:
            raise HTTPException(404, str(error)) from error
        except (OSError, SubprocessError, ValueError) as error:
            raise HTTPException(503, "Dźwięk jest niedostępny.") from error
        return media_response(path, media_type=mime)
