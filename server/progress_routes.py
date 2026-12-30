"""Reports, goals, reset previews and study activity."""

from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from fastapi import HTTPException, Query, Request, Response
from pydantic import Field, StringConstraints, model_validator

from server.assessment import Model
from server.catalog_routes import handled
from server.exercise_routes import Filters
from server.library_routes import Command
from server.progress_resets import Resets
from server.database import database
from server import study_coach
import json
from uuid import uuid4
from server.library import Conflict, encode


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


class PreviewGoal(Model):
    goal: Goal
    ident: UUID | None = None


class MissingPractice(Command):
    direction: Literal["front", "back"]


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
    kind: Literal["round", "path", "fsrs", "history", "image_recall"]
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


class PracticeMistakes(Command):
    set_id: UUID | None = None
    listing: Literal["errors", "difficult"] = "errors"
    status: Literal["open", "fixed", "history"] = "open"
    direction: Literal["front", "back"]


class Snooze(Command):
    card: UUID
    direction: Literal["front", "back"]
    version: Annotated[int, Field(ge=1)]


class UndoReset(Command):
    token: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]


class ProfileCommand(Command):
    name: Annotated[str, Field(max_length=40)] = ""
    options: dict = Field(default_factory=dict)
    remove: UUID | None = None


def profile_options(mode, options):
    from server.learning_routes import Options
    from server.exercise_routes import Settings as ExerciseSettings
    from server.exam_routes import Settings as ExamSettings
    if mode in {"learn", "write", "dictation"}:
        allowed = {"goal", "familiarity", "direction", "types", "retry_later"} if mode == "learn" else {"direction"}
        values = {key: value for key, value in options.items() if key in allowed}
        if values.get("goal") == "deadline": values["goal"] = "mastery"
        validated = Options.model_validate(values).model_dump(mode="json")
    else:
        allowed = {"direction", "language", "mode", "diacritics", "count"} | ({"kind", "graded"} if mode == "exercise" else {"minutes", "weights"})
        model = ExerciseSettings if mode == "exercise" else ExamSettings
        validated = model.model_validate({key: value for key, value in options.items() if key in allowed}).model_dump(mode="json")
    return {key: value for key, value in validated.items() if key in allowed}


