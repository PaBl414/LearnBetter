"""Account-local daily agenda and evidence from graded learning actions."""

from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from functools import lru_cache
import json
from statistics import median
from unicodedata import normalize
from uuid import uuid4

from server.database import database
from server.exercises import Exercises
from server.flashcards import Flashcards
from server.library import Missing, Conflict, encode
from server.progress import ProgressReport, assessment
from server.review_scheduler import utc_now

DIFFICULTY_WINDOW = 5
DIFFICULTY_ERRORS = 3
DIFFICULTY_DAYS = 2
SNOOZE_DAYS = 7


def refresh_delay(db, instant, zone, *, reviews=False, snoozes=False):
    local=instant.astimezone(zone)
    midnight=(local+timedelta(days=1)).replace(hour=0,minute=0,second=0,microsecond=0)
    deadlines=[midnight.timestamp()]
    if reviews:
        row=db.execute("""SELECT min(f.due_at) FROM flashcard_schedule f JOIN card c
          ON c.id=f.card_id AND c.knowledge_revision=f.knowledge_revision JOIN material m ON m.id=c.material_id
          WHERE f.due_at>? AND c.available=1 AND m.kind='set' AND m.trashed_at IS NULL AND m.archived_at IS NULL""",(instant.isoformat(),)).fetchone()
        if row[0]: deadlines.append(datetime.fromisoformat(row[0]).timestamp())
        row=db.execute("""SELECT min(e.deadline_ms) FROM exam_run e JOIN session s ON s.id=e.session_id
          WHERE e.deadline_ms>? AND s.status IN ('active','paused')""",(int(instant.timestamp()*1000),)).fetchone()
        if row[0]: deadlines.append(row[0]/1000)
    if snoozes:
        row=db.execute("SELECT min(until_at) FROM study_snooze WHERE until_at>?",(instant.isoformat(),)).fetchone()
        if row[0]:deadlines.append(datetime.fromisoformat(row[0]).timestamp())
    return max(1000,int((min(deadlines)-instant.timestamp())*1000)+100)


def agenda(db, instant, goals=None):
    config = Flashcards.settings(db)
    zone = ProgressReport.timezone(db)
    today = instant.astimezone(zone).date().isoformat()
    goal = None
    if goals:
        records = list(db.execute("SELECT * FROM study_goal WHERE deadline>=? ORDER BY deadline,id", (today,)))
        prepared = None
        projections = {}
        for index, record in enumerate(records):
            # Most requests stop after the first actionable goal. Only index all
            # history if a later goal needs a new projection.
            if index == 1:
                prepared = goals.report.prepare_attempts(db, instant)
            candidate = goals.serialize(record)
            plan = goals.project(db, candidate, instant.astimezone(zone).date(), prepared=prepared, instant=instant, projections=projections)
            slot = next((day for day in plan["days"] if day["day"] == today), None)
            if slot and plan["today_planned"] > plan["today_completed"]:
                goal = candidate | {"today_planned": plan["today_planned"], "today_completed": plan["today_completed"],
                                    "today_minutes": slot["minutes"], "review": slot["review"]}
                break
    resumable = [dict(row) for row in db.execute("""SELECT s.id,s.mode,e.deadline_ms,json_extract(s.snapshot_json,'$.lesson.kind') AS lesson_kind,max(s.started_at,coalesce(max(a.created_at),'')) AS at,
        (SELECT title FROM material WHERE id=coalesce(json_extract(s.snapshot_json,'$.filters.set_id'),json_extract(s.snapshot_json,'$.settings.filters.set_id')) AND trashed_at IS NULL) AS scope_title
        FROM session s LEFT JOIN attempt a ON a.session_id=s.id
        LEFT JOIN exam_run e ON e.session_id=s.id
        WHERE s.subject_id='owner' AND s.status IN ('active','paused') AND s.mode IN ('learn','write','dictation','exam','questions')
        AND (e.deadline_ms IS NULL OR e.deadline_ms>?)
        AND json_extract(s.snapshot_json,'$.contrast_checkpoint_id') IS NULL
        AND coalesce(json_extract(s.snapshot_json,'$.phase'),'')<>'complete' GROUP BY s.id
        ORDER BY at DESC,s.id""", (int(instant.timestamp() * 1000),))]
    player = db.execute("SELECT id,started_at FROM flashcard_player WHERE active=1").fetchone()
    if player:
        row, cards, state = Flashcards.load(db, player["id"])
        if Flashcards.available(db, row, cards, state, instant, config)[0]:
            scope = json.loads(row["scope"])
            material = db.execute("SELECT title FROM material WHERE id=? AND trashed_at IS NULL", (scope.get("set_id"),)).fetchone()
            resumable.append({"id": player["id"], "mode": "flashcards", "at": player["started_at"], "deadline_ms": None,
                              "scope_title": material[0] if material else None})
    resumable.sort(key=lambda item: (item["mode"] == "exam" and item["deadline_ms"] is not None, item["at"], item["id"]), reverse=True)
    pending = resumable[0] if resumable else None
    has_cards = db.execute("""SELECT 1 FROM card c JOIN material m ON m.id=c.material_id WHERE c.available=1
        AND m.kind='set' AND m.trashed_at IS NULL AND m.archived_at IS NULL LIMIT 1""").fetchone()
    return {"today": today, "timezone": config["timezone"], "due": Flashcards.due_count(db, instant),
            "goal": goal, "pending": pending, "resumable": resumable,
            "has_cards": bool(has_cards), "refresh_after_ms":refresh_delay(db,instant,zone,reviews=True)}


