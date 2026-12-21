"""Resume individual games from frozen cards and server-owned boards."""

from collections import defaultdict, deque
from datetime import datetime
from hashlib import sha256
import json
import random
from secrets import randbelow
from time import time_ns
from uuid import uuid4
from zoneinfo import ZoneInfo

from server.database import database, now
from server.exercises import Exercises
from server.game_rules import (CELLS, FIGURES, can_place, daily_blocks, draw_blocks, new_block_challenge,
                               new_gems, place, start_daily_blocks, swap_gems)
from server.grading import text
from server.library import Conflict, Missing, encode
from server.questions import candidate, plain


VERSION = "games-1"
ORBIT_MS = 60_000
ORBIT_ITEMS = 10
DAILY_ZONE = ZoneInfo("Europe/Warsaw")
MINIMUM = {"pairs": 2, "orbit": 2, "blocks": 6, "gems": 6}


def label(value):
    return " ".join(text(plain(value), "strict", True).split())


def distinct_pairs(cards, direction):
    edges = defaultdict(dict)
    for card in cards:
        item = candidate(card, direction)
        left, right = label(item["prompt"]), label(item["answer"])
        if not left or not right:
            continue
        aliases = [item["answer"], *item["aliases"]]
        if len(item["author"].get("required", [])) == 1:
            aliases.extend(item["author"]["required"])
            if groups := item["author"].get("required_aliases"):
                aliases.extend(groups[0])
        edges[left].setdefault(right, {"card": card["id"], "version": card["knowledge_revision"],
            "prompt": item["prompt"], "answer": item["answer"], "answer_rich": card[direction], "aliases": aliases,
            "explanation": card["options"].get("explanation", "")})

    assigned, owners = {}, {}
    for first in edges:
        queue, seen, parents = deque([first]), {first}, {}
        free = None
        while queue and free is None:
            left = queue.popleft()
            for right in edges[left]:
                if right in parents:
                    continue
                parents[right] = left
                owner = owners.get(right)
                if owner is None:
                    free = right
                    break
                if owner not in seen:
                    seen.add(owner)
                    queue.append(owner)
        while free is not None:
            left = parents[free]
            prior = assigned.get(left)
            assigned[left] = free
            owners[free] = left
            free = prior
    return [edges[left][right] for left, right in assigned.items()]


def question(snapshot):
    order, state, settings = snapshot["order"], snapshot["state"], snapshot["settings"]
    number = state["quiz"]
    training = state.get("training")
    index = training[number][0] if training is not None else order[number % len(order)]
    card = snapshot["pool"][index]
    excluded = {label(value) for value in card["aliases"]}
    rng = random.Random(f"{settings['seed']}:question:{number}")
    pool = snapshot["pool"]
    start = rng.randrange(len(pool))
    wrong = []
    for step in range(len(pool)):
        other = pool[(start + step) % len(pool)]
        value = other["answer"]
        if label(value) not in excluded:
            wrong.append(value)
            if len(wrong) == 3:
                break
    options = [card["answer"], *wrong]
    rng.shuffle(options)
    return card, options, options.index(card["answer"])


def key_for(settings, material_version, cards, pair_count):
    category = {key: settings[key] for key in ("game", "set_id", "direction", "stars", "ranked")}
    if settings["game"] == "orbit":
        category["static"] = settings["static"]
    if settings["game"] == "pairs":
        category["pairs"] = min(settings["pairs"], pair_count)
    if settings["game"] in {"blocks", "gems"}:
        category["quiz"] = settings["quiz"]
    if settings["game"] == "blocks" and settings.get("block_mode", "classic") != "classic":
        category["block_mode"] = settings["block_mode"]
    versions = sorted((item["id"], item["knowledge_revision"]) for item in cards)
    return sha256(encode([VERSION, category, material_version, versions]).encode()).hexdigest()


def elapsed(state, instant):
    started = state["running_since"]
    return state["elapsed_ms"] + (max(0, instant - started) if started is not None else 0)


