"""Evidence and ranking for independently confused cards in one material."""

from collections import defaultdict
from dataclasses import astuple, dataclass
from datetime import datetime, time, timedelta, timezone
from hashlib import sha256
import json
from random import Random
from uuid import uuid4

from server import grading, questions
from server.database import database
from server.library import Conflict, Missing, encode
from server.progress import ProgressReport
from server.review_scheduler import utc_now
from server.study_coach import comparable, confusion_answer_index, confusion_cards, refresh_delay, saved_attempts


@dataclass(frozen=True)
class ContrastRules:
    version: int = 1
    evidence_window: timedelta = timedelta(days=30)
    minimum_sessions: int = 2
    break_length: timedelta = timedelta(hours=12)
    active_lifetime: timedelta = timedelta(hours=24)
    snooze_length: timedelta = timedelta(days=7)
    page_size: int = 20


RULES = ContrastRules()
SIDES = ("front", "back")


@dataclass(frozen=True, order=True)
class PairKey:
    material_id: str
    a_id: str
    b_id: str
    a_knowledge: int
    b_knowledge: int
    direction: str


@dataclass(frozen=True)
class Swap:
    attempt_id: str
    session_id: str
    at: datetime
    seq: int
    from_a: bool
    given: str


@dataclass(frozen=True)
class Suggestion:
    key: PairKey
    a_to_b: int
    b_to_a: int
    sessions: int
    latest: datetime
    last_attempt_id: str


def answer_terms(values, *, diacritics=False):
    normalized = set()
    for value in values:
        normalized.update((comparable(value), grading.text(value, diacritics=diacritics)))
    normalized.discard("")
    return normalized


def plain_item(value, language):
    return bool(comparable(value)) and not any(marker in value for marker in ("$", r"\(", r"\[", "{{", "}}")) and (
        grading.number(value, language) is None)


class ContrastIndex:
    """Current questions and answer ownership shared by suggestions and pair validation."""

    def __init__(self, cards):
        self.cards = cards
        self.variants = {}
        self.items = {}
        self.prompts = defaultdict(set)
        for card in cards.values():
            decoded = card | {"options": json.loads(card["options_json"])}
            for side in SIDES:
                item = questions.candidate(decoded, side)
                ident = card["id"]
                prompt = questions.plain(item["prompt"])
                author = item["author"]
                variants = (item["answer"], *item["aliases"])
                self.variants[ident, side] = variants
                self.prompts[card["material_id"], side, grading.text(prompt, diacritics=False)].add(ident)
                if (any(author.get(field) for field in ("required", "numeric", "formula", "cloze", "rubric")) or
                        not all(plain_item(value, item["language"]) for value in (prompt, *variants))):
                    continue
                self.items[ident, side] = item
        self.answers = confusion_answer_index(cards, lambda card, side: answer_terms(self.variants[card["id"], side]))
        self._eligible = {}

    def eligible(self, ident, direction):
        key = ident, direction
        if key not in self._eligible:
            item = self.items.get(key)
            if item is None:
                return False
            scope = item["card"]["material_id"], direction
            prompt = grading.text(questions.plain(item["prompt"]), diacritics=False)
            self._eligible[key] = self.prompts[(*scope, prompt)] == {ident} and all(
                self.answers[(*scope, variant)] == {ident} for variant in answer_terms(self.variants[key]))
        return self._eligible[key]

    def pair(self, first, second, direction):
        if first == second or not self.eligible(first, direction) or not self.eligible(second, direction):
            return None
        a, b = sorted((first, second))
        left, right = self.cards[a], self.cards[b]
        if left["material_id"] != right["material_id"]:
            return None
        return PairKey(left["material_id"], a, b, left["knowledge_revision"], right["knowledge_revision"], direction)

    def replacement(self, asked, direction, given, *, diacritics):
        scope = self.cards[asked]["material_id"], direction
        terms = answer_terms((given,), diacritics=diacritics)
        targets = set().union(*(self.answers.get((*scope, term), ()) for term in terms))
        if len(targets) != 1 or asked in targets:
            return None
        target = next(iter(targets))
        # If accents count, an unaccented alternative must actually be recorded for the target.
        if not terms.intersection(answer_terms(self.variants[target, direction], diacritics=diacritics)):
            return None
        return target


