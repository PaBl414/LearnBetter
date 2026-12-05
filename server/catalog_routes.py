"""Authenticated endpoints for the catalog."""

from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from fastapi import HTTPException, Query, Request
from pydantic import Field, StringConstraints

from server.catalog import Catalog, fold
from server.database import database
from server.library import Conflict, Missing
from server.library_routes import Command


Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
IDs = Annotated[list[UUID], Field(max_length=100)]


class Create(Command):
    title: Name
    description: Annotated[str, Field(max_length=1000)] = ""
    language: Literal["", "pl", "en"] = ""


class Structure(Command):
    kind: Literal["folder", "course", "tag"]
    name: Name | None = None
    id: UUID | None = None


class Update(Command):
    action: Literal["pin", "unpin", "archive", "unarchive", "trash", "restore", "organize", "delete"]
    folders: IDs | None = None
    tags: IDs | None = None


class Combine(Command):
    ids: IDs
    title: Name
    keep_duplicates: bool = True


class Study(Command):
    ids: IDs
    folder: UUID | None = None
    selected: IDs | None = None


class Stars(Command):
    cards: IDs
    starred: bool


def keys(items):
    return [str(item) for item in items]


def handled(function, *args, **kwargs):
    try:
        return function(*args, **kwargs)
    except Conflict as error:
        raise HTTPException(409, str(error)) from error
    except Missing as error:
        raise HTTPException(404, str(error)) from error


def add_catalog(app, library, device):
    catalog = Catalog(library)

    @app.get("/api/v1/catalog")
    def browse(request: Request, q: Annotated[str, Query(max_length=100)] = "",
               view: Literal["active", "archive", "trash"] = "active", folder: UUID | None = None,
               tag: UUID | None = None, kind: Annotated[str, Query(max_length=24)] = "",
               language: Literal["", "pl", "en"] = "", since: date | None = None,
               progress: Literal["", "started", "new"] = "", sort: Literal["recent", "title", "oldest"] = "recent"):
        device(request, edit=view == "trash")
        return catalog.browse(q, view, str(folder) if folder else "", str(tag) if tag else "", kind,
                              language, since.isoformat() if since else "", progress, sort)

    @app.get("/api/v1/catalog/set/{ident}")
    def detail(request: Request, ident: UUID):
        grant = device(request)
        result = handled(catalog.detail, str(ident), grant["role"] == "edit")
        if result["trashed_at"] is not None and grant["role"] != "edit":
            raise HTTPException(404)
        return result

    @app.post("/api/v1/catalog/create")
    def create(request: Request, body: Create):
        actor = device(request, edit=True)["id"]
        return handled(catalog.create, actor, body.envelope(), body.title, body.description, body.language)

    @app.post("/api/v1/catalog/structure")
    def structure(request: Request, body: Structure):
        actor = device(request, edit=True)["id"]
        if (body.name is None) == (body.id is None):
            raise HTTPException(422, "Wybierz nazwę do utworzenia albo element do usunięcia.")
        return handled(catalog.structure, actor, body.envelope(), body.kind, body.name, str(body.id) if body.id else None)

    @app.post("/api/v1/catalog/set/{ident}")
    def update(request: Request, ident: UUID, body: Update):
        actor = device(request, edit=True)["id"]
        values = {key: keys(value) for key in ("folders", "tags") if (value := getattr(body, key)) is not None}
        return handled(catalog.update, actor, body.envelope(), str(ident), body.action, values)

    @app.get("/api/v1/catalog/duplicates")
    def duplicates(request: Request, ids: Annotated[list[UUID], Query(max_length=100)]):
        device(request, edit=True)
        with database(library.path, snapshot=True) as db:
            cards = handled(catalog._cards, db, keys(ids))
        groups = {}
        for card in cards:
            term = card["front"]
            group = groups.setdefault(fold(term.strip()), {"term": term, "definitions": {}, "count": 0})
            definition = card["back"]
            group["definitions"].setdefault((fold(definition.strip()), card["front_language"], card["back_language"]), definition)
            group["count"] += 1
        return [{**group, "definitions": list(group["definitions"].values())}
                for group in groups.values() if group["count"] > 1]

    @app.post("/api/v1/catalog/combine")
    def combine(request: Request, body: Combine):
        actor = device(request, edit=True)["id"]
        return handled(catalog.combine, actor, body.envelope(), keys(body.ids), body.title, body.keep_duplicates)

    @app.post("/api/v1/catalog/study")
    def start_study(request: Request, body: Study):
        actor = device(request)["id"]
        return handled(catalog.study, actor, body.envelope(), keys(body.ids), str(body.folder) if body.folder else None,
                       keys(body.selected) if body.selected is not None else None)

    @app.get("/api/v1/catalog/study/{ident}")
    def study(request: Request, ident: UUID):
        device(request)
        return handled(catalog.session, str(ident))

    @app.post("/api/v1/catalog/set/{ident}/stars")
    def stars(request: Request, ident: UUID, body: Stars):
        actor = device(request)["id"]
        return handled(catalog.stars, actor, body.envelope(), str(ident), keys(body.cards), body.starred)
