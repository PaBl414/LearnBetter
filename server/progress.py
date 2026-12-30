"""Rebuild progress from scored attempts, their corrections and reset boundaries."""

from collections import Counter, defaultdict, deque
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from functools import lru_cache
import csv
import io
import json
from statistics import median
from zoneinfo import ZoneInfo

from server.database import database
from server.exercises import Exercises
from server.flashcards import Flashcards
from server.library import Conflict


WRITING = {"written"}
RECOGNITION = {"choice", "truth", "image-choice", "match", "selection"}
SAFE_CSV = ("=", "+", "-", "@", "\t", "\r", "\n")


def utc_now():
    return datetime.now(timezone.utc)


def millis(value):
    return int(value.timestamp() * 1000)


def from_ms(value):
    return datetime.fromtimestamp(value / 1000, timezone.utc)


def merge_spans(spans):
    result = []
    for start, end in sorted(spans):
        if end <= start:
            continue
        if result and start <= result[-1][1]:
            result[-1] = (result[-1][0], max(end, result[-1][1]))
        else:
            result.append((start, end))
    return result


def activity_days(spans, zone):
    totals = Counter()
    for start, end in merge_spans(spans):
        while start < end:
            day = from_ms(start).astimezone(zone).date()
            next_day = millis(datetime.combine(day + timedelta(days=1), time(), zone))
            stop = min(end, next_day)
            totals[day.isoformat()] += stop - start
            start = stop
    return {day: total // 1000 for day, total in totals.items()}


@dataclass
class Direction:
    seen: bool = False
    last_rank: tuple | None = None
    streak: int = 0
    written: bool = False
    writing_allowed: bool = False
    recognized: bool = True
    seconds: float = 0.0
    mastery_seconds: float = 0.0
    ever_mastered: bool = False

    @property
    def mastered(self):
        return self.streak >= 2 and (self.written or not self.writing_allowed)

    def assess(self, passed, helped, rank, kind, writing_allowed, seconds):
        self.seen = True
        self.seconds += seconds
        if not passed:
            self.streak = 0
            self.written = False
            self.recognized = True
            self.last_rank = rank
            self.mastery_seconds = 0
        elif not helped and rank != self.last_rank:
            self.streak += 1
            self.written |= kind in WRITING
            self.recognized &= kind in RECOGNITION
            self.last_rank = rank
        self.writing_allowed |= writing_allowed or kind in WRITING
        if self.mastered and not self.mastery_seconds:
            self.mastery_seconds = self.seconds
        self.ever_mastered |= self.mastered

    def gap(self):
        if self.mastered:
            return "recognition" if self.recognized else "done"
        if not self.seen:
            return "new"
        return "written" if self.streak >= 2 and not self.written else "independent"


def assessment(snapshot, mode, record, row, *, include_empty_exam=False):
    grade = record.get("correction", record.get("automatic"))
    if "slot" in record:
        card, direction, kind = record["slot"]
        question = snapshot["bank"][card][direction][kind]
        options = snapshot["options"]
        writing = record.get("writing_allowed", mode == "write" or (mode == "learn" and "written" in options["types"]))
        return question, grade, record["round"], record.get("helped", False), writing
    if "index" in record and "questions" in snapshot:
        question = snapshot["questions"][record["index"]]
        settings = snapshot.get("settings", {})
        if mode == "exam" and grade["rule"] == "empty" and not include_empty_exam:
            return None
        return question, grade, 0, False, "written" in settings.get("weights", {})
    if row["card_id"]:
        # Older attempts confirm that learning started. Their direction was not stored.
        return {"refs": [[row["card_id"], row["knowledge_revision"], "legacy"]], "type": "selection"}, {
            "correct": bool(row["correct"]), "pending": False, "rule": "legacy"}, 0, True, False
    return None


class AttemptIndex:
    """Request-local projection. Shared goals reuse decoded attempts in row order."""
    def __init__(self, spans):
        self.spans = spans
        self.entries = []
        self.by_card = defaultdict(list)

    def add(self, entry):
        index = len(self.entries)
        self.entries.append(entry)
        for card in {ref[0] for ref in entry[2]["refs"]}:
            self.by_card[card].append(index)

    def for_cards(self, cards):
        if self.by_card.keys() <= cards.keys():
            yield from self.entries
            return
        indexes = {index for card in cards for index in self.by_card.get(card, ())}
        for index in sorted(indexes):
            yield self.entries[index]


class ProgressReport:
    def __init__(self, library, clock=utc_now):
        self.library = library
        self.exercises = Exercises(library)
        self.clock = clock

    @staticmethod
    def timezone(db):
        return ZoneInfo(Flashcards.settings(db)["timezone"])

    def cards(self, db, filters, *, preloaded=None):
        cards = self.exercises.cards(db, filters) if preloaded is None else preloaded
        ids = {card["id"] for card in cards}
        marks = {row["card_id"]: dict(row) for row in db.execute("""SELECT c.id AS card_id,
                EXISTS(SELECT 1 FROM card_star s WHERE s.card_id=c.id) AS starred,
                a.outcome, a.changed_at, r.path_at, coalesce(r.path_attempt,0) AS path_attempt,
                coalesce(r.history_attempt,0) AS history_attempt,
                f.last_review FROM card c LEFT JOIN progress_reset r ON r.card_id=c.id
                LEFT JOIN flashcard_self a ON a.card_id=c.id AND a.knowledge_revision=c.knowledge_revision
                LEFT JOIN (SELECT card_id,knowledge_revision,max(reviewed_at) AS last_review FROM flashcard_rating
                           WHERE undone_at IS NULL GROUP BY card_id,knowledge_revision) f
                ON f.card_id=c.id AND f.knowledge_revision=c.knowledge_revision
                WHERE (? IS NULL OR c.material_id=?)""", (filters.get("set_id"), filters.get("set_id"))) if row["card_id"] in ids}
        return cards, marks

    @staticmethod
    def spans(db):
        grouped = defaultdict(list)
        for row in db.execute("SELECT session_id,start_ms,end_ms FROM progress_activity WHERE end_ms>start_ms"):
            grouped[row["session_id"]].append((row["start_ms"], row["end_ms"]))
        return {ident: merge_spans(spans) for ident, spans in grouped.items()}

    def prepare_attempts(self, db, instant=None, *, card_ids=None):
        spans = self.spans(db)
        evidence = AttemptIndex(spans)
        for entry in self.iter_attempts(db, spans, self.timezone(db), card_ids=card_ids):
            evidence.add(entry)
        return evidence

    def iter_attempts(self, db, spans, zone, *, card_ids=None):
        previous = {}

        @lru_cache(maxsize=128)
        def sheet(ident):
            data = json.loads(db.execute("SELECT snapshot_json FROM session WHERE id=?", (ident,)).fetchone()[0])
            return data, sum(len(question["refs"]) for question in data.get("questions", ()))

        for row in db.execute("""SELECT a.rowid AS seq,a.*,s.mode,s.started_at FROM attempt a
                                 JOIN session s ON s.id=a.session_id WHERE s.subject_id='owner'
                                 AND s.mode NOT IN ('game','cards')
                                 ORDER BY a.rowid"""):
            ident, mode = row["session_id"], row["mode"]
            snapshot, references = sheet(ident)
            record = json.loads(row["payload_json"])
            item = assessment(snapshot, mode, record, row)
            at = datetime.fromisoformat(row["created_at"])
            end = millis(at)
            opened = millis(datetime.fromisoformat(row["started_at"]))
            start = opened if mode == "exam" else previous.get(ident, opened)
            previous[ident] = end
            if not item:
                continue
            question, grade, round_no, helped, writing = item
            if grade["pending"] or (card_ids is not None and not any(ref[0] in card_ids for ref in question["refs"])):
                continue
            duration = sum(max(0, min(stop, end) - max(begin, start)) for begin, stop in spans.get(ident, ()))
            seconds = duration / (1000 * (references if mode == "exam" else len(question["refs"])))
            day = at.astimezone(zone).date().isoformat()
            contributions = self.exercises.contribution(question, grade)
            yield row, record, question, grade, round_no, helped, writing, seconds, day, contributions

    def compute(self, db, filters, direction, *, full=True, history_limit=60, prepared=None, instant=None, preloaded=None):
        instant = instant or self.clock()
        cards, flags = self.cards(db, filters, preloaded=preloaded)
        card_index = {card["id"]: card for card in cards}
        wanted = ("front", "back") if direction == "both" else (direction,)
        tracks, recent = defaultdict(Direction), defaultdict(lambda: deque(maxlen=10))
        counted, history_counted, progress_days = set(), set(), defaultdict(Counter)
        log = deque(maxlen=history_limit)
        series, best_series, last_kind = 0, 0, None
        zone = self.timezone(db)
        today = instant.astimezone(zone).date()
        spans = prepared.spans if prepared is not None else self.spans(db)
        entries = prepared.for_cards(card_index) if prepared is not None else self.iter_attempts(db, spans, zone, card_ids=card_index)
        today_done = set()
        labels = {row["id"]: row["title"] for row in db.execute("SELECT id,title FROM material WHERE kind='set'")}

        for row, record, question, grade, round_no, helped, writing, seconds, day, contributions in entries:
            ident, mode = row["session_id"], row["mode"]
            rank = (record.get("lesson_parent") or ident, 0 if record.get("lesson_item") else round_no)
            kind = question["type"]
            for index, ((card, knowledge, side), passed) in enumerate(zip(question["refs"], contributions), 1):
                if card not in card_index:
                    continue
                if mode == "exam" and question["type"] == "match" and str(index) not in (record["answer"] or {}):
                    continue
                mark = flags[card]
                current = knowledge == card_index[card]["knowledge_revision"]
                first = (*rank, card, side, kind)
                if current and row["seq"] > mark["path_attempt"]:
                    track = tracks[card, side]
                    if first not in counted:
                        counted.add(first)
                        track.assess(passed, helped, rank, kind, writing, seconds)
                        if not helped and side in wanted:
                            recent[card].append(passed)
                    elif not passed:
                        track.assess(False, helped, rank, kind, writing, seconds)
                if current and passed and not helped and side in wanted and day == today.isoformat() and row["seq"] > mark["path_attempt"]:
                    today_done.add(card)
                if not full or row["seq"] <= mark["history_attempt"] or side not in (*wanted, "legacy"):
                    continue
                progress_days[day]["attempts"] += 1
                progress_days[day]["correct"] += passed
                log.append({"at": row["created_at"], "day": day, "prompt": card_index[card]["front"], "direction": side,
                            "mode": "lesson-check" if record.get("lesson_parent") else "lesson" if record.get("lesson_item") else mode, "kind": kind, "correct": bool(passed), "helped": helped,
                            "version": knowledge, "current": current, "session": ident})
                if first not in history_counted:
                    history_counted.add(first)
                    series = (series + 1 if last_kind == kind else 1) if passed and not helped else 0
                    last_kind = kind
                    best_series = max(best_series, series)

        rows, durations, ever = [], [], 0
        for card in cards:
            ident = card["id"]
            mark = flags[ident]
            started = (mark["outcome"] is not None and (not mark["path_at"] or
                       (mark["changed_at"] or "") > mark["path_at"])) or (mark["last_review"] or "") > (mark["path_at"] or "")
            directions = {side: tracks[ident, side].gap() for side in wanted}
            directions_ready = all(gap in {"done", "recognition"} for gap in directions.values())
            state = "known" if directions_ready else "learning" if started or tracks[ident, "legacy"].seen or any(
                gap != "new" for gap in directions.values()) else "new"
            sample = sum(tracks[ident, side].mastery_seconds for side in wanted)
            if state == "known" and sample:
                durations.append(sample)
            ever += all(tracks[ident, side].ever_mastered for side in wanted)
            tally = recent[ident]
            rows.append({"id": ident, "set_id": card["material_id"], "set": labels.get(card["material_id"], ""),
                         "term": card.get("front", ""), "state": state, "directions": directions,
                         "starred": bool(mark["starred"]), "attempts": len(tally), "errors": len(tally) - sum(tally)})
        rows.sort(key=lambda card: (-card["errors"] / max(1, card["attempts"]), -card["errors"], card["term"].casefold(), card["id"]))
        return {"cards": rows, "counts": dict(Counter(card["state"] for card in rows)),
                "median_seconds": round(median(durations)) if durations else None, "ever_mastered": ever,
                "days": progress_days, "history": list(reversed(log)), "today": today,
                "current_streak": series, "best_streak": best_series, "zone": zone, "spans": spans,
                "today_done": today_done}

    def view(self, filters, direction):
        with database(self.library.path, snapshot=True) as db:
            projection = self.compute(db, filters, direction)
            cutoff = db.execute("SELECT history_since_ms FROM progress_config WHERE owner='owner'").fetchone()
            since = cutoff[0] if cutoff else 0
        today = projection.pop("today")
        zone = projection.pop("zone")
        spans = projection.pop("spans")
        time_days = activity_days([(max(start, since), end) for entries in spans.values() for start, end in entries], zone)
        days = projection.pop("days")
        on = today if today.isoformat() in days else today - timedelta(days=1)
        day_streak = 0
        while on.isoformat() in days:
            day_streak += 1
            on -= timedelta(days=1)
        longest_days = steps = 0
        prior = None
        for day in sorted(days):
            current = datetime.fromisoformat(day).date()
            steps = steps + 1 if prior and (current - prior).days == 1 else 1
            longest_days = max(longest_days, steps)
            prior = current
        first = today - timedelta(days=89)
        calendar = []
        for offset in range(90):
            day = (first + timedelta(days=offset)).isoformat()
            calendar.append({"day": day, "attempts": days[day]["attempts"], "seconds": time_days.get(day, 0)})
        from server.study_coach import refresh_delay
        return projection | {"refresh_after_ms":refresh_delay(db,self.clock(),zone), "today": today.isoformat(), "timezone": str(zone), "calendar": calendar,
                             "activity_seconds": sum(time_days.values()), "day_streak": day_streak,
                             "achievements": {"first_attempt": any(day["attempts"] for day in days.values()),
                                              "first_mastery": projection["ever_mastered"] > 0,
                                              "three_days": longest_days >= 3, "ten_mastered": projection["ever_mastered"] >= 10}}

    def csv(self, filters, direction):
        with database(self.library.path, snapshot=True) as db:
            history = self.compute(db, filters, direction, history_limit=None)["history"]
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(["czas UTC", "dzień lokalny", "pojęcie", "kierunek", "tryb", "typ", "wynik", "podpowiedź", "wersja wiedzy"])
        for item in reversed(history):
            term = item["prompt"]
            safe = "'" + term if term.lstrip().startswith(SAFE_CSV) or term.startswith(SAFE_CSV) else term
            writer.writerow([item["at"], item["day"], safe, item["direction"], item["mode"], item["kind"],
                             int(item["correct"]), int(item["helped"]), item["version"]])
        return output.getvalue().encode("utf-8-sig")

    def ping(self, actor, stream, ident, device=None):
        instant = millis(self.clock())
        with database(self.library.path, write=True) as db:
            session = db.execute("""SELECT status FROM session WHERE id=? AND subject_id='owner'
                                    AND coalesce(json_extract(snapshot_json,'$.phase'),'question')<>'complete'""", (ident,)).fetchone()
            flashcards = db.execute("SELECT active FROM flashcard_player WHERE id=?", (ident,)).fetchone()
            image = db.execute("""SELECT 1 FROM image_recall_session WHERE id=? AND leading_device=?
                                 AND status='active'""", (ident, device)).fetchone() if device else None
            if not ((session and session[0] == "active") or (flashcards and flashcards[0]) or image):
                return
            last = db.execute("""SELECT id,end_ms FROM progress_activity WHERE actor=? AND stream=? AND session_id=?
                                 ORDER BY id DESC LIMIT 1""", (actor, stream, ident)).fetchone()
            if last and 0 <= instant - last["end_ms"] <= 60_000:
                db.execute("UPDATE progress_activity SET end_ms=? WHERE id=?", (instant, last["id"]))
            else:
                db.execute("INSERT INTO progress_activity(actor,stream,session_id,start_ms,end_ms) VALUES (?,?,?,?,?)",
                           (actor, stream, ident, instant, instant))

    def stars(self, actor, command, ids, starred):
        def apply(db):
            ids_json = json.dumps(ids)
            found = db.execute("""SELECT count(*) FROM card c JOIN material m ON m.id=c.material_id
                WHERE c.available=1 AND m.trashed_at IS NULL AND c.id IN (SELECT value FROM json_each(?))""", (ids_json,)).fetchone()[0]
            if found != len(set(ids)):
                raise Conflict("Zakres kart się zmienił.")
            if starred:
                db.execute("INSERT OR IGNORE INTO card_star SELECT value FROM json_each(?)", (ids_json,))
            else:
                db.execute("DELETE FROM card_star WHERE card_id IN (SELECT value FROM json_each(?))", (ids_json,))
            self.library._event(db, "library")
            return {"count": found}
        return self.library._command(actor, command, "progress/stars", [ids, starred], apply)