def instant_utc(value):
    moment = datetime.fromisoformat(value)
    return moment.astimezone(timezone.utc) if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def collect_swaps(db, instant, index, *, prepared=None, rules=RULES):
    """Keep the original written attempt even when it yields no usable evidence."""
    resets = {row["card_id"]: max(row["history_attempt"], row["path_attempt"])
              for row in db.execute("SELECT card_id,history_attempt,path_attempt FROM progress_reset")}
    seen = set()
    swaps = defaultdict(list)
    mastered = {}
    earliest = instant - rules.evidence_window
    for attempt in saved_attempts(db) if prepared is None else prepared:
        question = attempt.question
        if question["type"] != "written" or len(question["refs"]) != 1:
            continue
        ident, revision, direction = question["refs"][0]
        card = index.cards.get(ident)
        if card is None or card["knowledge_revision"] != revision or direction not in SIDES:
            continue
        first = attempt.root_session_id, ident, revision, direction
        if first in seen:
            continue
        seen.add(first)
        scoring = question.get("key") or {}
        if (not isinstance(scoring, dict) or scoring.get("all") or len(scoring.get("answers", ())) != 1 or
                attempt.mode == "offline" or attempt.confusion or
                not attempt.results_available or attempt.helped or attempt.recorded_help or attempt.corrected or
                attempt.excluded or attempt.grade["pending"] or attempt.grade["rule"] in {"empty", "legacy"} or
                not isinstance(attempt.answer, str) or not attempt.answer.strip() or attempt.seq <= resets.get(ident, 0) or
                not index.eligible(ident, direction)):
            continue
        at = instant_utc(attempt.at)
        if not earliest <= at <= instant:
            continue
        if attempt.grade["correct"]:
            key = ident, direction
            order = at, attempt.seq
            mastered[key] = max(mastered.get(key, order), order)
            continue
        target = index.replacement(ident, direction, attempt.answer, diacritics=question.get("diacritics", True))
        if target is not None and (key := index.pair(ident, target, direction)) is not None:
            swaps[key].append(Swap(attempt.id, attempt.root_session_id, at, attempt.seq, ident == key.a_id, attempt.answer))
    return swaps, mastered


def ranked_suggestions(db, instant, set_id=None, *, prepared=None, rules=RULES):
    """One ranking for the list and its short preview; this read creates no records."""
    index = ContrastIndex(confusion_cards(db, set_id, authored=True))
    swaps, mastered = collect_swaps(db, instant, index, prepared=prepared, rules=rules)
    return rank(swaps, mastered, rules)


def rank(swaps, mastered, rules=RULES):
    suggestions = []
    for key, evidence in swaps.items():
        sessions = len({item.session_id for item in evidence})
        if sessions < rules.minimum_sessions:
            continue
        # Stable attempt IDs give a deterministic tie break after import.
        latest = max(evidence, key=lambda item: (item.at, item.attempt_id))
        latest_order = max((item.at, item.seq) for item in evidence)
        if all(mastered.get((card, key.direction), latest_order) > latest_order for card in (key.a_id, key.b_id)):
            continue
        a_to_b = sum(item.from_a for item in evidence)
        suggestions.append(Suggestion(key, a_to_b, len(evidence) - a_to_b, sessions, latest.at, latest.attempt_id))
    return sorted(suggestions, key=lambda item: (-item.sessions, -item.latest.timestamp(), item.key))


class ContrastChanged(Conflict):
    def __init__(self, code="contrast_changed", **details):
        super().__init__("Stan pary się zmienił. Odśwież widok.")
        self.code, self.details = code, details


def digest(value):
    return sha256(encode(value).encode("utf-8")).hexdigest()


def row_key(row):
    return PairKey(*(row[key] for key in ("material_id", "a_id", "b_id", "a_knowledge", "b_knowledge", "direction")))


def eligible_at(instant, zone):
    tomorrow = instant.astimezone(zone).date() + timedelta(days=1)
    midnight = datetime.combine(tomorrow, time.min, tzinfo=zone).astimezone(timezone.utc)
    return max(instant.astimezone(timezone.utc) + RULES.break_length, midnight)


def pair_questions(index, key):
    cards = [index.items[card, key.direction]["card"] for card in (key.a_id, key.b_id)]
    return questions.build(cards, "written", key.direction, "pl", "strict", True, 2, 0, set())