def estimates(db):
    samples = defaultdict(list)
    for row in db.execute("""SELECT json_extract(payload_json,'$.slot[2]'),json_extract(payload_json,'$.active_ms')
          FROM attempt WHERE json_extract(payload_json,'$.active_ms') BETWEEN 1000 AND 1200000
          ORDER BY rowid DESC LIMIT 300"""):
        kind, duration = row
        if kind and len(samples[kind]) < 30:
            samples[kind].append(duration / 1000)
    return {kind: max(1, round(median(values))) for kind, values in samples.items()}


def lesson_estimates(db):
    """Last 50 valid active times for each kind, distinct attempt rows."""
    samples = defaultdict(list)
    for kind, duration in db.execute("""SELECT json_extract(payload_json,'$.slot[2]'),json_extract(payload_json,'$.active_ms')
        FROM attempt WHERE json_extract(payload_json,'$.active_ms') BETWEEN 1000 AND 180000
        AND NOT coalesce(json_extract(payload_json,'$.timing_interrupted'),0) ORDER BY rowid DESC"""):
        if kind and len(samples[kind]) < 50: samples[kind].append(duration/1000)
    return samples


@dataclass(frozen=True)
class SavedAttempt:
    id: str
    seq: int
    at: str
    session_id: str
    parent_session_id: str
    root_session_id: str
    source: str
    mode: str
    question: dict
    grade: dict
    answer: object
    helped: bool
    recorded_help: bool
    corrected: bool
    excluded: bool
    confusion: bool
    results_available: bool


def saved_attempts(db, *, available_only=False):
    """Read persisted assessment attempts in insertion order, before judging evidence."""
    skipped = {(row[0], row[1]) for row in db.execute("SELECT session_id,question_id FROM exam_issue WHERE excluded=1")}

    @lru_cache(maxsize=32)
    def snapshot(ident):
        row = db.execute("SELECT snapshot_json FROM session WHERE id=? AND subject_id='owner'", (ident,)).fetchone()
        return json.loads(row[0]) if row else {}

    @lru_cache(maxsize=256)
    def root_session(ident):
        chain = {ident}
        while True:
            lesson = snapshot(ident).get("lesson") or {}
            scope = lesson.get("scope") or {}
            parent = lesson.get("parent_session_id")
            if not parent and scope.get("kind") == "remaining":
                parent = scope.get("session_id")
            if not isinstance(parent, str) or not parent:
                return ident
            if parent in chain:
                return min(chain)
            chain.add(parent)
            ident = parent

    for row in db.execute("""SELECT a.rowid AS seq,a.*,s.mode,s.status FROM attempt a JOIN session s ON s.id=a.session_id
        WHERE s.subject_id='owner' AND s.mode IN ('learn','write','dictation','questions','exam','offline')
        AND (NOT ? OR s.status='closed' OR (s.mode<>'exam' AND NOT coalesce(json_extract(s.snapshot_json,'$.settings.graded'),0)))
        ORDER BY a.rowid""", (available_only,)):
        record = json.loads(row["payload_json"])
        session_id, mode = row["session_id"], row["mode"]
        saved = snapshot(session_id)
        entry = assessment(saved, mode, record, row, include_empty_exam=True)
        if not entry:
            continue
        question, grade, _, helped, _ = entry
        lesson = saved.get("lesson") or {}
        lesson_kind = lesson.get("kind")
        source = "lesson-check" if lesson_kind == "check" else "lesson" if lesson_kind == "lesson" else mode
        yield SavedAttempt(
            id=row["id"], seq=row["seq"], at=row["created_at"], session_id=session_id,
            parent_session_id=lesson.get("parent_session_id") or session_id,
            root_session_id=root_session(session_id) if lesson else session_id, source=source, mode=mode,
            question=question, grade=grade, answer=record.get("answer"), helped=bool(helped),
            recorded_help=bool(record.get("helped")), corrected="correction" in record,
            excluded=(session_id, question.get("id")) in skipped, confusion=bool(saved.get("confusion_set")),
            results_available=row["status"] == "closed" or (mode != "exam" and not (saved.get("settings") or {}).get("graded")),
        )


