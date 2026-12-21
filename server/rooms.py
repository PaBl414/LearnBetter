"""Server-authoritative LAN rooms. Guest work is kept outside the owner's study records."""

from collections import Counter
from hashlib import sha256
import json
import random
from secrets import choice, token_urlsafe
from time import time
from uuid import uuid4

from server.database import database
from server.exercises import Exercises
from server.game_rules import FIGURES
from server.games import Games, MINIMUM, distinct_pairs, due, fresh, label, orbit_stats, pair_round_size, study_summary
from server.grading import evaluate
from server.library import Conflict, Missing, encode
from server.questions import build, public

LIVE = {"race", "teams", "orbits"}
MODES = {*LIVE, *MINIMUM, "flashcards", "learn", "test"}
CODE_CHARS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
BEAT = 8
RESERVE = 60


def new_code(length=6):
    return "".join(choice(CODE_CHARS) for _ in range(length))


def digest(token):
    return sha256(token.encode("ascii")).hexdigest()


def initial():
    return {"position": 0, "points": 0, "streak": 0, "game": None, "finished": False, "last": None}


def media_refs(cards):
    return {value for card in cards for side in card["options"].get("media", {}).values()
            for value in (side.get("image"), (side.get("audio") or {}).get("digest")) if value}


class Rooms:
    def __init__(self, library, clock=None):
        self.library = library
        self.clock = clock or (lambda: int(time()))
        self.exercises = Exercises(library)
        self.games = Games(library)
        self.private = library.media_secret is not None

    def recover(self):
        with database(self.library.path, write=True) as db:
            db.execute("UPDATE live_room SET status='paused' WHERE status='active'")
            db.execute("UPDATE live_member SET seen=0 WHERE status='accepted'")

    @staticmethod
    def require(db, code):
        room = db.execute("SELECT * FROM live_room WHERE code=?", (code,)).fetchone()
        if not room:
            raise Missing("Brak pokoju.")
        return room

    @staticmethod
    def host(room, actor):
        if room["host"] != actor:
            raise Missing("Brak pokoju gospodarza.")

    @staticmethod
    def members(db, code):
        return db.execute("SELECT * FROM live_member WHERE code=? ORDER BY rowid", (code,)).fetchall()

    @staticmethod
    def guest(db, code, token):
        row = db.execute("SELECT * FROM live_member WHERE code=? AND token=?", (code, digest(token))).fetchone()
        if not row or row["status"] in {"removed", "replaced"}:
            raise Missing("Brak dostępu do pokoju.")
        return row

    def create(self, actor, command, options, code_available=None):
        def apply(db):
            set_id, mode = options["set_id"], options["mode"]
            material = db.execute("SELECT title FROM material WHERE id=? AND kind='set' AND trashed_at IS NULL", (set_id,)).fetchone()
            if not material:
                raise Missing("Brak zestawu.")
            if group := options.get("group_id"):
                self.group(db, actor, group)
                if not db.execute("SELECT 1 FROM group_set WHERE group_id=? AND set_id=?", (group, set_id)).fetchone():
                    raise Conflict("Najpierw udostępnij zestaw w grupie.")
            cards = self.exercises.cards(db, {"set_id": set_id})
            if not cards:
                raise Conflict("Dodaj karty do wybranego zestawu.")
            present = {key for key in media_refs(cards) if self.library.media_path(key).is_file()}
            if mode in MINIMUM:
                pool = distinct_pairs(cards, "front")
                if len(pool) < MINIMUM[mode]:
                    raise Conflict("Za mało rozróżnialnych kart.")
                questions, view = [], []
            else:
                pool = []
                kinds = ["choice", "diagram", "image-choice"] if mode in LIVE else (["written", "diagram"] if mode in {"learn", "test"} else [])
                questions = []
                for kind in kinds:
                    questions.extend(build(cards, kind, "front", "pl", "strict", True, len(cards), 1729, present))
                if kinds and not questions:
                    raise Conflict("Zestaw nie ma pytań dla tej aktywności.")
                if mode in LIVE:
                    # Interleave any available diagram with the textual questions.
                    questions.sort(key=lambda question: question["id"])
                view = [{"prompt": card["front"], "answer": card["back"],
                         "media": card["options"].get("media", {})} for card in cards] if mode == "flashcards" else []
            state = {"set_id": set_id, "set": material["title"], "cards": view, "questions": questions, "pool": pool,
                     "turn": 0, "winner": None, "round_ends": None, "poll": None, "scores": {}, "teams": options["teams"]}
            if mode == "blocks":
                state["block_mode"] = options.get("block_mode", "classic")
            at = self.clock()
            starts, ends = options.get("starts") or at, options.get("ends") or at + 86400
            if starts >= ends or ends <= at:
                raise Conflict("Okno aktywności musi kończyć się po rozpoczęciu.")
            for _ in range(10):
                code = new_code(8) if self.private else new_code()
                if (code_available is None or code_available(code)) and not db.execute(
                    "SELECT 1 FROM live_room WHERE code=?", (code,)).fetchone():
                    break
            else:
                raise Conflict("Nie można przydzielić kodu pokoju.")
            db.execute("""INSERT INTO live_room VALUES (?,?,?,?,'waiting',0,?,?,?,?)""",
                       (code, actor, options["title"] or material["title"], mode, group, starts, ends, encode(state)))
            db.executemany("INSERT INTO live_media VALUES (?,?)", ((code, key) for key in present))
            return {"code": code}
        return self.library._command(actor, command, "room/create", options, apply)

    def list(self, actor):
        with database(self.library.path, snapshot=True) as db:
            return [dict(row) for row in db.execute("""SELECT code,title,mode,status,starts,ends,group_id FROM live_room
                                                      WHERE host=? ORDER BY rowid DESC""", (actor,))]

    def join(self, code, name, token=None, transfer=None, device=None):
        at = self.clock()
        with database(self.library.path, write=True) as db:
            room = self.require(db, code)
            if room["locked"] or room["ends"] <= at or room["status"] in {"closed", "finished"}:
                raise Conflict("Pokój nie przyjmuje gości.")
            if token:
                try:
                    self.guest(db, code, token)
                    return token
                except Missing:
                    pass
            members = self.members(db, code)
            if sum(row["status"] in {"pending", "accepted"} for row in members) >= 48:
                raise Conflict("Pokój jest pełny.")
            replacement = None
            if transfer:
                old = db.execute("SELECT id FROM live_member WHERE code=? AND transfer=? AND status='accepted'",
                                 (code, digest(transfer))).fetchone()
                if not old:
                    raise Conflict("Kod przeniesienia jest nieprawidłowy.")
                replacement = old["id"]
            token = token_urlsafe(32)
            db.execute("""INSERT INTO live_member(id,code,name,token,status,seen,state,replacement,device)
                       VALUES (?,?,?,?,'pending',?,?,?,?)""",
                       (str(uuid4()), code, name, digest(token), at, encode(initial()), replacement,
                        digest(device) if device else None))
            return token

    @staticmethod
    def save(db, room, state, status=None):
        db.execute("UPDATE live_room SET snapshot=?,status=? WHERE code=?",
                   (encode(state), status or room["status"], room["code"]))

    def tick(self, db, room, state, at):
        if room["status"] in {"closed", "finished"}:
            return room
        if room["ends"] <= at:
            self.save(db, room, state, "closed")
        elif room["status"] == "active" and room["mode"] == "teams":
            members = [row for row in self.members(db, room["code"]) if row["status"] == "accepted"]
            online = {row["team"] for row in members if at - row["seen"] <= BEAT}
            if not set(state["teams"]).issubset(online):
                self.save(db, room, state, "paused")
        elif room["status"] == "active" and room["mode"] == "orbits" and state["round_ends"] <= at:
            state["turn"] += 1
            state["round_ends"] = at + 15
            self.save(db, room, state)
        return self.require(db, room["code"])

    @staticmethod
    def clock_game(game, at):
        if due(game, at * 1000):
            game["state"]["phase"] = "done"
            game["state"]["elapsed_ms"] = 60_000
            game["state"]["running_since"] = None

    def host_action(self, actor, command, code, action):
        def apply(db):
            room = self.require(db, code)
            self.host(room, actor)
            state, at = json.loads(room["snapshot"]), self.clock()
            if room["status"] in {"closed", "finished"} and action["type"] not in {"close", "poll-close"}:
                raise Conflict("Pokój jest zakończony.")
            kind = action["type"]
            members = [row for row in self.members(db, code) if row["status"] in {"pending", "accepted"}]
            member = next((row for row in members if row["id"] == action.get("member")), None)
            if kind in {"accept", "remove", "team"}:
                if not member:
                    raise Missing("Brak uczestnika.")
                if kind == "remove":
                    state["ready"] = [ident for ident in state.get("ready", []) if ident != member["id"]]
                    self.save(db, room, state)
                    db.execute("UPDATE live_member SET status='removed' WHERE id=?", (member["id"],))
                elif kind == "team":
                    if action["team"] not in state["teams"] or room["status"] not in {"waiting", "paused"}:
                        raise Conflict("Nie można przypisać drużyny w tym stanie.")
                    db.execute("UPDATE live_member SET team=? WHERE id=?", (action["team"], member["id"]))
                elif member["replacement"]:
                    old = next((row for row in members if row["id"] == member["replacement"] and row["transfer"]), None)
                    if old is None:
                        raise Conflict("To przeniesienie jest nieaktualne.")
                    state["ready"] = [ident for ident in state.get("ready", []) if ident != old["id"]]
                    self.save(db, room, state)
                    db.execute("UPDATE live_member SET token=?,transfer=NULL,seen=? WHERE id=?",
                               (digest(token_urlsafe(32)), at, old["id"]))
                    db.execute("UPDATE live_member SET status='replaced',token=? WHERE id=?",
                               (digest(token_urlsafe(32)), member["id"]))
                    db.execute("UPDATE live_member SET token=?,device=? WHERE id=?",
                               (member["token"], member["device"], old["id"]))
                    if old["group_member"] and member["device"] and old["device"] != member["device"]:
                        owner = db.execute("SELECT id FROM group_member WHERE group_id=? AND device=?",
                                           (room["group_id"], member["device"])).fetchone()
                        if owner:
                            raise Conflict("To urządzenie ma już inny profil w tej grupie.")
                        db.execute("UPDATE group_member SET device=? WHERE id=?", (member["device"], old["group_member"]))
                else:
                    group_member = None
                    if room["group_id"] and member["device"]:
                        db.execute("INSERT OR IGNORE INTO group_member VALUES (?,?,?)",
                                   (str(uuid4()), room["group_id"], member["device"]))
                        group_member = db.execute("SELECT id FROM group_member WHERE group_id=? AND device=?",
                                                  (room["group_id"], member["device"])).fetchone()[0]
                        if any(row["group_member"] == group_member and row["id"] != member["id"]
                               and row["status"] == "accepted" for row in members):
                            raise Conflict("Profil jest już aktywny w tym pokoju. Użyj przeniesienia.")
                    db.execute("UPDATE live_member SET status='accepted',group_member=? WHERE id=?",
                               (group_member or member["group_member"], member["id"]))
            elif kind == "lock":
                db.execute("UPDATE live_room SET locked=? WHERE code=?", (int(action["locked"]), code))
            elif kind in {"start", "resume"}:
                if at < room["starts"] or at >= room["ends"] or room["status"] not in {"waiting", "paused"}:
                    raise Conflict("Aktywności nie można teraz rozpocząć.")
                accepted = [row for row in members if row["status"] == "accepted" and at - row["seen"] <= BEAT]
                if room["mode"] in LIVE and len(accepted) < (4 if room["mode"] == "teams" and room["status"] == "waiting" else 2):
                    raise Conflict("Za mało połączonych uczestników.")
                if room["mode"] == "teams":
                    unassigned = [row for row in accepted if row["team"] not in state["teams"]]
                    random.SystemRandom().shuffle(unassigned)
                    counts = Counter(row["team"] for row in accepted)
                    for row in unassigned:
                        team = min(state["teams"], key=lambda value: counts[value])
                        db.execute("UPDATE live_member SET team=? WHERE id=?", (team, row["id"]))
                        counts[team] += 1
                    if any(not counts[team] for team in state["teams"]):
                        raise Conflict("Każda drużyna musi mieć uczestnika.")
                state["round_ends"] = at + 15
                state["ready"] = []
                self.save(db, room, state, "active")
            elif kind == "pause":
                if room["status"] != "active":
                    raise Conflict("Pokój nie jest aktywny.")
                self.save(db, room, state, "paused")
            elif kind == "close":
                self.save(db, room, state, "closed")
            elif kind == "poll":
                if not action["prompt"] or len(action["choices"]) < 2:
                    raise Conflict("Podaj pytanie i co najmniej dwie odpowiedzi.")
                state["poll"] = {"id": str(uuid4()), "prompt": action["prompt"], "choices": action["choices"],
                                 "votes": {}, "open": True, "discussion": action["discussion"]}
                self.save(db, room, state)
            elif kind == "poll-close" and state["poll"]:
                state["poll"]["open"] = False
                self.save(db, room, state)
            return {"code": code}
        return self.library._command(actor, command, "room/action", [code, action], apply)

    @staticmethod
    def round_view(room, state, member, online, members):
        turn = json.loads(member["state"])["position"] if room["mode"] == "race" else state["turn"]
        question = state["questions"][turn % len(state["questions"])]
        if room["mode"] != "teams":
            return question, None
        if question["type"] == "diagram":
            ids = [region["id"] for region in question["image"]["regions"]]
        else:
            ids = [item["id"] for item in question["choices"]]
        team = sorted(item["id"] for item in online if item["team"] == member["team"])
        slots = sorted((item["id"], item["team"]) for item in members if item["status"] == "accepted" and item["team"])
        connected = {row["id"] for row in online}
        random.Random(f"{room['code']}:{turn}").shuffle(slots)
        allowed = []
        for index, value in enumerate(ids):
            assigned, owner_team = slots[index % len(slots)]
            if owner_team == member["team"] and team:
                owner = assigned if assigned in connected else team[index % len(team)]
                if owner == member["id"]:
                    allowed.append(value)
        return question, allowed

    def describe(self, db, room, state, member=None):
        at = self.clock()
        host = member is None
        show = {"code": room["code"], "title": room["title"], "mode": room["mode"], "status": room["status"],
                "starts": room["starts"], "ends": room["ends"], "locked": bool(room["locked"]), "server_time": at}
        if not host and member["status"] != "accepted":
            if self.private:
                return {"code": room["code"], "status": "waiting", "membership": member["status"]}
            return show | {"membership": member["status"]}
        members = self.members(db, room["code"])
        online = [row for row in members if row["status"] == "accepted" and at-row["seen"] <= BEAT]
        summaries = []
        for row in members:
            if not host and row["status"] != "accepted":
                continue
            personal = json.loads(row["state"])
            summaries.append({"id": row["id"], "name": row["name"], "membership": row["status"], "team": row["team"],
                              "ready": room["status"] == "waiting" and row["status"] == "accepted" and row["id"] in state.get("ready", []),
                              "online": at - row["seen"] <= BEAT, "reserved": max(0, RESERVE - (at-row["seen"])),
                              "points": personal["points"], "position": personal["position"], "streak": personal["streak"]})
        show.update(members=summaries, turn=state["turn"], round_ends=state["round_ends"],
                    winner=state["winner"], scores=state["scores"], teams=state["teams"])
        if poll := state["poll"]:
            show["poll"] = {key: value for key, value in poll.items() if key != "votes" and (key != "discussion" or host or not poll["open"])}
            if host or not poll["open"]:
                show["poll"]["totals"] = [sum(vote == i for vote in poll["votes"].values()) for i in range(len(poll["choices"]))]
            if member:
                show["poll"]["voted"] = member["id"] in poll["votes"]
        if host:
            if self.private:
                return show | {"mistakes": [], "group_id": room["group_id"]}
            mistakes = db.execute("""SELECT a.question,count(*) AS errors FROM live_answer a
                 JOIN live_member m ON m.id=a.member WHERE m.code=? AND a.correct=0
                 GROUP BY a.question ORDER BY errors DESC, a.question LIMIT 12""", (room["code"],))
            return show | {"mistakes": [dict(row) for row in mistakes], "group_id": room["group_id"]}
        personal = json.loads(member["state"])
        show.update(membership="accepted", me=member["id"], personal={key: value for key, value in personal.items() if key != "game"})
        if self.private and member["group_member"]:
            consent = db.execute("SELECT report FROM group_consent WHERE member=?", (member["group_member"],)).fetchone()
            show["group_membership"] = {"report": bool(consent and consent[0])}
        mode = room["mode"]
        game = personal["game"] if mode in MINIMUM else None
        if game:
            if room["status"] == "active":
                self.clock_game(game, at)
            final = game["state"]
            done = final["phase"] == "done"
            if done or room["status"] in {"closed", "finished"}:
                show["personal"]["finished"] = done
                show["game_summary"] = {"study_summary": study_summary(game), "errors": final["errors"]}
                if mode == "orbit":
                    show["game_summary"]["orbit"] = orbit_stats(final)
                if mode == "blocks":
                    show["block_result"] = {
                        "board": final["board"], "pieces": [FIGURES[piece] if piece is not None else None
                                                          for piece in final["pieces"]],
                        "errors": final["errors"],
                        "block_history": final.get("block_history", []),
                    }
        group = db.execute("SELECT coauthor FROM study_group WHERE id=?", (room["group_id"],)).fetchone()
        show["coauthor"] = bool(group and group["coauthor"]) and room["status"] != "closed"
        if room["status"] != "active":
            return show
        if mode in LIVE:
            question, options = self.round_view(room, state, member, online, members)
            show["question"] = public(question)
            show["allowed"] = options
            if options is not None:
                if "choices" in show["question"]:
                    show["question"]["choices"] = [choice for choice in question["choices"] if choice["id"] in options]
                if question["type"] == "diagram":
                    show["question"]["image"] = question["image"] | {
                        "regions": [region for region in question["image"]["regions"] if region["id"] in options]}
        elif mode == "flashcards" and personal["position"] < len(state["cards"]):
            show["card"] = state["cards"][personal["position"]]
        elif mode in MINIMUM:
            if game and game["state"]["phase"] != "done":
                row = {"id": member["id"], "status": "active", "revision": personal["position"], "leading_device": member["id"]}
                show["game"] = self.games.describe(db, row, game, member["id"], at * 1000)
        elif personal["position"] < len(state["questions"]):
            show["question"] = public(state["questions"][personal["position"]])
        return show

    def view(self, code, *, actor=None, token=None):
        with database(self.library.path, write=True) as db:
            room = self.require(db, code)
            state, at = json.loads(room["snapshot"]), self.clock()
            member = None
            if actor:
                self.host(room, actor)
            else:
                member = self.guest(db, code, token or "")
                expired = room["mode"] in LIVE and room["status"] == "active" and at-member["seen"] > RESERVE
                db.execute("UPDATE live_member SET seen=?,status=? WHERE id=?",
                           (at, "pending" if expired else member["status"], member["id"]))
                member = self.guest(db, code, token)
            room = self.tick(db, room, state, at)
            return self.describe(db, room, state, member)

    def play(self, code, token, operation, action):
        with database(self.library.path, write=True) as db:
            room, member = self.require(db, code), self.guest(db, code, token)
            if member["status"] != "accepted":
                raise Missing("Najpierw potrzebna jest zgoda gospodarza.")
            state, personal, at = json.loads(room["snapshot"]), json.loads(member["state"]), self.clock()
            room = self.tick(db, room, state, at)
            if db.execute("SELECT 1 FROM live_answer WHERE member=? AND operation=?",
                          (member["id"], operation)).fetchone():
                return {"accepted": True, "repeat": True}
            kind = action["type"]
            if kind == "ready":
                if room["status"] != "waiting":
                    return {"accepted": False}
                ready = set(state.get("ready", []))
                if action.get("ready"):
                    ready.add(member["id"])
                else:
                    ready.discard(member["id"])
                state["ready"] = sorted(ready)
                self.save(db, room, state)
                return {"accepted": True}
            if kind == "transfer" and room["status"] not in {"closed", "finished"}:
                secret = new_code() + new_code()
                db.execute("UPDATE live_member SET transfer=? WHERE id=?", (digest(secret), member["id"]))
                return {"transfer": secret}
            if kind == "vote":
                poll = state["poll"]
                if room["status"] in {"closed", "finished"} or not poll or not poll["open"] or action["index"] >= len(poll["choices"]):
                    raise Conflict("Ankieta jest nieaktywna.")
                poll["votes"].setdefault(member["id"], action["index"])
                self.save(db, room, state)
                return {"accepted": True}
            if room["status"] != "active" or at-member["seen"] > RESERVE or personal["finished"]:
                return {"accepted": False}
            if kind == "game":
                return self.play_game(db, room, state, member, personal, operation, action, at)
            if kind != "answer":
                raise Conflict("Nieznana czynność.")
            mode = room["mode"]
            turn = state["turn"] if mode in {"teams", "orbits"} else personal["position"]
            if action["turn"] != turn:
                return {"accepted": False}
            given = action.get("answer")
            if mode in LIVE:
                members = self.members(db, code)
                online = [row for row in members if row["status"] == "accepted" and (at-row["seen"] <= BEAT or row["id"] == member["id"])]
                question, permitted = self.round_view(room, state, member, online, members)
                if permitted is not None and (not isinstance(given, list) or len(given) != 1 or given[0] not in permitted):
                    return {"accepted": False}
                correct = evaluate(question, given)["correct"]
                self.live_score(db, room, state, member, personal, correct, at)
            elif mode == "flashcards" and turn < len(state["cards"]):
                question = state["cards"][turn]
                correct = given is True
                personal.update(position=turn+1, finished=turn+1 == len(state["cards"]), points=personal["points"]+correct)
            elif mode not in MINIMUM and turn < len(state["questions"]):
                question = state["questions"][turn]
                correct = evaluate(question, given)["correct"]
                personal.update(position=turn+1, finished=turn+1 == len(state["questions"]), points=personal["points"]+correct)
            else:
                return {"accepted": False}
            personal["last"] = None if mode == "test" and not personal["finished"] else correct
            self.record(db, member, personal, operation, turn, question["prompt"], given, correct, at)
            return {"accepted": True, "correct": personal["last"]}

    def live_score(self, db, room, state, member, personal, correct, at):
        mode, status = room["mode"], "active"
        personal["position"] += 1
        personal["points"] += int(correct)
        personal["streak"] = personal["streak"]+1 if correct else 0
        if mode == "teams":
            team = member["team"]
            state["scores"][team] = state["scores"].get(team, 0)+1 if correct else 0
            if state["scores"][team] == 12:
                state["winner"], status = team, "finished"
            state["turn"] += 1
        elif mode == "orbits" and correct:
            state["scores"][member["id"]] = personal["points"]
            state["turn"] += 1
            state["round_ends"] = at + 15
        elif mode == "race":
            if personal["streak"] == 12:
                state["winner"], status = member["id"], "finished"
        self.save(db, room, state, status)

    @staticmethod
    def record(db, member, personal, operation, turn, question, given, correct, at):
        db.execute("INSERT INTO live_answer VALUES (?,?,?,?,?,?,?)",
                   (member["id"], operation, turn, question, encode(given), int(correct), at))
        db.execute("UPDATE live_member SET state=?,seen=? WHERE id=?", (encode(personal), at, member["id"]))

    def play_game(self, db, room, state, member, personal, operation, action, at):
        kind = room["mode"]
        if kind not in MINIMUM:
            raise Conflict("Pokój nie obsługuje tej gry.")
        game = personal["game"]
        move = action["move"]
        if move["action"] == "start" and game is None:
            settings = {"game": kind, "seed": 4321, "pairs": pair_round_size(state["pool"], 6), "quiz": "choice"}
            if kind == "blocks":
                settings["block_mode"] = state.get("block_mode", "classic")
            game = fresh({"settings": settings, "title": room["title"], "pool": state["pool"]}, at * 1000)
        elif not game or game["state"]["phase"] == "done" or action["turn"] != personal["position"]:
            return {"accepted": False}
        else:
            self.clock_game(game, at)
            game["state"]["signal"] = None
            if game["state"]["phase"] != "done" and self.games.play(game, move):
                game["state"]["phase"] = "done"
        personal.update(game=game, points=game["state"]["points"], position=personal["position"]+1,
                        finished=game["state"]["phase"] == "done")
        error = game["state"].get("signal") == "wrong"
        question = game["state"]["errors"][-1]["prompt"] if error else kind
        self.record(db, member, personal, operation, action["turn"], question, move, not error, at)
        if move["action"] == "swap":
            return {"accepted": True, "gem_effect": {
                "signal": game["state"]["signal"], "gem_steps": game["state"].get("gem_steps", []),
            }}
        if move["action"] == "place":
            return {"accepted": True, "block_effect": {"signal": game["state"]["signal"]}}
        return {"accepted": True}

    def media(self, code, token, key):
        with database(self.library.path, snapshot=True) as db:
            room = self.require(db, code)
            member = self.guest(db, room["code"], token)
            if room["status"] == "closed" or room["ends"] <= self.clock() or member["status"] != "accepted" or not db.execute(
                "SELECT 1 FROM live_media WHERE code=? AND digest=?", (code, key)
            ).fetchone():
                raise Missing("Brak tego pliku w pokoju.")
        return self.library.media_path(key)

    def report(self, code, actor=None, token=None):
        with database(self.library.path, snapshot=True) as db:
            room = self.require(db, code)
            query = """SELECT m.id,m.name,m.team,a.question,a.answer,a.correct,a.at FROM live_answer a
                       JOIN live_member m ON m.id=a.member WHERE m.code=?"""
            args = [code]
            if actor:
                self.host(room, actor)
            else:
                member = self.guest(db, code, token or "")
                if member["status"] != "accepted":
                    raise Missing("Brak dostępu do odpowiedzi.")
                query += " AND m.id=?"
                args.append(member["id"])
            return [dict(row) for row in db.execute(query+" ORDER BY a.rowid", args)]

    @staticmethod
    def group(db, actor, ident):
        row = db.execute("SELECT * FROM study_group WHERE id=? AND host=?", (ident, actor)).fetchone()
        if not row:
            raise Missing("Brak grupy.")
        return row

    def groups(self, actor):
        with database(self.library.path, snapshot=True) as db:
            return [self.group_details(db, group["id"]) for group in db.execute("SELECT id FROM study_group WHERE host=?", (actor,))]

    def group_report(self, actor, ident):
        with database(self.library.path, snapshot=True) as db:
            self.group(db, actor, ident)
            if self.private:
                totals = db.execute("""SELECT count(DISTINCT g.member) AS participants, count(a.operation) AS attempts,
                            coalesce(sum(a.correct),0) AS correct
                     FROM live_room r JOIN live_member m ON m.code=r.code
                     JOIN group_consent g ON g.member=m.group_member AND g.report=1
                     JOIN live_answer a ON a.member=m.id WHERE r.group_id=?""", (ident,)).fetchone()
                return {"activities": [], "concepts": [],
                        "summary": dict(totals) if totals["participants"] >= 5 else None}
            activities = db.execute("""SELECT r.code,r.title,m.name,m.state,coalesce(m.group_member,m.id) AS participant,
                count(a.operation) AS attempts,coalesce(sum(a.correct),0) AS correct,
                coalesce(max(a.at)-min(a.at),0) AS seconds
                FROM live_room r JOIN live_member m ON m.code=r.code
                LEFT JOIN live_answer a ON a.member=m.id
                WHERE r.group_id=? AND (m.status='accepted' OR a.operation IS NOT NULL)
                GROUP BY r.code,m.id ORDER BY r.rowid DESC,m.rowid""", (ident,))
            concepts = db.execute("""SELECT a.question,count(*) AS attempts,sum(a.correct) AS correct
                FROM live_answer a JOIN live_member m ON m.id=a.member JOIN live_room r ON r.code=m.code
                WHERE r.group_id=? GROUP BY a.question ORDER BY count(*)-sum(a.correct) DESC,a.question""", (ident,))
            rows = []
            for entry in activities:
                row = dict(entry)
                state = json.loads(row.pop("state"))
                rows.append(row | {"finished": state["finished"], "points": state["points"]})
            return {"activities": rows, "concepts": [dict(row) for row in concepts]}

    @staticmethod
    def group_details(db, ident):
        group = dict(db.execute("SELECT id,name,coauthor FROM study_group WHERE id=?", (ident,)).fetchone())
        group["folders"] = [dict(row) for row in db.execute("SELECT id,name FROM group_folder WHERE group_id=?", (ident,))]
        group["sets"] = [dict(row) for row in db.execute("""SELECT m.id,m.title,s.folder_id FROM group_set s JOIN material m
                                    ON m.id=s.set_id WHERE s.group_id=? AND m.trashed_at IS NULL""", (ident,))]
        return group

    def group_action(self, actor, command, values):
        def apply(db):
            ident, action = values.get("group"), values["type"]
            if action == "create":
                if not values["name"]:
                    raise Conflict("Podaj nazwę grupy.")
                ident = str(uuid4())
                db.execute("INSERT INTO study_group VALUES (?,?,?,?)", (ident, actor, values["name"], int(values["coauthor"])))
            else:
                self.group(db, actor, ident)
                if action == "folder":
                    if not values["name"]:
                        raise Conflict("Podaj nazwę folderu.")
                    db.execute("INSERT OR IGNORE INTO group_folder VALUES (?,?,?)", (str(uuid4()), ident, values["name"]))
                elif action == "share":
                    set_id, folder = values["set_id"], values["folder"]
                    if not db.execute("SELECT 1 FROM material WHERE id=? AND kind='set' AND trashed_at IS NULL", (set_id,)).fetchone():
                        raise Missing("Brak zestawu.")
                    if folder and not db.execute("SELECT 1 FROM group_folder WHERE id=? AND group_id=?", (folder, ident)).fetchone():
                        raise Missing("Brak folderu w tej grupie.")
                    db.execute("INSERT INTO group_set VALUES (?,?,?) ON CONFLICT(group_id,set_id) DO UPDATE SET folder_id=excluded.folder_id",
                               (ident, set_id, folder))
                elif action == "invite":
                    code = token_urlsafe(24)
                    db.execute("INSERT INTO group_view VALUES (?,?,?)", (code, ident, self.clock()+values["hours"]*3600))
                    return {"invitation": code}
            return self.group_details(db, ident)
        return self.library._command(actor, command, "group/change", values, apply)

    def invitation(self, code):
        with database(self.library.path, snapshot=True) as db:
            row = db.execute("SELECT * FROM group_view WHERE code=? AND expires>?", (code, self.clock())).fetchone()
            if not row:
                raise Missing("Zaproszenie wygasło.")
            result = self.group_details(db, row["group_id"]) | {"expires": row["expires"]}
            for item in result["sets"]:
                item["cards"] = [dict(card) for card in db.execute(
                    "SELECT front,back FROM card WHERE material_id=? AND available=1 ORDER BY position", (item["id"],))]
            return result

    def membership(self, code, token, action):
        with database(self.library.path, write=True, enforce_quota=False) as db:
            room = self.require(db, code)
            member = self.guest(db, code, token)
            profile = member["group_member"]
            if not room["group_id"] or not profile or member["status"] != "accepted":
                raise Missing("Brak członkostwa w grupie.")
            if action == "leave":
                db.execute("DELETE FROM group_consent WHERE member=?", (profile,))
                db.execute("UPDATE live_member SET group_member=NULL,status='removed' WHERE group_member=?", (profile,))
                db.execute("DELETE FROM group_member WHERE id=?", (profile,))
            else:
                db.execute("""INSERT INTO group_consent VALUES (?,?) ON CONFLICT(member)
                            DO UPDATE SET report=excluded.report""", (profile, int(action == "share")))
        return {"report": action == "share", "left": action == "leave"}

    def contribute(self, code, token, operation, front, back):
        def apply(db):
            room, member = self.require(db, code), self.guest(db, code, token)
            group = db.execute("SELECT coauthor FROM study_group WHERE id=?", (room["group_id"],)).fetchone()
            if not group or not group["coauthor"] or member["status"] != "accepted" or room["ends"] <= self.clock() or room["status"] == "closed":
                raise Missing("Brak dostępu do współtworzenia.")
            set_id = json.loads(room["snapshot"])["set_id"]
            if not db.execute("""SELECT 1 FROM group_set s JOIN material m ON m.id=s.set_id
                                 WHERE s.group_id=? AND s.set_id=? AND m.trashed_at IS NULL""", (room["group_id"], set_id)).fetchone():
                raise Missing("Zestaw nie jest już udostępniony.")
            position = db.execute("SELECT coalesce(max(position),-1)+1 FROM card WHERE material_id=?", (set_id,)).fetchone()[0]
            card = str(uuid4())
            db.execute("INSERT INTO card(id,material_id,position,front,back) VALUES (?,?,?,?,?)", (card, set_id, position, front, back))
            db.execute("UPDATE material SET revision=revision+1 WHERE id=?", (set_id,))
            self.library._event(db, "library", set_id)
            return {"id": card}
        return self.library._command("guest:"+digest(token), {"operation_id": operation, "base_revision": 0,
                                     "installation_id":self.library.installation_id}, "group/contribute", [code, front, back], apply)
