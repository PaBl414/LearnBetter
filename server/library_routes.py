"""Versioned library routes for the working interface."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from server.library import DEVICE_FIELDS, Conflict, Missing


Percent = Annotated[int, Field(ge=0, le=100)]
ShortName = Annotated[str, Field(max_length=80)]


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid")
    operation_id: UUID
    installation_id: UUID
    base_revision: Annotated[int, Field(ge=0)]

    def envelope(self):
        return self.model_dump(mode="json", include={"operation_id", "installation_id", "base_revision"})


class Preferences(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    theme: Literal["system", "light", "dark"] | None = None
    language: Literal["pl", "en"] | None = None
    text_size: Literal[100, 110, 125, 150, 175, 200] | None = None
    letter_spacing: Literal[0, 2, 4, 6] | None = None
    line_spacing: Literal[150, 175, 200] | None = None
    reduce_motion: bool | None = None
    high_contrast: bool | None = None
    hide_time: bool | None = None
    hide_streak: bool | None = None
    volume: Percent | None = None
    front_voice: ShortName | None = None
    back_voice: ShortName | None = None
    front_speed: Literal[75, 100, 125, 150] | None = None
    back_speed: Literal[75, 100, 125, 150] | None = None
    letter_shortcuts: bool | None = None


class PreferenceCommand(Command):
    values: Preferences


class ReadCommand(Command):
    ids: Annotated[list[UUID], Field(max_length=100)]


def add_library_routes(app, library, device):
    @app.get("/api/v1/library")
    def materials(request: Request):
        device(request)
        return library.materials()

    @app.get("/api/v1/library/{material_id}")
    def material(request: Request, material_id: UUID):
        device(request)
        try:
            return library.material(str(material_id))
        except Missing as error:
            raise HTTPException(404, str(error)) from error

    @app.post("/api/v1/demo")
    def demo(request: Request, command: Command):
        grant = device(request, edit=True)
        try:
            return library.seed_demo(grant["id"], command.envelope())
        except Conflict as error:
            raise HTTPException(409, str(error)) from error

    @app.get("/api/v1/preferences")
    def preferences(request: Request):
        grant = device(request)
        return {
            **library.preferences(grant["id"]), "role": grant["role"], "installation_id": library.installation_id,
        }

    @app.post("/api/v1/preferences/{scope}")
    def save_preferences(request: Request, scope: Literal["global", "local"], command: PreferenceCommand):
        grant = device(request, edit=scope == "global")
        values = command.values.model_dump(exclude_unset=True)
        if scope == "local" and not values.keys() <= DEVICE_FIELDS:
            raise HTTPException(422, "To ustawienie obowiązuje globalnie.")
        try:
            result = library.set_preferences(grant["id"], command.envelope(), scope, values)
        except Conflict as error:
            raise HTTPException(409, str(error)) from error
        return {**result, "role": grant["role"], "installation_id": library.installation_id}

    @app.get("/api/v1/notifications")
    def notifications(request: Request):
        return library.notifications(device(request)["id"])

    @app.post("/api/v1/notifications/read")
    def read_notifications(request: Request, command: ReadCommand):
        grant = device(request)
        try:
            return library.read_notifications(grant["id"], command.envelope(), [str(item) for item in command.ids])
        except Conflict as error:
            raise HTTPException(409, str(error)) from error

    @app.get("/api/v1/changes")
    def changes(request: Request, after: Annotated[int, Field(ge=0)] = 0):
        device(request)
        return library.changes(after)
