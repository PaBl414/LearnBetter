"""HTTPS upload, review and publication for primary document formats."""

from tempfile import SpooledTemporaryFile
from io import BytesIO
from typing import Annotated, Literal
from urllib.parse import quote
from uuid import UUID

from fastapi import HTTPException, Query, Request, Response
from fastapi.responses import FileResponse
from pydantic import Field, StringConstraints
from starlette.concurrency import run_in_threadpool

from server.assessment import Model
from server.catalog_routes import handled
from server.document_read import DocumentError, MAX_UPLOAD, PART_LENGTH
from server.document_recording import MAX_CHUNK, MAX_CHUNKS, Recordings
from server.library_routes import Command
from server.private_media import PrivateMedia


CardText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
Language = Literal["auto", "pl", "en"]
Rotation = Literal[0, 90, 180, 270]
Percent = Annotated[int, Field(ge=0, le=100)]


class Status(Command):
    action: Literal["cancel", "resume", "publish"]


class Edit(Command):
    text: Annotated[str, Field(max_length=PART_LENGTH)]
    reviewed: bool = False


class Scan(Command):
    language: Language
    rotation: Rotation
    crop: tuple[Percent, Percent, Percent, Percent] | None = None


class RecordingStart(Model):
    extension: Literal["webm", "m4a"]
    language: Language


class RecordingFinish(Model):
    count: Annotated[int, Field(ge=1, le=MAX_CHUNKS)]


class Selection(Model):
    fragment: UUID
    start: Annotated[int, Field(ge=0, le=PART_LENGTH)]
    end: Annotated[int, Field(ge=1, le=PART_LENGTH)]


class Card(Model):
    front: CardText
    back: CardText
    sources: Annotated[list[UUID], Field(min_length=1, max_length=10)]
    selections: Annotated[list[Selection], Field(max_length=2)] = Field(default_factory=list)


class CreateCards(Command):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    cards: Annotated[list[Card], Field(min_length=1, max_length=50)]


