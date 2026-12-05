"""Resume individual games from frozen cards and server-owned boards."""

from collections import defaultdict, deque
from hashlib import sha256
import json
import random
from secrets import randbelow
from time import time_ns
from uuid import uuid4

from server.database import database, now
from server.exercises import Exercises
from server.game_rules import CELLS, FIGURES, can_place, new_gems, place, swap_gems
from server.grading import text
from server.library import Conflict, Missing, encode
from server.questions import candidate, plain


VERSION = "games-1"
ORBIT_MS = 60_000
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
            "prompt": item["prompt"], "answer": item["answer"], "aliases": aliases,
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
    slot = number % len(order)
    card = snapshot["pool"][order[slot]]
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
    versions = sorted((item["id"], item["knowledge_revision"]) for item in cards)
    return sha256(encode([VERSION, category, material_version, versions]).encode()).hexdigest()


def elapsed(state, instant):
    started = state["running_since"]
    return state["elapsed_ms"] + (max(0, instant - started) if started is not None else 0)


def due(snapshot, instant):
    return snapshot["settings"]["game"] == "orbit" and elapsed(snapshot["state"], instant) >= ORBIT_MS


def fresh(snapshot, instant):
    settings = snapshot["settings"]
    game = settings["game"]
    rng = random.Random(settings["seed"])
    order = list(range(len(snapshot["pool"])))
    rng.shuffle(order)
    state = {"phase": "play", "paused": False, "elapsed_ms": 0, "running_since": instant, "points": 0,
             "quiz": 0, "draws": 0, "errors": [], "feedback": None, "signal": None}
    if game == "pairs":
        tiles = [(index, side) for index in order[:settings["pairs"]] for side in ("prompt", "answer")]
        rng.shuffle(tiles)
        state.update(tiles=tiles, removed=[], penalties=0)
    elif game == "blocks":
        state.update(board=[0] * CELLS, pieces=rng.choices(range(len(FIGURES)), k=3), lines=0)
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
            if game == "orbit":
                # Each timed prompt needs at least one choice that is not an alias.
                answers = {label(item["answer"]) for item in pool}
                playable = [index for index, item in enumerate(pool)
                            if len(answers.intersection(label(alias) for alias in item["aliases"])) < len(answers)]
                if len(playable) < 2:
                    raise Conflict("Orbity wymagają co najmniej dwóch rozróżnialnych odpowiedzi.")
            else:
                playable = None
            snapshot = {"settings": settings, "title": material["title"], "pool": pool, "playable": playable,
                        "key": key_for(settings, material["revision"], cards, len(pool))}
            return self.insert(db, actor, snapshot, self.clock())
        return self.library._command(actor, command, "games/start", settings, apply)

    def insert(self, db, actor, snapshot, instant):
        ident = str(uuid4())
        started = fresh(snapshot, instant)
        if started["playable"] is not None:
            playable = set(started["playable"])
            started["order"] = [index for index in started["order"] if index in playable]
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
        if state["signal"] == "cascade":
            result["gem_steps"] = state.get("gem_steps", [])
        if closed:
            return result | {"errors": state["errors"], "records": self.podium(db, snapshot["key"])}
        if state["paused"]:
            return result
        if game == "pairs":
            removed = set(state["removed"])
            result["tiles"] = [None if index in removed else {"label": plain(snapshot["pool"][card][side]), "side": side}
                               for index, (card, side) in enumerate(state["tiles"])]
        if game in {"blocks", "gems"}:
            result["board"] = state["board"]
        if game == "blocks":
            result["pieces"] = [FIGURES[piece] if piece is not None else None for piece in state["pieces"]]
        if game == "orbit" or state["phase"] in {"question", "feedback"}:
            card, options, _ = question(snapshot)
            result["question"] = {"number": state["quiz"], "prompt": card["prompt"],
                                  "options": options if game == "orbit" or settings["quiz"] == "choice" and len(options) >= 2 else None}
        if state["phase"] == "feedback":
            result["feedback"] = state["feedback"]
        return result

    def finish(self, db, row, snapshot, instant):
        game, state = snapshot["settings"]["game"], snapshot["state"]
        time = min(ORBIT_MS, elapsed(state, instant)) if game == "orbit" else elapsed(state, instant)
        if game == "pairs":
            time += state["penalties"] * 1000
        metric = time if game == "pairs" else -state["points"]
        state.update(elapsed_ms=time, running_since=None, paused=False, phase="done")
        db.execute("INSERT OR IGNORE INTO game_result VALUES (?,?,?,?,?,?,?)",
                   (row["id"], snapshot["key"], metric, state["points"], time, len(state["errors"]), now()))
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
            elif self.play(snapshot, operation):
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
            state["quiz"] += 1
            if game == "orbit":
                state["phase"] = "play"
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
        if card == other and side != other_side:
            removed.extend((first, second))
            state["points"] += 1
            state["signal"] = "correct"
            return len(removed) == len(tiles)
        state["penalties"] += 1
        right = snapshot["pool"][card]
        state["errors"].append({"prompt": right[side], "given": snapshot["pool"][other][other_side],
                                "expected": right["answer" if side == "prompt" else "prompt"], "explanation": right["explanation"]})
        state["signal"] = "wrong"
        return False

    @staticmethod
    def block(state, index, anchor):
        piece = state["pieces"][index]
        if piece is None:
            raise Conflict("Ta figura jest już użyta.")
        result = place(state["board"], piece, anchor)
        state["lines"] = 0
        if result is None:
            state["signal"] = "invalid"
            return False
        state["board"], points, state["lines"] = result
        state["points"] += points
        state["signal"] = "placed"
        state["pieces"][index] = None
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
        state["signal"] = "correct" if passed else "wrong"
        if game == "orbit":
            state["points"] = state["points"] + 100 if passed else max(0, state["points"] - 25)
        if game == "gems":
            state["waiting"] -= 1
            if passed:
                state["moves"] += 2
        if not passed:
            error = {"prompt": item["prompt"], "given": given, "expected": item["answer"], "explanation": item["explanation"]}
            state["errors"].append(error)
            state["feedback"] = error | {"correct_target": None if written else correct}
            state["phase"] = "feedback"
            return False
        state["quiz"] += 1
        if game == "blocks":
            rng = random.Random(f"{settings['seed']}:blocks:{state['draws']}")
            state["pieces"] = rng.choices(range(len(FIGURES)), k=3)
            state["draws"] += 1
        state["phase"] = "question" if game == "gems" and state["waiting"] else "play"
        return game == "blocks" and not can_place(state["board"], state["pieces"])