def sequenced_attempt_evidence(db, *, prepared=None):
    resets = {row["card_id"]: row["history_attempt"] for row in db.execute("SELECT card_id,history_attempt FROM progress_reset")}
    for attempt in saved_attempts(db, available_only=True) if prepared is None else prepared:
        question, grade = attempt.question, attempt.grade
        if not attempt.results_available or attempt.excluded or grade["pending"] or grade["rule"] in {"empty", "legacy"}:
            continue
        kind = question["type"]
        text = not (attempt.confusion or attempt.recorded_help) and kind in {"written", "image", "dictation"} and isinstance(attempt.answer, str)
        independent = not (attempt.helped or attempt.recorded_help or kind == "match" or attempt.mode == "offline")
        for index, ((ident, revision, direction), correct) in enumerate(zip(question["refs"], Exercises.contribution(question, grade)), 1):
            if attempt.seq <= resets.get(ident, 0):
                continue
            if kind == "match" and str(index) not in (attempt.answer or {}):
                continue
            value = (ident, revision, direction, attempt.source, attempt.at, bool(correct), attempt.answer, question.get("model", ""))
            yield attempt.seq, (value, attempt.parent_session_id, text, independent,
                                {"helped": attempt.helped, "corrected": attempt.corrected})


def attempt_evidence(db):
    for _, evidence in sequenced_attempt_evidence(db):
        yield evidence


def graded_evidence(db, *, first_text=False, since=None, independent=False, details=False, prepared=None):
    seen = set()
    for value, session, text, standalone, flags in (prepared if prepared is not None else attempt_evidence(db)):
        ident, revision, direction, _, at, correct, _, _ = value
        if since and at < since:
            continue
        if independent:
            if standalone and correct:
                yield ident, revision, direction, session, at
            continue
        if first_text:
            key = session, ident, revision, direction
            if not text or key in seen:
                continue
            seen.add(key)
        yield value + (flags,) if details else value
    if first_text or independent:
        return
    for row in db.execute("""SELECT r.*, coalesce(json_extract(p.scope,'$.answer_side'),'front') AS direction
        FROM flashcard_rating r JOIN flashcard_player p ON p.id=r.player_id WHERE r.undone_at IS NULL"""):
        value = (row["card_id"], row["knowledge_revision"], row["direction"], "fsrs", row["reviewed_at"], row["rating"] != 1, None, "")
        yield value + ({"helped":False,"corrected":False},) if details else value
    for row in db.execute("""SELECT payload,alternative FROM offline_event WHERE alternative IS NOT NULL
        AND json_extract(payload,'$.kind')='rating' AND json_extract(outcome,'$.status') IN ('recorded','kept-offline')"""):
        memory = json.loads(row["alternative"])
        reviewed = json.loads(memory["state_json"])["last_review"]
        value = (memory["card_id"], memory["knowledge_revision"], json.loads(row["payload"]).get("answer_side") or "back", "fsrs", reviewed, json.loads(row["payload"])["rating"] != 1, None, "")
        yield value + ({"helped":False,"corrected":False},) if details else value
    for row in db.execute("""SELECT snapshot_json,started_at FROM session WHERE subject_id='owner' AND mode='game'
        AND status IN ('active','closed')"""):
        data = json.loads(row["snapshot_json"])
        settings, state = data["settings"], data["state"]
        if settings["game"] not in {"blocks", "gems", "orbit", "pairs"}:
            continue
        pool = {entry["card"]: entry.get("version") for entry in data.get("pool", ())}
        evidence = state.get("study")
        if evidence is None and settings["game"] == "pairs":
            continue
        if evidence is None:
            evidence = [error | {"correct": False, "model": error["expected"], "at": row["started_at"]}
                        for error in state.get("errors", ()) if error.get("card")]
        for item in evidence:
            version = item.get("version") or pool.get(item["card"])
            if version is not None:
                value=(item["card"], version, item.get("direction", settings["direction"]), settings["game"], item["at"], item["correct"], item.get("given"), item["model"])
                yield value + ({"helped":False,"corrected":False},) if details else value


