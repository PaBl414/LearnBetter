"""Persist immutable questions, attempts and manual corrections."""

import json
from random import Random
from uuid import uuid4

from server.backup import media_key
from server.database import database, now
from server.grading import VERSION, evaluate, result
from server.library import Conflict, Missing, encode
from server.questions import FALLBACKS, build, choices, public
from server.review_scheduler import utc_now


FILTERS = {
    "set_id": "c.material_id=:set_id",
    "folder_id": "EXISTS (SELECT 1 FROM folder_material fm WHERE fm.folder_id=:folder_id AND fm.material_id=c.material_id)",
    "tag_id": "EXISTS (SELECT 1 FROM material_tag mt WHERE mt.tag_id=:tag_id AND mt.material_id=c.material_id)",
    "stars": "EXISTS (SELECT 1 FROM card_star cs WHERE cs.card_id=c.id)",
    "errors": "coalesce(progress.errors,0)>0",
    "selected": "c.id IN (SELECT value FROM json_each(:selected))",
    "flashcard_id": """c.id IN (SELECT scope.value FROM flashcard_player fp,
                       json_each(fp.state_json, '$.order') scope WHERE fp.id=:flashcard_id)""",
    "knowledge": """CASE WHEN coalesce(progress.total,0)=0 THEN 'new'
                   WHEN progress.total>=2 AND progress.errors=0 THEN 'known' ELSE 'learning' END=:knowledge""",
}


def reviewed_grade(question, decision, criteria, reviewer):
    maximum = question["maximum"]
    if question["type"] == "open":
        rubric = question["criteria"]
        if decision is not None or any(index >= len(rubric) for index in criteria) or len(set(criteria)) != len(criteria):
            raise Conflict("Nieprawidłowa ocena kryteriów.")
        points = sum(rubric[index]["points"] for index in criteria)
    elif decision is not None and not criteria:
        points = maximum if decision else 0
    else:
        raise Conflict("Wybierz poprawną albo błędną odpowiedź.")
    return result(points, maximum, "reviewer" if reviewer else "manual", criteria=criteria)


