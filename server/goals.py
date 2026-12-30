"""Calendar planning and reminders in the library's local timezone."""

from datetime import date, datetime, time, timedelta, timezone
from itertools import islice
import json
from math import ceil
from uuid import uuid4, uuid5, NAMESPACE_URL

from server.database import database, now
from server.library import Conflict, Missing, encode
from server.progress import ProgressReport


DEFAULTS = {"reminder_time": "10:00", "quiet_start": "22:00", "quiet_end": "07:00"}


def available_days(today, deadline, weekdays, days_off):
    remaining = (deadline - today).days + 1
    for offset in range(max(0, remaining)):
        day = today + timedelta(days=offset)
        if day.weekday() in weekdays and day not in days_off:
            yield day


def count_days(start, deadline, weekdays, days_off):
    span = max(0, (deadline - start).days + 1)
    weeks, tail = divmod(span, 7)
    planned = weeks * len(weekdays) + sum((start.weekday() + delta) % 7 in weekdays for delta in range(tail))
    return planned - sum(start <= day <= deadline and day.weekday() in weekdays for day in days_off)


def make_plan(today, deadline, weekdays, remaining, measured, budget, *, sample=30, original_start=None, days_off=()):
    excluded = set(days_off)
    available = count_days(today, deadline, weekdays, excluded)
    original = count_days(original_start or today, deadline, weekdays, excluded)
    reserve = None
    if available and original >= 2:
        reserve = deadline
        while reserve.weekday() not in weekdays or reserve in excluded:
            reserve -= timedelta(days=1)
    learning = available - bool(reserve)
    quota = ceil(remaining / learning) if learning else 0
    seconds = max(1, measured) if measured is not None else 90
    daily_capacity = budget * 60 // seconds
    capacity = daily_capacity * learning
    windows = []
    backlog = remaining
    for day in islice(available_days(today, deadline, weekdays, excluded), sample if sample is not None else learning):
        if sample is None and not backlog:
            break
        review = day == reserve
        count = 0 if review else min(backlog, quota, daily_capacity)
        windows.append({"day": day.isoformat(), "cards": count, "minutes": ceil(count * seconds / 60), "review": review})
        backlog -= count
    if sample is None and reserve:
        windows.append({"day": reserve.isoformat(), "cards": 0, "minutes": budget, "review": True})
    return {"remaining": remaining, "available_days": available, "learning_days": learning,
            "review_day": reserve.isoformat() if reserve else None, "daily_cards": quota, "capacity": capacity,
            "seconds_per_card": seconds, "median_based": measured is not None,
            "overload": remaining > capacity, "excess_cards": max(0, remaining - capacity),
            "missing_days": ceil(max(0, remaining - capacity) / daily_capacity) if daily_capacity else None,
            "missing_minutes": max(0, ceil((remaining * seconds) / 60) - budget * learning),
            "days": windows, "today_available": bool(available and today.weekday() in weekdays and today not in excluded)}


def reminder_at(day, settings, zone):
    at = time.fromisoformat(settings["reminder_time"])
    start = time.fromisoformat(settings["quiet_start"])
    end = time.fromisoformat(settings["quiet_end"])
    if start < end and start <= at < end:
        at = end
    elif start > end:
        if at >= start:
            day += timedelta(days=1)
            at = end
        if at < end:
            at = end
    return datetime.combine(day, at, zone).astimezone(timezone.utc).astimezone(zone)


def ics_escape(value):
    return value.replace("\\", "\\\\").replace("\n", "\\n").replace("\r", "").replace(",", "\\,").replace(";", "\\;")


def ics_lines(lines):
    result = []
    for line in lines:
        segment = bytearray()
        for character in line:
            encoded = character.encode("utf-8")
            if len(segment) + len(encoded) > 75:
                result.append(bytes(segment))
                segment = bytearray(b" ")
            segment.extend(encoded)
        result.append(bytes(segment))
    return b"\r\n".join(result) + b"\r\n"


