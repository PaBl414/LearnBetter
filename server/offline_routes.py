"""Offline bundles and synchronization for trusted paired devices."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import Field, StringConstraints, model_validator

from server.assessment import Model
from server.catalog_routes import handled
from server.library_routes import Command
from server.room_routes import AnswerValue


class Download(Command):
    material: UUID


class EditDraft(Model):
    front: Annotated[str, Field(max_length=4000)]
    back: Annotated[str, Field(max_length=4000)]


class Event(Model):
    id: UUID
    sequence: Annotated[int, Field(ge=1)]
    elapsed: Annotated[int, Field(ge=0, le=366*86400)]
    kind: Literal["answer", "rating", "draft", "game"]
    card: UUID | None = None
    rating: Annotated[int, Field(ge=1, le=4)] | None = None
    question: Annotated[str, Field(max_length=40)] | None = None
    answer: AnswerValue | None = None
    draft: EditDraft | None = None
    game: Literal["pairs", "orbit", "blocks", "gems"] | None = None
    points: Annotated[int, Field(ge=0)] | None = None

    @model_validator(mode="after")
    def fields(self):
        required = {"answer": ("question",), "rating": ("card", "rating"), "draft": ("card", "draft"), "game": ("game", "points")}
        if any(getattr(self, name) is None for name in required[self.kind]):
            raise ValueError("Brak danych próby.")
        return self


class Sync(Model):
    generation: UUID
    events: Annotated[list[Event], Field(max_length=30)]


class Resolve(Model):
    decision: Literal["online", "offline"]


def add_offline(app, engine, device, root):
    @app.get("/offline")
    def shell():
        return FileResponse(root / "web/dist/index.html")

    @app.get("/offline-worker.js")
    def worker():
        return FileResponse(root / "web/public/offline-worker.js", media_type="application/javascript",
                            headers={"Service-Worker-Allowed": "/"})

    @app.get("/offline.webmanifest")
    def manifest():
        return FileResponse(root / "web/public/offline.webmanifest", media_type="application/manifest+json")

    @app.get("/offline-icon-{size}.png")
    def icon(size: int):
        if size not in (192, 512):
            raise HTTPException(404)
        return FileResponse(root / f"web/public/offline-icon-{size}.png")

    @app.get("/offline-assets")
    def assets():
        return ["/ui-assets/" + path.name for path in sorted((root / "web/dist/ui-assets").iterdir()) if path.is_file()]

    @app.post("/api/v1/offline")
    def download(request: Request, body: Download):
        return handled(engine.download, device(request, edit=True)["id"], body.envelope(), str(body.material))

    @app.get("/api/v1/offline/{ident}")
    def bundle(request: Request, ident: UUID):
        return handled(engine.descriptor, device(request, edit=True)["id"], str(ident))

    @app.get("/api/v1/offline/{ident}/check")
    def handshake(request: Request, ident: UUID):
        return handled(engine.handshake, device(request, edit=True)["id"], str(ident))

    @app.post("/api/v1/offline/{ident}/sync")
    def sync(request: Request, ident: UUID, body: Sync):
        return handled(engine.sync, device(request, edit=True)["id"], str(ident), str(body.generation),
                       [item.model_dump(mode="json") for item in body.events])

    @app.post("/api/v1/offline/{ident}/resolve/{event}")
    def resolve(request: Request, ident: UUID, event: UUID, body: Resolve):
        return handled(engine.resolve, device(request, edit=True)["id"], str(ident), str(event), body.decision)

    @app.get("/api/v1/offline/{ident}/media/{key}")
    def media(request: Request, ident: UUID, key: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]):
        path = handled(engine.attachment, device(request, edit=True)["id"], str(ident), key)
        if not path.is_file():
            raise HTTPException(404)
        return FileResponse(path, media_type="application/octet-stream")
