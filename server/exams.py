"""Frozen test sheets, confirmed drafts and transactional submission."""

from collections import Counter, deque
from fractions import Fraction
from hashlib import sha256
import json
import random
from time import time_ns
from uuid import uuid4

from server.backup import media_key
from server.database import database, now
from server.exercises import Exercises, reviewed_grade
from server.grading import VERSION, evaluate
from server.library import Conflict, Missing, encode
from server.questions import build, public


def compose(cards, settings, available, quality=None):
    seed = settings["seed"]
    rng = random.Random(seed)
    ordered = list(cards)
    rng.shuffle(ordered)
    weights = settings["weights"]
    kinds = sorted(weights)
    offset = seed % len(kinds)
    kinds = kinds[offset:] + kinds[:offset]
    target = min(settings["count"], len(cards))
    distribution, used, questions = Counter(), set(), []

    def generate(source, kind, count, match_limit=6, diagnostics=None):
        return build(source, kind, settings["direction"], settings["language"], settings["mode"], settings["diacritics"],
                     count, seed, available, truth_pool_limit=16, match_limit=match_limit, diagnostics=diagnostics)

    diagnostics = set() if quality is not None else None
    queues = {kind: deque(generate(ordered, kind, len(ordered), diagnostics=diagnostics)) for kind in kinds if kind != "match"}
    if quality is not None:
        available_counts = {kind: len(queue) for kind, queue in queues.items()}
        if "match" in kinds:
            available_counts["match"] = len(generate(ordered, "match", len(ordered), diagnostics=diagnostics))
        quality.update(available=available_counts, issue_count=len(diagnostics),
                       issues=[{"card": card, "set": material, "direction": direction, "code": code}
                               for card, material, direction, code in sorted(diagnostics)[:100]])
    while len(used) < target and kinds:
        remaining = target - len(used)
        kind = min(kinds, key=lambda item: Fraction(distribution[item] + (2 if item == "match" else 1), weights[item]))
        if kind == "match":
            allocation = target * weights[kind] // sum(weights.values())
            limit = min(6, remaining, max(2, allocation - distribution[kind]))
            if all(other == "match" for other in kinds) and remaining - limit == 1:
                limit = limit + 1 if limit < 6 else limit - 1
            source = [card for card in ordered if card["id"] not in used]
            queue = generate(source, kind, 1, match_limit=limit) if limit >= 2 else []
            if not queue:
                kinds.remove(kind)
                continue
            question = queue[0]
        else:
            queue = queues[kind]
            while queue and queue[0]["refs"][0][0] in used:
                queue.popleft()
            if not queue:
                kinds.remove(kind)
                continue
            question = queue.popleft()
        refs = {ref[0] for ref in question["refs"]}
        used.update(refs)
        distribution[kind] += len(refs)
        questions.append(question)
    rng.shuffle(questions)
    if settings["direction"] == "alternating":
        sides = ("back", "front") if seed % 2 == 0 else ("front", "back")
        side_queues = [deque(q for q in questions if q["direction"] == side) for side in sides]
        questions = []
        while any(side_queues):
            questions.extend(queue.popleft() for queue in side_queues if queue)
    return [question | {"id": f"q{index}"} for index, question in enumerate(questions, 1)], dict(distribution)


def unanswered(question, answer):
    if answer is None:
        return True
    if isinstance(answer, str):
        return not answer.strip()
    if isinstance(answer, dict):
        return question["type"] != "match" or any(not answer.get(item["id"]) for item in question["left"])
    fields = question.get("fields", 1)
    return not answer or len(answer) < fields or any(not item.strip() for item in answer)


