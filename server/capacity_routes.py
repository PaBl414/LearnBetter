"""Private-account endpoints for the shared weekly study budget."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import Request, Response
from pydantic import Field, StrictBool

from server.api_errors import api_error
from server.assessment import Model
from server.catalog_routes import handled
from server.library_routes import Command
from server.study_capacity import (
    MAX_DAY_CHANGES, CapacityCalendarError, CapacityChanged, DayMinutes, StudyCapacity, WeekMinutes,
)


LocalDay = Annotated[str, Field(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")]


class DayChange(Model):
    day: LocalDay
    minutes: DayMinutes | None


class GoalRule(Model):
    goal_id: UUID
    last_day_allowed: StrictBool


class GoalEdit(Model):
    goal_id: UUID
    goal_revision: Annotated[int, Field(strict=True, ge=1)]
    deadline: LocalDay
    minutes: Annotated[int, Field(strict=True, ge=1, le=720)]


class ProfileInput(Model):
    enabled: StrictBool
    minutes: WeekMinutes
    day_changes: Annotated[list[DayChange], Field(max_length=MAX_DAY_CHANGES)] = Field(default_factory=list)
    goal_rule: GoalRule | None = None
    goal_edit: GoalEdit | None = None
    remaining_minutes: DayMinutes | None = None
    combined_reminder: StrictBool | None = None

    def changes(self):
        days = [item.model_dump(mode="json") for item in self.day_changes]
        return sorted(days, key=lambda item: item["day"]), self.goal_rule.model_dump(mode="json") if self.goal_rule else None

    def options(self):
        return self.model_dump(mode="json", include={"goal_edit", "remaining_minutes", "combined_reminder"}, exclude_none=True)


class ProfilePreview(ProfileInput):
    base_revision: Annotated[int, Field(strict=True, ge=0)]


class ProfileSave(ProfilePreview, Command):
    token: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]


class StartBlock(Command):
    day: LocalDay
    block_id: Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]
    token: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]


def capacity_call(function, *args, **kwargs):
    def call():
        try:
            return function(*args, **kwargs)
        except CapacityChanged as error:
            return api_error(409, "capacity_changed", revision=error.revision)
        except CapacityCalendarError as error:
            return api_error(422, error.code)
    return handled(call)


def add_capacity(app, library, device):
    capacity = StudyCapacity(library)
    path = "/api/v1/progress/capacity"

    @app.get(path)
    def profile(request: Request):
        device(request)
        return capacity.calendar()

    @app.post(path + "/preview")
    def preview(request: Request, body: ProfilePreview):
        device(request)
        return capacity_call(capacity.preview, body.base_revision, body.enabled, body.minutes, *body.changes(), **body.options())

    @app.post(path)
    def save(request: Request, body: ProfileSave):
        actor = device(request)["account_id"]
        return capacity_call(capacity.save, actor, body.envelope(), body.enabled, body.minutes, body.token,
                             *body.changes(), **body.options())

    @app.post(path + "/start")
    def start(request: Request, body: StartBlock):
        actor = device(request)["account_id"]
        return capacity_call(capacity.start, actor, body.envelope(), body.day, body.block_id, body.token)

    @app.get(path + "/calendar.ics")
    def calendar(request: Request, include_titles: bool = False, language: Literal["pl", "en"] = "pl"):
        device(request)
        contents = handled(capacity.export_calendar, include_titles, language)
        return Response(contents, media_type="text/calendar",
                        headers={"Content-Disposition": 'attachment; filename="lernbetter-study.ics"'})
