"""Authenticated endpoints for the catalog."""

from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from fastapi import HTTPException, Query, Request
from pydantic import Field, StringConstraints, model_validator

from server.catalog import Catalog, fold
from server.assessment import Model
from server.database import database
from server.library import Conflict, Missing
from server.library_routes import Command
from server.api_errors import api_error
from server.set_reader import SetReader, RowsQuery, SelectionQuery, SetViewChanged, SelectedRowsQuery, SelectionAvailabilityQuery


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


class ViewFilters(Model):
    view: Literal["active", "archive", "trash"] = "active"
    folder: UUID | None = None
    tag: UUID | None = None
    kind: Literal["", "set", "document", "note", "transcript"] = ""
    language: Literal["", "pl", "en"] = ""
    since: date | None = None
    progress: Literal["", "started", "new"] = ""
    sort: Literal["recent", "title", "oldest"] = "recent"


class SaveView(Command):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)] | None = None
    filters: ViewFilters | None = None
    remove: UUID | None = None


class MaterialRevision(Model):
    id: UUID
    revision: Annotated[int, Field(ge=1)]


class BulkTags(Command):
    materials: Annotated[list[MaterialRevision], Field(min_length=1, max_length=100)]
    add: IDs = Field(default_factory=list)
    remove: IDs = Field(default_factory=list)


class Combine(Command):
    ids: IDs
    title: Name
    keep_duplicates: bool = True


class Study(Command):
    ids: IDs
    folder: UUID | None = None
    selected: IDs | None = None
    ordered: bool = False