def latest_activity(db, library=None):
    key = None
    if library is not None:
        generation = db.execute("SELECT id FROM offline_generation").fetchone()
        seq = db.execute("SELECT coalesce(max(seq),0) FROM change_event").fetchone()
        if generation and seq:
            key = (generation[0], seq[0])
            cached = getattr(library, "_last_activity_cache", None)
            if cached and cached[0] == key:
                return cached[1]
    matches = {}
    for card, _, _, _, at, _, _, _ in graded_evidence(db):
        moment = datetime.fromisoformat(at)
        if card not in matches or moment > matches[card]:
            matches[card] = moment
    if key is not None:
        library._last_activity_cache = (key, matches)
    return matches


def review_status(db, items, instant, library=None):
    sets = {item["id"]: item for item in items if item["kind"] == "set"}
    if not sets:
        return
    for item in sets.values():
        item.update(due_count=0, last_studied_at=None)
    cards = {}
    for card in db.execute("""SELECT c.id,c.material_id,
        (c.available=1 AND m.archived_at IS NULL AND m.trashed_at IS NULL AND f.due_at<=?) AS due
        FROM card c JOIN material m ON m.id=c.material_id
        LEFT JOIN flashcard_schedule f ON f.card_id=c.id AND f.knowledge_revision=c.knowledge_revision
        WHERE c.material_id IN (SELECT value FROM json_each(?))""", (instant.isoformat(), json.dumps(list(sets)))):
        cards[card["id"]] = card["material_id"]
        sets[card["material_id"]]["due_count"] += int(bool(card["due"]))
    latest = {}
    for card, moment in latest_activity(db, library).items():
        if card in cards:
            material = cards[card]
            if material not in latest or moment > latest[material]:
                latest[material] = moment
    for material, at in latest.items():
        sets[material]["last_studied_at"] = at.astimezone(timezone.utc).isoformat()


def comparable(text):
    return " ".join(normalize("NFC", text).casefold().split())


def confusion_cards(db, set_id=None, *, authored=False):
    authored_columns = ",c.revision,c.front_language,c.back_language,c.options_json,m.default_language AS language" if authored else ""
    return {row["id"]: dict(row) for row in db.execute(f"""SELECT c.id,c.material_id,c.front,c.back,c.knowledge_revision{authored_columns}
        FROM card c JOIN material m ON m.id=c.material_id WHERE c.available=1 AND m.kind='set'
        AND m.trashed_at IS NULL AND m.archived_at IS NULL AND (? IS NULL OR m.id=?)""", (set_id, set_id))}


def confusion_answer_index(cards, variants):
    answers = defaultdict(set)
    for card in cards.values():
        for side in ("front", "back"):
            for value in variants(card, side):
                if value:
                    answers[card["material_id"], side, value].add(card["id"])
    return answers


def confusion_pairs(db, instant, set_id=None, *, prepared=None):
    cards = confusion_cards(db, set_id)
    answers = confusion_answer_index(cards, lambda card, side: (comparable(card[side]),))
    wrong = defaultdict(list)
    mastery = {}
    since = (instant - timedelta(days=30)).isoformat()
    for ident, revision, side, _, at, correct, given, _ in graded_evidence(db, first_text=True, since=since, prepared=prepared):
        card = cards.get(ident)
        if card is None or card["knowledge_revision"] != revision or side not in ("front", "back"):
            continue
        moment = datetime.fromisoformat(at)
        if correct:
            key = (ident, side)
            mastery[key] = max(mastery.get(key, moment), moment)
            continue
        value = comparable(given)
        targets = answers[card["material_id"], side, value] if value else ()
        if len(targets) != 1:
            continue
        other = next(iter(targets))
        if other == ident:
            continue
        prompt = "back" if side == "front" else "front"
        if comparable(card[prompt]) == comparable(cards[other][prompt]):
            continue
        first, second = sorted((ident, other))
        wrong[card["material_id"], side, first, second].append(moment)

    eligible = [(key, len(times), max(times)) for key, times in wrong.items() if len(times) >= 2]
    eligible.sort(key=lambda pair: (-pair[1], -pair[2].timestamp(), pair[0]))
    output = []
    for (material, side, first, second), count, latest in eligible:
        if all(mastery.get((card, side), latest) > latest for card in (first, second)):
            continue
        output.append({"set_id": material, "direction": side, "count": count,
                       "cards": [{"id": ident, "revision": cards[ident]["knowledge_revision"], "label": cards[ident][side]}
                                 for ident in (first, second)]})
    return output[:3]


