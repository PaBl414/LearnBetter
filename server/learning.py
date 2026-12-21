"""Adaptive rounds on top of the shared question and attempt engine."""

from collections import Counter, defaultdict
from dataclasses import dataclass
import json
import random
from uuid import uuid4

from server.backup import media_key
from server.database import database, now
from server.exercises import Exercises
from server.grading import VERSION, evaluate, result, text
from server.library import Conflict, Missing, encode
from server.media import Media
from server.questions import build, public


RECOGNITION = {"choice", "truth", "image-choice"}
LEARN_TYPES = ("choice", "truth", "written", "cloze", "number", "formula", "image", "image-choice", "diagram")


@dataclass
class Progress:
    seen: bool = False
    learned: bool = False
    streak: int = 0
    written: bool = False
    last_round: int = 0
    missed_round: int = 0

    def apply(self, record, question):
        grade = record.get("correction", record["automatic"])
        self.seen = True
        self.last_round = record["round"]
        if not grade["correct"]:
            self.streak = 0
            self.written = False
            self.missed_round = record["round"]
            return
        self.learned = True
        self.missed_round = 0
        if record["helped"]:
            self.streak = 0
            self.written = False
            return
        self.streak += 1
        self.written |= question["type"] == "written"


def enabled(mode, options):
    if mode == "write":
        return ("written",)
    if mode == "dictation":
        return ("dictation",)
    return options["types"]


def eligible(snapshot, mode):
    options = snapshot["options"]
    sides = {"front", "back"} if options["direction"] == "both" else {options["direction"]}
    kinds = enabled(mode, options)
    return {(card, side): [kind for kind in kinds if kind in variants]
            for card, directions in snapshot["bank"].items() for side, variants in directions.items()
            if side in sides and any(kind in variants for kind in kinds)}


def complete(mode, options, kinds, progress):
    if mode == "write" or (mode == "learn" and options["goal"] == "quick"):
        return progress.streak >= 1
    return progress.streak >= 2 and ("written" not in kinds or progress.written)


def choose_kind(kinds, progress, options, variety):
    recognition = [kind for kind in kinds if kind in RECOGNITION]
    recall = [kind for kind in kinds if kind not in RECOGNITION]
    if recognition and not progress.learned and options["familiarity"] != "good":
        return recognition[variety % len(recognition)]
    if "written" in recall and (progress.streak >= 2 or not progress.learned):
        return "written"
    if recall:
        return recall[variety % len(recall)]
    return recognition[variety % len(recognition)]


def copy_target(question):
    if question["type"] in {"written", "image", "dictation"} and not question["key"].get("all"):
        return question["key"]["answers"][0][0]
    return question["model"]


def next_round(snapshot, mode, progress):
    options = snapshot["options"]
    round_no = snapshot["round"] + 1
    deferred = set(snapshot["deferred"])
    ranks = list(eligible(snapshot, mode).items())
    random.Random(snapshot["seed"] + round_no).shuffle(ranks)
    pending = []
    seen_cards = {card for (card, _), info in progress.items() if info.seen}
    for variety, ((card, side), kinds) in enumerate(ranks):
        info = progress.get((card, side), Progress())
        if card in deferred or complete(mode, options, kinds, info):
            continue
        if mode == "learn":
            priority = 0 if info.missed_round == round_no - 1 and info.missed_round else 1 if card not in seen_cards else 2
        else:
            priority = 0 if card not in seen_cards else 1 if not info.seen else 2
        pending.append((-1 if card in snapshot.get("priority_due", ()) and not info.seen else priority, info.last_round, (card, side, choose_kind(kinds, info, options, variety))))
    pending.sort(key=lambda item: item[:2])
    # Delay scheduled mistakes while there are other eligible cards; the
    # existing next-round button is the fallback for very small sets.
    waiting = snapshot.get("retry_queue", {}) if mode == "learn" else {}
    count = snapshot.get("graded_count", 0)
    def retry_key(slot): return slot[0] + ":" + slot[1]
    ready = [entry for entry in pending if retry_key(entry[2]) not in waiting or waiting[retry_key(entry[2])] <= count]
    if ready:
        pending = ready
    distinct = {}
    for priority, _, slot in pending:
        distinct.setdefault(slot[0], (priority, slot))
    ordered = list(distinct.values())
    if mode == "learn":
        new = [slot for priority, slot in ordered if priority == 1][:2]
        selected = [slot for _, slot in ordered if slot not in new][:7 - len(new)]
        accepted = set(selected + new)
        return [slot for _, slot in ordered if slot in accepted]
    return [slot for _, slot in ordered[:7]]