def due(snapshot, instant):
    settings = snapshot["settings"]
    return settings["game"] == "orbit" and settings.get("orbit_mode") != "training" and elapsed(snapshot["state"], instant) >= ORBIT_MS


def pair_round_size(pool, maximum):
    longest = max((max(len(plain(item["prompt"])), len(item["answer"])) for item in pool), default=0)
    return min(maximum, len(pool), 3 if longest > 240 else 4 if longest > 120 else 6)


def results_key(snapshot):
    daily = snapshot["state"].get("daily")
    return sha256(encode([snapshot["key"], daily]).encode()).hexdigest() if daily else snapshot["key"]


def adjust_orbit_pace(pace, passed):
    correct = pace["correct"] + 1 if passed else 0
    wrong = 0 if passed else pace["wrong"] + 1
    seconds = pace["seconds"]
    if correct == 3 or wrong == 2:
        seconds = max(6, min(24, seconds + (-2 if passed else 3)))
        correct = wrong = 0
    return {"seconds": seconds, "correct": correct, "wrong": wrong}


def orbit_stats(state):
    stored = state.get("orbit")
    if stored is not None:
        return stored
    # Older sessions did not store their streaks. The question index still counts
    # every correct answer and each mistake the player has acknowledged.
    correct = state["quiz"] - len(state["errors"]) + int(state["feedback"] is not None)
    return {"correct": max(0, correct), "streak": 0, "best": 0, "delta": 0}


def pair_cards_seen(snapshot):
    state = snapshot["state"]
    if "pair_seen" in state:
        return set(state["pair_seen"])
    seen = {state["tiles"][index][0] for index in state["removed"]}
    labels = {tile for error in state["errors"] for tile in (error["prompt"], error["given"])}
    seen.update(index for index, _ in state["tiles"]
                if labels.intersection((snapshot["pool"][index]["prompt"], snapshot["pool"][index]["answer"])))
    return seen


def study_summary(snapshot):
    state = snapshot["state"]
    if snapshot["settings"]["game"] == "pairs":
        matched = len(state["removed"]) // 2
        return {"correct": matched, "answered": matched + len(state["errors"]),
                "cards": len(pair_cards_seen(snapshot))}
    # Older games and very long games can have an incomplete event list.
    # Questions cycle through a fixed order. Only an unacknowledged mistake
    # is answered without having advanced the question index.
    answered = state["quiz"] + int(state["feedback"] is not None)
    training = state.get("training")
    cards = len({card for card, _ in training[:answered]}) if training is not None else min(answered, len(snapshot["order"]))
    return {"correct": max(0, answered - len(state["errors"])), "answered": answered, "cards": cards}


def fresh(snapshot, instant):
    settings = snapshot["settings"]
    game = settings["game"]
    rng = random.Random(settings["seed"])
    order = list(range(len(snapshot["pool"])))
    rng.shuffle(order)
    if snapshot.get("playable") is not None:
        playable = set(snapshot["playable"])
        order = [index for index in order if index in playable]
    state = {"phase": "play", "paused": False, "elapsed_ms": 0, "running_since": instant, "points": 0,
             "quiz": 0, "draws": 0, "errors": [], "feedback": None, "signal": None}
    if game == "pairs":
        tiles = [(index, side) for index in order[:settings["pairs"]] for side in ("prompt", "answer")]
        rng.shuffle(tiles)
        state.update(tiles=tiles, removed=[], penalties=0)
    elif game == "orbit":
        state["orbit"] = orbit_stats(state)
        if settings.get("orbit_mode") == "training":
            state["training"] = [(order[index % len(order)], False) for index in range(ORBIT_ITEMS)]
            if settings.get("orbit_pace") == "adaptive":
                state["pace"] = {"seconds": 12, "correct": 0, "wrong": 0}
                state["pace_start"] = 0
    elif game == "blocks":
        mode = settings.get("block_mode", "classic")
        if mode == "challenges":
            new_block_challenge(state, 0)
        elif mode == "daily":
            day = datetime.fromtimestamp(instant / 1000, DAILY_ZONE).date().isoformat()
            puzzle = daily_blocks(day)
            state["daily"] = {"day": day, "version": puzzle["version"], "assisted": False}
            start_daily_blocks(state, puzzle)
            state["daily_board"] = {key: puzzle[key] for key in ("board", "pieces", "goal")}
        else:
            state.update(board=[0] * CELLS, pieces=draw_blocks([0] * CELLS, rng, mode), lines=0)
    elif game == "gems":
        state.update(board=new_gems(rng), moves=20, spawned=0, waiting=0, cascades=[], shuffled=False)
    return {**snapshot, "order": order, "state": state}


