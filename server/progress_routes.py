"""Reports, goals, reset previews and study activity."""

from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from fastapi import Request, Response
from pydantic import Field, StringConstraints, model_validator

from server.assessment import Model
from server.catalog_routes import handled
from server.exercise_routes import Filters
from server.library_routes import Command
from server.progress_resets import Resets


Direction = Literal["front", "back", "both"]
Clock = Annotated[str, Field(pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")]


class Scope(Model):
    set_id: UUID | None = None


class Heartbeat(Model):
    session: UUID
    stream: UUID


class Goal(Model):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    filters: Filters = Field(default_factory=Filters)
    direction: Direction = "both"
    deadline: date
    weekdays: Annotated[set[Annotated[int, Field(ge=0, le=6)]], Field(min_length=1, max_length=7)]
    days_off: set[date] = Field(default_factory=set)
    minutes: Annotated[int, Field(ge=1, le=720)]
    reminder: bool = True


class SaveGoal(Command):
    goal: Goal


class ReminderSettings(Model):
    reminder_time: Clock
    quiet_start: Clock
    quiet_end: Clock


class ReminderCommand(Command):
    settings: ReminderSettings


class Stars(Command):
    ids: Annotated[list[UUID], Field(min_length=1, max_length=500)]
    starred: bool


class Reset(Model):
    kind: Literal["round", "path", "fsrs", "history"]
    filters: Scope = Field(default_factory=Scope)
    session: UUID | None = None

    @model_validator(mode="after")
    def with_session(self):
        if (self.kind == "round") != (self.session is not None):
            raise ValueError("Reset rundy wymaga identyfikatora sesji.")
        return self


class ApplyReset(Command):
    reset: Reset
    token: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]


def add_progress(app, report, goals, device):
    resets = Resets(report.library, report)

    @app.get("/api/v1/progress")
    def view(request: Request, set_id: UUID | None = None, direction: Direction = "both"):
        device(request)
        return report.view({"set_id": str(set_id) if set_id else None}, direction)

    @app.get("/api/v1/progress/history.csv")
    def history(request: Request, set_id: UUID | None = None, direction: Direction = "both"):
        device(request)
        contents = report.csv({"set_id": str(set_id) if set_id else None}, direction)
        return Response(contents, media_type="text/csv", headers={"Content-Disposition": 'attachment; filename="lernbetter-historia.csv"'})

    @app.post("/api/v1/progress/activity", status_code=204)
    def ping(request: Request, body: Heartbeat):
        actor = device(request)["id"]
        report.ping(actor, str(body.stream), str(body.session))
        return Response(status_code=204)

    @app.post("/api/v1/progress/stars")
    def stars(request: Request, body: Stars):
        actor = device(request)["id"]
        return handled(report.stars, actor, body.envelope(), [str(ident) for ident in body.ids], body.starred)

    @app.get("/api/v1/progress/goals")
    def study_goals(request: Request):
        device(request)
        return goals.list()

    def save_goal(request, body, ident):
        actor = device(request)["id"]
        goal = body.goal.model_dump(mode="json")
        goal["weekdays"].sort()
        goal["days_off"].sort()
        return handled(goals.save, actor, body.envelope(), str(ident) if ident else None, goal)

    @app.post("/api/v1/progress/goals")
    def new_goal(request: Request, body: SaveGoal):
        return save_goal(request, body, None)

    @app.post("/api/v1/progress/goals/{ident}")
    def edit_goal(request: Request, ident: UUID, body: SaveGoal):
        return save_goal(request, body, ident)

    @app.post("/api/v1/progress/goals/{ident}/remove")
    def remove_goal(request: Request, ident: UUID, body: Command):
        actor = device(request)["id"]
        return handled(goals.remove, actor, body.envelope(), str(ident))

    @app.get("/api/v1/progress/goals/{ident}/calendar.ics")
    def calendar(request: Request, ident: UUID):
        device(request)
        contents = handled(goals.calendar, str(ident))
        return Response(contents, media_type="text/calendar", headers={"Content-Disposition": 'attachment; filename="lernbetter-plan.ics"'})

    @app.post("/api/v1/progress/reminders")
    def reminders(request: Request, body: ReminderCommand):
        actor = device(request)["id"]
        return handled(goals.set_config, actor, body.envelope(), body.settings.model_dump(mode="json"))

    @app.post("/api/v1/progress/reset/preview")
    def reset_preview(request: Request, body: Reset):
        device(request, edit=True)
        return handled(resets.preview, body.model_dump(mode="json"))

    @app.post("/api/v1/progress/reset")
    def reset_apply(request: Request, body: ApplyReset):
        actor = device(request, edit=True)["id"]
        return handled(resets.apply, actor, body.envelope(), body.reset.model_dump(mode="json"), body.token)