def add_documents(app, documents, device):
    recordings = Recordings(documents)

    def can_edit(request):
        return device(request)["role"] == "edit"

    def media_call(method, *args):
        try:
            return handled(method, *args)
        except DocumentError as error:
            raise HTTPException(422, str(error)) from error

    def scan_options(rotation, crop):
        if crop and (min(crop[2:]) < 1 or crop[0] + crop[2] > 100 or crop[1] + crop[3] > 100):
            raise HTTPException(422, "Wycinek musi mieścić się w granicach obrazu.")
        return {"rotation": rotation, "crop": crop}

    @app.get("/api/v1/documents")
    def listing(request: Request):
        return documents.list(can_edit(request))

    @app.post("/api/v1/documents/upload")
    async def upload(request: Request, filename: Annotated[str, Query(min_length=1, max_length=180)],
                     operation_id: UUID, installation_id: UUID, language: Language = "auto"):
        actor = device(request, edit=True)["account_id"]
        if request.headers.get("content-type") != "application/octet-stream":
            raise HTTPException(415, "Wyślij dokument jako strumień bajtów.")
        command = {"operation_id": str(operation_id), "installation_id": str(installation_id), "base_revision": 0}
        with (BytesIO() if documents.private else SpooledTemporaryFile(max_size=1024 * 1024, mode="w+b")) as incoming:
            consumed = 0
            async for chunk in request.stream():
                consumed += len(chunk)
                if consumed > MAX_UPLOAD:
                    raise HTTPException(413, "Dokument przekracza 32 MiB.")
                await run_in_threadpool(incoming.write, chunk)
            incoming.seek(0)
            try:
                return await run_in_threadpool(handled, documents.upload, actor, command, filename, incoming, language)
            except DocumentError as error:
                raise HTTPException(422, str(error)) from error

    @app.get("/api/v1/documents/{ident}")
    def view(request: Request, ident: UUID):
        return handled(documents.view, str(ident), can_edit(request))

    @app.get("/api/v1/documents/{ident}/search")
    def search(request: Request, ident: UUID, q: Annotated[str,Query(max_length=200)], page: Annotated[int,Query(ge=1)]=1):
        return handled(documents.search,str(ident),can_edit(request),q,page)

    @app.get("/api/v1/documents/{ident}/original")
    def original(request: Request, ident: UUID):
        path, filename = handled(documents.original, str(ident), can_edit(request))
        if isinstance(path, PrivateMedia):
            return Response(path.read_bytes(), media_type="application/octet-stream",
                            headers={"Content-Disposition": "attachment; filename*=UTF-8''" + quote(filename, safe="")})
        return FileResponse(path, filename=filename, media_type="application/octet-stream")

    @app.get("/api/v1/documents/{ident}/pages/{index}")
    def page(request: Request, ident: UUID, index: int, original: bool = False,
             rotation: Annotated[int, Query(ge=0, le=270)] | None = None,
             crop: Annotated[str, Query(pattern=r"^\d{1,3}(,\d{1,3}){3}$")] | None = None):
        if rotation not in {None, 0, 90, 180, 270}:
            raise HTTPException(422, "Nieprawidłowy obrót.")
        options = scan_options(rotation or 0, tuple(map(int, crop.split(","))) if crop else None) if rotation is not None or crop else None
        content = media_call(documents.preview, str(ident), index, can_edit(request), options, original)
        return Response(content, media_type="image/png")

    @app.get("/api/v1/documents/{ident}/audio")
    def audio(request: Request, ident: UUID):
        path = media_call(documents.audio_file, str(ident), can_edit(request))
        if isinstance(path, bytes):
            return Response(path, media_type="audio/wav")
        return FileResponse(path, media_type="audio/wav")

    @app.post("/api/v1/documents/{ident}/pages/{index}/scan")
    def scan(request: Request, ident: UUID, index: int, body: Scan):
        actor = device(request, edit=True)["account_id"]
        options = scan_options(body.rotation, body.crop) | {"language": body.language}
        return media_call(documents.scan, actor, body.envelope(), str(ident), index, options)

    @app.post("/api/v1/documents/recordings/{ident}/start")
    def start_recording(request: Request, ident: UUID, body: RecordingStart):
        return media_call(recordings.start, device(request, edit=True)["account_id"], str(ident), body.extension, body.language)

    @app.post("/api/v1/documents/recordings/{ident}/chunks/{sequence}")
    async def append_recording(request: Request, ident: UUID, sequence: int):
        actor = device(request, edit=True)["account_id"]
        if request.headers.get("content-type") != "application/octet-stream":
            raise HTTPException(415, "Wyślij partię jako strumień bajtów.")
        payload = bytearray()
        async for chunk in request.stream():
            if len(payload) + len(chunk) > MAX_CHUNK:
                raise HTTPException(413, "Partia nagrania przekracza 1 MiB.")
            payload.extend(chunk)
        return await run_in_threadpool(media_call, recordings.append, actor, str(ident), sequence, bytes(payload))

    @app.post("/api/v1/documents/recordings/{ident}/finish")
    def finish_recording(request: Request, ident: UUID, body: RecordingFinish):
        return media_call(recordings.finish, device(request, edit=True)["account_id"], str(ident), body.count)

    @app.get("/api/v1/documents/{ident}/fragments/{fragment}")
    def fragment(request: Request, ident: UUID, fragment: UUID):
        return handled(documents.fragment, str(ident), str(fragment), can_edit(request))

    @app.post("/api/v1/documents/{ident}/status")
    def status(request: Request, ident: UUID, body: Status):
        actor = device(request, edit=True)["account_id"]
        return handled(documents.advance, actor, body.envelope(), str(ident), body.action)

    @app.post("/api/v1/documents/{ident}/fragments/{fragment}")
    def edit(request: Request, ident: UUID, fragment: UUID, body: Edit):
        actor = device(request, edit=True)["account_id"]
        return handled(documents.edit, actor, body.envelope(), str(ident), str(fragment), body.text, body.reviewed)

    @app.post("/api/v1/documents/{ident}/cards")
    def cards(request: Request, ident: UUID, body: CreateCards):
        actor = device(request, edit=True)["account_id"]
        return handled(documents.cards, actor, body.envelope(), str(ident), body.title,
                       [item.model_dump(mode="json") for item in body.cards])