def mistakes(db, instant, set_id=None, *, listing=None, page=1, page_size=25, status="history",
             full=False, prepared=None, path_since=None, include_archived=False, include_pairs=True):
    if prepared is None:
        prepared = list(attempt_evidence(db))
    zone = ProgressReport.timezone(db)
    cards = {row["id"]: dict(row) for row in db.execute("""SELECT c.id,c.material_id,c.front,c.knowledge_revision
        FROM card c JOIN material m ON m.id=c.material_id WHERE c.available=1 AND m.kind='set'
        AND m.trashed_at IS NULL AND (m.archived_at IS NULL OR ?) AND (? IS NULL OR m.id=?)""",
        (include_archived, set_id, set_id))}
    snoozed = {(row[0], row[1], row[2]) for row in db.execute(
        "SELECT card_id,knowledge_revision,direction FROM study_snooze WHERE until_at>?", (instant.isoformat(),))}
    recent = defaultdict(lambda: deque(maxlen=DIFFICULTY_WINDOW))
    wrong = {}
    for card, revision, direction, source, at, correct, given, model in graded_evidence(db, prepared=prepared):
        if card not in cards:
            continue
        key = card, revision, direction
        moment = datetime.fromisoformat(at)
        if path_since and card in path_since and source in {"fsrs", "pairs", "orbit", "blocks", "gems"} and moment <= path_since[card]:
            continue
        sample = {"source": source, "at": at, "day": moment.astimezone(zone).date().isoformat(), "correct": correct,
                  "given": given, "model": model}
        past = recent[key]
        ordered = sorted([*past, (moment, sample)], key=lambda item: item[0])
        past.clear()
        past.extend(ordered[-DIFFICULTY_WINDOW:])
        if not correct:
            entry = wrong.setdefault(key, {"sources": set(), "latest": (moment, sample)})
            entry["sources"].add(source)
            if moment >= entry["latest"][0]:
                entry["latest"] = moment, sample
    successes = defaultdict(set)
    for card, revision, direction, session, at in graded_evidence(db, independent=True, prepared=prepared):
        key = card, revision, direction
        if key in wrong and datetime.fromisoformat(at) > wrong[key]["latest"][0]:
            successes[key].add(session)
    items = []
    for key, summary in sorted(wrong.items(), key=lambda entry: (-entry[1]["latest"][0].timestamp(), entry[0])):
        ident, revision, direction = key
        card = cards[ident]
        current = revision == card["knowledge_revision"]
        samples = [sample for _, sample in reversed(recent[key]) if not sample["correct"]]
        difficult = (current and key not in snoozed and len(samples) >= DIFFICULTY_ERRORS
                     and len({sample["day"] for sample in samples}) >= DIFFICULTY_DAYS)
        items.append({**card, "version": revision, "direction": direction, "current": current,
                      "sources": sorted(summary["sources"]), "latest": summary["latest"][1],
                      "difficult": difficult, "recent_errors": samples,
                      "recovery": min(2, len(successes[key])),
                      "status": "changed" if not current else "fixed" if len(successes[key]) >= 2 else "open"})
    if listing or full:
        selected = [item for item in items if (listing != "difficult" or item["difficult"])
                    and (status == "history" or item["status"] == status)]
        if full:
            return selected
        total = len(selected)
        page = min(page, max(1, (total + page_size - 1) // page_size))
        return {"items": selected[(page-1)*page_size:page*page_size], "total": total, "page": page,
                "difficult": [], "confusion_pairs": confusion_pairs(db, instant, set_id, prepared=prepared) if include_pairs else [],
                "directions": sorted({item["direction"] for item in selected if item["current"]}),
                "refresh_after_ms":refresh_delay(db,instant,zone,snoozes=True)}
    return {"items": items[:200], "difficult": [item for item in items if item["difficult"]][:30],
            "confusion_pairs": confusion_pairs(db, instant, set_id, prepared=prepared) if include_pairs else [],
            "refresh_after_ms":refresh_delay(db,instant,zone,snoozes=True)}


def practice_queue(library, actor, command, set_id, listing, status, direction):
    def apply(db):
        instant = utc_now()
        cards = [[item["id"], item["version"]] for item in mistakes(db, instant, set_id, listing=listing, status=status, full=True)
                 if item["current"] and item["direction"] == direction]
        return create_batches(db,cards,direction,instant)
    return library._command(actor, command, "progress/mistakes/practice", [set_id, listing, status, direction], apply)


def create_batches(db, cards, direction, instant):
    if not cards: raise Conflict("Brak aktualnych fiszek do powtórki.")
    db.execute("DELETE FROM study_setting WHERE key LIKE 'mistakes:%' AND json_extract(value,'$.expires')<=?", (instant.isoformat(),))
    origins = [str(uuid4()) for _ in range(0,len(cards),100)]
    for index,origin in enumerate(origins):
        db.execute("INSERT INTO study_setting VALUES (?,?)", ("mistakes:"+origin,encode({"cards":cards[index*100:(index+1)*100],"direction":direction,"part":index+1,"parts":len(origins),"total":len(cards),"next":origins[index+1] if index+1<len(origins) else None,"expires":(instant+timedelta(days=1)).isoformat()})))
    return {"origin":origins[0],"direction":direction,"total":len(cards)}


def readiness(db, instant, cards, direction, evidence=None):
    sides = ("front","back") if direction=="both" else (direction,)
    keys = {(row["id"],row["knowledge_revision"],side) for row in cards for side in sides}
    if evidence is None:
        prepared = list(attempt_evidence(db))
        seen = {}
        for card,revision,side,source,at,correct,_,_ in graded_evidence(db, prepared=prepared):
            key=card,revision,side
            seen[key]=max(at,seen.get(key,""))
        errors = {(item["id"],item["version"],item["direction"]) for item in mistakes(db,instant,listing="errors",status="open",full=True,prepared=prepared)}
        written = {(card,revision,side) for card,revision,side,source,at,correct,_,_ in graded_evidence(db,first_text=True,prepared=prepared) if correct}
    else: seen,errors,written=evidence
    result = {"missing":0,"errors":0,"written":0,"other":0,"missing_front":0,"missing_back":0,"last_at":None}
    missing = []
    for key in sorted(keys):
        if key not in seen:
            result["missing"]+=1;result["missing_"+key[2]]+=1;missing.append(key)
        else:
            result["last_at"]=max(result["last_at"] or "",seen[key])
            result["errors" if key in errors else "written" if key in written else "other"]+=1
    return result,missing


def card_history(db, ident, page):
    row=db.execute("SELECT c.knowledge_revision,c.material_id FROM card c JOIN material m ON c.material_id=m.id WHERE c.id=? AND c.available=1 AND m.trashed_at IS NULL", (ident,)).fetchone()
    if not row: raise Missing("Brak dostępnej fiszki.")
    entries=[]
    for card,revision,direction,source,at,correct,given,model,flags in graded_evidence(db,details=True):
        if card==ident: entries.append({"at":at,"direction":direction,"source":source,"correct":correct,"current":revision==row[0],"answer":given,"model":model} | flags)
    entries.sort(key=lambda item:item["at"],reverse=True)
    total=len(entries);page=min(page,max(1,(total+19)//20))
    return {"page":page,"total":total,"material":row[1],"items":entries[(page-1)*20:page*20]}


def practice_batch(db, origin, instant):
    if not origin:
        return None
    row = db.execute("SELECT value FROM study_setting WHERE key=?", ("mistakes:" + origin,)).fetchone()
    if not row:
        return None
    batch = json.loads(row[0])
    if datetime.fromisoformat(batch["expires"]) <= instant:
        raise Missing("Zakres powtórki wygasł.")
    return batch


def snooze(library, actor, command, card, direction, revision):
    def apply(db):
        if not db.execute("SELECT 1 FROM card WHERE id=? AND knowledge_revision=? AND available=1",
                          (card, revision)).fetchone():
            raise Missing("Brak bieżącej wersji fiszki.")
        until = (utc_now() + timedelta(days=SNOOZE_DAYS)).isoformat()
        db.execute("INSERT OR REPLACE INTO study_snooze VALUES (?,?,?,?)", (card, direction, revision, until))
        library._event(db, "study")
        return {"until": until}
    return library._command(actor, command, "progress/snooze", [card, direction, revision], apply)
