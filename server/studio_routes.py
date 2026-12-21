"""Paired-device endpoints for the assistant and content studio."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import Field, StringConstraints

from server.ai_runtime import AIError, status
from server.ai_sources import sources
from server.catalog_routes import handled
from server.library_routes import Command
from server.private_media import PrivateMedia
from fastapi.responses import Response
from server.studio_content import CardDraft, Short
from server.studio_starter import starter

Kind = Literal["guide", "bank", "podcast", "solution"]
Action = Literal["explain", "example", "hints", "recommend", "quiz", "image",
                 "definitions", "translations", "synonyms", "distractors"]
MaterialIds = Annotated[list[UUID], Field(max_length=60)]
Prompt = Annotated[str, StringConstraints(strip_whitespace=True, max_length=1500)]
AnswerText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]


class Job(Command):
    kind: Literal["assistant", "review", "guide", "bank", "podcast", "solution", "regenerate", "render"]
    action: Action = "explain"
    prompt: Prompt = ""
    title: Annotated[str, StringConstraints(strip_whitespace=True, max_length=160)] = ""
    sources: MaterialIds = Field(default_factory=list)
    thread: UUID | None = None
    whole: bool = False
    general: bool = False
    page: Annotated[int, Field(ge=0, lt=1500)] = 0
    item: UUID | None = None
    index: Annotated[int, Field(ge=0, lt=120)] = 0
    revision: Annotated[int, Field(ge=0)] = 0
    count: Annotated[int, Field(ge=1, le=50)] = 6
    minutes: Annotated[int, Field(ge=1, le=480)] = 10
    difficulty: Literal["basic", "medium", "advanced"] = "medium"
    question_types: Annotated[list[Literal["open", "written", "choice"]], Field(min_length=1, max_length=3)] = Field(
        default_factory=lambda: ["open", "written", "choice"])
    hidden: bool = True
    given: AnswerText | None = None
    sample: AnswerText | None = None
    criteria: Annotated[list[Annotated[str, Field(min_length=1, max_length=512)]], Field(max_length=12)] = Field(
        default_factory=list)


class JobChange(Command):
    action: Literal["cancel", "delete"]


class Item(Command):
    kind: Kind
    title: Short
    body: dict
    sources: MaterialIds = Field(default_factory=list)


class Cards(Command):
    title: Short
    cards: Annotated[list[CardDraft], Field(min_length=1, max_length=50)]
    sources: MaterialIds = Field(default_factory=list)
    item: UUID | None = None
    job: UUID | None = None


def add_studio(app, studio, device):
    def checked(method, *args):
        try:
            return handled(method, *args)
        except AIError as error:
            raise HTTPException(422, str(error)) from error

    @app.get("/api/v1/studio")
    def jobs(request: Request):
        grant=device(request);actor=grant["account_id"]
        return {"models": status(), "jobs": studio.jobs(actor,grant["role"]=="edit"), "items": studio.items(actor)}

    @app.get("/api/v1/studio/starter")
    def solutions(request: Request):
        device(request)
        return starter()

    @app.get("/api/v1/studio/sources/{ident}")
    def excerpts(request: Request, ident: UUID):
        grant = device(request)
        return checked(sources, studio.library, [str(ident)], grant["role"] == "edit")

    @app.post("/api/v1/studio/jobs")
    def submit(request: Request, body: Job):
        grant = device(request, edit=body.kind not in {"assistant", "review"})
        if body.kind == "assistant" and not body.prompt:
            raise HTTPException(422, "Wpisz pytanie do asystenta.")
        if body.kind == "review" and (not body.given or not body.sample or not body.criteria):
            raise HTTPException(422, "Podaj odpowiedź, wzorzec i kryteria.")
        if body.kind in {"render", "regenerate"} and not body.item:
            raise HTTPException(422, "Wybierz zapisany materiał.")
        if body.kind in {"guide", "bank", "podcast", "solution"} and (not body.sources or body.whole):
            raise HTTPException(422, "Wybierz źródła materiału.")
        if body.kind == "podcast" and body.minutes not in {5, 10, 20}:
            raise HTTPException(422, "Wybierz podcast 5, 10 lub 20 minut.")
        values = body.model_dump(mode="json", exclude={"kind", "operation_id", "installation_id", "base_revision"})
        values["sources"] = list(dict.fromkeys(values["sources"]))
        return checked(studio.submit, grant["account_id"], body.envelope(), body.kind, values, grant["role"] == "edit")

    @app.post("/api/v1/studio/jobs/{ident}")
    def change(request: Request, ident: UUID, body: JobChange):
        return checked(studio.change_job, device(request)["account_id"], body.envelope(), str(ident), body.action)

    @app.get("/api/v1/studio/items/{ident}")
    def item(request: Request, ident: UUID):
        grant = device(request)
        return checked(studio.item, grant["account_id"], str(ident), grant["role"] == "edit")

    @app.post("/api/v1/studio/items")
    @app.post("/api/v1/studio/items/{ident}")
    def save(request: Request, body: Item, ident: UUID | None = None):
        actor = device(request, edit=True)["account_id"]
        return checked(studio.save, actor, body.envelope(), body.kind, body.title, body.body, str(ident) if ident else None,
                       list(dict.fromkeys(map(str, body.sources))))

    @app.get("/api/v1/studio/items/{ident}/audio")
    def audio(request: Request, ident: UUID, download: bool = False):
        path = checked(studio.audio, device(request)["account_id"], str(ident))
        if isinstance(path, PrivateMedia):
            headers = {"Content-Disposition": 'attachment; filename="LernBetter-podcast.wav"'} if download else None
            return Response(path.read_bytes(), media_type="audio/wav", headers=headers)
        return FileResponse(path, media_type="audio/wav", filename="LernBetter-podcast.wav" if download else None)

    @app.post("/api/v1/studio/items/{ident}/exam")
    def exam(request: Request, ident: UUID, body: Command):
        return checked(studio.start_exam, device(request)["account_id"], body.envelope(), str(ident))

    @app.post("/api/v1/studio/cards")
    def cards(request: Request, body: Cards):
        grant = device(request, edit=True)
        return checked(studio.cards, grant["account_id"], body.envelope(), body.title,
                       [card.model_dump() for card in body.cards], list(dict.fromkeys(map(str, body.sources))), True,
                       str(body.item) if body.item else None, str(body.job) if body.job else None)