class Exercises:
    def __init__(self, library, clock=utc_now):
        self.library = library
        self.clock = clock

    def cards(self, db, filters):
        conditions = [clause for key, clause in FILTERS.items() if filters.get(key)]
        if not filters.get("set_id") and not filters.get("flashcard_id"):
            conditions.append("m.archived_at IS NULL")
        where = " AND ".join(["c.available=1", "m.kind='set'", "m.trashed_at IS NULL", *conditions])
        args = {**filters, "selected": encode(filters.get("selected", []))}
        return [dict(row) | {"options": json.loads(row["options_json"])} for row in db.execute(f"""
            SELECT c.*, m.default_language AS language FROM card c JOIN material m ON m.id=c.material_id
            LEFT JOIN (
              SELECT card_id,knowledge_revision,sum(attempt_count) AS total,sum(attempt_count-correct_count) AS errors
              FROM study_progress WHERE subject_id='owner' GROUP BY card_id,knowledge_revision
            ) progress ON progress.card_id=c.id AND progress.knowledge_revision=c.knowledge_revision
            WHERE {where} ORDER BY m.id,c.position,c.id
        """, args)]

    def prepare(self, db, settings):
        filters = settings["filters"]
        cards = self.cards(db, filters)
        if not cards:
            active = [key for key in FILTERS if filters.get(key)]
            removable = [key for key in active if self.cards(db, filters | {key: None})]
            return [], {"scope": 0, "available": 0, "remove": removable or active,
                        "suggestion": "Zakres jest pusty. Zmień wskazany filtr lub dodaj pełne karty."}
        digests = {value for row in cards for side in row["options"].get("media", {}).values()
                   for value in (side.get("image"), (side.get("audio") or {}).get("digest")) if value}
        present = {digest for digest in digests if (self.library.media_path(digest)).is_file()}
        questions = build(cards, settings["kind"], settings["direction"], settings["language"], settings["mode"],
                          settings["diacritics"], settings["count"], settings["seed"], present)
        warning = ""
        if len(questions) < settings["count"]:
            warning = FALLBACKS.get(settings["kind"], "Zmniejsz liczbę pytań albo poszerz zakres.")
            if settings["direction"] == "language" and not questions:
                warning = "Brak kart w wybranym języku odpowiedzi. Zmień język lub kierunek."
        return questions, {"scope": len(cards), "available": len(questions), "remove": [], "suggestion": warning}

    def preview(self, settings):
        with database(self.library.path, snapshot=True) as db:
            questions, details = self.prepare(db, settings)
            return details | {"example": public(questions[0], graded=settings["graded"]) if questions else None}

    def start(self, actor, command, settings):
        def apply(db):
            questions, details = self.prepare(db, settings)
            if not questions:
                raise Conflict(details["suggestion"])
            if len(questions) < settings["count"]:
                raise Conflict("Potwierdź mniejszą liczbę pytań w ustawieniach.")
            ident = str(uuid4())
            snapshot = {"settings": settings, "questions": questions, "version": VERSION}
            db.execute("""INSERT INTO session(id,subject_id,mode,status,snapshot_json,leading_device,started_at)
                          VALUES (?,'owner','questions','active',?,?,?)""", (ident, encode(snapshot), actor, now()))
            return {"id": ident}
        return self.library._command(actor, command, "assessment/start", settings, apply)

    def start_confusion(self, actor, command, material, direction, refs):
        from server.study_coach import comparable

        def apply(db):
            found = self.cards(db, {"set_id": material, "selected": [ref["id"] for ref in refs]})
            cards = {card["id"]: card for card in found}
            if len(cards) != 2 or any(ref["id"] not in cards or
                    ref["revision"] != cards[ref["id"]]["knowledge_revision"] for ref in refs):
                raise Conflict("Karty w tej parze si\u0119 zmieni\u0142y.")
            active = db.execute("SELECT 1 FROM material WHERE id=? AND archived_at IS NULL", (material,)).fetchone()
            first, second = (cards[ref["id"]] for ref in refs)
            prompt = "back" if direction == "front" else "front"
            if not active or any(not comparable(first[side]) or not comparable(second[side]) or
                                 comparable(first[side]) == comparable(second[side]) for side in ("front", "back")):
                raise Conflict("Nie mo\u017cna u\u017cy\u0107 tej pary.")
            rng = Random(command["operation_id"])
            questions = []
            for index, card in enumerate((first, second, second, first), 1):
                options = choices([{"label": item[direction]} for item in (first, second)], rng)
                questions.append({"id": f"q{index}", "type": "choice", "direction": direction,
                    "prompt": card[prompt], "language": card.get(prompt + "_language") or card["language"] or "pl",
                    "maximum": 1, "mode": "strict", "diacritics": True, "multiple": False, "choices": options,
                    "key": [option["id"] for option in options if option["label"] == card[direction]],
                    "refs": [[card["id"], card["knowledge_revision"], direction]],
                    "hint": "", "explanation": "", "model": card[direction]})
            ident = str(uuid4())
            snapshot = {"settings": {"graded": False}, "questions": questions, "version": VERSION,
                        "confusion_set": material}
            db.execute("""INSERT INTO session(id,subject_id,mode,status,snapshot_json,leading_device,started_at)
                          VALUES (?,'owner','questions','active',?,?,?)""", (ident, encode(snapshot), actor, now()))
            self.library._event(db, "study", ident)
            return {"id": ident}

        return self.library._command(actor, command, "assessment/confusion", [material, direction, refs], apply)

    @staticmethod
    def load(db, ident):
        session = db.execute("SELECT * FROM session WHERE id=? AND subject_id='owner' AND mode='questions'", (ident,)).fetchone()
        if session is None:
            raise Missing("Brak ćwiczenia.")
        return session, json.loads(session["snapshot_json"])

    @staticmethod
    def require_revision(session, command):
        if session["revision"] != command["base_revision"]:
            raise Conflict("Stan ćwiczenia się zmienił. Odśwież widok.")

    def view(self, ident, actor):
        with database(self.library.path, snapshot=True) as db:
            session, snapshot = self.load(db, ident)
            return self.state(db, session, snapshot, actor)

    def state(self, db, session, snapshot, actor):
        if snapshot.get("contrast_checkpoint_id"):
            from server.contrast_sessions import check_view
            return check_view(db, session, snapshot, actor, self.clock())
        questions = snapshot["questions"]
        graded = snapshot["settings"]["graded"]
        closed = session["status"] == "closed"
        attempts = []
        streak = points = 0
        pending = False
        wrong = []
        for attempt in db.execute("SELECT * FROM attempt WHERE session_id=? ORDER BY rowid", (session["id"],)):
            data = json.loads(attempt["payload_json"])
            grade = data.get("correction", data["automatic"])
            question = questions[data["index"]]
            points += grade["points"]
            streak = streak + 1 if grade["correct"] else 0
            pending |= grade["pending"]
            if not grade["correct"]:
                wrong.append(question["id"])
            if not graded or closed:
                attempts.append({
                    "id": attempt["id"], "question_id": question["id"], "type": question["type"],
                    "answer": data["answer"], "grade": grade, "corrected": "correction" in data, "model": question["model"], "explanation": question["explanation"],
                    "prompt": question["prompt"], "criteria": question.get("criteria"), "rule_version": attempt["rule_version"],
                    "choices": question.get("choices"), "left": question.get("left"),
                })
        reveal = not graded or closed
        maximum = sum(question["maximum"] for question in questions)
        return {"id": session["id"], "revision": session["revision"], "position": session["position"], "total": len(questions),
                "closed": closed, "graded": graded, "can_answer": session["leading_device"] == actor,
                "question": None if closed else public(questions[session["position"]], graded=graded),
                "results": attempts, "confusion_set": snapshot.get("confusion_set"),
                "summary": {"points": points, "maximum": maximum, "streak": streak, "wrong": wrong, "pending": pending}
                    if reveal else None}

    @staticmethod
    def contribution(question, grade):
        if question["type"] == "match" and grade["rule"] == "pairs":
            matched = set(grade["matched"])
            return [int(str(index) in matched) for index in range(1, len(question["refs"]) + 1)]
        return [int(grade["correct"])] * len(question["refs"])

    @classmethod
    def update_progress(cls, db, question, grade, previous=None):
        counted = not grade["pending"]
        old_counted = previous is not None and not previous["pending"]
        if not counted and not old_counted:
            return
        zero = [0] * len(question["refs"])
        new = cls.contribution(question, grade) if counted else zero
        before = cls.contribution(question, previous) if old_counted else zero
        for (card, knowledge, direction), success, old in zip(question["refs"], new, before):
            if not db.execute("SELECT 1 FROM card WHERE id=?", (card,)).fetchone():
                continue
            if not old_counted:
                db.execute("""INSERT INTO study_progress(subject_id,card_id,direction,knowledge_revision,correct_count,attempt_count)
                    VALUES ('owner',?,?,?,?,1) ON CONFLICT(subject_id,card_id,direction,knowledge_revision)
                    DO UPDATE SET correct_count=correct_count+excluded.correct_count,attempt_count=attempt_count+1""",
                           (card, direction, knowledge, success))
            elif success != old or not counted:
                db.execute("""UPDATE study_progress SET correct_count=max(0,correct_count+?),attempt_count=max(0,attempt_count+?)
                             WHERE subject_id='owner' AND card_id=? AND direction=? AND knowledge_revision=?""",
                           (success - old, int(counted) - 1, card, direction, knowledge))

    def takeover(self, ident, actor, command):
        def apply(db):
            row, snapshot = self.load(db, ident)
            self.require_revision(row, command)
            if row["status"] != "active":
                raise Conflict("To ćwiczenie zostało zakończone.")
            if snapshot.get("contrast_checkpoint_id"):
                from server.contrast_sessions import require_active
                require_active(db, row, snapshot, self.clock())
            db.execute("""UPDATE session SET leading_device=?,revision=revision+1,lease_revision=lease_revision+1
                          WHERE id=?""", (actor, ident))
            self.library._event(db, "study", ident)
            if snapshot.get("contrast_checkpoint_id"):
                return {"taken_over": True}
            updated, snapshot = self.load(db, ident)
            return self.state(db, updated, snapshot, actor)
        return self.library._command(actor, command, "assessment/takeover", ident, apply)

    def submit(self, ident, question_id, actor, command, answer):
        def apply(db):
            session, snapshot = self.load(db, ident)
            self.require_revision(session, command)
            if session["status"] != "active" or session["leading_device"] != actor:
                raise Conflict("To urządzenie nie prowadzi tej próby.")
            index = session["position"]
            question = snapshot["questions"][index]
            if question_id != question["id"]:
                raise Conflict("To nie jest bieżące pytanie.")
            if snapshot.get("contrast_checkpoint_id"):
                from server.contrast_sessions import submit_check
                return submit_check(self, db, session, snapshot, answer, self.clock())
            grade = evaluate(question, answer)
            card, knowledge, _ = question["refs"][0]
            attached_card = card if db.execute("SELECT 1 FROM card WHERE id=?", (card,)).fetchone() else None
            db.execute("INSERT INTO attempt VALUES (?,?,?,?,?,?,?,?)", (str(uuid4()), ident, attached_card, knowledge,
                encode({"index": index, "answer": answer, "automatic": grade}), int(grade["correct"]), VERSION, now()))
            self.update_progress(db, question, grade)
            closed = index + 1 == len(snapshot["questions"])
            db.execute("UPDATE session SET position=position+1,revision=revision+1,status=? WHERE id=?",
                       ("closed" if closed else "active", ident))
            self.library._event(db, "study", ident)
            updated, _ = self.load(db, ident)
            return self.state(db, updated, snapshot, actor)
        return self.library._command(actor, command, "assessment/answer", [ident, question_id, answer], apply)

    def correct(self, ident, attempt_id, actor, command, decision, criteria, reviewer, undo=False):
        def apply(db):
            session, snapshot = self.load(db, ident)
            self.require_revision(session, command)
            if snapshot["settings"]["graded"]:
                if not reviewer or session["status"] != "closed":
                    raise Conflict("Zadanie oceniane może poprawić tylko prowadzący po zakończeniu.")
            elif session["leading_device"] != actor:
                raise Conflict("Ocenę zmienia urządzenie prowadzące próbę.")
            attempt = db.execute("SELECT * FROM attempt WHERE id=? AND session_id=?", (attempt_id, ident)).fetchone()
            if attempt is None:
                raise Missing("Brak próby.")
            data = json.loads(attempt["payload_json"])
            question = snapshot["questions"][data["index"]]
            previous = data.get("correction", data["automatic"])
            if undo:
                if "correction" not in data:
                    raise Conflict("Brak poprawki do cofnięcia.")
                data.pop("correction")
                grade = data["automatic"]
            else:
                grade = reviewed_grade(question, decision, criteria, snapshot["settings"]["graded"])
                data["correction"] = grade
            self.update_progress(db, question, grade, previous)
            db.execute("UPDATE attempt SET payload_json=?,correct=? WHERE id=?", (encode(data), int(grade["correct"]), attempt_id))
            db.execute("INSERT INTO assessment_correction VALUES (?,?,?,?,?,?)",
                       (str(uuid4()), attempt_id, actor, encode(previous), encode(grade), now()))
            db.execute("UPDATE session SET revision=revision+1 WHERE id=?", (ident,))
            self.library._event(db, "study", ident)
            updated, _ = self.load(db, ident)
            return self.state(db, updated, snapshot, actor)
        return self.library._command(actor, command, "assessment/correct", [ident, attempt_id, decision, criteria, undo] if undo else [ident, attempt_id, decision, criteria], apply)

    def add_alias(self, ident, attempt_id, actor, command):
        def apply(db):
            session, snapshot = self.load(db, ident)
            self.require_revision(session, command)
            if snapshot["settings"]["graded"] and session["status"] != "closed":
                raise Conflict("Najpierw zakończ zadanie oceniane.")
            attempt = db.execute("SELECT payload_json FROM attempt WHERE id=? AND session_id=?", (attempt_id, ident)).fetchone()
            if attempt is None:
                raise Missing("Brak próby.")
            data = json.loads(attempt[0])
            question = snapshot["questions"][data["index"]]
            alias = data["answer"]
            grade = data.get("correction", data["automatic"])
            if question["type"] not in {"written", "image", "dictation"} or not isinstance(alias, str) or not alias.strip() or len(alias.strip()) > 512 or not grade["correct"]:
                raise Conflict("Alias można dodać z poprawnej pojedynczej odpowiedzi tekstowej.")
            card_id, knowledge, side = question["refs"][0]
            card = db.execute("SELECT options_json,material_id,knowledge_revision FROM card WHERE id=? AND available=1", (card_id,)).fetchone()
            if card is None or card["knowledge_revision"] != knowledge:
                raise Conflict("Treść fiszki zmieniła się od czasu ćwiczenia.")
            options = json.loads(card["options_json"])
            aliases = options.setdefault("assessment", {}).setdefault(side, {}).setdefault("aliases", [])
            if alias.strip() not in aliases:
                if len(aliases) >= 16:
                    raise Conflict("Limit aliasów dla strony został osiągnięty.")
                aliases.append(alias.strip())
                db.execute("UPDATE card SET options_json=?,revision=revision+1 WHERE id=?", (encode(options), card_id))
                db.execute("UPDATE material SET revision=revision+1,updated_at=? WHERE id=?", (now(), card["material_id"]))
                self.library._event(db, "library", card["material_id"])
            return {"ok": True}
        return self.library._command(actor, command, "assessment/alias", [ident, attempt_id], apply)

    def retry_errors(self, ident, actor, command, reviewer):
        def apply(db):
            session, snapshot = self.load(db, ident)
            self.require_revision(session, command)
            if snapshot.get("contrast_checkpoint_id"):
                raise Conflict("Powtórkę tej pary rozpocznij w widoku mylonych pojęć.")
            if session["status"] != "closed" or (snapshot["settings"]["graded"] and not reviewer):
                raise Conflict("Kolejka jest dostępna po zakończeniu ćwiczenia.")
            state = self.state(db, session, snapshot, actor)
            needs_retry = set(state["summary"]["wrong"])
            questions = [question for question in snapshot["questions"] if question["id"] in needs_retry]
            if not questions:
                raise Conflict("Brak błędów do powtórki.")
            new_id = str(uuid4())
            repeated = {**snapshot, "questions": questions, "settings": {**snapshot["settings"], "graded": False}}
            db.execute("""INSERT INTO session(id,subject_id,mode,status,snapshot_json,leading_device,started_at)
                          VALUES (?,'owner','questions','active',?,?,?)""", (new_id, encode(repeated), actor, now()))
            return {"id": new_id}
        return self.library._command(actor, command, "assessment/retry", ident, apply)