def pair_version(index, key):
    sheet = pair_questions(index, key)
    if len(sheet) != 2:
        raise ContrastChanged()
    fields = ("type", "prompt", "model", "language", "key", "refs", "mode", "diacritics")
    grading_hash = digest([grading.VERSION, RULES.version, [{field: q[field] for field in fields} for q in sheet]])
    token = digest([grading_hash, [index.cards[card]["revision"] for card in (key.a_id, key.b_id)]])
    return sheet, grading_hash, token


def saved_pair(db, ident):
    pair = db.execute("SELECT * FROM contrast_pair WHERE id=?", (ident,)).fetchone()
    if pair is None:
        raise Missing("Brak dostępnej pary.")
    return pair


def check_revision(pair, command):
    if command["base_revision"] != pair["revision"]:
        raise ContrastChanged()


def find_pair(db, key):
    return db.execute("""SELECT * FROM contrast_pair WHERE material_id=? AND a_id=? AND b_id=?
        AND a_knowledge=? AND b_knowledge=? AND direction=?""", astuple(key)).fetchone()


def open_cycle(db, ident):
    return db.execute("""SELECT c.*,s.started_at FROM contrast_checkpoint c LEFT JOIN session s ON s.id=c.session_id
        WHERE c.pair_id=? AND c.status IN ('armed','active')""", (ident,)).fetchone()


def cancel_cycles(db, cycles):
    for cycle in cycles:
        db.execute("DELETE FROM contrast_pending WHERE checkpoint_id=?", (cycle["id"],))
        db.execute("UPDATE contrast_checkpoint SET status='cancelled',revision=revision+1 WHERE id=?", (cycle["id"],))
        if cycle["session_id"]:
            db.execute("UPDATE session SET status='closed',revision=revision+1 WHERE id=? AND status='active'",
                       (cycle["session_id"],))
    for pair_id in {cycle["pair_id"] for cycle in cycles}:
        db.execute("""DELETE FROM contrast_checkpoint WHERE pair_id=:pair AND status='cancelled'
            AND cycle<(SELECT max(cycle) FROM contrast_checkpoint WHERE pair_id=:pair)""", {"pair": pair_id})


def affected_cycles(db, ids):
    return list(db.execute("""SELECT c.* FROM contrast_checkpoint c JOIN contrast_pair p ON p.id=c.pair_id
        WHERE c.status IN ('armed','active') AND (p.a_id IN (SELECT value FROM json_each(:ids))
        OR p.b_id IN (SELECT value FROM json_each(:ids))) ORDER BY c.id""", {"ids": encode(ids)}))


def expired(cycle, instant):
    return cycle["status"] == "active" and (not cycle["started_at"] or
        instant >= instant_utc(cycle["started_at"]) + RULES.active_lifetime)


def expire_checks(library, instant=None):
    instant = instant or utc_now()
    cutoff = (instant - RULES.active_lifetime).isoformat()
    sql = """SELECT c.* FROM contrast_checkpoint c LEFT JOIN session s ON s.id=c.session_id
             WHERE c.status='active' AND (s.started_at IS NULL OR s.started_at<=?)"""
    with database(library.path) as db:
        if not db.execute(sql, (cutoff,)).fetchone():
            return
    with database(library.path, write=True) as db:
        cycles = list(db.execute(sql, (cutoff,)))
        cancel_cycles(db, cycles)
        for cycle in cycles:
            library._event(db, "study", cycle["session_id"])


def retire_suggestions(library, instant=None):
    instant = instant or utc_now()
    cutoff = (instant - RULES.evidence_window).isoformat()
    sql = """SELECT p.* FROM contrast_pair p WHERE p.origin='suggested' AND p.created_at<?
        AND (p.snoozed_until IS NULL OR p.snoozed_until<=?)
        AND NOT EXISTS(SELECT 1 FROM contrast_note WHERE pair_id=p.id)
        AND NOT EXISTS(SELECT 1 FROM contrast_checkpoint WHERE pair_id=p.id AND status<>'cancelled')"""
    args = cutoff, instant.isoformat()
    with database(library.path) as db:
        if not db.execute(sql, args).fetchone():
            return
    with database(library.path, write=True) as db:
        candidates = list(db.execute(sql, args))
        if not candidates:
            return
        index = ContrastIndex(confusion_cards(db, None, authored=True))
        evidence, _ = collect_swaps(db, instant, index)
        retired = [row["id"] for row in candidates if not evidence.get(row_key(row))]
        db.executemany("DELETE FROM contrast_pair WHERE id=?", ((ident,) for ident in retired))
        if retired:
            library._event(db, "study")