class Goals:
    def __init__(self, library, report=None):
        self.library = library
        self.report = report or ProgressReport(library)
        self.clock = self.report.clock
        self.capacity_reminder_check = None

    @staticmethod
    def config(db):
        row = db.execute("SELECT reminder_time,quiet_start,quiet_end FROM progress_config WHERE owner='owner'").fetchone()
        return dict(row) if row else dict(DEFAULTS)

    @staticmethod
    def serialize(row):
        return {key: row[key] for key in ("id", "title", "direction", "deadline", "minutes", "revision", "created_at")} | {
            "filters": json.loads(row["filters_json"]), "weekdays": json.loads(row["weekdays_json"]),
            "days_off": json.loads(row["days_off_json"]), "reminder": bool(row["reminder"])}

    @staticmethod
    def require(db, ident):
        row = db.execute("SELECT * FROM study_goal WHERE id=?", (ident,)).fetchone()
        if not row:
            raise Missing("Brak celu nauki.")
        return Goals.serialize(row)

    def project(self, db, goal, today, sample=30, *, include_work=False, prepared=None, instant=None, projections=None):
        key = encode([goal["filters"], goal["direction"]])
        state = projections.get(key) if projections is not None else None
        if state is None:
            state = self.report.compute(db, goal["filters"], goal["direction"], full=False, prepared=prepared, instant=instant)
            if projections is not None:
                projections[key] = state
        work = {card["id"] for card in state["cards"] if card["state"] != "known"}
        original_start = datetime.fromisoformat(goal["created_at"]).astimezone(state["zone"]).date()
        deadline = date.fromisoformat(goal["deadline"])
        weekdays = set(goal["weekdays"])
        days_off = {date.fromisoformat(day) for day in goal["days_off"]}
        plan = make_plan(today, deadline, weekdays, len(work), state["median_seconds"], goal["minutes"],
                         sample=sample, original_start=original_start, days_off=days_off)
        completed = state["today_done"]
        today_slot = next((row for row in plan["days"] if row["day"] == today.isoformat()), None)
        extra = plan["missing_days"]
        suggestion = None
        if plan["overload"] and extra and extra <= 366:
            # There is no reserve day once only one calendar day is available.
            required = ceil(len(work) / (goal["minutes"] * 60 // plan["seconds_per_card"]))
            if required >= 2 or count_days(original_start, deadline, weekdays, days_off) >= 2:
                required += 1
            base = max(today, deadline)
            delta = max(0, required - count_days(today, base, weekdays, days_off))
            if delta and base < date.max - timedelta(days=2):
                last = base + timedelta(days=min(730, (date.max - base).days - 1))
                suggestion = next(islice(available_days(base + timedelta(days=1), last, weekdays, days_off), delta - 1, None), None)
            elif base > deadline:
                suggestion = base
        return plan | {"today_completed": len(completed),
                       "today_planned": len(completed) + (today_slot["cards"] if today_slot else 0),
                       "proposed_deadline": suggestion.isoformat() if suggestion else None} | (
                           {"work_ids": work, "today_ids": completed} if include_work else {})

    def list(self):
        with database(self.library.path, snapshot=True) as db:
            zone = self.report.timezone(db)
            instant = self.clock()
            today = instant.astimezone(zone).date()
            records = list(db.execute("SELECT * FROM study_goal ORDER BY deadline,id"))
            prepared = self.report.prepare_attempts(db, instant) if records else None
            projections = {}
            work, completed, items = set(), set(), []
            for row in records:
                goal = self.serialize(row)
                plan = self.project(db, goal, today, include_work=True, prepared=prepared, instant=instant, projections=projections)
                work.update(plan.pop("work_ids"))
                completed.update(plan.pop("today_ids"))
                items.append(goal | {"plan": plan})
            from server.study_coach import refresh_delay
            return {"refresh_after_ms":refresh_delay(db,instant,zone,reviews=True), "settings": self.config(db), "today": today.isoformat(), "timezone": str(zone), "items": items,
                    "unique_remaining": len(work), "unique_today": len(completed)}

    def week(self):
        with database(self.library.path,snapshot=True) as db:
            zone=self.report.timezone(db);instant=self.clock();today=instant.astimezone(zone).date()
            records=list(db.execute("SELECT * FROM study_goal WHERE deadline>=?",(today.isoformat(),)))
            prepared=self.report.prepare_attempts(db,instant) if records else None
            projections={}
            days={(today+timedelta(days=index)).isoformat():{"day":(today+timedelta(days=index)).isoformat(),"minutes":0,"reviews":0,"overdue":0} for index in range(7)}
            for record in records:
                goal=self.serialize(record)
                for slot in self.project(db,goal,today,sample=7,prepared=prepared,instant=instant,projections=projections)["days"]:
                    if slot["day"] in days: days[slot["day"]]["minutes"]+=goal["minutes"] if slot["review"] else slot["minutes"]
            for row in db.execute("""SELECT f.due_at FROM flashcard_schedule f JOIN card c ON c.id=f.card_id AND c.knowledge_revision=f.knowledge_revision JOIN material m ON m.id=c.material_id WHERE c.available=1 AND m.trashed_at IS NULL AND m.archived_at IS NULL"""):
                due=datetime.fromisoformat(row[0]).astimezone(zone).date();key=max(due,today).isoformat()
                if key in days:
                    days[key]["reviews"]+=1
                    if due<today: days[key]["overdue"]+=1
            from server.study_capacity import StudyCapacity
            from server.capacity_projection import public_block

            capacity = StudyCapacity(self.library).project_capacity(db, instant)
            if capacity is not None:
                for day in capacity["days"][:7]:
                    days[day["day"]].update(minutes=day["planned_ms"] // 60000,
                                             capacity=day | {"blocks": [public_block(block) for block in day["blocks"]]})
            return list(days.values())

    def preview(self, goal, ident=None):
        with database(self.library.path,snapshot=True) as db:
            if not self.report.exercises.cards(db,goal["filters"]): raise Conflict("Zakres celu nie zawiera kart.")
            existing=self.require(db,ident) if ident else None
            today=self.clock().astimezone(self.report.timezone(db)).date()
            candidate=goal | {"created_at":existing["created_at"] if existing else self.clock().isoformat()}
            return {"before":self.project(db,existing,today) if existing else None,"after":self.project(db,candidate,today)}

    def readiness(self, ident):
        from server.study_coach import readiness
        with database(self.library.path,snapshot=True) as db:
            goal=self.require(db,ident)
            return readiness(db,self.clock(),self.report.exercises.cards(db,goal["filters"]),goal["direction"])[0]

    def practice_missing(self, actor, command, ident, direction):
        from server.study_coach import readiness,create_batches
        def apply(db):
            goal=self.require(db,ident)
            _,missing=readiness(db,self.clock(),self.report.exercises.cards(db,goal["filters"]),goal["direction"])
            return create_batches(db,[[card,revision] for card,revision,side in missing if side==direction],direction,self.clock())
        return self.library._command(actor,command,"progress/goals/missing",[ident,direction],apply)

    def set_config(self, actor, command, values):
        def apply(db):
            db.execute("""INSERT INTO progress_config(owner,reminder_time,quiet_start,quiet_end) VALUES ('owner',?,?,?)
                       ON CONFLICT(owner) DO UPDATE SET reminder_time=excluded.reminder_time,
                       quiet_start=excluded.quiet_start,quiet_end=excluded.quiet_end""",
                       (values["reminder_time"], values["quiet_start"], values["quiet_end"]))
            self.library._event(db, "study")
            return values
        return self.library._command(actor, command, "progress/reminders", values, apply)

    def save_goal_in_db(self, db, ident, goal, base_revision):
        key = ident or str(uuid4())
        existing = self.require(db, key) if ident else None
        if existing and existing["revision"] != base_revision:
            raise Conflict("Cel zmienił się na innym urządzeniu.")
        if not self.report.exercises.cards(db, goal["filters"]):
            raise Conflict("Zakres celu nie zawiera kart.")
        db.execute("""INSERT INTO study_goal VALUES (?,?,?,?,?,?,?,?,?,1,?) ON CONFLICT(id) DO UPDATE SET
                title=excluded.title,filters_json=excluded.filters_json,direction=excluded.direction,deadline=excluded.deadline,
                weekdays_json=excluded.weekdays_json,days_off_json=excluded.days_off_json,minutes=excluded.minutes,reminder=excluded.reminder,
                revision=study_goal.revision+1""", (key, goal["title"], encode(goal["filters"]), goal["direction"],
                    goal["deadline"], encode(goal["weekdays"]), encode(goal.get("days_off", [])), goal["minutes"],
                    int(goal["reminder"]), self.clock().isoformat()))
        return self.require(db, key)

    def save(self, actor, command, ident, goal):
        def apply(db):
            result = self.save_goal_in_db(db, ident, goal, command["base_revision"])
            self.library._event(db, "study", result["id"])
            return result
        return self.library._command(actor, command, "progress/goal", [ident, goal], apply)

    def remove(self, actor, command, ident):
        def apply(db):
            if self.require(db, ident)["revision"] != command["base_revision"]:
                raise Conflict("Cel zmienił się na innym urządzeniu.")
            db.execute("""UPDATE study_capacity SET revision=revision+1,updated_at=?
                          WHERE slot=1 AND EXISTS (SELECT 1 FROM study_capacity_goal WHERE goal_id=?)""", (now(), ident))
            db.execute("DELETE FROM notification WHERE id IN (SELECT notice_id FROM study_reminder WHERE goal_id=?)", (ident,))
            db.execute("DELETE FROM study_goal WHERE id=?", (ident,))
            self.library._event(db, "study", ident)
            self.library._event(db, "notifications")
            return {"id": ident}
        return self.library._command(actor, command, "progress/remove-goal", ident, apply)

    def notify(self):
        from server.study_capacity import read_profile

        with database(self.library.path, snapshot=True) as db:
            zone = self.report.timezone(db)
            instant = self.clock().astimezone(zone)
            today = instant.date()
            config = self.config(db)
            profile = read_profile(db)
            combine = profile["enabled"] and profile["combined_reminder"]
            due = []
            combined = False
            for day in (today - timedelta(days=1), today):
                cutoff = reminder_at(day, config, zone)
                if cutoff.date() != today or instant < cutoff:
                    continue
                if combine:
                    combined = True
                    continue
                if db.execute("SELECT 1 FROM study_capacity_reminder WHERE local_day=?", (today.isoformat(),)).fetchone():
                    continue
                goals = db.execute("""SELECT * FROM study_goal g WHERE reminder=1 AND deadline>=?
                     AND NOT EXISTS (SELECT 1 FROM study_reminder r WHERE r.goal_id=g.id AND r.local_day=?)""",
                     (day.isoformat(), day.isoformat()))
                for row in goals:
                    goal = self.serialize(row)
                    if day.weekday() in goal["weekdays"] and day.isoformat() not in goal["days_off"]:
                        plan = self.project(db, goal, day, sample=1)
                        if plan["days"] and (plan["days"][0]["cards"] or plan["days"][0]["review"]):
                            due.append((goal, day.isoformat()))
        if combined:
            self.notify_capacity(instant, zone, config, profile)
            return
        if not due:
            return
        with database(self.library.path, write=True) as db:
            if (self.config(db) != config or self.report.timezone(db) != zone or
                    read_profile(db) != profile):
                return
            for goal, day in due:
                current = db.execute("SELECT revision FROM study_goal WHERE id=?", (goal["id"],)).fetchone()
                if current is None or current[0] != goal["revision"]:
                    continue
                ident = str(uuid5(NAMESPACE_URL, f"lernbetter-reminder/{goal['id']}/{day}"))
                db.execute("INSERT OR IGNORE INTO notification VALUES (?,'study_reminder',?)", (ident, instant.isoformat()))
                saved = db.execute("INSERT OR IGNORE INTO study_reminder VALUES (?,?,?)", (goal["id"], day, ident))
                if saved.rowcount:
                    self.library._event(db, "notifications", ident)

    def notify_capacity(self, instant, zone, config, profile):
        from server.study_capacity import StudyCapacity, read_profile

        day = instant.date().isoformat()
        with database(self.library.path, write=True) as db:
            if self.config(db) != config or self.report.timezone(db) != zone or read_profile(db) != profile:
                return
            if db.execute("""SELECT 1 FROM study_capacity_reminder WHERE local_day=?
                UNION ALL SELECT 1 FROM study_reminder r JOIN notification n ON n.id=r.notice_id
                WHERE substr(n.created_at,1,10)=? LIMIT 1""", (day, day)).fetchone():
                return
            goals = {row[0] for row in db.execute("SELECT id FROM study_goal WHERE reminder=1 AND deadline>=?", (day,))}
            if not goals:
                return
            sequence = db.execute("SELECT coalesce(max(seq),0) FROM change_event").fetchone()[0]
            key = (day, str(zone), profile["revision"], sequence)
            if self.capacity_reminder_check and self.capacity_reminder_check[0] == key:
                if instant.timestamp() < self.capacity_reminder_check[1]:
                    return
            projection = StudyCapacity(self.library).project_capacity(db, instant.astimezone(timezone.utc))
            if not any(goals.intersection(item["sources"])
                       for block in projection["days"][0]["blocks"] for item in block["items"]):
                self.capacity_reminder_check = key, instant.timestamp() + projection["refresh_after_ms"] / 1000
                return
            ident = str(uuid4())
            db.execute("INSERT INTO notification VALUES (?,'study_reminder',?)", (ident, instant.isoformat()))
            db.execute("INSERT INTO study_capacity_reminder VALUES (?,?)", (day, ident))
            self.library._event(db, "notifications", ident)

    def panel_reminders(self):
        with database(self.library.path, snapshot=True) as db:
            today = self.clock().astimezone(self.report.timezone(db)).date()
            if db.execute("SELECT 1 FROM study_capacity_reminder WHERE local_day=?", (today.isoformat(),)).fetchone():
                return ["Zaplanowana nauka"]
            return [row[0] for row in db.execute("""SELECT DISTINCT g.title FROM study_reminder r JOIN study_goal g ON g.id=r.goal_id
                                            JOIN notification n ON n.id=r.notice_id WHERE substr(n.created_at,1,10)=?
                                            ORDER BY g.deadline,g.title""", (today.isoformat(),))]

    def calendar(self, ident):
        with database(self.library.path, snapshot=True) as db:
            zone, values = self.report.timezone(db), self.config(db)
            instant = self.clock()
            goal = self.require(db, ident)
            today = instant.astimezone(zone).date()
            plan = self.project(db, goal, today, sample=None)
        lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//LernBetter//Study goals//PL", "CALSCALE:GREGORIAN"]
        utc = timezone.utc
        stamp = instant.astimezone(utc).strftime("%Y%m%dT%H%M%SZ")
        for row in plan["days"]:
            if not row["cards"] and not row["review"]:
                continue
            day = date.fromisoformat(row["day"])
            start = reminder_at(day, values, zone)
            summary = "Powtórka błędów" if row["review"] else f"Nauka · {row['cards']} kart"
            lines += ["BEGIN:VEVENT", f"UID:{ident}-{row['day']}@lernbetter.local", f"DTSTAMP:{stamp}", f"SEQUENCE:{goal['revision']}",
                      f"DTSTART:{start.astimezone(utc):%Y%m%dT%H%M%SZ}",
                      f"DURATION:PT{max(1, row['minutes'] or goal['minutes'])}M",
                      "SUMMARY:" + ics_escape(f"{goal['title']} · {summary}"), "END:VEVENT"]
        return ics_lines([*lines, "END:VCALENDAR"])
