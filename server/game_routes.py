"""Authenticated access to individual game sessions."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import Request
from pydantic import Field, model_validator

from server.assessment import Model
from server.catalog_routes import handled
from server.game_rules import CELLS
from server.games import Games
from server.library_routes import Command


Game = Literal["pairs", "orbit", "blocks", "gems"]
Cell = Annotated[int, Field(ge=0, lt=CELLS)]
Target = Annotated[int, Field(ge=0, le=3)]


class Settings(Model):
    game: Game
    set_id: UUID
    direction: Literal["front", "back"] = "front"
    stars: bool = False
    static: bool = False
    ranked: bool = False
    sound: bool = False
    quiz: Literal["choice", "written"] = "choice"
    block_mode: Literal["classic", "gentle", "challenges", "daily"] = "classic"
    orbit_mode: Literal["timed", "training"] = "timed"
    orbit_pace: Literal["free", "adaptive"] = "free"
    pair_training: bool = False
    pairs: Annotated[int, Field(ge=2, le=6)] = 6
    seed: Annotated[int, Field(ge=0, le=2147483647)] = 42


class Start(Command):
    settings: Settings


class Simple(Model):
    action: Literal["pause", "conceal", "resume", "takeover", "restart", "next", "retry_challenge", "block_hint"]


class Connect(Model):
    action: Literal["pair", "swap"]
    first: Cell
    second: Cell


class Place(Model):
    action: Literal["place"]
    piece: Annotated[int, Field(ge=0, le=2)]
    cell: Cell


class Pick(Model):
    action: Literal["pick"]
    target: Target


class Answer(Model):
    action: Literal["answer"]
    target: Target | None = None
    text: Annotated[str, Field(max_length=4000)] | None = None

    @model_validator(mode="after")
    def one_value(self):
        if self.target is not None and self.text is not None:
            raise ValueError("Choose one answer format.")
        return self


class Change(Command):
    operation: Annotated[Simple | Connect | Place | Pick | Answer, Field(discriminator="action")]


def add_games(app, library, device):
    engine = Games(library)

    @app.get("/api/v1/games")
    def recent(request: Request):
        device(request)
        return engine.recent()

    @app.post("/api/v1/games")
    def new(request: Request, body: Start):
        actor = device(request)["session_id"]
        options = body.settings.model_dump(mode="json", exclude={"orbit_mode"} if body.settings.orbit_mode == "timed" else None)
        return handled(engine.start, actor, body.envelope(), options)

    @app.get("/api/v1/games/{ident}")
    def view(request: Request, ident: UUID):
        return handled(engine.view, str(ident), device(request)["session_id"])

    @app.post("/api/v1/games/{ident}/action")
    def action(request: Request, ident: UUID, body: Change):
        actor = device(request)["session_id"]
        return handled(engine.change, str(ident), actor, body.envelope(), body.operation.model_dump(mode="json"))
