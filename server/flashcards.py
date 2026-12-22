"""Shared flashcard player and transactional review queue."""

from copy import deepcopy
from datetime import datetime, timedelta
from hashlib import sha256
import json
from random import Random
from uuid import uuid4

from server.catalog import Catalog
from server.database import database
from server.library import Conflict, Missing, encode
from server.review_scheduler import algorithm, retention_setting, VERSION, day_bounds, schedule, utc_now


DEFAULTS = {"timezone": "Europe/Warsaw", "daily_limit": 20}
MAX_FORECAST_AGE = timedelta(minutes=10)


def key(card):
    return card["id"], card["knowledge_revision"]


def shuffled(ids, seed, last):
    order = list(ids)
    Random(seed).shuffle(order)
    if len(order) > 1 and order[0] == last:
        order[0], order[1] = order[1], order[0]
    return order


class Flashcards:
    def __init__(self, library, clock=utc_now):
        self.library = library
        self.catalog = Catalog(library)
        self.clock = clock

    @staticmethod
    def settings(db):
        row = db.execute("SELECT timezone,daily_limit FROM flashcard_settings WHERE owner='owner'").fetchone()
        return (dict(row) if row else dict(DEFAULTS)) | retention_setting(db)

    @staticmethod
    def due_count(db, instant):
        return db.execute("""SELECT count(*) FROM flashcard_schedule f JOIN card c
            ON c.id=f.card_id AND c.knowledge_revision=f.knowledge_revision JOIN material m ON m.id=c.material_id
            WHERE f.due_at<=? AND c.available=1 AND m.kind='set' AND m.trashed_at IS NULL AND m.archived_at IS NULL""",
                          (instant.isoformat(),)).fetchone()[0]

    def workload(self):
        with database(self.library.path, snapshot=True) as db:
            instant = self.clock()
            config = self.settings(db)
            end = day_bounds(instant + timedelta(days=29), config["timezone"])[1]
            rows = db.execute("""SELECT f.* FROM flashcard_schedule f JOIN card c
                ON c.id=f.card_id AND c.knowledge_revision=f.knowledge_revision JOIN material m ON m.id=c.material_id
                WHERE f.due_at<? AND c.available=1 AND m.kind='set' AND m.trashed_at IS NULL
                AND m.archived_at IS NULL ORDER BY f.due_at,c.id LIMIT 2001""", (end.isoformat(),)).fetchall()
            totals = {}
            for retention in (85, 90, 95):
                count = 0
                for row in rows[:2000]:
                    at = max(instant, datetime.fromisoformat(row["due_at"]))
                    memory = json.loads(row["state_json"])
                    for _ in range(31):
                        if at >= end:
                            break
                        count += 1
                        memory = schedule(row["card_id"], memory, 3, at, retention)
                        at = datetime.fromisoformat(memory["due"])
                totals[retention] = count
            return {"reviews": totals, "cards": min(len(rows), 2000), "sampled": len(rows) > 2000}

    def home(self):
        with database(self.library.path, snapshot=True) as db:
            settings = self.settings(db)
            active = db.execute("SELECT id,mode,scope FROM flashcard_player WHERE active=1").fetchone()
            return {"settings": settings, "active": dict(active) if active else None,
                    "introduced": len(self.introduced(db, self.clock(), settings)), "due": self.due_count(db, self.clock())}

    @staticmethod
    def introduced(db, instant, settings):
        start, end = day_bounds(instant, settings["timezone"])
        return {row[0] for row in db.execute("""SELECT DISTINCT card_id FROM flashcard_schedule
                WHERE introduced_at>=? AND introduced_at<?""", (start.isoformat(), end.isoformat()))}

    def configure(self, actor, command, settings):
        def apply(db):
            db.execute("""INSERT INTO flashcard_settings VALUES ('owner',?,?) ON CONFLICT(owner)
                DO UPDATE SET timezone=excluded.timezone,daily_limit=excluded.daily_limit""",
                       (settings["timezone"], settings["daily_limit"]))
            current = retention_setting(db)
            proposed = settings.get("retention") or current["retention"]
            if proposed != current["retention"]:
                current = {"retention": proposed, "retention_version": current["retention_version"] + 1}
                db.execute("INSERT OR REPLACE INTO study_setting VALUES ('retention',?)", (encode(current),))
            self.library._event(db, "study")
            return settings | current
        return self.library._command(actor, command, "flashcards/settings", settings, apply)

    def snapshot(self, db, set_id, origin):
        if origin:
            row = db.execute("""SELECT mode,status,snapshot_json FROM session WHERE id=? AND subject_id='owner'
                             AND mode IN ('cards','game')""", (origin,)).fetchone()
            if row is None:
                raise Missing("Brak zakresu fiszek.")
            snapshot = json.loads(row["snapshot_json"])
            if row["mode"] == "cards":
                return snapshot
            if row["status"] != "closed" or snapshot["settings"]["game"] != "blocks":
                raise Missing("Brak zakresu fiszek.")
            by_answer = {(card["prompt"], card["answer"]): card["card"] for card in snapshot["pool"]}
            ids = {error.get("card") or by_answer.get((error["prompt"], error["expected"]))
                   for error in snapshot["state"]["errors"]}
            return [card for card in self.snapshot(db, snapshot["settings"]["set_id"], None) if card["id"] in ids]
        if set_id:
            cards = self.catalog._cards(db, [set_id])
        else:
            cards = db.execute("""SELECT c.*,m.default_language FROM card c JOIN material m ON c.material_id=m.id
                    WHERE m.kind='set' AND m.trashed_at IS NULL AND m.archived_at IS NULL AND c.available=1
                    ORDER BY m.id,c.position,c.id""")
        return [{name: row[name] for name in ("id", "material_id", "front", "back", "front_language",
                                              "back_language", "knowledge_revision")}
                | {"options": json.loads(row["options_json"])} for row in cards]

    @staticmethod
    def selected_cards(db, ids):
        if not ids or len(ids) > 100 or len(set(ids)) != len(ids):
            raise Conflict("Zakres musi zawierać od 1 do 100 różnych fiszek.")
        by_id = {row["id"]: dict(row) for row in db.execute("""SELECT c.id,c.material_id,c.front,c.back,
            c.front_language,c.back_language,c.revision,c.knowledge_revision,c.options_json
            FROM card c JOIN material m ON c.material_id=m.id
            WHERE c.id IN (SELECT value FROM json_each(?)) AND c.available=1 AND m.kind='set'
            AND m.archived_at IS NULL AND m.trashed_at IS NULL""", (encode(ids),))}
        if by_id.keys() != set(ids):
            raise Conflict("Część wybranych fiszek jest niedostępna. Sprawdź aktualny zakres.")
        return {ident: by_id[ident] for ident in ids}

    @staticmethod
    def selection_token(cards):
        versions = [(key, card["material_id"], card["revision"], card["knowledge_revision"]) for key, card in cards.items()]
        return sha256(encode(versions).encode("utf-8")).hexdigest()

    def selection_preview(self, ids):
        with database(self.library.path, snapshot=True) as db:
            cards = self.selected_cards(db, ids)
            if len({card["material_id"] for card in cards.values()}) != 1:
                raise Conflict("Wybierz fiszki z jednego zestawu.")
            instant, settings = self.clock(), self.settings(db)
            queue, _, schedules, _ = self.queue(db, {"order": ids}, cards, instant, settings)
            introduced = self.introduced(db, instant, settings)
            day = day_bounds(instant, settings["timezone"])[0].isoformat()
            used = introduced | {row[0] for row in db.execute(
                "SELECT card FROM offline_reservation WHERE day=? AND used=0", (day,))}
            available_without_slot = sum(key(cards[ident]) in schedules or ident in introduced for ident in queue)
            available_now = available_without_slot + min(len(queue) - available_without_slot, max(0, settings["daily_limit"] - len(used)))
            return {"count": len(cards), "available_now": available_now, "selection_token": self.selection_token(cards)}

    def start(self, actor, command, args):
        def apply(db):
            mode, set_id, origin = (args[name] for name in ("mode", "set_id", "origin"))
            active = db.execute("SELECT id FROM flashcard_player WHERE active=1").fetchone()
            if (active[0] if active else None) != args["replace"]:
                raise Conflict("Inne urządzenie otworzyło sesję. Odśwież wybór.")
            from server.study_coach import practice_batch
            batch = practice_batch(db, origin, self.clock())
            selected = args.get("selected")
            if selected is not None:
                if set_id is not None or origin is not None:
                    raise Conflict("Wybierz jeden zakres fiszek.")
                cards = self.selected_cards(db, selected)
                token = args.get("selection_token")
                if args.get("preview_required") and not token:
                    raise Conflict("Sprawdź podgląd wybranej partii.")
                if token and (len({card["material_id"] for card in cards.values()}) != 1 or token != self.selection_token(cards)):
                    raise Conflict("Zmieniła się wybrana partia. Sprawdź aktualny podgląd.")
                for card in cards.values():
                    card["options"] = json.loads(card.pop("options_json"))
                    card.pop("revision")
            elif batch:
                if mode != "browse" or args.get("answer_side") != batch["direction"]:
                    raise Conflict("Niewłaściwy kierunek lub tryb powtórki.")
                wanted = dict(batch["cards"])
                base = [card for card in self.snapshot(db, None, None)
                        if wanted.get(card["id"]) == card["knowledge_revision"]]
                order = {ident: index for index, (ident, _) in enumerate(batch["cards"])}
                base.sort(key=lambda card: order[card["id"]])
                cards = {card["id"]: card for card in base}
            else:
                cards = {card["id"]: card for card in self.snapshot(db, set_id, origin)}
            if not cards and not batch:
                raise Conflict("Brak pełnych fiszek w tym zakresie.")
            ids, ident = list(cards), str(uuid4())
            state = {"order": ids, "position": 0, "flipped": False, "offer": None, "marks": {},
                     "seed": args["seed"], "shuffle_count": 0, "ratings": 0, "speed": 3,
                     "auto_owner": None, "last": None}
            if active:
                db.execute("UPDATE flashcard_player SET active=0,revision=revision+1 WHERE id=?", (active[0],))
                self.library._event(db, "study", active[0])
            scope = {"set_id": set_id, "origin": origin}
            if args.get("answer_side"):
                scope["answer_side"] = args["answer_side"]
            if batch:
                scope["batch"] = {key: batch[key] for key in ("part", "parts", "total", "next")}
                scope["batch"]["skipped"] = len(batch["cards"]) - len(base)
            db.execute("INSERT INTO flashcard_player VALUES (?,1,?,?,?,?,NULL,1,?)",
                       (ident, mode, encode(scope), encode(cards), encode(state), self.clock().isoformat()))
            self.library._event(db, "study", ident)
            return {"id": ident}
        return self.library._command(actor, command, "flashcards/start", args, apply)

    @staticmethod
    def load(db, ident):
        row = db.execute("SELECT * FROM flashcard_player WHERE id=?", (ident,)).fetchone()
        if row is None:
            raise Missing("Brak sesji fiszek.")
        return row, json.loads(row["cards_json"]), json.loads(row["state_json"])

    @staticmethod
    def queue(db, state, cards, instant, settings):
        days = Flashcards.introduced(db, instant, settings)
        day = day_bounds(instant, settings["timezone"])[0].isoformat()
        reserved = {row[0] for row in db.execute("SELECT card FROM offline_reservation WHERE day=? AND used=0", (day,))}
        schedules = {(row["card_id"], row["knowledge_revision"]): row for row in db.execute("""
            SELECT * FROM flashcard_schedule WHERE card_id IN (SELECT value FROM json_each(?))
        """, (encode(state["order"]),))}
        current, fresh, future = [], [], []
        for ident in state["order"]:
            item = schedules.get(key(cards[ident]))
            if item is None:
                if ident not in reserved and (len(days | reserved) < settings["daily_limit"] or ident in days):
                    fresh.append(ident)
                elif settings["daily_limit"]:
                    future.append(day_bounds(instant, settings["timezone"])[1])
            else:
                due = datetime.fromisoformat(item["due_at"])
                if due <= instant:
                    current.append((due, ident))
                else:
                    future.append(due)
        current.sort(key=lambda pair: pair[0])
        return [ident for _, ident in current] + fresh, min(future, default=None), schedules, len(days)

    def view(self, ident, actor):
        with database(self.library.path, snapshot=True) as db:
            row, cards, state = self.load(db, ident)
            return self.describe(db, row, cards, state, actor, self.clock())

    @staticmethod
    def available(db, row, cards, state, instant, settings):
        if row["mode"] == "review":
            queue, future, schedules, introduced = Flashcards.queue(db, state, cards, instant, settings)
            offer = state["offer"]
            current = offer["card_id"] if offer and offer["card_id"] in queue else next(iter(queue), None)
            return current, future, schedules, introduced
        order, position = state["order"], state["position"]
        return order[position] if position < len(order) else None, None, {}, 0

    @staticmethod
    def fresh_offer(offer, instant, settings, previous):
        if not offer:
            return False
        stamped = datetime.fromisoformat(offer["at"])
        return (offer["state"] == previous and timedelta(0) <= instant - stamped <= MAX_FORECAST_AGE
                and offer.get("retention_version", 0) == settings["retention_version"]
                and day_bounds(stamped, settings["timezone"]) == day_bounds(instant, settings["timezone"]))

    def describe(self, db, row, cards, state, actor, instant):
        config = self.settings(db)
        current, future, schedules, introduced = self.available(db, row, cards, state, instant, config)
        card = cards.get(current)
        predictions, outcome = {}, None
        if card is not None:
            mark = db.execute("SELECT outcome FROM flashcard_self WHERE card_id=? AND knowledge_revision=?", key(card)).fetchone()
            outcome = mark[0] if mark else None
            memory = schedules.get(key(card))
            previous = json.loads(memory["state_json"]) if memory else None
            offer = state["offer"]
            if row["mode"] == "review" and offer and offer["card_id"] == current and self.fresh_offer(offer, instant, config, previous):
                predictions = {rating: schedule(card["id"], previous, rating, datetime.fromisoformat(offer["at"]), config["retention"])["due"]
                               for rating in range(1, 5)}
        flipped = bool(card and state["flipped"] and (row["mode"] != "review" or (
            state["offer"] and state["offer"]["card_id"] == current)))
        visible = dict(card) if card else None
        scope = json.loads(row["scope"])
        if visible and not flipped:
            answer_side = scope.get("answer_side", "front")
            prompt = "back" if answer_side == "front" else "front"
            visible.pop(answer_side)
            visible["options"] = {"media": {prompt: card["options"].get("media", {}).get(prompt)}}
        return {
            "id": row["id"], "revision": row["revision"], "active": bool(row["active"]), "mode": row["mode"],
            "scope": scope, "card": visible, "flipped": flipped,
            "position": state["position"], "total": len(state["order"]), "known": list(state["marks"].values()).count("known"),
            "learning": list(state["marks"].values()).count("learning"), "ratings": state["ratings"],
            "speed": state["speed"], "auto": state["auto_owner"] == actor, "auto_running": bool(state["auto_owner"]),
            "outcome": outcome, "can_undo": row["undo_json"] is not None, "predictions": predictions,
            "next_due": future.isoformat() if future else None, "server_time": instant.isoformat(), "introduced": introduced,
            "daily_limit": config["daily_limit"], "timezone": config["timezone"],
        }

    @staticmethod
    def set_self(db, ident, knowledge, outcome, changed_at=None):
        if outcome is None:
            db.execute("DELETE FROM flashcard_self WHERE card_id=? AND knowledge_revision=?", (ident, knowledge))
        else:
            db.execute("""INSERT INTO flashcard_self(card_id,knowledge_revision,outcome,changed_at) VALUES (?,?,?,?)
                          ON CONFLICT(card_id,knowledge_revision) DO UPDATE SET outcome=excluded.outcome,
                          changed_at=excluded.changed_at""", (ident, knowledge, outcome, changed_at))

    @staticmethod
    def save_memory(db, ident, knowledge, memory):
        if memory is None:
            db.execute("DELETE FROM flashcard_schedule WHERE card_id=? AND knowledge_revision=?", (ident, knowledge))
        else:
            db.execute("""INSERT INTO flashcard_schedule VALUES (?,?,?,?,?,?) ON CONFLICT(card_id,knowledge_revision)
                DO UPDATE SET state_json=excluded.state_json,due_at=excluded.due_at,introduced_at=excluded.introduced_at,
                              algorithm=excluded.algorithm""",
                       (ident, knowledge, memory["state_json"], memory["due_at"], memory["introduced_at"], memory["algorithm"]))

    def rate(self, db, row, card, previous, rating, at):
        config = retention_setting(db)
        version = algorithm(config)
        old = dict(previous) if previous else None
        reviewed = schedule(card["id"], json.loads(old["state_json"]) if old else None, rating, at, config["retention"])
        updated = {"state_json": encode(reviewed), "due_at": reviewed["due"],
                   "introduced_at": old["introduced_at"] if old else at.isoformat(), "algorithm": version}
        self.save_memory(db, *key(card), updated)
        event = str(uuid4())
        db.execute("INSERT INTO flashcard_rating VALUES (?,?,?,?,?,?,?,?,?,NULL)",
                   (event, row["id"], *key(card), rating, at.isoformat(), version, encode(old) if old else None, encode(updated)))
        return {"memory": old, "key": key(card), "rating_id": event}

    def change(self, ident, actor, command, operation):
        def apply(db):
            row, cards, state = self.load(db, ident)
            if not row["active"] or row["revision"] != command["base_revision"]:
                raise Conflict("Sesja zmieniła się na drugim urządzeniu.")
            instant, config = self.clock(), self.settings(db)
            current, _, memories, _ = self.available(db, row, cards, state, instant, config)
            action = operation["action"]
            undo = json.loads(row["undo_json"]) if row["undo_json"] else None
            mode = row["mode"]
            card = cards.get(current)
            if action == "undo":
                if undo is None:
                    raise Conflict("Brak zmiany do cofnięcia.")
                if "rating_id" in undo:
                    self.save_memory(db, *undo["key"], undo["memory"])
                    db.execute("UPDATE flashcard_rating SET undone_at=? WHERE id=?", (instant.isoformat(), undo["rating_id"]))
                elif "key" in undo:
                    self.set_self(db, *undo["key"], undo["outcome"], undo.get("changed_at"))
                mode = undo.get("mode", mode)
                state, undo = undo["state"], None
            elif action == "speed" and mode == "browse":
                state["speed"] = operation["speed"]
            elif action == "auto" and mode == "browse":
                state["auto_owner"] = actor if operation["enabled"] and card else None
            elif action in {"shuffle", "restart", "hard-only"}:
                if mode == "review" or (action == "hard-only" and mode != "sort"):
                    raise Conflict("Ta akcja jest niedostępna w tym trybie.")
                order = [ident for ident in state["order"] if state["marks"].get(ident) == "learning"] if action == "hard-only" else list(cards)
                if not order:
                    raise Conflict("Brak trudnych fiszek.")
                undo = {"state": deepcopy(state)}
                if action == "shuffle":
                    state["shuffle_count"] += 1
                    order = shuffled(order, state["seed"] + state["shuffle_count"], state["last"] or current)
                state.update(order=order, position=0, flipped=False, offer=None, marks={}, auto_owner=None)
            elif action == "browse" and mode == "review":
                mode = "browse"
                if undo is not None:
                    undo["mode"] = "review"
                state.update(order=list(cards), position=0, flipped=False, offer=None, auto_owner=None)
            elif action == "previous" and mode == "browse" and state["position"] > 0:
                undo = {"state": deepcopy(state)}
                state.update(position=state["position"] - 1, flipped=False)
            elif card is None:
                raise Conflict("Brak dostępnej fiszki.")
            elif action in {"flip", "forecast"}:
                if action == "forecast" and (mode != "review" or not state["flipped"]):
                    raise Conflict("Najpierw odsłoń fiszkę.")
                state["last"] = current
                state["flipped"] = not state["flipped"] if action == "flip" else True
                state["offer"] = None
                if mode == "review" and state["flipped"]:
                    memory = memories.get(key(card))
                    state["offer"] = {"card_id": current, "at": instant.isoformat(),
                                      "state": json.loads(memory["state_json"]) if memory else None,
                                      "retention_version": config["retention_version"]}
            elif action == "next" and mode == "browse":
                undo = {"state": deepcopy(state)}
                state.update(position=state["position"] + 1, flipped=False, last=current)
                if state["position"] >= len(state["order"]):
                    state["auto_owner"] = None
            elif action == "sort" and mode == "sort":
                old = db.execute("SELECT outcome,changed_at FROM flashcard_self WHERE card_id=? AND knowledge_revision=?", key(card)).fetchone()
                undo = {"state": deepcopy(state), "key": key(card), "outcome": old[0] if old else None,
                        "changed_at": old[1] if old else None}
                self.set_self(db, *key(card), operation["outcome"], instant.isoformat())
                state["marks"][current] = operation["outcome"]
                state.update(position=state["position"] + 1, flipped=False, last=current)
            elif action == "rate" and mode == "review":
                memory = memories.get(key(card))
                previous = json.loads(memory["state_json"]) if memory else None
                offer = state["offer"]
                if not state["flipped"] or not offer or offer["card_id"] != current or not self.fresh_offer(offer, instant, config, previous):
                    raise Conflict("Odśwież prognozę przed wystawieniem oceny.")
                undo = {"state": deepcopy(state)} | self.rate(
                    db, row, card, memory, operation["rating"], datetime.fromisoformat(offer["at"]))
                state.update(flipped=False, offer=None, last=current, ratings=state["ratings"] + 1)
            else:
                raise Conflict("Ta akcja jest niedostępna w tym trybie.")
            db.execute("UPDATE flashcard_player SET mode=?,state_json=?,undo_json=?,revision=revision+1 WHERE id=?",
                       (mode, encode(state), encode(undo) if undo is not None else None, ident))
            self.library._event(db, "study", ident)
            new_row, _, _ = self.load(db, ident)
            return self.describe(db, new_row, cards, state, actor, instant)
        return self.library._command(actor, command, "flashcards/action", [ident, operation], apply)