class Exams:
    def __init__(self, library, *, clock=None):
        self.library = library
        self.exercises = Exercises(library)
        self.clock = clock or (lambda: time_ns() // 1_000_000)

    def prepare(self, db, settings):
        cards = self.exercises.cards(db, settings["filters"])
        digests = {value for row in cards for side in row["options"].get("media", {}).values()
                   for value in (side.get("image"), (side.get("audio") or {}).get("digest")) if value}
        available = {digest for digest in digests if (self.library.media_path(digest)).is_file()}
        quality = {}
        questions, distribution = compose(cards, settings, available, quality)
        snapshot = {"settings": settings, "questions": questions, "version": VERSION}
        preview = {"token": sha256(encode(snapshot).encode()).hexdigest(), "cards": sum(distribution.values()),
                   "scope": len(cards), "questions": len(questions), "distribution": distribution,
                   "maximum": sum(question["maximum"] for question in questions), "quality": quality}
        return snapshot, preview

    def preview(self, settings):
        with database(self.library.path, snapshot=True) as db:
            return self.prepare(db, settings)[1]

    def insert(self, db, actor, snapshot, instant):
        ident = str(uuid4())
        minutes = snapshot["settings"]["minutes"]
        db.execute("""INSERT INTO session(id,subject_id,mode,status,snapshot_json,leading_device,started_at)
                      VALUES (?,'owner','exam','active',?,?,?)""", (ident, encode(snapshot), actor, now()))
        db.execute("INSERT INTO exam_run(session_id,deadline_ms) VALUES (?,?)",
                   (ident, instant + minutes * 60_000 if minutes else None))
        self.library._event(db, "study", ident)
        return {"id": ident}

    def start(self, actor, command, settings, token):
        def apply(db):
            snapshot, preview = self.prepare(db, settings)
            if not snapshot["questions"] or token != preview["token"]:
                raise Conflict("Zakres testu się zmienił. Odśwież podgląd.")
            return self.insert(db, actor, snapshot, self.clock())
        return self.library._command(actor, command, "exam/start", [settings, token], apply)

    @staticmethod
    def load(db, ident):
        row = db.execute("""SELECT s.*,e.deadline_ms,e.answers_json,e.late_json,e.marked_json,e.closed_by
                            FROM session s JOIN exam_run e ON e.session_id=s.id
                            WHERE s.id=? AND s.subject_id='owner' AND s.mode='exam'""", (ident,)).fetchone()
        if row is None:
            raise Missing("Brak podejścia do testu.")
        return row, json.loads(row["snapshot_json"])

    def expire(self, ident=None):
        instant = self.clock()
        sql = "SELECT session_id FROM exam_run WHERE deadline_ms<=? AND closed_by IS NULL"
        args = (instant, ident) if ident else (instant,)
        with database(self.library.path) as db:
            ids = [row[0] for row in db.execute(sql + (" AND session_id=?" if ident else ""), args)]
        for expired in ids:
            with database(self.library.path, write=True) as db:
                row, snapshot = self.load(db, expired)
                if self.due(row, instant):
                    self.finish(db, row, snapshot, "timeout")

    @staticmethod
    def due(row, instant):
        return row["status"] == "active" and row["deadline_ms"] is not None and row["deadline_ms"] <= instant

    def history(self, actor=None):
        self.expire()
        with database(self.library.path, snapshot=True) as db:
            rows = db.execute("""SELECT s.id,s.status,s.started_at,e.deadline_ms,e.closed_by,
                          json_extract(s.snapshot_json,'$.settings.filters.set_id') AS set_id
                          FROM session s JOIN exam_run e ON e.session_id=s.id
                          WHERE s.subject_id='owner' AND s.mode='exam'
                          AND (json_extract(s.snapshot_json,'$.bank_owner') IS NULL OR
                               json_extract(s.snapshot_json,'$.bank_owner')=?)
                          ORDER BY started_at DESC, s.rowid DESC""", (actor,))
            return [dict(row) for row in rows]

    def view(self, ident, actor):
        self.expire(ident)
        with database(self.library.path, snapshot=True) as db:
            row, snapshot = self.load(db, ident)
            self.bank_access(snapshot, actor)
            return self.state(db, row, snapshot, actor, self.clock())

    def compare(self, before, after, actor):
        def comparable(db, ident):
            row, snapshot = self.load(db, ident)
            self.bank_access(snapshot, actor)
            if row["status"] != "closed": raise Conflict("Porównanie wymaga oddanych testów.")
            entries = {}
            duplicates = set()
            state = self.state(db, row, snapshot, actor, self.clock())
            for question, item in zip(snapshot["questions"], state["results"]):
                grade = item["grade"]
                refs = question.get("refs", [])
                if len(refs)!=1 or grade["pending"] or not grade["maximum"] or (item["issue"] or {}).get("excluded"): continue
                key = (*refs[0],question["type"],question.get("mode"),question.get("diacritics"),question.get("language"), item["rule_version"])
                if key in entries: duplicates.add(key)
                entries[key] = Fraction(str(grade["points"])) / Fraction(str(grade["maximum"]))
            return {key:value for key,value in entries.items() if key not in duplicates},len(state["results"])
        with database(self.library.path,snapshot=True) as db:
            old,old_count = comparable(db,before)
            new,new_count = comparable(db,after)
            common = old.keys() & new.keys()
            counts = {key:0 for key in ("improved","still_wrong","worse","still_correct","partial")}
            for key in common:
                a,b=old[key],new[key]
                group="improved" if b>a else "worse" if b<a else "still_correct" if b==1 else "still_wrong"
                counts[group]+=1
                if group=="still_wrong" and b>0: counts["partial"]+=1
            return counts | {"common":len(common),"unmatched_before":old_count-len(common),"unmatched_after":new_count-len(common)}

    @staticmethod
    def bank_access(snapshot, actor):
        if snapshot.get("bank_owner") and snapshot["bank_owner"] != actor:
            raise Missing("Brak dostępu do tego arkusza.")

    @staticmethod
    def missing(questions, answers):
        return [question["id"] for question in questions if unanswered(question, answers.get(question["id"]))]

    def state(self, db, row, snapshot, actor, instant):
        questions = snapshot["questions"]
        answers = json.loads(row["answers_json"])
        closed = row["status"] == "closed"
        results, summary = [], None
        if closed:
            issues = {issue["question_id"]: dict(issue) for issue in db.execute(
                "SELECT question_id,reason,excluded FROM exam_issue WHERE session_id=?", (row["id"],))}
            for attempt in db.execute("SELECT * FROM attempt WHERE session_id=? ORDER BY rowid", (row["id"],)):
                data = json.loads(attempt["payload_json"])
                question = questions[data["index"]]
                results.append({
                    "id": attempt["id"], "question_id": question["id"], "type": question["type"],
                    "answer": data["answer"], "grade": data.get("correction", data["automatic"]),
                    "corrected": "correction" in data, "model": question["model"],
                    "explanation": question["explanation"], "prompt": question["prompt"], "rule_version": attempt["rule_version"],
                    "criteria": question.get("criteria") if question["type"] == "open" else None,
                    "choices": question.get("choices"), "left": question.get("left"),
                    "citations": question.get("citations", []), "issue": issues.get(question["id"]),
                    "solution": question["key"] if question["type"] in {"truth", "image-choice", "diagram"} else None,
                })
            counted = [item for item in results if not (item["issue"] or {}).get("excluded")]
            points = sum(item["grade"]["points"] for item in counted)
            maximum = sum(item["grade"]["maximum"] for item in counted)
            summary = {"points": points, "maximum": maximum, "percent": round(100 * points / maximum, 1) if maximum else 0,
                       "pending": any(item["grade"]["pending"] for item in counted),
                       "wrong": sum(not item["grade"]["correct"] and not item["grade"]["pending"] for item in counted)}
        return {
            "id": row["id"], "status": row["status"], "revision": row["revision"], "lease": row["lease_revision"],
            "position": row["position"], "can_write": row["leading_device"] == actor, "deadline_ms": row["deadline_ms"],
            "server_ms": instant, "closed_by": row["closed_by"], "questions": [public(q, graded=True) for q in questions],
            "answers": answers, "marked": json.loads(row["marked_json"]), "missing": self.missing(questions, answers),
            "late": json.loads(row["late_json"]) if closed else {}, "results": results, "summary": summary,
            "generated": "bank" in snapshot,
        }

    def finish(self, db, row, snapshot, reason):
        if row["status"] == "closed":
            return
        answers = json.loads(row["answers_json"])
        for index, question in enumerate(snapshot["questions"]):
            answer = answers.get(question["id"])
            grade = evaluate(question, answer)
            card, knowledge, _ = question["refs"][0]
            attached = card if db.execute("SELECT 1 FROM card WHERE id=?", (card,)).fetchone() else None
            db.execute("INSERT INTO attempt VALUES (?,?,?,?,?,?,?,?)", (str(uuid4()), row["id"], attached, knowledge,
                encode({"index": index, "answer": answer, "automatic": grade}), int(grade["correct"]), VERSION, now()))
            self.exercises.update_progress(db, question, grade)
        db.execute("UPDATE exam_run SET closed_by=? WHERE session_id=?", (reason, row["id"]))
        db.execute("UPDATE session SET status='closed',revision=revision+1 WHERE id=?", (row["id"],))
        self.library._event(db, "study", row["id"])

    def change(self, ident, actor, command, operation, editor=False):
        def apply(db):
            row, snapshot = self.load(db, ident)
            self.bank_access(snapshot, actor)
            instant = self.clock()
            action = operation["action"]
            if self.due(row, instant):
                self.finish(db, row, snapshot, "timeout")
                row, snapshot = self.load(db, ident)
                if action not in {"save", "submit"}:
                    return self.state(db, row, snapshot, actor, instant)
            if action == "save" and row["status"] == "closed" and row["closed_by"] == "timeout":
                self.save_late(db, row, snapshot, actor, operation)
            elif row["status"] == "closed" and action == "submit":
                pass
            else:
                self.exercises.require_revision(row, command)
                if row["status"] == "closed":
                    if action == "correct":
                        self.correct(db, row, snapshot, actor, operation, editor)
                    elif action in {"report", "exclude"}:
                        self.issue(db, row, snapshot, operation, editor)
                    elif action in {"same", "variant", "retry"}:
                        return self.repeat(db, row, snapshot, actor, action, instant)
                    else:
                        raise Conflict("To podejście jest już oddane.")
                elif action == "takeover":
                    db.execute("UPDATE session SET leading_device=?,lease_revision=lease_revision+1,revision=revision+1 WHERE id=?",
                               (actor, ident))
                    self.library._event(db, "study", ident)
                elif row["leading_device"] != actor:
                    raise Conflict("Najpierw przejmij test na tym urządzeniu.")
                elif action == "save" and row["status"] == "active":
                    self.save(db, row, snapshot, operation)
                elif action == "submit" and row["status"] == "active":
                    if self.missing(snapshot["questions"], json.loads(row["answers_json"])) and not operation["confirm_blank"]:
                        raise Conflict("Potwierdź oddanie testu z pustymi polami.")
                    self.finish(db, row, snapshot, "submit")
                elif row["deadline_ms"] is None and (action, row["status"]) in {("pause", "active"), ("resume", "paused")}:
                    db.execute("UPDATE session SET status=?,revision=revision+1 WHERE id=?",
                               ("paused" if action == "pause" else "active", ident))
                    self.library._event(db, "study", ident)
                else:
                    raise Conflict("Ta akcja jest niedostępna w tym podejściu.")
            updated, snapshot = self.load(db, ident)
            return self.state(db, updated, snapshot, actor, instant)
        # Commit expiry independently if the requested mutation is now disallowed.
        self.expire(ident)
        return self.library._command(actor, command, "exam/action", [ident, operation], apply)

    @staticmethod
    def patch(snapshot, operation):
        questions = snapshot["questions"]
        ids = {question["id"] for question in questions}
        answers, marked, position = operation["answers"], operation["marked"], operation["position"]
        if (answers.keys() | marked.keys()) - ids or (position is not None and position >= len(questions)):
            raise Conflict("Szkic odwołuje się do pytania spoza arkusza.")
        return answers, marked, position

    def save(self, db, row, snapshot, operation):
        if row["lease_revision"] != operation["lease"]:
            raise Conflict("Szkic pochodzi z poprzedniego przejęcia testu.")
        answers, marks, position = self.patch(snapshot, operation)
        saved = json.loads(row["answers_json"]) | answers
        marked = json.loads(row["marked_json"])
        for ident, value in marks.items():
            if value:
                marked[ident] = True
            else:
                marked.pop(ident, None)
        db.execute("UPDATE exam_run SET answers_json=?,marked_json=? WHERE session_id=?", (encode(saved), encode(marked), row["id"]))
        db.execute("UPDATE session SET position=coalesce(?,position),revision=revision+1 WHERE id=?", (position, row["id"]))
        self.library._event(db, "study", row["id"])

    def save_late(self, db, row, snapshot, actor, operation):
        if row["leading_device"] != actor or row["lease_revision"] != operation["lease"]:
            raise Conflict("Szkic pochodzi z innego urządzenia lub poprzedniego przejęcia.")
        answers, _, _ = self.patch(snapshot, operation)
        confirmed, late = json.loads(row["answers_json"]), json.loads(row["late_json"])
        for ident, value in answers.items():
            if value == confirmed.get(ident):
                late.pop(ident, None)
            else:
                late[ident] = value
        if late != json.loads(row["late_json"]):
            db.execute("UPDATE exam_run SET late_json=? WHERE session_id=?", (encode(late), row["id"]))
            db.execute("UPDATE session SET revision=revision+1 WHERE id=?", (row["id"],))
            self.library._event(db, "study", row["id"])

    def correct(self, db, row, snapshot, actor, operation, editor):
        if row["deadline_ms"] is not None and not editor:
            raise Conflict("Ocenę testu na czas zmienia urządzenie z prawem edycji.")
        attempt = db.execute("SELECT payload_json FROM attempt WHERE session_id=? AND id=?",
                             (row["id"], operation["attempt_id"])).fetchone()
        if attempt is None:
            raise Missing("Brak sprawdzanej odpowiedzi.")
        data = json.loads(attempt["payload_json"])
        question = snapshot["questions"][data["index"]]
        previous = data.get("correction", data["automatic"])
        if operation.get("undo"):
            if "correction" not in data:
                raise Conflict("Brak poprawki do cofnięcia.")
            data.pop("correction")
            grade = data["automatic"]
        else:
            grade = reviewed_grade(question, operation["decision"], operation["criteria"], row["deadline_ms"] is not None)
            data["correction"] = grade
        self.exercises.update_progress(db, question, grade, previous)
        db.execute("UPDATE attempt SET payload_json=?,correct=? WHERE id=?",
                   (encode(data), int(grade["correct"]), operation["attempt_id"]))
        db.execute("INSERT INTO assessment_correction VALUES (?,?,?,?,?,?)",
                   (str(uuid4()), operation["attempt_id"], actor, encode(previous), encode(grade), now()))
        db.execute("UPDATE session SET revision=revision+1 WHERE id=?", (row["id"],))
        self.library._event(db, "study", row["id"])

    def repeat(self, db, row, snapshot, actor, action, instant):
        if action == "same":
            return self.insert(db, actor, snapshot, instant)
        if action == "variant":
            if "bank" in snapshot:
                raise Conflict("Nową wersję banku przygotujesz w pracowni.")
            settings = snapshot["settings"] | {"seed": (snapshot["settings"]["seed"] + 1) % (2 ** 31)}
            fresh, _ = self.prepare(db, settings)
            if not fresh["questions"]:
                raise Conflict("Aktualny zestaw nie zawiera pytań dla tych ustawień.")
            return self.insert(db, actor, fresh, instant)
        wrong = []
        excluded = {item["question_id"] for item in db.execute(
            "SELECT question_id FROM exam_issue WHERE session_id=? AND excluded=1", (row["id"],))}
        for attempt in db.execute("SELECT payload_json FROM attempt WHERE session_id=? AND correct=0 ORDER BY rowid", (row["id"],)):
            data = json.loads(attempt["payload_json"])
            question = snapshot["questions"][data["index"]]
            if question["id"] not in excluded and not data.get("correction", data["automatic"])["pending"]:
                wrong.append(question)
        if not wrong:
            raise Conflict("Brak rozstrzygniętych błędów do powtórki.")
        ident = str(uuid4())
        exercise = {"questions": wrong, "settings": {"graded": False}, "version": VERSION}
        db.execute("""INSERT INTO session(id,subject_id,mode,status,snapshot_json,leading_device,started_at)
                      VALUES (?,'owner','questions','active',?,?,?)""", (ident, encode(exercise), actor, now()))
        self.library._event(db, "study", ident)
        return {"id": ident}

    def issue(self, db, row, snapshot, operation, editor):
        ident, action = operation["question"], operation["action"]
        if "bank" not in snapshot or not any(question["id"] == ident for question in snapshot["questions"]):
            raise Conflict("Brak pytania w wygenerowanym arkuszu.")
        if action == "exclude" and not editor:
            raise Conflict("Z wyniku może wykluczyć pytanie urządzenie z prawem edycji.")
        db.execute("""INSERT INTO exam_issue VALUES (?,?,?,?)
                      ON CONFLICT(session_id,question_id) DO UPDATE SET
                      reason=excluded.reason,excluded=max(exam_issue.excluded,excluded.excluded)""",
                   (row["id"], ident, operation["reason"].strip(), int(action == "exclude")))
        db.execute("UPDATE session SET revision=revision+1 WHERE id=?", (row["id"],))
        self.library._event(db, "study", row["id"])
