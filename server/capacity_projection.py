"""Read the evidence and settings for one account-local capacity projection."""

from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta, timezone
import json

from server.capacity_plan import HORIZON, goal_open, measured_time, plan_capacity
from server.goals import Goals
from server.lesson_planner import SIDES, candidate_evidence, lesson_candidates
from server.library import encode
from server.progress import ProgressReport, millis
from server.study_coach import refresh_delay


class CapacityProjection:
    def __init__(self, library, db, instant, rows):
        from server.lesson_session import result

        self.zone = ProgressReport.timezone(db)
        self.today = instant.astimezone(self.zone).date()
        self.instant = instant
        self.refresh = refresh_delay(db, instant, self.zone, reviews=True, snoozes=True)
        self.goals = {row["id"]: Goals.serialize(row) | {"last_day_allowed": bool(row["last_day_allowed"])}
                      for row in rows}
        report = ProgressReport(library)
        prepared = report.prepare_attempts(db, instant)
        cards = {card["id"]: card for card in report.exercises.cards(db, {})}
        self.material_revisions = dict(db.execute("SELECT id,revision FROM material WHERE kind='set'"))
        activity, written, errors, independent = candidate_evidence(db, cards, instant, include_offline=True)
        schedule = dict(db.execute("""SELECT f.card_id,f.due_at FROM flashcard_schedule f JOIN card c
                     ON f.card_id=c.id AND f.knowledge_revision=c.knowledge_revision WHERE f.due_at<=?""", (instant.isoformat(),)))
        refs, matches = defaultdict(dict), defaultdict(list)
        projections = {}
        for goal in self.goals.values():
            scope = encode([goal["filters"], goal["direction"]])
            if scope not in projections:
                projections[scope] = report.compute(db, goal["filters"], goal["direction"], full=False,
                                                    prepared=prepared, instant=instant)["cards"]
            for row in projections[scope]:
                if row["id"] not in cards:
                    continue
                rev = cards[row["id"]]["knowledge_revision"]
                for side, gap in row["directions"].items():
                    key = (row["id"], rev, side)
                    matches[row["id"]].append((key, goal["id"], goal["deadline"]))
                    if gap in ("new", "independent", "written") or key in errors:
                        refs[key][goal["id"]] = goal["deadline"]

        due_keys, remaining_reviews = {}, set()
        for ident, due_at in schedule.items():
            if ident not in cards:
                continue
            rev = cards[ident]["knowledge_revision"]
            options = {(ident, rev, side) for side in SIDES}
            possible = {key for key, _, _ in matches[ident]} or options
            key = min(possible, key=lambda value: (value not in errors, value not in refs,
                                                    activity.get(value, ""), SIDES.index(value[2])))
            if not matches[ident]:
                remaining_reviews.add(ident)
            due_keys[key] = due_at
            for match, goal, deadline in matches[ident]:
                if match == key:
                    refs[key][goal] = deadline
            refs[key]

        self.in_flight = set()
        self.resumable_id = None
        self.resumable_ms = 0
        completed = set()
        session_goals = {}
        midnight = datetime.combine(self.today, time.min, self.zone)
        for row in db.execute("""SELECT * FROM session
            WHERE json_extract(snapshot_json,'$.lesson.scope.kind')='capacity'
            AND (status IN ('active','paused') OR started_at>=? OR id IN
                 (SELECT session_id FROM progress_activity WHERE end_ms>?))
            ORDER BY started_at DESC,id""", (midnight.astimezone(timezone.utc).isoformat(), millis(midnight))):
            snapshot = json.loads(row["snapshot_json"])
            lesson = snapshot["lesson"]
            weights = Counter()
            for item in lesson["items"]:
                if item["lead"]:
                    weights[item["lead"]] += item["cost"]
            session_goals[row["id"]] = dict(weights)
            if row["status"] in ("active", "paused") and snapshot["phase"] != "complete" and not self.resumable_id:
                self.resumable_id = row["id"]
                budget = snapshot["budget"]
                self.resumable_ms = max(0, budget["limit_ms"] - budget["elapsed_ms"])
                self.in_flight.update(tuple(item["key"]) for item in lesson["items"])
            elif lesson["day"] == self.today.isoformat() and (row["status"] == "closed" or snapshot["phase"] == "complete"):
                outcomes = {item["id"]: item for item in result(db, row, snapshot)["items"]}
                for item in lesson["items"]:
                    outcome = outcomes[item["id"]]
                    if item.get("due_at") and outcome["attempted"] and outcome["category"] in ("first", "repaired"):
                        completed.add((tuple(item["key"]), item["due_at"]))

        self.active_ms, self.goal_ms = measured_time(prepared.spans, self.today, self.zone, session_goals)
        yesterday = self.today - timedelta(days=1)
        self.missed_day = not measured_time(prepared.spans, yesterday, self.zone, {})[0]
        self.remaining_reviews = len(remaining_reviews)
        self.excluded = Counter()
        snoozes = {tuple(row[:3]): row[3] for row in db.execute(
            "SELECT card_id,knowledge_revision,direction,until_at FROM study_snooze WHERE until_at>?", (instant.isoformat(),))}
        reserved = defaultdict(set)
        for card, day in db.execute("SELECT card,day FROM offline_reservation WHERE used=0 AND day>=? AND day<=?",
                                    (self.today.isoformat(), (self.today + timedelta(days=HORIZON - 1)).isoformat())):
            reserved[card].add(date.fromisoformat(day))

        for key in list(due_keys):
            if (key, due_keys[key]) in completed and key not in errors:
                del due_keys[key]
                if not refs[key]:
                    del refs[key]
        items, self.cards, self.present = lesson_candidates(
            library, db, cards, refs, activity, written, errors, due_keys, set(), set(), self.excluded)
        self.candidates = []
        for item in items:
            key = tuple(item["key"])
            until = snoozes.get(key)
            earliest = self.today
            if until:
                earliest = max(earliest + timedelta(days=1), datetime.fromisoformat(until).astimezone(self.zone).date())
            evidence = independent.get(key)
            if evidence and key not in errors and datetime.fromisoformat(evidence).astimezone(self.zone).date() == self.today:
                if item["reason"] == "due" and evidence >= due_keys[key]:
                    if not item["sources"]:
                        continue
                earliest = max(earliest, self.today + timedelta(days=1))
                item["strengthen_later"] = True
            self.candidates.append(item | {"earliest": earliest, "reserved": reserved.get(key[0], set()),
                                           "until_at": until, "due_at": due_keys.get(key)})

    def plan(self, profile, exceptions, *, rule=None, goal_edit=None):
        goals = {}
        for ident, source in self.goals.items():
            goal = source.copy()
            if goal_edit and goal_edit["goal_id"] == ident:
                goal.update(deadline=goal_edit["deadline"], minutes=goal_edit["minutes"])
            if rule and rule["goal_id"] == ident:
                goal["last_day_allowed"] = rule["last_day_allowed"]
            goals[ident] = goal | {"deadline": date.fromisoformat(goal["deadline"]), "weekdays": set(goal["weekdays"]),
                                   "days_off": {date.fromisoformat(day) for day in goal["days_off"]}}
        material_ids = {item["material"] for item in self.candidates}
        identity = [str(self.zone), profile["enabled"], profile.get("revision"), profile["minutes"], exceptions,
                    rule, goal_edit, sorted((ident, source["revision"]) for ident, source in self.goals.items()),
                    sorted((ident, self.material_revisions[ident]) for ident in material_ids)]
        if not profile["enabled"]:
            return None
        projection = plan_capacity(self.today, profile["minutes"], exceptions, goals, self.candidates,
                                   active_ms=self.active_ms, goal_ms=self.goal_ms, resumable_ms=self.resumable_ms,
                                   in_flight=self.in_flight, identity=identity, excluded=self.excluded)
        return projection | {"today": self.today.isoformat(), "timezone": str(self.zone),
                             "refresh_after_ms": self.refresh, "resumable_id": self.resumable_id,
                             "missed_day": self.missed_day, "remaining_reviews": self.remaining_reviews,
                             "goals": {ident: state | {"title": goals[ident]["title"],
                                                       "deadline": goals[ident]["deadline"].isoformat()}
                                       for ident, state in projection["goals"].items()},
                             "expired_goals": [{"id": ident, "title": goal["title"], "deadline": goal["deadline"].isoformat()}
                                               for ident, goal in goals.items() if goal["deadline"] < self.today]}

    def variants(self, profile, exceptions, baseline, rule, goal_edit):
        baseline_cost = baseline["unplaced_seconds"]
        proposals = []
        targets = {ident for ident, goal in baseline["goals"].items() if goal["unplaced"] and not goal["beyond_horizon"]}
        if not targets:
            return proposals
        goals = [
            source | {"deadline": date.fromisoformat(source["deadline"]), "weekdays": set(source["weekdays"]),
                      "days_off": {date.fromisoformat(day) for day in source["days_off"]}}
            for ident, source in self.goals.items() if ident in targets
        ]
        days = [(date.fromisoformat(day["day"]), day["cap_ms"] // 60000) for day in baseline["days"]]
        for day, old_minutes in days:
            if old_minutes == 0 or old_minutes >= 720 or not any(goal_open(goal, day) for goal in goals):
                continue
            for added in range(5, 31, 5):
                minutes = min(720, old_minutes + added)
                override = {"day": day.isoformat(), "minutes": minutes, "exact_cap_ms": None}
                if len(exceptions) == 366 and override["day"] not in exceptions:
                    break
                updated = self.plan(profile, exceptions | {override["day"]: override}, rule=rule, goal_edit=goal_edit)
                if updated["unplaced_seconds"] < baseline_cost:
                    proposals.append({"day_change": {"day": override["day"], "minutes": minutes},
                                      "gain_seconds": baseline_cost - updated["unplaced_seconds"],
                                      "simulation": compare_plans(baseline, updated)})
                    break
                if minutes == 720:
                    break
            break
        # A separate alternative can change the goal limit while keeping the exam date.
        for goal in sorted(goals, key=lambda value: (value["deadline"], value["id"])):
            if goal_edit or goal["minutes"] >= 720:
                continue
            option = {"goal_id": goal["id"], "goal_revision": goal["revision"], "deadline": goal["deadline"].isoformat(),
                      "minutes": min(720, goal["minutes"] + 5)}
            updated = self.plan(profile, exceptions, rule=rule, goal_edit=option)
            if updated["unplaced_seconds"] < baseline_cost:
                proposals.append({"goal_edit": option, "gain_seconds": baseline_cost - updated["unplaced_seconds"],
                                  "simulation": compare_plans(baseline, updated)})
            break
        if goal_edit:
            target = self.goals[goal_edit["goal_id"]]
            start = date.fromisoformat(goal_edit["deadline"])
            for offset in range(1, 15):
                if (date.max - start).days < offset:
                    break
                day = start + timedelta(days=offset)
                if day.weekday() not in target["weekdays"] or day.isoformat() in target["days_off"]:
                    continue
                option = goal_edit | {"deadline": day.isoformat()}
                updated = self.plan(profile, exceptions, rule=rule, goal_edit=option)
                if updated["unplaced_seconds"] < baseline_cost:
                    proposals.append({"goal_edit": option, "gain_seconds": baseline_cost - updated["unplaced_seconds"],
                                      "simulation": compare_plans(baseline, updated)})
                    break
        return proposals


def compare_plans(before, after):
    if after is None:
        return None
    before_assignments = before["assigned"] if before else {}
    after_assignments = after["assigned"]
    before_goals = before["goals"] if before else {}
    impact = {ident: {"before": before_goals.get(ident, {}).get("unplaced", 0), "after": goal["unplaced"]}
              for ident, goal in after["goals"].items()}
    return {"moved": sum(before_assignments[key] != after_assignments[key]
                         for key in before_assignments.keys() & after_assignments.keys()),
            "added": len(after_assignments.keys() - before_assignments.keys()),
            "removed": len(before_assignments.keys() - after_assignments.keys()),
            "unplaced": sum(after["unplaced"].values()), "work_seconds": after["unplaced_seconds"],
            "first_overloaded_day": min((goal["deadline"] for goal in after["goals"].values()
                                         if goal["unplaced"] and not goal["beyond_horizon"]), default=None),
            "goals": impact}


def public_block(block):
    items = block["items"]
    lead = Counter(item["lead"] for item in items if item["lead"])
    counts = Counter(item["kind"] for item in items)
    return {key: value for key, value in block.items() if key != "items"} | {
        "planned_questions": len(items), "goal_ids": sorted({goal for item in items for goal in item["sources"]}),
        "question_ids": [item["id"] for item in items],
        "lead": min(lead, key=lambda ident: (-lead[ident], ident)) if lead else None,
        "by_kind": dict(counts), "repair_count": sum(item["reason"] == "repair" for item in items),
        "estimate_source": items[0]["estimate_source"]
        if all(item["estimate_source"] == items[0]["estimate_source"] for item in items) else "mixed",
        "strengthen_count": sum(bool(item.get("strengthen_later")) for item in items),
    }


def public_plan(projection):
    if projection is None:
        return None
    blocks = {block["id"]: public_block(block) for block in projection["blocks"]}
    return {key: value for key, value in projection.items() if key not in ("days", "blocks", "assigned")} | {
        "days": [day | {"blocks": [blocks[block["id"]] for block in day["blocks"]]} for day in projection["days"]],
    }