class Games:
    def __init__(self, library, *, clock=None):
        self.library = library
        self.exercises = Exercises(library)
        self.clock = clock or (lambda: time_ns() // 1_000_000)

    def start(self, actor, command, settings):
        def apply(db):
            material = db.execute("SELECT title,revision FROM material WHERE id=? AND kind='set' AND trashed_at IS NULL",
                                  (settings["set_id"],)).fetchone()
            if material is None:
                raise Missing("Brak zestawu.")
            cards = self.exercises.cards(db, {"set_id": settings["set_id"], "stars": settings["stars"]})
            pool = distinct_pairs(cards, settings["direction"])
            game = settings["game"]
            if len(pool) < MINIMUM[game]:
                raise Conflict("Zakres zawiera za mało rozróżnialnych par.")
            actual = settings
            if game == "pairs":
                actual = settings | {"pairs": pair_round_size(pool, settings["pairs"])}
                if settings.get("pair_training"):
                    actual["ranked"] = False
            elif game == "orbit" and settings.get("orbit_mode") == "training":
                actual = settings | {"ranked": False, "static": True}
            if actual.get("orbit_pace") and not (game == "orbit" and settings.get("orbit_mode") == "training"):
                actual = actual | {"orbit_pace": "free"}
            if game == "orbit":
                if any(len(item["answer"]) > 55 or len(item["prompt"]) > 110 for item in pool):
                    actual = actual | {"static": True}
                # Each timed prompt needs at least one choice that is not an alias.
                answers = {label(item["answer"]) for item in pool}
                playable = [index for index, item in enumerate(pool)
                            if len(answers.intersection(label(alias) for alias in item["aliases"])) < len(answers)]
                if len(playable) < 2:
                    raise Conflict("Orbity wymagają co najmniej dwóch rozróżnialnych odpowiedzi.")
            else:
                playable = None
            snapshot = {"settings": actual, "title": material["title"], "pool": pool, "playable": playable,
                        "key": key_for(actual, material["revision"], cards, len(pool))}
            return self.insert(db, actor, snapshot, self.clock())
        return self.library._command(actor, command, "games/start", settings, apply)

    def insert(self, db, actor, snapshot, instant):
        ident = str(uuid4())
        started = fresh(snapshot, instant)
        material = db.execute("SELECT id FROM material WHERE id=?", (snapshot["settings"]["set_id"],)).fetchone()
        db.execute("""INSERT INTO session(id,material_id,subject_id,mode,status,snapshot_json,leading_device,started_at)
                      VALUES (?,?,'owner','game','active',?,?,?)""",
                   (ident, material[0] if material else None, encode(started), actor, now()))
        self.library._event(db, "study", ident)
        return {"id": ident}

    @staticmethod
    def load(db, ident):
        row = db.execute("SELECT * FROM session WHERE id=? AND mode='game' AND subject_id='owner'", (ident,)).fetchone()
        if row is None:
            raise Missing("Brak rozgrywki.")
        return row, json.loads(row["snapshot_json"])

    @staticmethod
    def podium(db, key):
        rows = db.execute("""SELECT id,points,elapsed_ms,mistakes,created_at,
                   dense_rank() OVER (ORDER BY metric) AS rank FROM game_result
                   WHERE board_key=? ORDER BY metric,created_at,id LIMIT 10""", (key,))
        return [dict(row) for row in rows]

    def expire(self, ident=None):
        instant = self.clock()
        sql = """SELECT id FROM session WHERE subject_id='owner' AND mode='game' AND status='active'
                 AND json_extract(snapshot_json,'$.settings.game')='orbit'
                 AND coalesce(json_extract(snapshot_json,'$.settings.orbit_mode'),'timed')='timed'
                 AND json_extract(snapshot_json,'$.state.running_since') IS NOT NULL
                 AND json_extract(snapshot_json,'$.state.running_since') + ? - json_extract(snapshot_json,'$.state.elapsed_ms') <= ?"""
        args = (ORBIT_MS, instant, ident) if ident else (ORBIT_MS, instant)
        with database(self.library.path) as db:
            ids = [row[0] for row in db.execute(sql + (" AND id=?" if ident else ""), args)]
        for key in ids:
            with database(self.library.path, write=True) as db:
                row, snapshot = self.load(db, key)
                if row["status"] == "active" and due(snapshot, instant):
                    self.finish(db, row, snapshot, instant)

    def recent(self):
        self.expire()
        with database(self.library.path, snapshot=True) as db:
            rows = db.execute("""SELECT s.id,s.status,s.started_at,g.points,g.elapsed_ms,
                    json_extract(s.snapshot_json,'$.settings.game') AS game,
                    json_extract(s.snapshot_json,'$.title') AS title
                    FROM session s LEFT JOIN game_result g ON g.id=s.id
                    WHERE s.subject_id='owner' AND s.mode='game' AND s.status<>'abandoned'
                    ORDER BY s.started_at DESC,s.rowid DESC""")
            return [dict(row) for row in rows]

    def view(self, ident, actor):
        self.expire(ident)
        with database(self.library.path, snapshot=True) as db:
            row, snapshot = self.load(db, ident)
            return self.describe(db, row, snapshot, actor, self.clock())

    def describe(self, db, row, snapshot, actor, instant):
        state = snapshot["state"]
        settings = snapshot["settings"]
        game, closed = settings["game"], row["status"] != "active"
        result = {"id": row["id"], "status": row["status"], "revision": row["revision"],
                  "settings": {key: value for key, value in settings.items() if key != "seed"},
                  "title": snapshot["title"], "paused": state["paused"], "phase": state["phase"],
                  "can_play": row["leading_device"] == actor, "running": state["running_since"] is not None and not closed,
                  "elapsed_ms": elapsed(state, instant), "points": state["points"], "mistakes": len(state["errors"]),
                  "penalties": state.get("penalties", 0), "moves": state.get("moves"), "signal": state["signal"],
                  "lines": state.get("lines", 0), "cascades": state.get("cascades", []), "shuffled": state.get("shuffled", False)}
        if game == "orbit":
            result["orbit"] = orbit_stats(state)
            if "pace" in state and not closed:
                result["pace"] = state.get("pace_feedback", state["pace"])
                result["pace_elapsed_ms"] = state.get("pace_frozen", max(0, elapsed(state, instant) - state["pace_start"]))
            if "training" in state:
                answered = state["quiz"] + int(state["feedback"] is not None)
                result["training_done"] = sum(not retry for _, retry in state["training"][:answered])
        if state["signal"] == "cascade":
            result["gem_steps"] = state.get("gem_steps", [])
        if game == "blocks" and (closed or not state["paused"]):
            result.update(board=state["board"], pieces=[FIGURES[piece] if piece is not None else None
                          for piece in state["pieces"]], challenge=state.get("challenge"))
        if "daily" in state:
            result["daily"] = state["daily"]
        if closed and game == "blocks":
            result["block_history"] = state.get("block_history", [])
        if closed:
            return result | {"errors": state["errors"], "study_summary": study_summary(snapshot),
                             "records": [] if "training" in state or settings.get("pair_training") else self.podium(db, results_key(snapshot))}
        if state["paused"]:
            return result
        if game == "pairs":
            removed = set(state["removed"])
            result["tiles"] = [None if index in removed else {
                               "label": snapshot["pool"][card].get("answer_rich", snapshot["pool"][card][side])
                               if side == "answer" else snapshot["pool"][card][side], "side": side}
                               for index, (card, side) in enumerate(state["tiles"])]
        if game == "gems":
            result["board"] = state["board"]
        if game == "orbit" or game != "pairs" and state["phase"] in {"question", "feedback"}:
            card, options, _ = question(snapshot)
            result["question"] = {"number": state["quiz"], "prompt": card["prompt"],
                                  "options": options if game == "orbit" or settings["quiz"] == "choice" and len(options) >= 2 else None}
        if state["phase"] == "feedback":
            result["feedback"] = state["feedback"]
        return result

    def finish(self, db, row, snapshot, instant):
        game, state = snapshot["settings"]["game"], snapshot["state"]
        time = elapsed(state, instant)
        if game == "orbit" and "training" not in state:
            time = min(ORBIT_MS, time)
        if game == "pairs":
            time += state["penalties"] * 1000
        metric = time if game == "pairs" else -state["points"]
        state.update(elapsed_ms=time, running_since=None, paused=False, phase="done")
        if "training" not in state and not snapshot["settings"].get("pair_training"):
            db.execute("INSERT OR IGNORE INTO game_result VALUES (?,?,?,?,?,?,?)",
                       (row["id"], results_key(snapshot), metric, state["points"], time, len(state["errors"]), now()))
        self.persist(db, row, snapshot, status="closed")

    def persist(self, db, row, snapshot, *, status=None, actor=None):
        db.execute("""UPDATE session SET snapshot_json=?,status=?,leading_device=?,revision=revision+1 WHERE id=?""",
                   (encode(snapshot), status or row["status"], actor or row["leading_device"], row["id"]))
        self.library._event(db, "study", row["id"])

    def change(self, ident, actor, command, operation):
        def apply(db):
            row, snapshot = self.load(db, ident)
            instant = self.clock()
            action = operation["action"]
            state = snapshot["state"]
            if row["status"] == "active" and due(snapshot, instant):
                self.finish(db, row, snapshot, instant)
                row, snapshot = self.load(db, ident)
                return self.describe(db, row, snapshot, actor, instant)
            if action != "conceal":
                self.exercises.require_revision(row, command)
            if action != "takeover" and not (action == "restart" and row["status"] != "active") and actor != row["leading_device"]:
                raise Conflict("Przejmij rozgrywkę na tym urządzeniu.")
            if action == "restart":
                if row["status"] == "active":
                    self.persist(db, row, snapshot, status="abandoned")
                seed = randbelow(2 ** 31)
                options = snapshot["settings"] | {"seed": seed}
                return self.insert(db, actor, snapshot | {"settings": options}, instant)
            if row["status"] != "active":
                return self.describe(db, row, snapshot, actor, instant)

            state["signal"] = None
            if action == "takeover":
                self.persist(db, row, snapshot, actor=actor)
            elif action in {"pause", "conceal", "resume"}:
                if action == "resume":
                    state["paused"] = False
                    if state["running_since"] is None:
                        state["running_since"] = instant
                else:
                    state["paused"] = True
                    if not snapshot["settings"]["ranked"]:
                        state.update(elapsed_ms=elapsed(state, instant), running_since=None)
                self.persist(db, row, snapshot)
            elif state["paused"]:
                raise Conflict("Najpierw wznów grę.")
            else:
                previous = state["quiz"]
                finished = self.play(snapshot, operation)
                if "pace" in state:
                    if state["quiz"] != previous:
                        state["pace_start"] = elapsed(state, instant)
                        state.pop("pace_frozen", None)
                        state.pop("pace_feedback", None)
                    elif state["phase"] == "feedback":
                        state["pace_frozen"] = max(0, elapsed(state, instant) - state["pace_start"])
                if finished:
                    self.finish(db, row, snapshot, instant)
                else:
                    self.persist(db, row, snapshot)
            updated, snapshot = self.load(db, ident)
            return self.describe(db, updated, snapshot, actor, instant)
        return self.library._command(actor, command, "games/action", [ident, operation], apply)

    def play(self, snapshot, operation):
        game, state = snapshot["settings"]["game"], snapshot["state"]
        action, phase = operation["action"], state["phase"]
        state["feedback"] = None
        state.pop("gem_steps", None)
        if action == "next" and phase == "feedback":
            if game == "pairs":
                state["phase"] = "play"
                return False
            state["quiz"] += 1
            if game == "orbit":
                state["phase"] = "play"
                if "training" in state:
                    return state["quiz"] >= len(state["training"])
            elif game == "blocks":
                state["phase"] = "question"
            else:
                state["phase"] = "question" if state["waiting"] else "play"
                return not state["waiting"] and state["moves"] == 0
            return False
        if phase != "feedback" and (action == "pick" and game == "orbit" or action == "answer" and phase == "question"):
            return self.answer(snapshot, operation)
        if phase != "play":
            raise Conflict("Najpierw rozstrzygnij pytanie.")
        if game == "blocks" and action == "block_hint" and "daily" in state:
            state["daily"]["assisted"] = True
            return False
        if game == "blocks" and action == "retry_challenge" and state.get("challenge", {}).get("failed"):
            challenge = state["challenge"]
            state.update(points=challenge["startPoints"], signal=None)
            if "daily" in state:
                start_daily_blocks(state, state["daily_board"])
            else:
                new_block_challenge(state, challenge["number"] - 1)
            return False
        if game == "pairs" and action == "pair":
            return self.pair(snapshot, operation["first"], operation["second"])
        if game == "blocks" and action == "place":
            return self.block(state, operation["piece"], operation["cell"])
        if game == "gems" and action == "swap":
            return self.gems(snapshot, operation["first"], operation["second"])
        raise Conflict("Ta akcja nie należy do tej gry.")

    @staticmethod
    def pair(snapshot, first, second):
        state = snapshot["state"]
        tiles, removed = state["tiles"], state["removed"]
        if first == second or max(first, second) >= len(tiles) or first in removed or second in removed:
            raise Conflict("Wybierz dwa dostępne pola.")
        card, side = tiles[first]
        other, other_side = tiles[second]
        state["pair_seen"] = sorted(pair_cards_seen(snapshot) | {card, other})
        right = snapshot["pool"][card]
        expected = right["answer" if side == "prompt" else "prompt"]
        given = snapshot["pool"][other][other_side]
        correct = card == other and side != other_side
        direction = snapshot["settings"]["direction"]
        if side == "answer":
            direction = "front" if direction == "back" else "back"
        if side != other_side:
            state.setdefault("study", []).append({"card": right["card"], "version": right.get("version"),
                "direction": direction, "at": now(), "correct": correct, "given": given, "model": expected})
        if card == other and side != other_side:
            removed.extend((first, second))
            state["points"] += 1
            state["signal"] = "correct"
            return len(removed) == len(tiles)
        state["penalties"] += 1
        right = snapshot["pool"][card]
        error = {"prompt": right[side], "given": given, "expected": expected,
                 "explanation": right["explanation"]}
        if side != other_side:
            error.update(card=right["card"], version=right.get("version"), direction=direction)
        state["errors"].append(error)
        if snapshot["settings"].get("pair_training"):
            state.update(phase="feedback", feedback=error | {"correct_target": None})
        state["signal"] = "wrong"
        return False

    @staticmethod
    def block(state, index, anchor):
        challenge = state.get("challenge")
        if challenge and challenge["failed"]:
            raise Conflict("Najpierw ponów wyzwanie.")
        if index >= len(state["pieces"]):
            raise Conflict("Brak tej figury.")
        piece = state["pieces"][index]
        if piece is None:
            raise Conflict("Ta figura jest już użyta.")
        result = place(state["board"], piece, anchor)
        state["lines"] = 0
        if result is None:
            state["signal"] = "invalid"
            return False
        history = state.setdefault("block_history", [])
        history.append({"board": list(state["board"]), "pieces": [FIGURES[p] if p is not None else None for p in state["pieces"]],
                        "piece": index, "cell": anchor, "after": result[0]})
        del history[:-3]
        state["board"], points, state["lines"] = result
        state["points"] += points
        state["signal"] = "placed"
        state["pieces"][index] = None
        if challenge:
            challenge["cleared"] += state["lines"]
            if challenge["cleared"] >= challenge["goal"]:
                state["phase"] = "question"
            else:
                challenge["failed"] = not can_place(state["board"], state["pieces"])
            return False
        if all(piece is None for piece in state["pieces"]):
            state["phase"] = "question"
            return False
        return not can_place(state["board"], state["pieces"])

    @staticmethod
    def gems(snapshot, first, second):
        state = snapshot["state"]
        rng = random.Random(f"{snapshot['settings']['seed']}:gems:{state['draws']}")
        steps = []
        result = swap_gems(state["board"], first, second, state["spawned"], rng, steps=steps)
        state.update(cascades=[], shuffled=False)
        if result is None:
            state["signal"] = "invalid"
            return False
        state["board"], state["spawned"], state["cascades"], state["waiting"], state["shuffled"] = result
        state["draws"] += 1
        state["moves"] -= 1
        state["points"] += 10 * sum(state["cascades"])
        state["phase"] = "question" if state["waiting"] else "play"
        state["signal"] = "cascade"
        state["gem_steps"] = steps
        return state["moves"] == 0 and not state["waiting"]

    @staticmethod
    def answer(snapshot, operation):
        state, settings = snapshot["state"], snapshot["settings"]
        game = settings["game"]
        item, options, correct = question(snapshot)
        choice = operation.get("target")
        written = game != "orbit" and (settings["quiz"] == "written" or len(options) < 2)
        if written:
            given = operation.get("text") or ""
            passed = bool(label(given)) and label(given) in {label(value) for value in item["aliases"]}
        else:
            if choice is not None and choice >= len(options):
                raise Conflict("Brak takiego wariantu.")
            given = options[choice] if choice is not None else ""
            passed = choice == correct
        evidence = state.setdefault("study", [])
        evidence.append({"card": item["card"], "version": item.get("version"), "at": now(),
                         "correct": passed, "given": given, "model": item["answer"]})
        if len(evidence) > 2000:
            del evidence[:-2000]
        state["signal"] = "correct" if passed else "wrong"
        if game == "orbit":
            if "pace" in state:
                if not passed:
                    state["pace_feedback"] = state["pace"]
                if not state["training"][state["quiz"]][1]:
                    state["pace"] = adjust_orbit_pace(state["pace"], passed)
            stats = orbit_stats(state)
            points = state["points"]
            state["points"] = points + 100 if passed else max(0, points - 25)
            streak = stats["streak"] + 1 if passed else 0
            state["orbit"] = {"correct": stats["correct"] + int(passed), "streak": streak,
                              "best": max(stats["best"], streak), "delta": state["points"] - points}
        if game == "gems":
            state["waiting"] -= 1
            if passed:
                state["moves"] += 2
        if not passed:
            if (training := state.get("training")) is not None:
                index, retry = training[state["quiz"]]
                if not retry:
                    training.insert(state["quiz"] + 3, (index, True))
            error = {"card": item["card"], "prompt": item["prompt"], "given": given,
                     "expected": item["answer"], "explanation": item["explanation"]}
            state["errors"].append(error)
            state["feedback"] = error | {"correct_target": None if written else correct}
            state["phase"] = "feedback"
            return False
        state["quiz"] += 1
        if "training" in state:
            return state["quiz"] >= len(state["training"])
        if game == "blocks":
            if challenge := state.get("challenge"):
                if challenge["number"] == challenge["total"]:
                    return True
                new_block_challenge(state, challenge["number"])
                state["phase"] = "play"
                return False
            rng = random.Random(f"{settings['seed']}:blocks:{state['draws']}")
            state["pieces"] = draw_blocks(state["board"], rng, settings.get("block_mode", "classic"))
            state["draws"] += 1
        state["phase"] = "question" if game == "gems" and state["waiting"] else "play"
        return game == "blocks" and not can_place(state["board"], state["pieces"])
