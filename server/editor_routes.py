"""Authorized editor, import and multimedia endpoints."""

from base64 import b64decode
from binascii import Error as Base64Error
import csv
from subprocess import SubprocessError
from typing import Annotated, Literal
from uuid import UUID, uuid4
from zipfile import BadZipFile

from fastapi import HTTPException, Request
from fastapi.responses import FileResponse, Response
from openpyxl.utils.exceptions import InvalidFileException
from pydantic import Field

from server.private_media import media_response
from server.catalog_routes import handled
from server.editor import Digest, Editor, Model, SetDraft, completed
from server.library import Missing
from server.library_routes import Command
from server.media import Media
from server.transfer import preview, read_set, set_export, text_export


class Save(Command):
    draft: SetDraft


class Import(Model):
    kind: Literal["text", "xlsx", "lbset"]
    content: str
    delimiter: Annotated[str, Field(min_length=1, max_length=1)] = "\t"
    records: Annotated[str, Field(max_length=8)] | None = None
    encoding: Literal["utf-8-sig", "cp1250", "utf-16", "iso8859-2"] = "utf-8-sig"
    sheet: Annotated[str, Field(max_length=100)] | None = None
    front: Annotated[int, Field(ge=0, le=255)] = 0
    back: Annotated[int, Field(ge=0, le=255)] = 1
    header: bool = False
    apply: bool = False


class Upload(Model):
    kind: Literal["image", "audio"]
    content: str


class Reuse(Model):
    kind: Literal["image", "audio"]
    digest: Digest


class Speech(Model):
    text: Annotated[str, Field(min_length=1, max_length=4000)]
    language: Literal["pl", "en"]
    voice: Annotated[str, Field(max_length=80)] = ""
    speed: Literal[75, 100, 125, 150] = 100


def add_editor(app, library, device):
    editor, media = Editor(library), Media(library)

    @app.get("/api/v1/editor/{ident}")
    def editor_state(request: Request, ident: UUID):
        device(request, edit=True)
        return handled(editor.read, str(ident))

    @app.post("/api/v1/editor/{ident}")
    def editor_save(request: Request, ident: UUID, body: Save):
        actor = device(request, edit=True)["id"]
        return handled(editor.save, str(ident), actor, body.envelope(), body.draft.model_dump(mode="json"))

    @app.post("/api/v1/editor/{ident}/import")
    def editor_import(request: Request, ident: UUID, body: Import):
        device(request, edit=True)
        handled(editor.read, str(ident))
        try:
            raw = b64decode(body.content, validate=True)
            if body.kind == "lbset":
                content, attachments = read_set(raw)
                if body.apply:
                    for kind, blob in attachments.values():
                        handled(media.upload, str(ident), blob, kind)
                for row in content["rows"]:
                    row["id"] = str(uuid4())
                return {"set": content, "media_count": len(attachments)}
            options = body.model_dump(exclude={"kind", "content", "apply"})
            return preview(raw, body.kind, **options)
        except (ValueError, KeyError, TypeError, BadZipFile, InvalidFileException, csv.Error, Base64Error) as error:
            raise HTTPException(422, "Nie udało się odczytać importu. " + str(error)) from error

    @app.get("/api/v1/editor/{ident}/export/{kind}")
    def editor_export(request: Request, ident: UUID, kind: Literal["csv", "tsv", "lbset"]):
        grant = device(request)
        content = handled(editor.read, str(ident))
        if grant["role"] != "edit":
            content["rows"] = [row for row in content["rows"] if completed(row)]
        try:
            blob = set_export(library, content) if kind == "lbset" else text_export(content["rows"], "," if kind == "csv" else "\t")
        except (OSError, ValueError) as error:
            raise HTTPException(422, "Nie udało się przygotować eksportu.") from error
        return Response(blob, media_type="application/octet-stream", headers={
            "Content-Disposition": f'attachment; filename="LernBetter-{ident}.{kind}"'})

    @app.post("/api/v1/editor/{ident}/media")
    def upload_media(request: Request, ident: UUID, body: Upload):
        device(request, edit=True)
        try:
            return {"digest": handled(media.upload, str(ident), b64decode(body.content, validate=True), body.kind)}
        except (ValueError, Base64Error) as error:
            raise HTTPException(422, str(error)) from error

    @app.post("/api/v1/editor/{ident}/reuse")
    def reuse_media(request: Request, ident: UUID, body: Reuse):
        device(request, edit=True)
        try:
            path, _ = handled(media.access, body.digest, True)
            return {"digest": handled(media.upload, str(ident), path.read_bytes(), body.kind)}
        except (OSError, ValueError) as error:
            raise HTTPException(422, "Nie można użyć załącznika.") from error

    @app.get("/api/v1/media/gallery/{kind}")
    def gallery(request: Request, kind: Literal["image", "audio"]):
        device(request, edit=True)
        return media.gallery(kind)

    @app.get("/api/v1/media/blob/{digest}")
    def blob(request: Request, digest: Digest):
        grant = device(request)
        try:
            path, mime = handled(media.access, digest, grant["role"] == "edit")
        except (OSError, ValueError) as error:
            raise HTTPException(404) from error
        return media_response(path, media_type=mime)

    @app.get("/api/v1/media/voices")
    def voices(request: Request):
        device(request)
        return {code: list(media.voices(code)) for code in ("pl", "en")}

    @app.post("/api/v1/media/speech")
    def speech(request: Request, body: Speech):
        device(request)
        if library.media_secret:
            raise HTTPException(503, "Synteza głosu jest niedostępna w trybie kont.")
        try:
            path = media.speech(body.text, body.language, body.voice, body.speed)
        except Missing as error:
            raise HTTPException(404, str(error)) from error
        except (OSError, SubprocessError) as error:
            raise HTTPException(503, "Synteza głosu jest niedostępna.") from error
        return FileResponse(path, media_type="audio/wav")