class Learning:
    def __init__(self, library):
        self.library = library
        self.exercises = Exercises(library)
        self.media = Media(library)

    def new(self, actor, command, settings):
        def apply(db):
            cards = self.exercises.cards(db, settings["filters"])
            bank = defaultdict(lambda: defaultdict(dict))
            digests = {value for row in cards for side in row["options"].get("media", {}).values()
                       for value in (side.get("image"), (side.get("audio") or {}).get("digest")) if value}
            present = {digest for digest in digests if (self.library.media_path(digest)).is_file()}
            mode = settings["mode"]
            kinds = LEARN_TYPES if mode == "learn" else enabled(mode, settings["options"])
            speech = {code for code in ("pl", "en") if self.media.voices(code)} if mode == "dictation" else None
            for side in ("front", "back"):
                for kind in kinds:
                    for question in build(cards, kind, side, "pl", "strict", True, len(cards),
                                          settings["seed"], present, spoken_languages=speech, truth_pool_limit=16):
                        card = question["refs"][0][0]
                        bank[card][side][kind] = question
            snapshot = {"bank": bank, "materials": {row["id"]: row["material_id"] for row in cards},
                        "filters": settings["filters"],
                        "options": settings["options"], "seed": settings["seed"], "round": 0, "slots": [],
                        "deferred": [], "phase": "round", "helped": False, "last_attempt": None}
            if minutes := settings.get("minutes"):
                from server.study_coach import estimates
                due = db.execute("""SELECT f.card_id FROM flashcard_schedule f JOIN card c ON c.id=f.card_id
                    AND c.knowledge_revision=f.knowledge_revision WHERE f.due_at<=?""", (now(),))
                snapshot["priority_due"] = list({row[0] for row in due} & set(bank))
                timing = estimates(db)
                snapshot["budget"] = {"limit_ms": minutes * 60000, "elapsed_ms": 0, "question_ms": 0,
                                      "estimate": max(1, minutes * 60 // max(1, timing.get(next(iter(enabled(mode, settings["options"])), "written"), 30)))}
            return self.insert(db,actor,mode,snapshot)
        return self.library._command(actor, command, "learning/start", settings, apply)

    def insert(self, db, actor, mode, snapshot):
        if not self.advance(snapshot, mode, {}, db):
            raise Conflict("No eligible questions.")
        ident = str(uuid4())
        db.execute("""INSERT INTO session(id,subject_id,mode,status,snapshot_json,leading_device,started_at)
                          VALUES (?,'owner',?,'active',?,?,?)""", (ident, mode, encode(snapshot), actor, now()))
        self.library._event(db, "study", ident)
        return {"id": ident}

    def recent(self):
        with database(self.library.path, snapshot=True) as db:
            rows = db.execute("""SELECT id,mode,status,json_extract(snapshot_json,'$.round') AS round,
                       json_extract(snapshot_json,'$.phase') AS phase,json_extract(snapshot_json,'$.lesson.kind') AS lesson_kind FROM session
                WHERE subject_id='owner' AND mode IN ('learn','write','dictation')
                ORDER BY started_at DESC LIMIT 10""")
            return [dict(row) | {"status": "closed"} if row["phase"] == "complete" else dict(row) for row in rows]

    @staticmethod
    def load(db, ident):
        row = db.execute("""SELECT * FROM session WHERE id=? AND subject_id='owner'
                            AND mode IN ('learn','write','dictation')""", (ident,)).fetchone()
        if row is None:
            raise Missing("Brak sesji nauki.")
        return row, json.loads(row["snapshot_json"])

    @staticmethod
    def question(snapshot, slot):
        card, side, kind = slot
        return snapshot["bank"][card][side][kind]

    @classmethod
    def history(cls, db, ident, snapshot):
        progress, mistakes, rounds, records = defaultdict(Progress), Counter(), Counter(), {}
        skipped = set(snapshot.get("skipped_rounds", ()))
        for row in db.execute("""SELECT a.id,a.payload_json,
                                 a.rowid > coalesce(r.path_attempt,0) AS on_path
                                 FROM attempt a LEFT JOIN progress_reset r ON r.card_id=a.card_id
                                 WHERE a.session_id=? ORDER BY a.rowid""", (ident,)):
            record = json.loads(row["payload_json"])
            records[row["id"]] = record
            if not row["on_path"] or record["round"] in skipped:
                continue
            slot = record["slot"]
            card, side, _ = slot
            grade = record.get("correction", record["automatic"])
            seen = any((card, direction) in progress for direction in ("front", "back"))
            if not seen and record["round"] == snapshot["round"]:
                rounds["new"] += 1
            progress[card, side].apply(record, cls.question(snapshot, slot))
            if not grade["correct"]:
                mistakes[card] += 1
            if record["round"] == snapshot["round"]:
                rounds["correct" if grade["correct"] else "difficult"] += 1
                if snapshot.get("lesson"):
                    rounds["aided" if record.get("helped") else "independent" if grade["correct"] else "return"] += 1
        return progress, mistakes, rounds, records

    @staticmethod
    def advance(snapshot, mode, progress, db=None):
        if snapshot.get("lesson"):
            from server.lesson_session import advance
            return advance(snapshot,db)
        slots = next_round(snapshot, mode, progress)
        snapshot.update(slots=slots, helped=False, last_attempt=None, phase="question" if slots else "complete")
        if slots:
            snapshot["round"] += 1
        return slots

    def view(self, ident):
        with database(self.library.path, snapshot=True) as db:
            row, snapshot = self.load(db, ident)
            return self.state(db, row, snapshot)

    def state(self, db, row, snapshot):
        mode, phase = row["mode"], snapshot["phase"]
        progress, mistakes, rounds, records = self.history(db, row["id"], snapshot)
        slots, pos = snapshot["slots"], row["position"]
        question = self.question(snapshot, slots[pos]) if phase in {"question", "feedback"} else None
        token = f"{snapshot['round']}-{pos + 1}"
        shown = public(question) if phase == "question" else None
        feedback = None
        if shown:
            shown.pop("hint", None)
            shown.update(id=token, has_context=bool(question.get("listening_context")))
            if snapshot["helped"]:
                if mode == "dictation":
                    shown["context"] = question.get("listening_context")
                else:
                    shown["hint"] = question["hint"] or question["model"][:1] + "…"
        if phase == "feedback":
            record = records[snapshot["last_attempt"]]
            grade = record.get("correction", record["automatic"])
            card = slots[pos][0]
            feedback = {"grade": grade, "kind": question["type"], "model": question["model"], "copy_target": copy_target(question),
                        "explanation": question["explanation"], "helped": record["helped"], "copied": bool(record.get("copied")),
                        "material": snapshot["materials"][card], "card_id": card, "answer_side": slots[pos][1],
                        "mistakes": mistakes[card],
                        "streak": progress[card, slots[pos][1]].streak,
                        "can_correct": mode != "dictation" and not grade["correct"] and record["automatic"]["rule"] != "empty"}
        pairs = eligible(snapshot, mode)
        options = snapshot["options"]
        directions = 2 if options["direction"] == "both" else 1
        state = {"id": row["id"], "mode": mode, "status": "closed" if phase == "complete" else row["status"], "phase": phase, "revision": row["revision"],
                "options": options, "filters": snapshot.get("filters", {}), "round": snapshot["round"], "position": pos + 1, "round_size": len(slots), "budget": snapshot.get("budget"),
                "question": shown, "feedback": feedback, "summary": dict(rounds),
                "streak": max((info.streak for info in progress.values()), default=0),
                "deferred": len(snapshot["deferred"]), "unavailable": len(snapshot["materials"]) * directions - len(pairs),
                "finished": sum(complete(mode, options, kinds, progress.get(pair, Progress())) for pair, kinds in pairs.items()),
                "total": len(pairs), "recognition": mode == "learn" and all(
                    set(kinds) <= RECOGNITION for kinds in pairs.values())}

        if snapshot.get("lesson"):
            from server.lesson_session import public_lesson
            state["lesson"]=public_lesson(db,row,snapshot)
            state["finished"]=state["lesson"]["practiced"]
            state["total"]=state["lesson"]["planned"]
            state["unavailable"]=len(snapshot["lesson"]["skipped"])
            if snapshot["lesson"]["kind"]=="check" and state["feedback"]:
                state["feedback"]["can_correct"]=False
        return state

    def audio(self, ident, token, preferences=None):
        with database(self.library.path, snapshot=True) as db:
            row, snapshot = self.load(db, ident)
            pos = row["position"]
            if row["status"] != "active" or snapshot["phase"] != "question" or token != f"{snapshot['round']}-{pos + 1}":
                raise Missing("Brak bieżącego nagrania.")
            question = self.question(snapshot, snapshot["slots"][pos])
            if clip := question.get("audio"):
                path = self.library.media_path(clip["digest"])
                if path.is_file():
                    with path.open("rb") as stream:
                        return path, self.media.mime(stream.read(16))
            if "speech_text" not in question:
                raise Missing("Brak nagrania dla tego pytania.")
        side = question["direction"]
        config = preferences or {}
        voices = self.media.voices(question["language"])
        preferred = config.get(side + "_voice", "")
        if preferred not in voices:
            preferred = ""
        return self.media.speech(question["speech_text"], question["language"], preferred,
                                 config.get(side + "_speed", 100)), "audio/wav"

    def change(self, ident, actor, command, operation):
        def apply(db):
            row, snapshot = self.load(db, ident)
            self.exercises.require_revision(row, command)
            action = operation["action"]
            phase, mode, status, pos = snapshot["phase"], row["mode"], row["status"], row["position"]
            slots = snapshot["slots"]
            budget = snapshot.get("budget")
            lesson = snapshot.get("lesson")
            if lesson:
                from server.lesson_session import is_valid, mark_skipped, after_feedback
                if action == "options" or (lesson["kind"]=="check" and action in {"help","copy","correct","defer"}):
                    raise Conflict("Action is not available in this lesson.")
            if action in {"answer", "pause", "finish"} and phase == "question":
                duration = max(0, min(1200000, operation.get("active_ms", 0) or 0))
                snapshot["current_active_ms"] = snapshot.get("current_active_ms", 0) + duration
                if budget:
                    budget["elapsed_ms"] += duration
                    budget["question_ms"] = snapshot["current_active_ms"]
            if action == "extend" and budget and status == "active" and phase in {"feedback", "round"}:
                budget["limit_ms"] += 5 * 60000
                if lesson:lesson["remaining_reserve"] += 5*60*20//100
                if phase == "round" and pos < len(slots) and budget["elapsed_ms"] < budget["limit_ms"]:
                    snapshot["phase"] = "question"
            elif action == "finish" and budget and status in {"active", "paused"}:
                snapshot.update(phase="complete", last_attempt=None)
                status = "closed"
            elif action == "resume" and status == "paused":
                status = "active"
            elif status != "active":
                raise Conflict("Najpierw wznów sesję.")
            elif action == "pause":
                status = "paused"
            elif phase == "question" and action in {"help", "answer"}:
                if operation["question_id"] != f"{snapshot['round']}-{pos + 1}":
                    raise Conflict("To nie jest bieżące pytanie.")
                question = self.question(snapshot, slots[pos])
                if lesson and not is_valid(db,snapshot,pos):
                    mark_skipped(snapshot,pos)
                    pos += 1
                    snapshot.update(phase="round" if pos>=len(slots) or (budget and budget["elapsed_ms"]>=budget["limit_ms"]) else "question",helped=False,last_attempt=None,current_active_ms=0)
                    if budget:budget["question_ms"]=0
                elif action == "help":
                    if mode == "dictation" and not question.get("listening_context"):
                        raise Conflict("Brak dodatkowego kontekstu.")
                    snapshot["helped"] = True
                else:
                    self.answer(db, ident, mode, snapshot, slots[pos], question, operation["answer"], pos)
            elif phase == "feedback" and action in {"correct", "copy", "defer", "next"}:
                question = self.question(snapshot, slots[pos])
                if lesson and not is_valid(db,snapshot,pos):
                    mark_skipped(snapshot,pos)
                    action="next"
                else:
                    self.feedback(db, row, snapshot, slots[pos], question, actor, operation)
                if action in {"defer", "next"}:
                    if lesson and is_valid(db,snapshot,pos):after_feedback(db,snapshot,pos,action)
                    pos += 1
                    limit_reached = budget and budget["elapsed_ms"] >= budget["limit_ms"]
                    snapshot.update(phase="round" if pos >= len(slots) or limit_reached else "question",
                                    helped=False, last_attempt=None, current_active_ms=0)
                    if budget:
                        budget["question_ms"] = 0
            elif phase in {"round", "complete"} and action in {"options", "next"}:
                if budget and budget["elapsed_ms"] >= budget["limit_ms"]:
                    raise Conflict("Budżet czasu minął. Zakończ lub przedłuż sesję.")
                if action == "options":
                    snapshot["options"] = operation["options"]
                    if not eligible(snapshot, mode):
                        raise Conflict("Brak kart dla wybranych opcji.")
                progress, _, _, _ = self.history(db, ident, snapshot)
                if not self.advance(snapshot, mode, progress, db):
                    status = "closed"
                pos = 0
            else:
                raise Conflict("Ta akcja jest niedostępna w tej części rundy.")
            if lesson and status=="active" and snapshot["phase"]=="question":
                slots=snapshot["slots"]
                while pos<len(slots) and not is_valid(db,snapshot,pos):
                    mark_skipped(snapshot,pos);pos+=1
                if pos>=len(slots):snapshot.update(phase="round",helped=False,last_attempt=None,current_active_ms=0)
            db.execute("""UPDATE session SET snapshot_json=?,status=?,position=?,revision=revision+1,leading_device=?
                          WHERE id=?""", (encode(snapshot), status, pos, actor, ident))
            self.library._event(db, "study", ident)
            updated, _ = self.load(db, ident)
            return self.state(db, updated, snapshot)
        return self.library._command(actor, command, "learning/action", [ident, operation], apply)

    def answer(self, db, ident, mode, snapshot, slot, question, answer, pos=0):
        grade = evaluate(question, answer)
        card, knowledge, _ = question["refs"][0]
        if mode == "learn" and snapshot["options"].get("retry_later"):
            key = card + ":" + slot[1]
            queue = snapshot.setdefault("retry_queue", {})
            used = snapshot.setdefault("retry_used", [])
            count = snapshot["graded_count"] = snapshot.get("graded_count", 0) + 1
            if key in queue:
                queue.pop(key)
                if key not in used: used.append(key)
            elif not grade["correct"] and key not in used:
                queue[key] = count + 3
        attached = card if db.execute("SELECT 1 FROM card WHERE id=?", (card,)).fetchone() else None
        attempt = str(uuid4())
        record = {"slot": slot, "round": snapshot["round"], "helped": snapshot["helped"], "answer": answer, "automatic": grade,
                  "writing_allowed": "written" in enabled(mode, snapshot["options"]),
                  "active_ms": snapshot.get("current_active_ms", 0)}
        if snapshot.get("lesson"):
            from server.lesson_session import entry
            item,retry=entry(snapshot,pos)
            record.update(lesson_item=item["id"],lesson_retry=retry,lesson_parent=snapshot["lesson"].get("parent_session_id"))
        db.execute("INSERT INTO attempt VALUES (?,?,?,?,?,?,?,?)", (attempt, ident, attached, knowledge,
                   encode(record), int(grade["correct"]), VERSION, now()))
        if not record["helped"]:
            self.exercises.update_progress(db, question, grade)
        snapshot.update(phase="feedback", last_attempt=attempt)

    def feedback(self, db, row, snapshot, slot, question, actor, operation):
        action, attempt = operation["action"], snapshot["last_attempt"]
        if action == "next":
            return
        if action == "defer":
            _, mistakes, _, _ = self.history(db, row["id"], snapshot)
            if not snapshot.get("lesson") and mistakes[slot[0]] < 3:
                raise Conflict("Kartę można odłożyć po trzech błędach.")
            if not snapshot.get("lesson"):snapshot["deferred"].append(slot[0])
            return
        record = json.loads(db.execute("SELECT payload_json FROM attempt WHERE id=?", (attempt,)).fetchone()[0])
        previous = record.get("correction", record["automatic"])
        if previous["correct"]:
            raise Conflict("Ta odpowiedź jest już poprawna.")
        if action == "copy":
            comparison = "literal" if question["mode"] == "literal" else "strict"
            if text(operation["copied_text"], comparison, True) != text(copy_target(question), comparison, True):
                raise Conflict("Przepisz odpowiedź zgodnie z wzorcem.")
            record["copied"] = operation["copied_text"]
        else:
            if row["mode"] == "dictation" or record["automatic"]["rule"] == "empty":
                raise Conflict("Tej odpowiedzi nie można zaliczyć ręcznie.")
            grade = result(question["maximum"], question["maximum"], "manual")
            record["correction"] = grade
            if not record["helped"]:
                self.exercises.update_progress(db, question, grade, previous)
            db.execute("INSERT INTO assessment_correction VALUES (?,?,?,?,?,?)",
                       (str(uuid4()), attempt, actor, encode(previous), encode(grade), now()))
            previous = grade
        db.execute("UPDATE attempt SET payload_json=?,correct=? WHERE id=?", (encode(record), int(previous["correct"]), attempt))
