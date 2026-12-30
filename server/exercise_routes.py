"""Exercise preview, session and scoring endpoints."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import Request
from pydantic import Field

from server.assessment import Model, QuestionType
from server.catalog_routes import handled
from server.exercises import Exercises
from server.library_routes import Command


Short = Annotated[str, Field(max_length=4000)]
ChoiceId = Annotated[str, Field(max_length=48)]
Answer = Short | Annotated[list[Short], Field(max_length=16)] | Annotated[dict[ChoiceId, ChoiceId], Field(max_length=6)] | None


class Filters(Model):
    set_id: UUID | None = None
    flashcard_id: UUID | None = None
    folder_id: UUID | None = None
    tag_id: UUID | None = None
    selected: Annotated[list[UUID], Field(max_length=120)] | None = None
    stars: bool = False
    errors: bool = False
    knowledge: Literal["new", "learning", "known"] | None = None


class Settings(Model):
    kind: QuestionType
    filters: Filters = Field(default_factory=Filters)
    direction: Literal["front", "back", "language", "alternating"] = "back"
    language: Literal["pl", "en"] = "pl"
    mode: Literal["literal", "strict", "tolerant", "meaning"] = "strict"
    diacritics: bool = True
    count: Annotated[int, Field(ge=1, le=100)] = 6
    seed: Annotated[int, Field(ge=0, le=2147483647)] = 42
    graded: bool = False


class Start(Command):
    settings: Settings


class ConfusionCard(Model):
    id: UUID
    revision: Annotated[int, Field(ge=1)]


class ConfusionStart(Command):
    set_id: UUID
    direction: Literal["front", "back"]
    cards: Annotated[list[ConfusionCard], Field(min_length=2, max_length=2)]


class Submit(Command):
    question_id: Annotated[str, Field(pattern=r"^q[1-9][0-9]{0,2}$")]
    answer: Answer


class Correction(Command):
    attempt_id: UUID
    undo: bool = False
    decision: bool | None = None
    criteria: Annotated[list[Annotated[int, Field(ge=0, le=11)]], Field(max_length=12)] = Field(default_factory=list)


class Alias(Command):
    attempt_id: UUID


def add_exercises(app, library, device, *, private=False):
    engine = Exercises(library)
    if private:
        from server.contrast_routes import contrast_call
    else:
        contrast_call = handled

    @app.post("/api/v1/exercises/preview")
    def preview(request: Request, body: Settings):
        device(request)
        return handled(engine.preview, body.model_dump(mode="json"))

    @app.post("/api/v1/exercises")
    def start(request: Request, body: Start):
        actor = device(request, edit=body.settings.graded)["session_id"]
        return handled(engine.start, actor, body.envelope(), body.settings.model_dump(mode="json"))

    @app.post("/api/v1/exercises/confusion")
    def confusion(request: Request, body: ConfusionStart):
        actor = device(request)["session_id"]
        return handled(engine.start_confusion, actor, body.envelope(), str(body.set_id), body.direction,
                       [card.model_dump(mode="json") for card in body.cards])

    @app.get("/api/v1/exercises/{ident}")
    def session(request: Request, ident: UUID):
        return contrast_call(engine.view, str(ident), device(request)["session_id"])

    if private:
        @app.post("/api/v1/exercises/{ident}/takeover")
        def takeover(request: Request, ident: UUID, body: Command):
            actor = device(request)["session_id"]
            return contrast_call(engine.takeover, str(ident), actor, body.envelope())

    @app.post("/api/v1/exercises/{ident}/answer")
    def submit(request: Request, ident: UUID, body: Submit):
        actor = device(request)["session_id"]
        return contrast_call(engine.submit, str(ident), body.question_id, actor, body.envelope(), body.answer)

    @app.post("/api/v1/exercises/{ident}/correct")
    def correct(request: Request, ident: UUID, body: Correction):
        grant = device(request)
        return handled(engine.correct, str(ident), str(body.attempt_id), grant["session_id"], body.envelope(),
                       body.decision, body.criteria, grant["role"] == "edit", body.undo)

    @app.post("/api/v1/exercises/{ident}/alias")
    def alias(request: Request, ident: UUID, body: Alias):
        actor = device(request, edit=True)["session_id"]
        return handled(engine.add_alias, str(ident), str(body.attempt_id), actor, body.envelope())

    @app.post("/api/v1/exercises/{ident}/retry")
    def retry(request: Request, ident: UUID, body: Command):
        grant = device(request)
        return handled(engine.retry_errors, str(ident), grant["session_id"], body.envelope(), grant["role"] == "edit")
