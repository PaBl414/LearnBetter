"""Versioned study downloads and replay of ordered, idempotent offline work."""

from datetime import datetime, timedelta, timezone
import json
from uuid import uuid4

from server.database import database, now
from server.exercises import Exercises
from server.flashcards import Flashcards
from server.grading import VERSION, evaluate
from server.library import Conflict, Missing, encode
from server.questions import build
from server.review_scheduler import algorithm, day_bounds, retention_setting, schedule, scheduler, utc_now
from server.rooms import media_refs


class Offline:
    def __init__(self, library, clock=utc_now):
        self.library = library
        self.clock = clock
        self.exercises = Exercises(library)
        self.private = library.media_secret is not None

    @staticmethod
    def generation(db):
        return db.execute("SELECT id FROM offline_generation").fetchone()[0]

    @staticmethod
    def pack(db, actor, ident):
        row = db.execute("SELECT * FROM offline_pack WHERE id=? AND actor=?", (ident, actor)).fetchone()
        if not row:
            raise Missing("Brak pobranego materiału dla tego urządzenia.")
        return row

    @staticmethod
    def current(db, material):
        return db.execute("SELECT revision FROM material WHERE id=? AND trashed_at IS NULL", (material,)).fetchone()

    def download(self, actor, command, material_id):
        def apply(db):
            material = db.execute("SELECT * FROM material WHERE id=? AND trashed_at IS NULL", (material_id,)).fetchone()
            if not material or material["kind"] not in {"set", "document"}:
                raise Missing("Brak materiału do pobrania.")
            generation, instant = self.generation(db), self.clock()
            pack_id = str(uuid4())
            config = Flashcards.settings(db)
            start, end = day_bounds(instant, config["timezone"])
            day = start.isoformat()
            existing = {row[0] for row in db.execute("SELECT card FROM offline_reservation WHERE day=? AND used=0", (day,))}
            introduced = Flashcards.introduced(db, instant, config)
            remaining = max(0, config["daily_limit"] - len(existing | introduced))
            cards, text, questions, memories = [], [], {}, {}
            reserved = []
            if material["kind"] == "set":
                rows = self.exercises.cards(db, {"set_id": material_id})
                if len(rows) > 2000:
                    raise Conflict("Pakiet offline obsługuje maksymalnie 2000 kart. Podziel zestaw na części.")
                cards = [{name: row[name] for name in ("id", "front", "back", "knowledge_revision", "revision", "options")}
                         for row in rows]
                present = {key for key in media_refs(cards) if self.library.media_path(key).is_file()}
                for kind in ("written", "choice", "dictation", "formula", "number", "diagram", "image-choice"):
                    for index, question in enumerate(build(rows, kind, "front", "pl", "strict", True, len(rows), 2027, present)):
                        questions[f"{kind}:{index}"] = question
                for row in db.execute("""SELECT f.* FROM flashcard_schedule f JOIN card c ON f.card_id=c.id
                    WHERE c.material_id=? AND c.knowledge_revision=f.knowledge_revision""", (material_id,)):
                    memories[row["card_id"]] = dict(row)
                reserved = [card["id"] for card in cards if card["id"] not in existing and card["id"] not in memories][:remaining]
            else:
                present = set()
                text = [dict(row) for row in db.execute("""SELECT f.id,f.text FROM source s JOIN document_piece p ON p.source_id=s.id
                       JOIN source_fragment f ON f.id=p.fragment_id WHERE s.material_id=? ORDER BY p.unit,p.part""", (material_id,))]
            attachments = {row["digest"]: row["byte_count"] for row in db.execute(
                "SELECT digest,byte_count FROM media WHERE digest IN (SELECT value FROM json_each(?))",
                (encode(sorted(present)),))}
            config = retention_setting(db)
            snapshot = {"id": pack_id, "material": material_id, "title": material["title"], "kind": material["kind"],
                        "revision": material["revision"], "generation": generation, "actor": actor,
                        "issued_at": int(instant.timestamp()), "reservation_ends": int(end.timestamp()), "day": day,
                        "cards": cards, "questions": questions, "paragraphs": text, "memory": memories,
                        "reserved": reserved, "attachments": attachments, "scheduler": scheduler(config["retention"]).to_dict(), "retention_config": config}
            data = encode(snapshot)
            if len(data.encode("utf-8")) + sum(attachments.values()) > 128 * 1024**2:
                raise Conflict("Pakiet offline przekracza 128 MiB.")
            db.execute("INSERT INTO offline_pack VALUES (?,?,?,?,?,?,?)", (pack_id, actor, material_id, material["revision"],
                       snapshot["issued_at"], generation, data))
            db.executemany("INSERT INTO offline_reservation VALUES (?,?,?,0)", ((card, day, pack_id) for card in reserved))
            return {"id": pack_id}
        return self.library._command(actor, command, "offline/download", material_id, apply)

    def descriptor(self, actor, ident):
        with database(self.library.path, snapshot=True) as db:
            row = self.pack(db, actor, ident)
            if row["generation"] != self.generation(db):
                raise Conflict("Baza została odtworzona. Pobierz pakiet ponownie.")
            value = json.loads(row["snapshot"])
            value["bytes"] = len(row["snapshot"].encode("utf-8")) + sum(value["attachments"].values())
            return value

    def handshake(self, actor, ident):
        with database(self.library.path, snapshot=True) as db:
            row = self.pack(db, actor, ident)
            current = self.current(db, row["material"])
            next_event = db.execute("SELECT coalesce(max(sequence),0)+1 FROM offline_event WHERE pack=?", (ident,)).fetchone()[0]
            outcomes = [json.loads(item[0]) for item in db.execute(
                "SELECT outcome FROM offline_event WHERE pack=? ORDER BY sequence", (ident,))]
            return {"generation": self.generation(db), "revision": current[0] if current else None,
                    "next": next_event, "conflicts": [item for item in outcomes if item["status"] in {"conflict", "draft", "changed"}]}

    def sync(self, actor, ident, generation, events):
        with database(self.library.path, write=True) as db:
            pack = self.pack(db, actor, ident)
            if not generation == pack["generation"] == self.generation(db):
                raise Conflict("Przywrócono inną generację bazy. Zachowano lokalną kolejkę bez nadpisywania.")
            frozen = json.loads(pack["snapshot"])
            cards = {item["id"]: item for item in frozen["cards"]}
            last = db.execute("SELECT coalesce(max(sequence),0) FROM offline_event WHERE pack=?", (ident,)).fetchone()[0]
            anchor = self.clock()
            results = []
            for event in events:
                prior = db.execute("SELECT pack,payload,outcome FROM offline_event WHERE id=?", (event["id"],)).fetchone()
                if prior:
                    if prior["pack"] != ident or prior["payload"] != encode(event):
                        raise Conflict("Identyfikator próby jest już przypisany do innych danych.")
                    results.append(json.loads(prior["outcome"]))
                    continue
                if event["sequence"] != last+1:
                    raise Conflict("Kolejka ma brakującą lub sprzeczną kolejność.")
                previous = db.execute("SELECT json_extract(payload,'$.elapsed') FROM offline_event WHERE pack=? AND sequence=?",
                                      (ident, last)).fetchone()
                if previous and event["elapsed"] < previous[0]:
                    raise Conflict("Czas względny próby cofnął się.")
                instant = min(anchor, datetime.fromtimestamp(pack["issued_at"], timezone.utc) + timedelta(seconds=event["elapsed"]))
                outcome, alt = self.apply(db, pack, frozen, cards, event, instant)
                outcome.update(id=event["id"], sequence=event["sequence"])
                db.execute("INSERT INTO offline_event VALUES (?,?,?,?,?,?)",
                           (event["id"], ident, event["sequence"], encode(event), encode(outcome), encode(alt) if alt else None))
                last += 1
                results.append(outcome)
            if events:
                self.library._event(db, "study")
            return {"items": results, "next": last+1}

    def apply(self, db, pack, frozen, cards, event, instant):
        kind = event["kind"]
        if kind == "draft":
            if event["card"] not in cards:
                raise Missing("Brak karty z tego pakietu.")
            material = self.current(db, pack["material"])
            return {"status": "draft" if material and material[0] == pack["revision"] else "changed",
                    "card": event["card"], "draft": event["draft"]}, None
        if kind == "game":
            result = {"status": "recorded", "game": event["game"], "points": event["points"]}
            if event["game"] == "blocks" and event.get("block_mode"):
                result["block_mode"] = event["block_mode"]
            if event["game"] == "orbit" and event.get("orbit_mode"):
                result["orbit_mode"] = event["orbit_mode"]
            return result, None
        if kind == "rating":
            card = cards.get(event["card"])
        else:
            question = frozen["questions"].get(event["question"])
            card = cards.get(question["refs"][0][0]) if question else None
        if not card:
            raise Missing("Próba nie należy do pobranego materiału.")
        current = db.execute("SELECT available,knowledge_revision FROM card WHERE id=?", (card["id"],)).fetchone()
        changed = not current or not current["available"] or current["knowledge_revision"] != card["knowledge_revision"] or not self.current(db, pack["material"])
        if self.private and not current:
            return {"status": "changed", "card": card["id"]}, None
        if kind == "rating":
            if changed:
                return {"status": "changed", "card": card["id"]}, None
            return self.rate(db, pack, frozen, card, event, instant)
        grade = evaluate(question, event["answer"])
        db.execute("""INSERT OR IGNORE INTO session(id,material_id,subject_id,mode,status,snapshot_json,leading_device,started_at)
                      VALUES (?,?,'owner','offline','closed',?,?,?)""",
                   (pack["id"], pack["material"] if not changed else None, encode({"questions": list(frozen["questions"].values())}),
                    pack["actor"], now()))
        db.execute("INSERT INTO attempt VALUES (?,?,?,?,?,?,?,?)", (event["id"], pack["id"], card["id"] if current else None,
                   card["knowledge_revision"], encode({"answer": event["answer"], "question": event["question"], "automatic": grade,
                   "index": list(frozen["questions"]).index(event["question"])}), int(grade["correct"]), VERSION, instant.isoformat()))
        if not changed:
            Exercises.update_progress(db, question, grade)
        return {"status": "changed" if changed else "recorded", "card": card["id"], "correct": grade["correct"]}, None

    def rate(self, db, pack, frozen, card, event, instant):
        ident, rev = card["id"], card["knowledge_revision"]
        current = db.execute("SELECT * FROM flashcard_schedule WHERE card_id=? AND knowledge_revision=?", (ident, rev)).fetchone()
        expected = frozen["memory"].get(ident)
        prior = db.execute("""SELECT alternative,outcome FROM offline_event WHERE pack=? AND alternative IS NOT NULL
            AND json_extract(payload,'$.card')=? ORDER BY sequence DESC LIMIT 1""", (pack["id"], ident)).fetchone()
        if prior and json.loads(prior["outcome"])["status"] != "kept-online":
            expected = json.loads(prior["alternative"])
        if expected is None:
            claim = db.execute("SELECT used FROM offline_reservation WHERE card=? AND day=? AND pack=?",
                               (ident, frozen["day"], pack["id"])).fetchone()
            if not claim or claim["used"] or instant.timestamp() >= frozen["reservation_ends"]:
                return {"status": "changed", "card": ident}, None
            db.execute("UPDATE offline_reservation SET used=1 WHERE card=? AND day=? AND pack=?", (ident, frozen["day"], pack["id"]))
        previous = json.loads(expected["state_json"]) if expected else None
        if previous:
            instant = max(instant, datetime.fromisoformat(previous["last_review"]))
        config = frozen.get("retention_config", {"retention": 90})
        state = schedule(ident, previous, event["rating"], instant, config["retention"])
        after = {"card_id": ident, "knowledge_revision": rev, "state_json": encode(state), "due_at": state["due"],
                 "introduced_at": expected["introduced_at"] if expected else instant.isoformat(), "algorithm": algorithm(config)}
        current = dict(current) if current else None
        if current == expected:
            Flashcards.save_memory(db, ident, rev, after)
        return {"status": "recorded" if current == expected else "conflict", "card": ident,
                "online_due": current["due_at"] if current else None, "offline_due": after["due_at"]}, after

    def resolve(self, actor, pack_id, event_id, decision):
        with database(self.library.path, write=True) as db:
            pack = self.pack(db, actor, pack_id)
            if pack["generation"] != self.generation(db):
                raise Conflict("Pakiet pochodzi z innej generacji bazy.")
            row = db.execute("SELECT * FROM offline_event WHERE id=? AND pack=?", (event_id, pack_id)).fetchone()
            if not row:
                raise Missing("Brak próby.")
            outcome = json.loads(row["outcome"])
            if outcome["status"] != "conflict":
                return outcome
            if decision == "offline":
                alternative = json.loads(row["alternative"])
                card_id, rev = alternative["card_id"], alternative["knowledge_revision"]
                card = db.execute("SELECT knowledge_revision FROM card WHERE id=? AND available=1", (card_id,)).fetchone()
                if not card or rev != card[0] or not self.current(db, pack["material"]):
                    raise Conflict("Karta zmieniła się. Historia jest nadal dostępna.")
                Flashcards.save_memory(db, card_id, rev, alternative)
                self.library._event(db, "study")
            outcome["status"] = "kept-" + decision
            db.execute("UPDATE offline_event SET outcome=? WHERE id=?", (encode(outcome), event_id))
            return outcome

    def attachment(self, actor, pack_id, key):
        if key not in self.descriptor(actor, pack_id)["attachments"]:
            raise Missing("Brak tego pliku w pakiecie.")
        return self.library.media_path(key)