def result_evidence(db, cycle, pair, *, with_sequence=False):
    if not cycle or cycle["status"] != "completed" or not cycle["session_id"]:
        return None
    session = db.execute("SELECT * FROM session WHERE id=? AND status='closed'", (cycle["session_id"],)).fetchone()
    if not session or instant_utc(session["started_at"]) < instant_utc(cycle["eligible_at"]):
        return None
    snapshot = json.loads(session["snapshot_json"])
    if snapshot.get("contrast_checkpoint_id") != cycle["id"] or snapshot.get("questions_hash") != cycle["questions_hash"]:
        return None
    expected = {(pair["a_id"], pair["a_knowledge"]), (pair["b_id"], pair["b_knowledge"])}
    cutoffs = dict(db.execute("""SELECT card_id,max(path_attempt,history_attempt) FROM progress_reset
        WHERE card_id IN (?,?)""", (pair["a_id"], pair["b_id"])))
    rows = list(db.execute("SELECT rowid AS seq,* FROM attempt WHERE session_id=? ORDER BY rowid", (session["id"],)))
    if len(rows) != 2 or len(snapshot.get("questions", ())) != 2:
        return None
    grades = []
    for offset, row in enumerate(rows):
        data = json.loads(row["payload_json"])
        ref = row["card_id"], row["knowledge_revision"]
        question = snapshot["questions"][offset]
        if (ref not in expected or data.get("index") != offset or row["seq"] <= cutoffs.get(ref[0], 0) or
                question["refs"] != [[*ref, pair["direction"]]] or
                question["type"] != "written" or data.get("helped") or "correction" in data or data["automatic"]["pending"]):
            return None
        expected.remove(ref)
        grades.append(data["automatic"]["correct"])
    result = {"correct": sum(grades), "at": rows[-1]["created_at"]}
    if with_sequence:
        result["seq"] = rows[-1]["seq"]
    return result


