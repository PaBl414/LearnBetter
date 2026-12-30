"""Weekly budget settings for a private library."""

from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
import json
from typing import Annotated
from uuid import UUID, uuid4

from pydantic import Field, TypeAdapter

from server.database import database, now
from server.library import Conflict, Missing, encode
from server.progress import ProgressReport, utc_now


DEFAULT_MINUTES = (20, 20, 20, 20, 20, 10, 0)
POLICY_VERSION = 1
DayMinutes = Annotated[int, Field(strict=True, ge=0, le=720)]
WeekMinutes = Annotated[list[DayMinutes], Field(min_length=7, max_length=7)]
_week_minutes = TypeAdapter(WeekMinutes)
MAX_DAY_CHANGES = 31
MAX_EXCEPTIONS = 366


class CapacityChanged(Conflict):
    def __init__(self, revision):
        self.revision = revision
        super().__init__("Budżet nauki się zmienił. Sprawdź podgląd ponownie.")


class CapacityCalendarError(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def local_date(value):
    if not isinstance(value, str) or len(value) != 10:
        raise ValueError("Oczekiwano daty YYYY-MM-DD.")
    parsed = date.fromisoformat(value)
    if parsed.isoformat() != value:
        raise ValueError("Oczekiwano daty YYYY-MM-DD.")
    return parsed


def read_profile(db):
    row = db.execute("SELECT enabled,minutes_json,revision,combined_reminder FROM study_capacity WHERE slot=1").fetchone()
    if row is None:
        return {"enabled": False, "minutes": list(DEFAULT_MINUTES), "revision": 0, "source": "template",
                "combined_reminder": False}
    return {"enabled": bool(row["enabled"]), "minutes": json.loads(row["minutes_json"]),
            "revision": row["revision"], "source": "saved", "combined_reminder": bool(row["combined_reminder"])}


def shared_minutes(day, weekly_minutes, exceptions):
    exception = exceptions.get(day.isoformat())
    return exception["minutes"] if exception is not None else weekly_minutes[day.weekday()]


def last_study_day(goal, today, weekly_minutes, exceptions):
    deadline = local_date(goal["deadline"])
    if deadline < today:
        return None, "deadline_passed"
    if not goal["last_day_allowed"]:
        if deadline == today:
            return None, "exam_day_excluded"
        deadline -= timedelta(days=1)
    weekdays = set(json.loads(goal["weekdays_json"]))
    excluded = set(json.loads(goal["days_off_json"]))

    def available(day):
        return (day.weekday() in weekdays and day.isoformat() not in excluded
                and min(goal["minutes"], shared_minutes(day, weekly_minutes, exceptions)) > 0)

    # When all regular weekdays are blocked, only a dated exception can open a slot.
    if not any(weekly_minutes[weekday] for weekday in weekdays):
        for value in sorted(exceptions, reverse=True):
            day = local_date(value)
            if today <= day <= deadline and available(day):
                return value, None
    else:
        day = deadline
        while day >= today:
            if available(day):
                return day.isoformat(), None
            if day == today:
                break
            day -= timedelta(days=1)
    return None, "no_common_day"


def calendar_goals(rows, today, profile, exceptions):
    weekly = profile["minutes"] if profile["enabled"] else (720,) * 7
    applicable = exceptions if profile["enabled"] else {}
    return {
        goal["id"]: {"last_day_allowed": bool(goal["last_day_allowed"]),
                     "last_day": last_day, "unavailable_reason": reason}
        for goal in rows
        for last_day, reason in [last_study_day(goal, today, weekly, applicable)]
    }


def validate_archive_capacity(tables):
    rows = tables["study_capacity"]
    if len(rows) > 1:
        raise ValueError("Archiwum zawiera więcej niż jeden profil budżetu.")
    for row in rows:
        if (type(row["slot"]) is not int or row["slot"] != 1 or
                any(type(row[key]) is not int or row[key] not in (0, 1)
                    for key in ("enabled", "combined_reminder")) or
                type(row["revision"]) is not int or row["revision"] < 1):
            raise ValueError("Nieprawidłowy profil budżetu.")
        _week_minutes.validate_json(row["minutes_json"])
        uid = row["calendar_uid"]
        if (not isinstance(uid, str) or len(uid) != 36 or str(UUID(uid)) != uid or
                datetime.fromisoformat(row["updated_at"]).utcoffset() != timedelta(0)):
            raise ValueError("Nieprawidłowy identyfikator lub data profilu budżetu.")

    days, rules, reminders = (tables["study_capacity_day"], tables["study_capacity_goal"],
                              tables["study_capacity_reminder"])
    if (not rows and (days or rules or reminders)) or len(days) > MAX_EXCEPTIONS:
        raise ValueError("Nieprawidłowy kalendarz budżetu.")
    dates = set()
    for row in days:
        day = local_date(row["day"])
        minutes, exact = row["minutes"], row["exact_cap_ms"]
        if (day in dates or type(minutes) is not int or not 0 <= minutes <= 720 or
                (exact is not None and (type(exact) is not int or exact < 0 or (exact + 59999) // 60000 != minutes))):
            raise ValueError("Nieprawidłowy wyjątek budżetu.")
        dates.add(day)
    goal_ids = {row["id"] for row in tables["study_goal"]}
    for row in rules:
        goal_id, allowed = row["goal_id"], row["last_day_allowed"]
        if goal_id not in goal_ids or type(allowed) is not int or allowed not in (0, 1):
            raise ValueError("Nieprawidłowa reguła dnia sprawdzianu.")
        goal_ids.remove(goal_id)
    notice_ids = {row["id"] for row in tables["notification"] if row["kind"] == "study_reminder"}
    reminder_days = set()
    for row in reminders:
        day = local_date(row["local_day"])
        if day in reminder_days or row["notice_id"] not in notice_ids:
            raise ValueError("Nieprawidłowe przypomnienie wspólnego planu.")
        reminder_days.add(day)
        notice_ids.remove(row["notice_id"])


def apply_day_changes(today, exceptions, changes):
    try:
        dates = [local_date(change["day"]) for change in changes]
    except ValueError as error:
        raise CapacityCalendarError("capacity_invalid_day") from error
    if len(dates) > MAX_DAY_CHANGES:
        raise CapacityCalendarError("capacity_invalid_range")
    if dates:
        if len(set(dates)) != len(dates) or (max(dates) - min(dates)).days >= MAX_DAY_CHANGES:
            raise CapacityCalendarError("capacity_invalid_range")
        if min(dates) < today:
            raise CapacityCalendarError("capacity_past_day")
    proposed = exceptions.copy()
    for change in changes:
        day, minutes = change["day"], change["minutes"]
        if minutes is None:
            proposed.pop(day, None)
        else:
            proposed[day] = {"day": day, "minutes": minutes, "exact_cap_ms": None}
    if len(proposed) > MAX_EXCEPTIONS:
        raise CapacityCalendarError("capacity_exception_limit")
    return proposed


class StudyCapacity:
    def __init__(self, library, clock=utc_now):
        self.library = library
        self.clock = clock

    def profile(self):
        with database(self.library.path, snapshot=True) as db:
            return read_profile(db)

    def _calendar(self, db, instant):
        zone = ProgressReport.timezone(db)
        today = instant.astimezone(zone).date()
        exceptions = {row["day"]: dict(row) for row in db.execute(
            "SELECT day,minutes,exact_cap_ms FROM study_capacity_day WHERE day>=? ORDER BY day", (today.isoformat(),))}
        goals = [dict(row) for row in db.execute("""SELECT g.*,coalesce(r.last_day_allowed,1) AS last_day_allowed
            FROM study_goal g LEFT JOIN study_capacity_goal r ON r.goal_id=g.id ORDER BY g.id""")]
        return today, str(zone), exceptions, goals

    def calendar(self):
        from server.capacity_projection import public_plan

        with database(self.library.path, snapshot=True) as db:
            instant = self.clock()
            current = read_profile(db)
            today, zone, exceptions, goals = self._calendar(db, instant)
            return current | {"today": today.isoformat(), "timezone": zone, "exceptions": list(exceptions.values()),
                              "goals": calendar_goals(goals, today, current, exceptions),
                              "projection": public_plan(self.project_capacity(db, instant, (current, exceptions, goals)))}

    def project_capacity(self, db, instant, prepared_settings=None):
        from server.capacity_projection import CapacityProjection

        if prepared_settings is None:
            profile = read_profile(db)
            if not profile["enabled"]:
                return None
            _, _, exceptions, goals = self._calendar(db, instant)
        else:
            profile, exceptions, goals = prepared_settings
        if not profile["enabled"]:
            return None
        return CapacityProjection(self.library, db, instant, goals).plan(profile, exceptions)

    def _preview(self, db, revision, enabled, minutes, day_changes, goal_rule, options, *, suggestions=False):
        from server.capacity_projection import CapacityProjection, compare_plans

        current = read_profile(db)
        if revision != current["revision"]:
            raise CapacityChanged(current["revision"])
        combined = options.get("combined_reminder")
        proposed = {"enabled": enabled, "minutes": minutes,
                    "combined_reminder": current["combined_reminder"] if combined is None else combined}
        instant = self.clock()
        today, zone, exceptions, goals = self._calendar(db, instant)
        next_exceptions = apply_day_changes(today, exceptions, day_changes)
        requested_goal = goal_rule["goal_id"] if goal_rule is not None else None
        if requested_goal is not None and not any(goal["id"] == requested_goal for goal in goals):
            raise Missing("Brak celu nauki.")
        next_goals = [goal | {"last_day_allowed": goal_rule["last_day_allowed"]}
                      if goal["id"] == requested_goal else goal for goal in goals]
        goal_edit = options.get("goal_edit")
        if goal_edit:
            old_goal = next((goal for goal in goals if goal["id"] == goal_edit["goal_id"]), None)
            if old_goal is None:
                raise Missing("Brak celu nauki.")
            if old_goal["revision"] != goal_edit["goal_revision"]:
                raise CapacityChanged(revision)
            try:
                deadline = local_date(goal_edit["deadline"])
            except ValueError as error:
                raise CapacityCalendarError("capacity_invalid_day") from error
            if deadline < today:
                raise CapacityCalendarError("capacity_past_day")
            next_goals = [goal | {"deadline": goal_edit["deadline"], "minutes": goal_edit["minutes"]}
                          if goal["id"] == goal_edit["goal_id"] else goal for goal in next_goals]

        exact = options.get("remaining_minutes")
        if exact is not None and day_changes:
            raise CapacityCalendarError("capacity_invalid_range")
        projection = CapacityProjection(self.library, db, instant, goals) if current["enabled"] or enabled or exact is not None else None
        if exact is not None:
            cap = projection.active_ms + exact * 60000
            if cap > 720 * 60000:
                raise CapacityCalendarError("capacity_invalid_cap")
            value = today.isoformat()
            next_exceptions[value] = {"day": value, "minutes": (cap + 59999) // 60000, "exact_cap_ms": cap}
            if len(next_exceptions) > MAX_EXCEPTIONS:
                raise CapacityCalendarError("capacity_exception_limit")
        before = calendar_goals(goals, today, current, exceptions)
        after = calendar_goals(next_goals, today, proposed, next_exceptions)
        goal_changes = {key: {"before": before[key], "after": result} for key, result in after.items()
                        if key == requested_goal or result != before[key]}
        changed_dates = sorted(change["day"] for change in day_changes) if exact is None else [today.isoformat()]
        day_preview = [
            {"day": value, "before": shared_minutes(local_date(value), current["minutes"], exceptions),
             "after": shared_minutes(local_date(value), minutes, next_exceptions),
             "override": value in next_exceptions, "exact_cap_ms": next_exceptions.get(value, {}).get("exact_cap_ms")}
            for value in changed_dates
        ]
        original = projection.plan(current, exceptions) if projection is not None else None
        variant = projection.plan(proposed | {"revision": revision}, next_exceptions, rule=goal_rule,
                                  goal_edit=goal_edit) if projection is not None else None
        token = sha256(encode(["study_capacity.profile", POLICY_VERSION, self.library.installation_id,
                               current, proposed, today.isoformat(), zone, day_changes, goal_rule, options,
                               [(goal["id"], goal["revision"]) for goal in goals], next_exceptions,
                               variant["token"] if variant else None]).encode()).hexdigest()
        result = {"current": current, "proposed": proposed, "weekly_minutes": sum(minutes),
                  "day_changes": day_preview, "goal_changes": goal_changes,
                  "simulation": compare_plans(original, variant),
                  "policy_version": POLICY_VERSION, "token": token}
        if suggestions and variant and variant["unplaced_seconds"]:
            result["variants"] = projection.variants(proposed | {"revision": revision}, next_exceptions,
                                                      variant, goal_rule, goal_edit)
        return result, today, exceptions, next_exceptions

    def preview(self, revision, enabled, minutes, day_changes=(), goal_rule=None, **options):
        with database(self.library.path, snapshot=True) as db:
            return self._preview(db, revision, enabled, minutes, day_changes, goal_rule, options, suggestions=True)[0]

    def save(self, actor, command, enabled, minutes, token, day_changes=(), goal_rule=None, **options):
        def apply(db):
            try:
                preview, today, exceptions, next_exceptions = self._preview(
                    db, command["base_revision"], enabled, minutes, day_changes, goal_rule, options)
            except Missing as error:
                raise CapacityChanged(command["base_revision"]) from error
            current = preview["current"]
            revision = current["revision"]
            if token != preview["token"]:
                raise CapacityChanged(revision)
            removed = db.execute("DELETE FROM study_capacity_day WHERE day<?", (today.isoformat(),)).rowcount
            rule = preview["goal_changes"].get(goal_rule["goal_id"]) if goal_rule is not None else None
            rule_changed = rule is not None and rule["before"]["last_day_allowed"] != rule["after"]["last_day_allowed"]
            combined = preview["proposed"]["combined_reminder"]
            goal_edit = options.get("goal_edit")
            if goal_edit:
                from server.goals import Goals

                goals = Goals(self.library)
                old = goals.require(db, goal_edit["goal_id"])
                if (old["deadline"], old["minutes"]) == (goal_edit["deadline"], goal_edit["minutes"]):
                    goal_edit = None
            if (revision and current["enabled"] == enabled and current["minutes"] == minutes and
                    current["combined_reminder"] == combined and not removed and
                    exceptions == next_exceptions and not rule_changed and not goal_edit):
                return {"revision": revision}

            next_revision = revision + 1
            db.execute("""INSERT INTO study_capacity(slot,enabled,minutes_json,combined_reminder,calendar_uid,revision,updated_at)
                VALUES (1,?,?,?,?,?,?)
                ON CONFLICT(slot) DO UPDATE SET enabled=excluded.enabled, minutes_json=excluded.minutes_json,
                    combined_reminder=excluded.combined_reminder,
                    revision=excluded.revision, updated_at=excluded.updated_at""",
                       (int(enabled), encode(minutes), int(combined), str(uuid4()), next_revision, now()))
            for day in exceptions.keys() - next_exceptions.keys():
                db.execute("DELETE FROM study_capacity_day WHERE day=?", (day,))
            for day, row in next_exceptions.items():
                if row != exceptions.get(day):
                    db.execute("""INSERT INTO study_capacity_day(day,minutes,exact_cap_ms) VALUES (?,?,?)
                        ON CONFLICT(day) DO UPDATE SET minutes=excluded.minutes,exact_cap_ms=excluded.exact_cap_ms""",
                               (day, row["minutes"], row["exact_cap_ms"]))
            if rule_changed:
                ident = goal_rule["goal_id"]
                if goal_rule["last_day_allowed"]:
                    db.execute("DELETE FROM study_capacity_goal WHERE goal_id=?", (ident,))
                else:
                    db.execute("""INSERT INTO study_capacity_goal(goal_id,last_day_allowed) VALUES (?,0)
                        ON CONFLICT(goal_id) DO UPDATE SET last_day_allowed=0""", (ident,))
            if goal_edit:
                goals.save_goal_in_db(db, old["id"], old | {"deadline": goal_edit["deadline"],
                                                            "minutes": goal_edit["minutes"]},
                                      goal_edit["goal_revision"])
            self.library._event(db, "study")
            return {"revision": next_revision}

        return self.library._command(actor, command, "study_capacity.profile",
                                     {"enabled": enabled, "minutes": minutes, "token": token,
                                      "day_changes": day_changes, "goal_rule": goal_rule, "options": options}, apply)

    def start(self, actor, command, day, block_id, token):
        from server.capacity_projection import CapacityProjection
        from server.learning import Learning
        from server.lesson_session import make_snapshot

        def apply(db):
            current = read_profile(db)
            prior = db.execute("""SELECT id FROM session WHERE subject_id='owner' AND status IN ('active','paused')
                AND json_extract(snapshot_json,'$.lesson.scope.kind')='capacity'
                AND json_extract(snapshot_json,'$.phase')<>'complete' ORDER BY started_at DESC,id LIMIT 1""").fetchone()
            if prior:
                return {"id": prior["id"], "resumed": True}
            instant = self.clock()
            today, _, exceptions, goals = self._calendar(db, instant)
            if not current["enabled"] or day != today.isoformat() or command["base_revision"] != current["revision"]:
                raise CapacityChanged(current["revision"])
            engine = CapacityProjection(self.library, db, instant, goals)
            projection = engine.plan(current, exceptions)
            block = next((item for item in projection["days"][0]["blocks"] if item["id"] == block_id), None)
            if block is None or block["token"] != token:
                raise CapacityChanged(current["revision"])
            items = [{key: value for key, value in item.items() if key not in {"earliest", "reserved", "until_at"}}
                     for item in block["items"]]
            scope = {"kind": "capacity", "block_id": block_id, "capacity_policy_version": projection["policy_version"]}
            snapshot = make_snapshot(items, engine.cards, engine.present, {"scope": scope, "minutes": block["minutes"]},
                                     day, block)
            return Learning(self.library).insert(db, actor, "learn", snapshot) | {"resumed": False}

        return self.library._command(actor, command, "study_capacity.start", [day, block_id, token], apply)

    def export_calendar(self, include_titles=False, language="pl"):
        from server.goals import ics_escape, ics_lines

        with database(self.library.path, snapshot=True) as db:
            instant = self.clock()
            projection = self.project_capacity(db, instant)
            if projection is None:
                raise Missing("Wspólny budżet jest wyłączony.")
            uid = db.execute("SELECT calendar_uid FROM study_capacity WHERE slot=1").fetchone()[0]
        stamp = instant.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//LernBetter//Study capacity//EN", "CALSCALE:GREGORIAN"]
        for day in projection["days"]:
            first = local_date(day["day"])
            for index, block in enumerate(day["blocks"], 1):
                summary = ("Nauka" if language == "pl" else "Study") + f" · {block['minutes']} min"
                if include_titles:
                    ids = sorted({ident for item in block["items"] for ident in item["sources"]})
                    if ids:
                        summary += " · " + ", ".join(projection["goals"][ident]["title"] for ident in ids)
                lines.extend(("BEGIN:VEVENT", f"UID:{uid}-{first}-{index}@lernbetter.local", f"DTSTAMP:{stamp}",
                              f"DTSTART;VALUE=DATE:{first:%Y%m%d}",
                              f"DTEND;VALUE=DATE:{first + timedelta(days=1):%Y%m%d}",
                              "SUMMARY:" + ics_escape(summary), "END:VEVENT"))
        return ics_lines([*lines, "END:VCALENDAR"])
