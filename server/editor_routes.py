"""Authorized editor, import and multimedia endpoints."""

from base64 import b64decode
from binascii import Error as Base64Error
import csv
from io import StringIO
from subprocess import SubprocessError
from typing import Annotated, Literal
from uuid import UUID, uuid4
from zipfile import BadZipFile

from fastapi import HTTPException, Request
from fastapi.responses import Response
from openpyxl.utils.exceptions import InvalidFileException
from pydantic import Field, StringConstraints

from server.private_media import media_response
from server.api_errors import api_error
from server.catalog import Catalog
from server.catalog_routes import handled
from server.editor import Digest, Editor, EditorRevisionConflict, Model, SetDraft, completed, media_refs
from server.library import Conflict, Missing
from server.library_routes import Command
from server.media import Media
from server.database import QuotaExceeded, database
from server.transfer import MAX_ROWS, preview, preview_numbered_list, read_set, set_export, text_export


class Save(Command):
    draft: SetDraft


class Import(Model):
    kind: Literal["text", "xlsx", "lbset"]
    content: str
    profile: Literal["columns", "numbered"] = "columns"
    delimiter: Literal["auto"] | Annotated[str, Field(min_length=1, max_length=1)] = "\t"
    records: Annotated[str, Field(max_length=8)] | None = None
    encoding: Literal["utf-8-sig", "cp1250", "utf-16", "iso8859-2"] = "utf-8-sig"
    sheet: Annotated[str, Field(max_length=100)] | None = None
    front: Annotated[int, Field(ge=0, le=255)] = 0
    back: Annotated[int, Field(ge=0, le=255)] = 1
    header: bool = False
    apply: bool = False
    scan_library: bool = False
    selected_rows: Annotated[list[Annotated[int, Field(ge=0, lt=5000)]], Field(max_length=5000)] | None = None


class TextImport(Model):
    text: Annotated[str, Field(max_length=1_000_000)]
    delimiter: Literal["auto", "|", "\t", ";", ","] = "auto"


class CreateTextImport(Command, TextImport):
    title: Annotated[str, StringConstraints(min_length=1, max_length=120, strip_whitespace=True)]


def text_import(body):
    if sum(bool(line.strip()) for line in StringIO(body.text, newline="")) > MAX_ROWS:
        return [], [{"kind": "too_many"}], {"sample":[], "sample_total":0, "needs_delimiter":False, "delimiter":None}
    result = preview_numbered_list(body.text, body.delimiter, False, allow_blank_lines=True)
    issues = result["issues"]
    rejected = {issue["line"] for issue in issues if issue["kind"] != "duplicate"}
    rows = [row for row in result["rows"] if row["line"] not in rejected]
    return rows, issues, {"sample":result["rows"][:5], "sample_total":len(result["rows"]),
                          "needs_delimiter":result.get("needs_delimiter", False), "delimiter":result.get("delimiter")}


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


def estimate_rows(rows):
    # Approximation includes IDs, row metadata and the draft position entry.
    return sum(120 + len(row["front"].encode()) + len(row["back"].encode()) for row in rows)


def add_editor(app, library, device):
    editor, media, catalog = Editor(library), Media(library), Catalog(library)

    @app.post("/api/v1/editor/import-text/preview")
    def preview_text_import(request: Request, body: TextImport):
        device(request, edit=True)
        rows, issues, details = text_import(body)
        return {"count": len(rows), "rows": rows[:10], "issues": issues, **details}

    @app.post("/api/v1/editor/import-text/create")
    def create_text_import(request: Request, body: CreateTextImport):
        actor = device(request, edit=True)["account_id"]
        rows, issues, details = text_import(body)
        if not rows or issues or details["needs_delimiter"]:
            raise HTTPException(422, "Popraw tekst importu.")
        return handled(editor.create_import, actor, body.envelope(), body.title, rows)

    @app.get("/api/v1/editor/{ident}")
    def editor_state(request: Request, ident: UUID):
        device(request, edit=True)
        return handled(editor.read, str(ident))

    @app.post("/api/v1/editor/{ident}")
    def editor_save(request: Request, ident: UUID, body: Save):
        actor = device(request, edit=True)["account_id"]
        try:
            return editor.save(str(ident), actor, body.envelope(), body.draft.model_dump(mode="json"))
        except EditorRevisionConflict:
            return api_error(409, "editor_revision")
        except Conflict as error:
            raise HTTPException(409, str(error)) from error
        except Missing as error:
            raise HTTPException(404, str(error)) from error

    @app.post("/api/v1/editor/{ident}/import")
    def editor_import(request: Request, ident: UUID, body: Import):
        device(request, edit=True)
        handled(editor.read, str(ident))
        try:
            raw = b64decode(body.content, validate=True)
            if body.kind == "lbset":
                content, attachments = read_set(raw)
                if body.apply:
                    if body.selected_rows is not None:
                        if any(index >= len(content["rows"]) for index in body.selected_rows):
                            raise ValueError("Wybrano fiszkę spoza podglądu.")
                        selected = {digest for index in body.selected_rows
                                    for _, _, digest in media_refs(content["rows"][index])}
                        attachments = {digest: value for digest, value in attachments.items() if digest in selected}
                    handled(media.upload_bundle, str(ident), attachments)
                for row in content["rows"]:
                    row["id"] = str(uuid4())
                with database(library.path) as db:
                    known = {row[0] for row in db.execute("SELECT digest FROM quota_ref")} if library.media_secret else set()
                result = {"set": content, "media_count": len(attachments),
                        "estimated_bytes": sum(len(blob) for digest, (_, blob) in attachments.items()
                                               if digest not in known)
                        + estimate_rows(content["rows"])}
                rows = content["rows"]
            else:
                options = body.model_dump(exclude={"kind", "content", "apply", "scan_library", "selected_rows"})
                result = preview(raw, body.kind, **options)
                rows = result["rows"]
                result["estimated_bytes"] = estimate_rows(rows)
            if body.scan_library and not body.apply:
                result["library_matches"] = catalog.import_matches(str(ident), rows)
            return result
        except QuotaExceeded:
            raise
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
        except QuotaExceeded:
            raise
        except (ValueError, Base64Error) as error:
            raise HTTPException(422, str(error)) from error

    @app.post("/api/v1/editor/{ident}/reuse")
    def reuse_media(request: Request, ident: UUID, body: Reuse):
        device(request, edit=True)
        try:
            path, _ = handled(media.access, body.digest, True)
            return {"digest": handled(media.upload, str(ident), path.read_bytes(), body.kind)}
        except QuotaExceeded:
            raise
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
        try:
            path = media.speech(body.text, body.language, body.voice, body.speed)
        except Missing as error:
            raise HTTPException(404, str(error)) from error
        except (OSError, SubprocessError) as error:
            raise HTTPException(503, "Synteza głosu jest niedostępna.") from error
        return media_response(path, media_type="audio/wav")
