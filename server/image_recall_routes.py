"""Private image recall API. Preview and session views are read-only."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import Request
from pydantic import Field, model_validator

from server.api_errors import api_error
from server.catalog_routes import handled
from server.editor import Digest, Model, Side
from server.image_recall import ImageRecall, ImageRecallChanged
from server.library_routes import Command


class Setup(Model):
    card_id: UUID
    side: Side
    mode: Literal["name", "locate", "description"]
    frame: Literal["crop", "full"] = "crop"
    selection: Literal["all", "difficult"] = "all"
    region_ids: Annotated[list[UUID], Field(min_length=1, max_length=80)] | None = None
    count: Literal[5, 10, 20] | None = None
    diacritics: bool = True

    @model_validator(mode="after")
    def distinct_ids(self):
        if self.region_ids is not None and len(set(self.region_ids)) != len(self.region_ids):
            raise ValueError("Choose distinct regions.")
        return self


class Start(Command, Setup):
    token: Digest

    def spec(self):
        return self.model_dump(mode="json", include=set(Setup.model_fields))


class Answer(Command):
    step: Annotated[int, Field(ge=1, le=160)]
    text: Annotated[str, Field(min_length=1, max_length=512)] | None = None
    choice: UUID | None = None
    forgot: bool = False

    @model_validator(mode="after")
    def one_answer(self):
        if sum((bool(self.text and self.text.strip()), self.choice is not None, self.forgot)) != 1:
            raise ValueError("Supply one answer.")
        return self


def recall_call(function, *args):
    def call():
        try:
            result = function(*args)
        except ImageRecallChanged:
            return api_error(409, "image_recall_changed")
        if result.get("stale") is True:
            return api_error(409, "image_recall_stale")
        return result

    return handled(call)


def add_image_recall(app, library, device):
    recall = ImageRecall(library)

    @app.get("/api/v1/image-recall/cards/{card_id}/{side}")
    def card(request: Request, card_id: UUID, side: Side):
        device(request)
        return recall_call(recall.card_summary, str(card_id), side)

    @app.post("/api/v1/image-recall/preview")
    def preview(request: Request, body: Setup):
        device(request)
        return recall_call(recall.preview, body.model_dump(mode="json"))

    @app.post("/api/v1/image-recall/start")
    def start(request: Request, body: Start):
        grant = device(request)
        return recall_call(recall.start, grant["session_id"], body.envelope(), body.spec(), body.token)

    @app.get("/api/v1/image-recall/sessions/{ident}")
    def session(request: Request, ident: UUID):
        return recall_call(recall.view, str(ident), device(request)["session_id"])

    @app.post("/api/v1/image-recall/sessions/{ident}/answer")
    def answer(request: Request, ident: UUID, body: Answer):
        data = body.model_dump(mode="json", include={"step", "text", "choice", "forgot"})
        return recall_call(recall.change, str(ident), device(request)["session_id"], body.envelope(), "answer", data)

    @app.post("/api/v1/image-recall/sessions/{ident}/{action}")
    def action(request: Request, ident: UUID, body: Command,
               action: Literal["hint", "next", "finish", "takeover"]):
        return recall_call(recall.change, str(ident), device(request)["session_id"], body.envelope(), action, {})