class Contrast:
    def __init__(self, library, clock=utc_now):
        self.library, self.clock = library, clock

    @staticmethod
    def resolve(db, key):
        index = ContrastIndex(confusion_cards(db, key.material_id, authored=True))
        actual = index.pair(key.a_id, key.b_id, key.direction)
        if actual != key:
            if all(ident in index.cards and index.cards[ident]["knowledge_revision"] == revision
                   for ident, revision in ((key.a_id, key.a_knowledge), (key.b_id, key.b_knowledge))):
                raise ContrastChanged("contrast_ambiguous")
            raise ContrastChanged("contrast_ineligible")
        return index

    @staticmethod
    def requested(material, cards, direction):
        (a, a_revision), (b, b_revision) = sorted(cards)
        return PairKey(material, a, b, a_revision, b_revision, direction)

    @staticmethod
    def comparison(index, key):
        sheet, _, token = pair_version(index, key)
        return {"token": token, "cards": [
            {name: index.cards[ident][name] for name in ("id", "front", "back", "front_language", "back_language")}
            | {"prompt": question["prompt"], "answer": question["model"], "language": question["language"],
               "options": {"media": {key.direction: index.items[ident, key.direction]["answer_media"]}}}
            for ident, question in zip((key.a_id, key.b_id), sheet)]}

    def preview(self, material, cards, direction):
        key = self.requested(material, cards, direction)
        with database(self.library.path, snapshot=True) as db:
            index = self.resolve(db, key)
            existing = find_pair(db, key)
            _, _, token = pair_version(index, key)
            if existing and (cycle := open_cycle(db, existing["id"])) and not expired(cycle, self.clock()):
                return {"id": existing["id"], "revision": existing["revision"], "locked": True, "token": token,
                        "eligible_at": cycle["eligible_at"], "session_id": cycle["session_id"]}
            return self.comparison(index, key) | {"id": existing["id"] if existing else None, "locked": False}

    def save(self, actor, command, material, cards, direction, token, origin):
        key = self.requested(material, cards, direction)

        def apply(db):
            index = self.resolve(db, key)
            if pair_version(index, key)[2] != token:
                raise ContrastChanged()
            existing = find_pair(db, key)
            if existing:
                return {"id": existing["id"]}
            if origin == "suggested" and not any(item.key == key for item in ranked_suggestions(db, self.clock(), material)):
                raise ContrastChanged()
            ident = str(uuid4())
            db.execute("""INSERT INTO contrast_pair(id,material_id,a_id,b_id,a_knowledge,b_knowledge,direction,origin,created_at)
                VALUES (?,?,?,?,?,?,?,?,?)""", (ident, *astuple(key), origin, self.clock().isoformat()))
            self.library._event(db, "study", ident)
            return {"id": ident}

        return self.library._command(actor, command, "contrast/pair", [astuple(key), token, origin], apply)

    def list(self, set_id=None, status="practice", page=1):
        with database(self.library.path, snapshot=True) as db:
            return self.list_view(db, self.clock(), set_id, status, page)

    @staticmethod
    def list_view(db, instant, set_id=None, status="practice", page=1, *, prepared=None):
        zone = ProgressReport.timezone(db)
        index = ContrastIndex(confusion_cards(db, set_id, authored=True))
        swaps, mastered = collect_swaps(db, instant, index, prepared=prepared)
        ranked = {item.key: item for item in rank(swaps, mastered)}
        known = {row_key(row): row for row in db.execute("""SELECT p.*,m.title,m.archived_at,
            EXISTS(SELECT 1 FROM contrast_note WHERE pair_id=p.id) has_note
            FROM contrast_pair p JOIN material m ON m.id=p.material_id
            WHERE m.trashed_at IS NULL AND (? IS NULL OR p.material_id=?)""", (set_id, set_id))}
        checkpoints = defaultdict(list)
        for row in db.execute("""SELECT c.*,s.started_at FROM contrast_checkpoint c
            JOIN contrast_pair p ON p.id=c.pair_id LEFT JOIN session s ON s.id=c.session_id
            WHERE (? IS NULL OR p.material_id=?) ORDER BY cycle DESC""", (set_id, set_id)):
            checkpoints[row["pair_id"]].append(row)
        titles = dict(db.execute("""SELECT id,title FROM material WHERE kind='set' AND archived_at IS NULL
            AND trashed_at IS NULL AND (? IS NULL OR id=?)""", (set_id, set_id)))
        counts = dict.fromkeys(("due", "practice", "waiting", "passed", "hidden"), 0)
        output, deadlines = [], []
        attempted = confirmed = 0
        last_by_id = {swap.attempt_id: swap for evidence in swaps.values() for swap in evidence}
        for key in known.keys() | ranked.keys():
            saved = known.get(key)
            evidence = swaps.get(key, [])
            current = index.pair(key.a_id, key.b_id, key.direction) == key
            cycle = latest = result = None
            reopened = False
            hidden = False
            if saved is not None:
                cycles = checkpoints[saved["id"]]
                cycle = next((row for row in cycles if row["status"] in {"active", "armed"} and not expired(row, instant)), None)
                latest = next((row for row in cycles if row["status"] == "completed"), None)
                hidden = bool(saved["archived_at"]) or not current
                if saved["snoozed_until"] and instant < instant_utc(saved["snoozed_until"]):
                    hidden = True
                    deadlines.append(instant_utc(saved["snoozed_until"]))
                if saved["ignored_through"]:
                    boundary = json.loads(saved["ignored_through"])
                    cutoff = instant_utc(boundary["at"])
                    last = last_by_id.get(boundary["id"])
                    recent = [item for item in evidence if item.at > cutoff or
                              (last and item.at == cutoff and item.seq > last.seq)]
                    hidden |= len({item.session_id for item in recent}) < RULES.minimum_sessions
                if current and latest and pair_version(index, key)[1] == latest["questions_hash"]:
                    result = result_evidence(db, latest, saved, with_sequence=True)
                if result:
                    at, seq = instant_utc(result["at"]).replace(microsecond=0), result.pop("seq")
                    reopened = any((entry.at.replace(microsecond=0), entry.seq) > (at, seq) for entry in evidence)
                    attempted += 1
                    confirmed += int(result["correct"] == 2 and not reopened)
                if not current and not saved["has_note"] and saved["origin"] != "manual" and not cycle:
                    continue
            if hidden:
                state = "hidden"
            elif cycle:
                due = instant_utc(cycle["eligible_at"])
                state = "due" if due <= instant else "waiting"
                if state == "waiting":
                    deadlines.append(due)
                if cycle["status"] == "active":
                    deadlines.append(instant_utc(cycle["started_at"]) + RULES.active_lifetime)
            elif result and result["correct"] == 2 and not reopened:
                state = "passed"
            else:
                state = "practice"
            counts[state] += 1
            summary = {"set_id": key.material_id, "material": saved["title"] if saved else titles[key.material_id],
                       "direction": key.direction, "status": state, "id": saved["id"] if saved else None,
                       "revision": saved["revision"] if saved else None, "origin": saved["origin"] if saved else "suggested",
                       "eligible_at": cycle["eligible_at"] if cycle else None, "session_id": cycle["session_id"] if cycle else None,
                       "stale": not current, "reopened": reopened, "result": result}
            sessions = len({item.session_id for item in evidence})
            latest_mistake = max((item.at for item in evidence), default=None)
            if not cycle and current:
                summary.update(a_to_b=sum(item.from_a for item in evidence), b_to_a=sum(not item.from_a for item in evidence),
                               sessions=sessions, last_error_at=latest_mistake.isoformat() if latest_mistake else None,
                               cards=[{"id": ident, "revision": version, "label": index.items[ident, key.direction]["prompt"]}
                                      for ident, version in ((key.a_id, key.a_knowledge), (key.b_id, key.b_knowledge))])
            if cycle:
                # The queue only identifies the material and how to resume the check.
                summary.pop("result")
                summary.pop("reopened")
            output.append((state != "due", -sessions, -(latest_mistake.timestamp() if latest_mistake else 0), key, summary))
        ordered = [item[-1] for item in sorted(output, key=lambda row: row[:-1])]
        filtered = [item for item in ordered if item["status"] == status]
        pages = (len(filtered) + RULES.page_size - 1) // RULES.page_size
        page = min(page, max(1, pages))
        delay = refresh_delay(db, instant, zone)
        if deadlines:
            delay = min(delay, max(1000, int((min(deadlines)-instant).total_seconds()*1000)+100))
        card_counts = defaultdict(int)
        for card in index.cards.values():
            card_counts[card["material_id"]] += 1
        return {"items": filtered[(page-1)*RULES.page_size:page*RULES.page_size], "counts": counts,
                "page": page, "page_count": pages, "total": len(filtered), "timezone": str(zone),
                "recommendation": next((item for item in ordered if item["status"] in {"due", "practice"}), None),
                "refresh_after_ms": delay, "confirmed": confirmed, "attempted": attempted,
                "can_choose": any(count >= 2 for count in card_counts.values())}

    def detail(self, ident):
        with database(self.library.path, snapshot=True) as db:
            pair = saved_pair(db, ident)
            instant = self.clock()
            cycle = open_cycle(db, ident)
            if cycle and expired(cycle, instant):
                cycle = None
            key = row_key(pair)
            title = db.execute("SELECT title FROM material WHERE id=?", (key.material_id,)).fetchone()[0]
            deadline = (instant_utc(cycle["started_at"]) + RULES.active_lifetime if cycle and cycle["session_id"]
                        else instant_utc(cycle["eligible_at"]) if cycle else None)
            response = {"id": ident, "set_id": key.material_id, "direction": key.direction, "revision": pair["revision"],
                        "material": title, "hidden": bool(pair["ignored_through"] or
                            (pair["snoozed_until"] and instant < instant_utc(pair["snoozed_until"]))),
                        "locked": bool(cycle), "eligible_at": cycle["eligible_at"] if cycle else None,
                        "session_id": cycle["session_id"] if cycle else None, "timezone": str(ProgressReport.timezone(db)),
                        "due": bool(cycle and instant >= instant_utc(cycle["eligible_at"])),
                        "refresh_after_ms": (max(1000, int((deadline-instant).total_seconds()*1000)+100)
                                             if deadline is not None and deadline > instant else None)}
            try:
                index = self.resolve(db, key)
            except ContrastChanged:
                return response | {"stale": True}
            _, version, token = pair_version(index, key)
            evidence = []
            if not cycle:
                swaps, _ = collect_swaps(db, self.clock(), index)
                for from_a in (True, False):
                    last = max((item for item in swaps.get(key, ()) if item.from_a == from_a),
                               key=lambda item: (item.at, item.seq), default=None)
                    if last:
                        evidence.append({"from_a": from_a, "given": last.given})
                response.update(self.comparison(index, key), evidence=evidence)
            if cycle:
                return response | {"token": token, "stale": version != cycle["questions_hash"]}
            latest = db.execute("""SELECT * FROM contrast_checkpoint WHERE pair_id=? AND status='completed'
                AND questions_hash=? ORDER BY cycle DESC LIMIT 1""", (ident, version)).fetchone()
            return response | {"token": token, "origin": pair["origin"], "can_ignore": bool(evidence),
                               "result": result_evidence(db, latest, pair)}

    def note(self, ident):
        with database(self.library.path, snapshot=True) as db:
            pair = saved_pair(db, ident)
            cycle = open_cycle(db, ident)
            if cycle and not expired(cycle, self.clock()):
                raise ContrastChanged("contrast_locked")
            note = db.execute("SELECT body FROM contrast_note WHERE pair_id=?", (ident,)).fetchone()
            return {"body": note[0] if note else "", "revision": pair["revision"]}

    def change_note(self, actor, command, ident, body, clear):
        def apply(db):
            pair = saved_pair(db, ident)
            check_revision(pair, command)
            cycle = open_cycle(db, ident)
            if cycle and not expired(cycle, self.clock()):
                raise ContrastChanged("contrast_locked")
            if not body and not clear:
                raise ContrastChanged("contrast_confirm")
            if body:
                self.resolve(db, row_key(pair))
                db.execute("""INSERT INTO contrast_note VALUES (?,?,?) ON CONFLICT(pair_id) DO UPDATE
                    SET body=excluded.body,updated_at=excluded.updated_at""", (ident, body, self.clock().isoformat()))
            else:
                db.execute("DELETE FROM contrast_note WHERE pair_id=?", (ident,))
            db.execute("UPDATE contrast_pair SET revision=revision+1 WHERE id=?", (ident,))
            self.library._event(db, "study", ident)
            return {"revision": pair["revision"] + 1}

        return self.library._command(actor, command, "contrast/note", [ident, body, clear], apply)

    def action(self, actor, command, ident, action, token=None):
        def apply(db):
            pair = saved_pair(db, ident)
            check_revision(pair, command)
            key, instant = row_key(pair), self.clock()
            cycle = open_cycle(db, ident)
            if cycle and expired(cycle, instant):
                cancel_cycles(db, [cycle])
                cycle = None
            out = {"id": ident}
            if action == "delete":
                if cycle:
                    cancel_cycles(db, [cycle])
                db.execute("DELETE FROM contrast_pair WHERE id=?", (ident,))
            elif action == "reveal":
                if cycle:
                    cancel_cycles(db, [cycle])
            elif action == "restore":
                db.execute("UPDATE contrast_pair SET snoozed_until=NULL,ignored_through=NULL WHERE id=?", (ident,))
            elif action == "snooze":
                end = (instant + RULES.snooze_length).isoformat()
                db.execute("UPDATE contrast_pair SET snoozed_until=? WHERE id=?", (end, ident))
            elif action == "ignore":
                index = self.resolve(db, key)
                evidence = collect_swaps(db, instant, index)[0].get(key, ())
                last = max(evidence, key=lambda item: (item.at, item.seq), default=None)
                if not last:
                    raise ContrastChanged()
                db.execute("UPDATE contrast_pair SET ignored_through=? WHERE id=?",
                           (encode({"id": last.attempt_id, "at": last.at.isoformat()}), ident))
            else:
                index = self.resolve(db, key)
                sheet, version, current_token = pair_version(index, key)
                if token != current_token:
                    raise ContrastChanged()
                if action == "arm":
                    if cycle:
                        if version != cycle["questions_hash"]:
                            raise ContrastChanged()
                        return out | {"eligible_at": cycle["eligible_at"]}
                    checkpoint = str(uuid4())
                    number = db.execute("SELECT coalesce(max(cycle),0)+1 FROM contrast_checkpoint WHERE pair_id=?", (ident,)).fetchone()[0]
                    boundary = eligible_at(instant, ProgressReport.timezone(db)).isoformat()
                    db.execute("""INSERT INTO contrast_checkpoint(id,pair_id,cycle,status,armed_at,eligible_at,questions_hash)
                                  VALUES (?,?,?,'armed',?,?,?)""", (checkpoint, ident, number, instant.isoformat(), boundary, version))
                    db.execute("DELETE FROM contrast_checkpoint WHERE pair_id=? AND status='cancelled'", (ident,))
                    out["eligible_at"] = boundary
                elif action == "start":
                    if not cycle or version != cycle["questions_hash"]:
                        raise ContrastChanged()
                    if instant < instant_utc(cycle["eligible_at"]):
                        raise ContrastChanged("contrast_early", eligible_at=cycle["eligible_at"])
                    if cycle["status"] == "active":
                        return out | {"session_id": cycle["session_id"]}
                    session = str(uuid4())
                    Random(session).shuffle(sheet)
                    snapshot = {"settings": {"graded": True, "weights": {"written": 1}}, "questions": sheet,
                                "contrast_checkpoint_id": cycle["id"], "questions_hash": version}
                    db.execute("""INSERT INTO session(id,material_id,subject_id,mode,status,snapshot_json,leading_device,started_at)
                                  VALUES (?,?,'owner','questions','active',?,?,?)""",
                               (session, key.material_id, encode(snapshot), actor, instant.isoformat()))
                    db.execute("""UPDATE contrast_checkpoint SET status='active',session_id=?,revision=revision+1 WHERE id=?""",
                               (session, cycle["id"]))
                    out["session_id"] = session
                else:
                    raise ValueError("Unsupported contrast action")
            if action != "delete":
                db.execute("UPDATE contrast_pair SET revision=revision+1 WHERE id=?", (ident,))
            self.library._event(db, "study", cycle["session_id"] if cycle and cycle["session_id"] else ident)
            return out

        return self.library._command(actor, command, "contrast/"+action, [ident, token], apply)

    def delete_preview(self, ident):
        with database(self.library.path, snapshot=True) as db:
            pair = saved_pair(db, ident)
            cycles = db.execute("SELECT count(*) FROM contrast_checkpoint WHERE pair_id=?", (ident,)).fetchone()[0]
            note = db.execute("SELECT 1 FROM contrast_note WHERE pair_id=?", (ident,)).fetchone()
            return {"revision": pair["revision"], "cycles": cycles, "has_note": bool(note)}

    def practice(self, ident, token, seed, *, step=None, answer=None):
        with database(self.library.path, snapshot=True) as db:
            pair = saved_pair(db, ident)
            cycle = open_cycle(db, ident)
            if cycle and not expired(cycle, self.clock()):
                raise ContrastChanged("contrast_locked")
            key = row_key(pair)
            index = self.resolve(db, key)
            sheet, _, current = pair_version(index, key)
            if token != current:
                raise ContrastChanged()
            rng = Random(seed)
            rng.shuffle(sheet)
            labels = [question["model"] for question in sheet]
            practice = []
            for question in sheet:
                choices = questions.choices([{"label": label} for label in labels], rng)
                practice.append(question | {"type": "choice", "choices": choices,
                                            "key": [choice["id"] for choice in choices if choice["label"] == question["model"]]})
            distractors = [item["card"] for (card, side), item in index.items.items()
                           if side == key.direction and card not in (key.a_id, key.b_id) and index.eligible(card, side)
                           and all(comparable(label) not in comparable(value) for label in (
                               *index.variants[key.a_id, key.direction], *index.variants[key.b_id, key.direction])
                               for value in (item["prompt"], *index.variants[card, side]))]
            distractors.sort(key=lambda card: card["id"])
            rng.shuffle(distractors)
            interruptions = questions.build(distractors[:2], "written", key.direction, "pl", "strict", True, 2, seed, set())
            for offset, question in enumerate(sheet):
                if offset < len(interruptions):
                    practice.append(interruptions[offset])
                elif offset == 0:
                    practice.append({"type": "pause"})
                practice.append(question)
            if step is None:
                return {"steps": [{name: question[name] for name in ("type", "prompt", "language", "choices") if name in question}
                                  | {"extra": any(question is item for item in interruptions)}
                                  for question in practice]}
            if not 0 <= step < len(practice) or practice[step]["type"] == "pause":
                raise ContrastChanged()
            question = practice[step]
            if ((question["type"] == "choice" and not isinstance(answer, list)) or
                    (question["type"] == "written" and not isinstance(answer, str))):
                raise ContrastChanged("contrast_answer_required")
            return {"grade": grading.evaluate(question, answer), "model": question["model"]}