def add_progress(app, report, goals, device, *, private=False):
    resets = Resets(report.library, report)

    @app.get("/api/v1/progress/profiles/{mode}")
    def profiles(request: Request, mode: Literal["learn", "write", "dictation", "exercise", "exam"]):
        device(request)
        with database(report.library.path, snapshot=True) as db:
            row = db.execute("SELECT value FROM study_setting WHERE key=?", ("profiles:"+mode,)).fetchone()
            return json.loads(row[0])["items"] if row else []

    @app.post("/api/v1/progress/profiles/{mode}")
    def save_profile(request: Request, mode: Literal["learn", "write", "dictation", "exercise", "exam"], body: ProfileCommand):
        actor = device(request)["account_id"]
        def apply(db):
            key = "profiles:" + mode
            row = db.execute("SELECT value FROM study_setting WHERE key=?", (key,)).fetchone()
            items = json.loads(row[0])["items"] if row else []
            if body.remove:
                items = [item for item in items if item["id"] != str(body.remove)]
            else:
                name = body.name.strip()
                if not name or len(items)>=8 or any(item["name"].casefold()==name.casefold() for item in items):
                    raise Conflict("Nieprawidłowa nazwa lub limit profili.")
                try: options = profile_options(mode, body.options)
                except ValueError as error: raise Conflict("Nieprawidłowe ustawienia profilu.") from error
                items.append({"id":str(uuid4()),"name":name,"options":options})
            db.execute("INSERT OR REPLACE INTO study_setting VALUES (?,?)", (key, encode({"version":1,"items":items})))
            report.library._event(db,"study")
            return items
        return handled(report.library._command, actor, body.envelope(), "progress/profile", [mode,body.model_dump(mode="json")], apply)

    @app.get("/api/v1/progress/today")
    def today(request: Request):
        device(request)
        with database(report.library.path, snapshot=True) as db:
            instant = report.clock()
            plan = None
            if private:
                from server.capacity_projection import public_block
                from server.study_capacity import StudyCapacity, read_profile

                profile = read_profile(db)
                plan = StudyCapacity(report.library).project_capacity(db, instant)
            agenda = study_coach.agenda(db, instant, goals if plan is None else None)
            if private:
                if plan is not None:
                    today = plan["days"][0]
                    agenda["capacity"] = {"revision": profile["revision"], "resumable_id": plan["resumable_id"],
                                          "missed_day": plan["missed_day"], "day": today["day"],
                                          "block": public_block(today["blocks"][0]) if today["blocks"] else None,
                                          "unplaced": sum(plan["unplaced"].values()),
                                          "goals": {ident: state["title"] for ident, state in plan["goals"].items()}}
                    agenda["refresh_after_ms"] = min(agenda["refresh_after_ms"], plan["refresh_after_ms"])
                from server.contrast import Contrast
                exists = db.execute("SELECT 1 FROM contrast_checkpoint WHERE status IN ('armed','active') LIMIT 1").fetchone()
                if exists:
                    summary = Contrast.list_view(db, instant, status="due")
                    agenda.update(contrast_due=summary["counts"]["due"],
                                  refresh_after_ms=min(agenda["refresh_after_ms"], summary["refresh_after_ms"]))
            return agenda

    @app.get("/api/v1/progress/mistakes")
    def mistakes(request: Request, set_id: UUID | None = None,
                 listing: Literal["errors", "difficult"] | None = Query(None, alias="list"),
                 page: Annotated[int, Query(ge=1)] = 1, page_size: Annotated[int, Query(ge=1, le=50)] = 25,
                 status: Literal["open", "fixed", "history"] = "history"):
        device(request)
        with database(report.library.path, snapshot=True) as db:
            instant, scope = report.clock(), str(set_id) if set_id else None
            if not private:
                return study_coach.mistakes(db, instant, scope, listing=listing, page=page, page_size=page_size, status=status)
            from server.contrast import Contrast
            history = list(study_coach.saved_attempts(db))
            prepared = [evidence for _, evidence in study_coach.sequenced_attempt_evidence(db, prepared=history)]
            data = study_coach.mistakes(db, instant, scope, listing=listing, page=page, page_size=page_size, status=status,
                                        prepared=prepared, include_pairs=False)
            pairs = Contrast.list_view(db, instant, scope, prepared=history)
            data["contrast_pairs"] = pairs["items"][:3]
            data["refresh_after_ms"] = min(data["refresh_after_ms"], pairs["refresh_after_ms"])
            return data

    @app.post("/api/v1/progress/mistakes/practice")
    def practice(request: Request, body: PracticeMistakes):
        actor = device(request)["account_id"]
        return handled(study_coach.practice_queue, report.library, actor, body.envelope(),
                       str(body.set_id) if body.set_id else None, body.listing, body.status, body.direction)

    @app.post("/api/v1/progress/snooze")
    def snooze(request: Request, body: Snooze):
        actor = device(request)["account_id"]
        return handled(study_coach.snooze, report.library, actor, body.envelope(), str(body.card),
                       body.direction, body.version)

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
        grant = device(request)
        report.ping(grant["account_id"], str(body.stream), str(body.session),
                    grant["session_id"] if private else None)
        return Response(status_code=204)

    @app.post("/api/v1/progress/stars")
    def stars(request: Request, body: Stars):
        actor = device(request)["account_id"]
        return handled(report.stars, actor, body.envelope(), [str(ident) for ident in body.ids], body.starred)

    @app.get("/api/v1/progress/goals")
    def study_goals(request: Request):
        device(request)
        return goals.list()

    @app.get("/api/v1/progress/week")
    def week(request: Request):
        device(request)
        return goals.week()

    @app.post("/api/v1/progress/goals/preview")
    def goal_preview(request: Request, body: PreviewGoal):
        device(request)
        return handled(goals.preview,body.goal.model_dump(mode="json"),str(body.ident) if body.ident else None)

    @app.get("/api/v1/progress/goals/{ident}/readiness")
    def readiness(request: Request, ident: UUID):
        device(request)
        return handled(goals.readiness,str(ident))

    @app.post("/api/v1/progress/goals/{ident}/missing")
    def missing_practice(request: Request, ident: UUID, body: MissingPractice):
        return handled(goals.practice_missing,device(request)["account_id"],body.envelope(),str(ident),body.direction)

    @app.get("/api/v1/progress/cards/{ident}/history")
    def card_history(request: Request, ident: UUID, page: Annotated[int, Query(ge=1)] = 1):
        device(request)
        with database(report.library.path,snapshot=True) as db:
            return handled(study_coach.card_history,db,str(ident),page)

    @app.get("/api/v1/progress/cards-to-fix/{ident}")
    def cards_to_fix(request: Request, ident: UUID):
        device(request)
        with database(report.library.path,snapshot=True) as db:
            rows=study_coach.mistakes(db,report.clock(),str(ident),listing="errors",status="open",full=True)
            return sorted({item["id"] for item in rows if item["current"]})

    def save_goal(request, body, ident):
        actor = device(request)["account_id"]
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
        actor = device(request)["account_id"]
        return handled(goals.remove, actor, body.envelope(), str(ident))

    @app.get("/api/v1/progress/goals/{ident}/calendar.ics")
    def calendar(request: Request, ident: UUID):
        device(request)
        contents = handled(goals.calendar, str(ident))
        return Response(contents, media_type="text/calendar", headers={"Content-Disposition": 'attachment; filename="lernbetter-plan.ics"'})

    @app.post("/api/v1/progress/reminders")
    def reminders(request: Request, body: ReminderCommand):
        actor = device(request)["account_id"]
        return handled(goals.set_config, actor, body.envelope(), body.settings.model_dump(mode="json"))

    @app.get("/api/v1/progress/reset/undo")
    def undo_points(request: Request):
        device(request, edit=True)
        return resets.undo_points()

    @app.get("/api/v1/progress/reset/undo/{ident}")
    def undo_preview(request: Request, ident: UUID):
        device(request, edit=True)
        return handled(resets.undo_preview, str(ident))

    @app.post("/api/v1/progress/reset/undo/{ident}")
    def undo_reset(request: Request, ident: UUID, body: UndoReset):
        actor = device(request, edit=True)["account_id"]
        return handled(resets.undo, actor, body.envelope(), str(ident), body.token)

    @app.post("/api/v1/progress/reset/preview")
    def reset_preview(request: Request, body: Reset):
        device(request, edit=True)
        return handled(resets.preview, body.model_dump(mode="json"))

    @app.post("/api/v1/progress/reset")
    def reset_apply(request: Request, body: ApplyReset):
        actor = device(request, edit=True)["account_id"]
        try:
            return handled(resets.apply, actor, body.envelope(), body.reset.model_dump(mode="json"), body.token)
        except OSError as error:
            raise HTTPException(503, "Nie udało się zapisać punktu przywracania. Reset został przerwany.") from error