class Stars(Command):
    cards: IDs
    starred: bool
    expected: Annotated[list[bool], Field(min_length=1, max_length=100)] | None = None

    @model_validator(mode="after")
    def expected_matches_cards(self):
        if self.expected is not None and len(self.expected) != len(self.cards):
            raise ValueError("Provide one expected state for each card.")
        return self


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
    reader = SetReader(library)

    @app.get("/api/v1/catalog/set/{ident}/overview")
    def overview(request: Request, ident: UUID):
        return handled(reader.overview, str(ident), device(request)["role"] == "edit")

    def read_view(request, ident, body, read):
        editor = device(request)["role"] == "edit"
        try:
            return handled_view(read, str(ident), editor, body)
        except SetViewChanged:
            return api_error(409, "set_view_changed")

    def handled_view(read, *args):
        try:
            return read(*args)
        except Missing as error:
            raise HTTPException(404, "Brak dostępnego zestawu.") from error

    @app.post("/api/v1/catalog/set/{ident}/rows")
    def set_rows(request: Request, ident: UUID, body: RowsQuery):
        return read_view(request, ident, body, reader.rows)

    @app.post("/api/v1/catalog/set/{ident}/selection")
    def set_selection(request: Request, ident: UUID, body: SelectionQuery):
        return read_view(request, ident, body, reader.selection)

    @app.post("/api/v1/catalog/set/{ident}/selected-rows")
    def selected_rows(request: Request, ident: UUID, body: SelectedRowsQuery):
        return read_view(request, ident, body, reader.selected_rows)

    @app.post("/api/v1/catalog/set/{ident}/selection-availability")
    def selection_availability(request: Request, ident: UUID, body: SelectionAvailabilityQuery):
        return read_view(request, ident, body, reader.selection_availability)

    @app.post("/api/v1/catalog/set/{ident}/star-states")
    def star_states(request: Request, ident: UUID, body: SelectionAvailabilityQuery):
        return read_view(request, ident, body, reader.star_states)

    @app.get("/api/v1/catalog/set/{ident}/cards/{card_id}")
    def set_card(request: Request, ident: UUID, card_id: UUID):
        return handled(reader.card, str(ident), str(card_id), device(request)["role"] == "edit")

    @app.get("/api/v1/catalog/set/{ident}/fragments")
    def set_fragments(request: Request, ident: UUID, page: Annotated[int, Query(ge=1)] = 1,
                      anchor_id: UUID | None = None):
        return handled(reader.fragments, str(ident), device(request)["role"] == "edit", page,
                       str(anchor_id) if anchor_id else None)

    @app.get("/api/v1/catalog")
    def browse(request: Request, q: Annotated[str, Query(max_length=100)] = "",
               view: Literal["active", "archive", "trash"] = "active", folder: UUID | None = None,
               tag: UUID | None = None, kind: Annotated[str, Query(max_length=24)] = "",
               language: Literal["", "pl", "en"] = "", since: date | None = None,
               progress: Literal["", "started", "new"] = "", sort: Literal["recent", "title", "oldest"] = "recent",
               page: Annotated[int, Query(ge=1)] | None = None):
        device(request, edit=view == "trash")
        return catalog.browse(q, view, str(folder) if folder else "", str(tag) if tag else "", kind,
                              language, since.isoformat() if since else "", progress, sort, page)

    @app.get("/api/v1/catalog/views")
    def views(request: Request):
        device(request)
        return catalog.saved_views()

    @app.post("/api/v1/catalog/views")
    def save_view(request: Request, body: SaveView):
        actor = device(request, edit=True)["account_id"]
        if not ((body.remove and body.name is None and body.filters is None) or
                (not body.remove and body.name and body.filters is not None)):
            raise HTTPException(422, "Wybierz zapis albo usunięcie widoku.")
        return handled(catalog.save_view, actor, body.envelope(), body.name,
                       body.filters.model_dump(mode="json", exclude_none=True) if body.filters else None,
                       str(body.remove) if body.remove else None)

    @app.post("/api/v1/catalog/bulk-tags")
    def bulk_tags(request: Request, body: BulkTags):
        actor = device(request, edit=True)["account_id"]
        return handled(catalog.bulk_tags, actor, body.envelope(),
                       [item.model_dump(mode="json") for item in body.materials], keys(body.add), keys(body.remove))

    @app.get("/api/v1/catalog/cards")
    def card_search(request: Request, q: Annotated[str, Query(max_length=100)] = "",
                    view: Literal["active", "archive", "trash"] = "active", folder: UUID | None = None,
                    tag: UUID | None = None, kind: Annotated[str, Query(max_length=24)] = "",
                    language: Literal["", "pl", "en"] = "", since: date | None = None,
                    progress: Literal["", "started", "new"] = "",
                    card_page: Annotated[int, Query(ge=0, le=100000)] = 0, match: Literal["loose", "literal"] = "loose"):
        device(request, edit=view == "trash")
        return catalog.card_search(q, view, str(folder) if folder else "", str(tag) if tag else "", kind,
                                   language, since.isoformat() if since else "", progress, card_page, match == "literal")

    @app.get("/api/v1/catalog/set/{ident}")
    def detail(request: Request, ident: UUID):
        grant = device(request)
        result = handled(catalog.detail, str(ident), grant["role"] == "edit")
        if result["trashed_at"] is not None and grant["role"] != "edit":
            raise HTTPException(404)
        return result

    @app.post("/api/v1/catalog/create")
    def create(request: Request, body: Create):
        actor = device(request, edit=True)["account_id"]
        return handled(catalog.create, actor, body.envelope(), body.title, body.description, body.language)

    @app.post("/api/v1/catalog/structure")
    def structure(request: Request, body: Structure):
        actor = device(request, edit=True)["account_id"]
        if (body.name is None) == (body.id is None):
            raise HTTPException(422, "Wybierz nazwę do utworzenia albo element do usunięcia.")
        return handled(catalog.structure, actor, body.envelope(), body.kind, body.name, str(body.id) if body.id else None)

    @app.post("/api/v1/catalog/set/{ident}")
    def update(request: Request, ident: UUID, body: Update):
        actor = device(request, edit=True)["account_id"]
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
        actor = device(request, edit=True)["account_id"]
        return handled(catalog.combine, actor, body.envelope(), keys(body.ids), body.title, body.keep_duplicates)

    @app.post("/api/v1/catalog/study")
    def start_study(request: Request, body: Study):
        actor = device(request)["account_id"]
        return handled(catalog.study, actor, body.envelope(), keys(body.ids), str(body.folder) if body.folder else None,
                       keys(body.selected) if body.selected is not None else None, body.ordered)

    @app.get("/api/v1/catalog/study/{ident}")
    def study(request: Request, ident: UUID):
        device(request)
        return handled(catalog.session, str(ident))

    @app.post("/api/v1/catalog/set/{ident}/stars")
    def stars(request: Request, ident: UUID, body: Stars):
        actor = device(request)["account_id"]
        return handled(catalog.stars, actor, body.envelope(), str(ident), keys(body.cards), body.starred, body.expected)
