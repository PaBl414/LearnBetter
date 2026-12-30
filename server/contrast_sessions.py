"""Atomic, answer-blind submissions for the delayed contrast check."""

import json
from uuid import uuid4

from server import grading
from server.contrast import Contrast, ContrastChanged, expired, pair_version, result_evidence, row_key
from server.library import encode
from server.review_scheduler import utc_now


def bound_cycle(db, session, snapshot):
    return db.execute("""SELECT c.*,s.started_at FROM contrast_checkpoint c JOIN session s ON s.id=c.session_id
        WHERE c.id=? AND c.session_id=?""", (snapshot["contrast_checkpoint_id"], session["id"])).fetchone()


def require_active(db, session, snapshot, instant):
    cycle = bound_cycle(db, session, snapshot)
    if not cycle or cycle["status"] != "active" or expired(cycle, instant):
        raise ContrastChanged("contrast_closed")
    pair = db.execute("SELECT * FROM contrast_pair WHERE id=?", (cycle["pair_id"],)).fetchone()
    key = row_key(pair)
    index = Contrast.resolve(db, key)
    if snapshot.get("questions_hash") != cycle["questions_hash"] or pair_version(index, key)[1] != cycle["questions_hash"]:
        raise ContrastChanged()
    return cycle


def check_view(db, session, snapshot, actor, instant):
    cycle = bound_cycle(db, session, snapshot)
    active = session["status"] == "active"
    result = []
    summary = None
    pair_id = cycle["pair_id"] if cycle else None
    question = None
    if active:
        require_active(db, session, snapshot, instant)
        current = snapshot["questions"][session["position"]]
        question = {field: current[field] for field in ("id", "type", "prompt", "language", "direction")}
    elif session["position"] == 2 and (not cycle or cycle["status"] == "completed"):
        attempts = list(db.execute("SELECT * FROM attempt WHERE session_id=? ORDER BY rowid", (session["id"],)))
        if len(attempts) == 2:
            for attempt in attempts:
                data = json.loads(attempt["payload_json"])
                item = snapshot["questions"][data["index"]]
                result.append({"id": attempt["id"], "question_id": item["id"], "type": "written",
                               "card_id": attempt["card_id"],
                               "answer": data["answer"], "grade": data.get("correction", data["automatic"]),
                               "model": item["model"], "prompt": item["prompt"], "corrected": "correction" in data,
                               "rule_version": attempt["rule_version"], "explanation": ""})
            evidence = None
            if cycle:
                pair = db.execute("SELECT * FROM contrast_pair WHERE id=?", (pair_id,)).fetchone()
                key = row_key(pair)
                try:
                    index = Contrast.resolve(db, key)
                    if pair_version(index, key)[1] == cycle["questions_hash"]:
                        evidence = result_evidence(db, cycle, pair)
                except ContrastChanged:
                    pass
            summary = {"points": sum(item["grade"]["points"] for item in result), "maximum": 2, "streak": 0,
                       "wrong": [item["question_id"] for item in result if not item["grade"]["correct"]],
                       "pending": any(item["grade"]["pending"] for item in result),
                       "confirmed": bool(evidence and evidence["correct"] == 2)}
    return {"id": session["id"], "revision": session["revision"], "position": session["position"], "total": 2,
            "closed": not active, "graded": True, "can_answer": active and session["leading_device"] == actor,
            "question": question, "results": result, "summary": summary, "contrast_pair": pair_id,
            "contrast_check": True}


def submit_check(engine, db, session, snapshot, answer, instant=None):
    instant = instant or utc_now()
    cycle = require_active(db, session, snapshot, instant)
    if not isinstance(answer, str) or not answer.strip() or len(answer) > 4000:
        raise ContrastChanged("contrast_answer_required")
    at = instant.isoformat()
    index = session["position"]
    if index == 0:
        db.execute("INSERT INTO contrast_pending VALUES (?,?,?)", (cycle["id"], answer, at))
        db.execute("UPDATE session SET position=1,revision=revision+1 WHERE id=?", (session["id"],))
        # A replay only confirms reception. It cannot reveal either prompt or result.
        engine.library._event(db, "study", session["id"])
        return {"received": True, "closed": False}
    if index != 1:
        raise ContrastChanged()
    draft = db.execute("SELECT answer,answered_at FROM contrast_pending WHERE checkpoint_id=?", (cycle["id"],)).fetchone()
    if draft is None:
        raise ContrastChanged()
    for offset, (given, answered_at) in enumerate((tuple(draft), (answer, at))):
        question = snapshot["questions"][offset]
        grade = grading.evaluate(question, given)
        card, revision, _ = question["refs"][0]
        db.execute("INSERT INTO attempt VALUES (?,?,?,?,?,?,?,?)", (str(uuid4()), session["id"], card, revision,
                   encode({"index": offset, "answer": given, "automatic": grade}), int(grade["correct"]),
                   grading.VERSION, answered_at))
        engine.update_progress(db, question, grade)
    db.execute("DELETE FROM contrast_pending WHERE checkpoint_id=?", (cycle["id"],))
    db.execute("UPDATE session SET position=2,status='closed',revision=revision+1 WHERE id=?", (session["id"],))
    db.execute("UPDATE contrast_checkpoint SET status='completed',revision=revision+1 WHERE id=?", (cycle["id"],))
    db.execute("DELETE FROM contrast_checkpoint WHERE pair_id=? AND id<>? AND status IN ('completed','cancelled')",
               (cycle["pair_id"], cycle["id"]))
    db.execute("UPDATE contrast_pair SET revision=revision+1 WHERE id=?", (cycle["pair_id"],))
    engine.library._event(db, "study", session["id"])
    return {"received": True, "closed": True}
