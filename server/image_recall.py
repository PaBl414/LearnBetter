"""Plan and run private image exercises using the current card and existing grading rules."""

from collections import Counter
from datetime import timedelta
from hashlib import sha256
import json
from random import Random
import re
from uuid import UUID, uuid4

from server import grading
from server.database import database
from server.image_geometry import FULL_IMAGE, bounds, boxes_overlap, normalized_points, valid_region, within_frame
from server.library import Conflict, Missing, encode
from server.review_scheduler import utc_now


MODES = ("name", "locate", "description")
POLICY_VERSION = 1
VERSION_KEY = ("card_id", "side", "image_digest", "region_id", "generation", "mode", "region_version")


class ImageRecallChanged(Conflict):
    pass


def digest(value):
    return sha256(encode(value).encode()).hexdigest()


def structure(media, region, mode, frame=None):
    label = grading.text(region.get("label", ""))
    common = [POLICY_VERSION, media["image"], region["id"], label]
    if mode == "description":
        return common + [grading.text(region.get("definition", ""))]
    return common + [region["shape"], normalized_points(region["shape"], region["points"]),
                     bool(region.get("mask", True)), tuple(frame or media.get("crop") or FULL_IMAGE)]


def hashes(options):
    return {(side, region["id"], mode): digest(structure(media, region, mode))
            for side, media in options.get("media", {}).items() if media.get("image")
            for region in media.get("regions", ()) for mode in MODES}


def update_generations(db, card_id, previous, current):
    if previous.get("media", {}) == current.get("media", {}):
        return
    old, new = hashes(previous), hashes(current)
    for key in old.keys() | new.keys():
        if old.get(key) == new.get(key):
            continue
        row = db.execute("""SELECT generation,current_hash FROM image_region_generation
                            WHERE card_id=? AND side=? AND region_id=? AND mode=?""", (card_id, *key)).fetchone()
        value = new.get(key)
        if row and row["current_hash"] == value:
            continue
        generation = row["generation"] + 1 if row else 2 if key in old else 1
        db.execute("""INSERT INTO image_region_generation VALUES (?,?,?,?,?,?)
            ON CONFLICT(card_id,side,region_id,mode) DO UPDATE SET
            generation=excluded.generation,current_hash=excluded.current_hash""", (card_id, *key, generation, value))


def validate_changed_geometry(previous, current):
    for side, media in current.get("media", {}).items():
        old = {region["id"]: region for region in previous.get("media", {}).get(side, {}).get("regions", ())}
        for region in media.get("regions", ()):
            earlier = old.get(region["id"])
            if earlier and (earlier["shape"], earlier["points"]) == (region["shape"], region["points"]):
                continue
            if not valid_region(region["shape"], region["points"]):
                raise Conflict("Kształt obszaru ma zerowe pole, nakładające się wierzchołki lub przecinające się krawędzie.")


def quality(media, mode, frame, diacritics):
    regions = media.get("regions", ())
    names = {region["id"]: grading.text(region["label"], "strict", diacritics) for region in regions}
    definitions = {region["id"]: grading.text(region.get("definition", ""), "strict", diacritics) for region in regions}
    labels = Counter(names.values())
    descriptions = Counter(definitions.values())
    locations = Counter(digest([region["shape"], normalized_points(region["shape"], region["points"])]) for region in regions)
    visible = {}
    for region in regions:
        if valid_region(region["shape"], region["points"]) and within_frame(region["points"], frame):
            visible[region["id"]] = bounds(region["points"])
    records = []
    for index, region in enumerate(regions, 1):
        ident = region["id"]
        label, definition = names[ident], definitions[ident]
        reasons = []
        warnings = []
        if not label:
            reasons.append("empty_label")
        if mode == "description":
            if not definition:
                reasons.append("empty_description")
            elif descriptions[definition] > 1:
                reasons.append("duplicate_description")
            elif label and re.search(r"(?<!\w)" + re.escape(label) + r"(?!\w)", definition):
                reasons.append("revealing_description")
        else:
            if not valid_region(region["shape"], region["points"]):
                reasons.append("invalid_shape")
            elif ident not in visible:
                reasons.append("outside_frame")
            if mode == "name" and (not region.get("mask", True) or region["shape"] == "point"):
                reasons.append("unmasked")
            if mode == "locate" and label and labels[label] > 1:
                reasons.append("duplicate_label")
            position = digest([region["shape"], normalized_points(region["shape"], region["points"])])
            if locations[position] > 1:
                reasons.append("duplicate_position")
            elif ident in visible and any(key != ident and boxes_overlap(visible[ident], area) for key, area in visible.items()):
                warnings.append("overlap")
        records.append({"id": ident, "number": index, "reasons": reasons, "warnings": warnings})
    if mode == "locate" and sum(not row["reasons"] for row in records) < 2:
        for record in records:
            if not record["reasons"]:
                record["reasons"].append("too_few_choices")
    return records


def public_geometry(region, number, *, mask=None):
    return {key: region[key] for key in ("id", "shape", "points")} | {
        "mask": region.get("mask", True) if mask is None else mask, "number": number,
    }


def session_totals(state):
    first = state["first"]
    retries = state["retries"]
    return {"first_total": len(first), "first_hits": sum(row["correct"] and not row["helped"] for row in first.values()),
            "retry_total": len(retries), "retry_hits": sum(row["correct"] and not row["helped"] for row in retries.values()),
            "needs_work": sum(not row["correct"] or row["helped"] for row in first.values())}


class ImageRecall:
    def __init__(self, library, clock=utc_now):
        self.library = library
        self.clock = clock

    def media(self, db, card_id, side):
        row = db.execute("""SELECT c.options_json,c.material_id FROM card c JOIN material m ON m.id=c.material_id
            WHERE c.id=? AND c.available=1 AND m.kind='set' AND m.archived_at IS NULL AND m.trashed_at IS NULL""", (card_id,)).fetchone()
        if not row:
            raise Missing("Brak dostępnej fiszki.")
        media = json.loads(row["options_json"]).get("media", {}).get(side, {})
        if not media.get("image") or not self.library.media_path(media["image"]).is_file():
            raise Missing("Brak obrazu fiszki.")
        return media, row["material_id"]

    @staticmethod
    def versions(db, spec, media, frame, regions):
        generations = {(row["region_id"], row["mode"]): row["generation"] for row in db.execute(
            "SELECT region_id,mode,generation FROM image_region_generation WHERE card_id=? AND side=?",
            (spec["card_id"], spec["side"]))}
        mode = spec["mode"]
        return {region["id"]: (generations.get((region["id"], mode), 1),
                               digest([structure(media, region, mode, frame), spec["diacritics"] if mode != "locate" else None]))
                for region in regions}

    @staticmethod
    def status_rows(db, spec, media, versions):
        return {row["region_id"]: dict(row) for row in db.execute("""SELECT * FROM image_recall_state
            WHERE card_id=? AND side=? AND image_digest=? AND mode=?""",
                (spec["card_id"], spec["side"], media["image"], spec["mode"]))
                if versions.get(row["region_id"]) == (row["generation"], row["region_version"])}

    def plan(self, db, spec):
        media, material = self.media(db, spec["card_id"], spec["side"])
        frame = tuple(media.get("crop") or FULL_IMAGE) if spec["frame"] == "crop" else FULL_IMAGE
        regions = media.get("regions", ())
        raw = {region["id"]: region for region in regions}
        records = quality(media, spec["mode"], frame, spec["diacritics"])
        versions = self.versions(db, spec, media, frame, regions)
        progress = self.status_rows(db, spec, media, versions)
        eligible = [row for row in records if not row["reasons"]]
        matching = eligible
        if spec["selection"] == "difficult":
            matching = [row for row in eligible if progress.get(row["id"], {}).get("needs_work")]
        if spec.get("region_ids") is not None:
            if set(spec["region_ids"]) - raw.keys():
                raise ImageRecallChanged("Zakres obrazu się zmienił.")
            matching = [row for row in matching if row["id"] in spec["region_ids"]]
        order = sorted(matching, key=lambda row: (
            not progress.get(row["id"], {}).get("needs_work", False), row["id"] in progress,
            progress.get(row["id"], {}).get("last_at", ""), row["number"], row["id"]))
        targets = [row["id"] for row in order[:spec["count"] or 80]]
        choices = [row["id"] for row in eligible] if spec["mode"] == "locate" else []
        # Every displayed mask and additional choice participates in staleness detection.
        observed = set(targets) | set(choices)
        if spec["mode"] != "description":
            observed.update(region["id"] for region in regions if region.get("mask", True))
        identity = {ident: list(versions[ident]) for ident in sorted(observed)}
        token = digest([spec, media["image"], frame, records, targets, choices, identity, POLICY_VERSION])
        open_session = db.execute("""SELECT id FROM image_recall_session
            WHERE card_id=? AND side=? AND status='active'""", (spec["card_id"], spec["side"])).fetchone()
        active = None
        if open_session:
            row, existing, _ = self.load(db, open_session["id"])
            if self.current(db, row, existing) is not None:
                active = row["id"]
        preview = {"active_session": active, "eligible_count": len(eligible), "selected_count": len(targets), "requested_count": spec["count"],
                   "reason_counts": dict(Counter(reason for row in records for reason in row["reasons"])),
                   "regions": [row | {"needs_work": bool(progress.get(row["id"], {}).get("needs_work"))} for row in records],
                   "token": token, "material_id": material}
        return preview, {"spec": spec, "digest": media["image"], "frame": frame, "targets": targets,
                         "choices": choices, "versions": identity, "numbers": {row["id"]: row["number"] for row in records},
                         "policy_version": POLICY_VERSION}, media

    def preview(self, spec):
        with database(self.library.path, snapshot=True) as db:
            return self.plan(db, spec)[0]

    def card_summary(self, card, side):
        with database(self.library.path, snapshot=True) as db:
            media, _ = self.media(db, card, side)
            frame = tuple(media.get("crop") or FULL_IMAGE)
            summary = {}
            for mode in MODES:
                difficult = set()
                frames = (frame, FULL_IMAGE) if mode != "description" and frame != FULL_IMAGE else (frame,)
                for current_frame in frames:
                    for diacritics in ((True,) if mode == "locate" else (True, False)):
                        spec = {"card_id": card, "side": side, "mode": mode, "diacritics": diacritics}
                        versions = self.versions(db, spec, media, current_frame, media.get("regions", []))
                        progress = self.status_rows(db, spec, media, versions)
                        difficult.update(ident for ident, row in progress.items() if row["needs_work"])
                summary[mode] = len(difficult)
            return summary

    def start(self, device, command, spec, token):
        def apply(db):
            prior = db.execute("""SELECT id FROM image_recall_session
                WHERE card_id=? AND side=? AND status='active'""", (spec["card_id"], spec["side"])).fetchone()
            if prior:
                previous, previous_plan, _ = self.load(db, prior["id"])
                if self.current(db, previous, previous_plan) is not None:
                    return {"id": prior["id"], "resume": True}
                db.execute("UPDATE image_recall_session SET status='stale',revision=revision+1,updated_at=? WHERE id=?",
                           (self.clock().isoformat(), prior["id"]))
            preview, plan, media = self.plan(db, spec)
            if token != preview["token"] or not plan["targets"]:
                raise ImageRecallChanged("Podgląd obrazu się zmienił.")
            seed = uuid4().int & 0x7fffffff
            plan["seed"] = seed
            order = list(plan["targets"])
            Random(seed).shuffle(order)
            ident = str(uuid4())
            state = {"first_queue": order, "retry_due": {}, "target": order[0], "phase": "question", "help_used": False,
                     "retry": False, "retry_stage": False, "step": 1, "first": {}, "retries": {}, "help_choices": []}
            for region in media.get("regions", ()):
                version = plan["versions"].get(region["id"])
                if version:
                    db.execute("INSERT OR IGNORE INTO image_region_generation VALUES (?,?,?,?,?,?)",
                               (spec["card_id"], spec["side"], region["id"], spec["mode"], version[0],
                                digest(structure(media, region, spec["mode"]))))
            stamp = self.clock().isoformat()
            db.execute("INSERT INTO image_recall_session VALUES (?,?,?,?,1,'active',?,?,?,?)",
                       (ident, spec["card_id"], spec["side"], device, encode(plan), encode(state), stamp, stamp))
            self.library._event(db, "study")
            return {"id": ident, "resume": False}

        return self.library._command(device, command, "image_recall/start", [spec, token], apply)

    @staticmethod
    def load(db, ident):
        row = db.execute("SELECT * FROM image_recall_session WHERE id=?", (ident,)).fetchone()
        if row is None:
            raise Missing("Brak rundy nauki z obrazu.")
        return row, json.loads(row["plan_json"]), json.loads(row["state_json"])

    def current(self, db, row, plan):
        try:
            media, material = self.media(db, row["card_id"], row["side"])
        except Missing:
            return None
        spec = plan["spec"]
        frame = tuple(media.get("crop") or FULL_IMAGE) if spec["frame"] == "crop" else FULL_IMAGE
        region_map = {region["id"]: region for region in media.get("regions", ())}
        versions = self.versions(db, spec, media, frame, region_map.values())
        if (media["image"] != plan["digest"] or
                (spec["mode"] != "description" and list(frame) != plan["frame"]) or any(
                tuple(version) != versions.get(key) for key, version in plan["versions"].items())):
            return None
        if spec["mode"] != "description" and any(region.get("mask", True) and key not in plan["versions"]
                                                   for key, region in region_map.items()):
            return None
        if spec["mode"] == "locate":
            eligible = [region["id"] for region in quality(media, spec["mode"], frame, spec["diacritics"])
                        if not region["reasons"]]
            if set(eligible) != set(plan["choices"]):
                return None
        return region_map, material

    def view(self, ident, device):
        with database(self.library.path, snapshot=True) as db:
            row, plan, state = self.load(db, ident)
            current = self.current(db, row, plan)
            spec = plan["spec"]
            data = {"id": ident, "revision": row["revision"], "status": row["status"],
                    "leading": row["leading_device"] == device, "phase": state["phase"], "step": state["step"],
                    "total": len(state["first_queue"]), "retry": state["retry"], "totals": session_totals(state),
                    "mode": spec["mode"], "card_id": row["card_id"], "side": row["side"],
                    "frame_option": spec["frame"], "diacritics": spec["diacritics"]}
            if current is None or row["status"] == "stale":
                return data | {"status": "stale", "phase": "stale"}
            regions, material = current
            data["material_id"] = material
            visible = spec["mode"] != "description" or row["status"] == "finished"
            if visible:
                data.update(image=plan["digest"], frame=plan["frame"] if spec["mode"] != "description" else None, geometry=[
                    public_geometry(regions[key], number) for key, number in sorted(plan["numbers"].items(), key=lambda item: item[1])
                    if key in plan["versions"] and key in regions and valid_region(regions[key]["shape"], regions[key]["points"])])
            if row["status"] == "finished":
                media = {"image": plan["digest"]}
                versions = {key: tuple(value) for key, value in plan["versions"].items()}
                progress = self.status_rows(db, spec, media, versions)
                data["results"] = [{"id": key, "number": plan["numbers"][key], "label": regions[key]["label"],
                                   "definition": regions[key].get("definition", ""), "first": first,
                                   "retry": state["retries"].get(key), "streak": progress.get(key, {}).get("streak", 0)} for key, first in state["first"].items()]
                return data
            target = state["target"]
            if target is None or state["phase"] == "retry":
                return data
            region = regions[target]
            choices = state["help_choices"] if state["help_used"] and state["phase"] == "question" and state["help_choices"] else plan["choices"]
            data["question"] = {"number": plan["numbers"][target] if spec["mode"] == "name" else None,
                                 "active": target if spec["mode"] == "name" else None,
                                 "prompt": region["label"] if spec["mode"] == "locate" else
                                           region.get("definition", "") if spec["mode"] == "description" else None,
                                 "choices": choices, "help_used": state["help_used"],
                                 "can_hint": len(choices) >= 3 if spec["mode"] == "locate" else len(region["label"].strip()) > 2}
            if state["help_used"] and spec["mode"] != "locate" and state["phase"] == "question":
                data["question"]["hint"] = region["label"].strip()[:1]
            if state["phase"] == "feedback":
                recorded = (state["retries"] if state["retry"] else state["first"])[target]
                data["feedback"] = recorded | {"correct_id": target, "label": region["label"]}
            return data

    def change(self, ident, device, command, action, values):
        def apply(db):
            row, plan, state = self.load(db, ident)
            if row["status"] != "active" or row["revision"] != command["base_revision"]:
                raise ImageRecallChanged("Runda zmieniła się.")
            if action != "takeover" and row["leading_device"] != device:
                raise ImageRecallChanged("Inne urządzenie prowadzi rundę.")
            current = self.current(db, row, plan)
            if current is None:
                db.execute("UPDATE image_recall_session SET status='stale',revision=revision+1,updated_at=? WHERE id=?",
                           (self.clock().isoformat(), ident))
                self.library._event(db, "study")
                return {"stale": True}
            regions, _ = current
            target = state["target"]
            mode = plan["spec"]["mode"]
            status = "active"
            if action == "answer":
                if state["phase"] != "question" or target is None or values["step"] != state["step"]:
                    raise ImageRecallChanged("Pytanie zmieniło się.")
                selected = values.get("choice")
                given = values.get("text")
                forgot = values.get("forgot", False)
                region = regions[target]
                if forgot:
                    correct = False
                elif mode == "locate" and selected in (state["help_choices"] or plan["choices"]) and given is None:
                    correct = grading.evaluate({"type": "diagram", "key": [target], "maximum": 1}, [selected])["correct"]
                elif mode != "locate" and selected is None and given and given.strip():
                    correct = grading.evaluate({"type": "written", "mode": "strict", "maximum": 1,
                        "diacritics": plan["spec"]["diacritics"],
                        "key": {"answers": [[region["label"]]], "all": False, "ordered": False}}, given)["correct"]
                else:
                    raise ImageRecallChanged("Wybierz prawidłowy rodzaj odpowiedzi.")
                attempt = {"correct": bool(correct), "helped": state["help_used"], "selected": selected}
                (state["retries"] if state["retry"] else state["first"])[target] = attempt
                if not state["retry"]:
                    self.score(db, plan, target, correct and not state["help_used"])
                    if not correct or state["help_used"]:
                        state["retry_due"][target] = len(state["first"]) + 2
                state["phase"] = "feedback"
            elif action == "hint":
                if state["phase"] != "question" or target is None or state["help_used"]:
                    raise ImageRecallChanged("Pomoc jest niedostępna.")
                if mode == "locate":
                    if len(plan["choices"]) < 3:
                        raise ImageRecallChanged("Pomoc jest niedostępna.")
                    other = Random(plan["seed"] + state["step"]).choice([choice for choice in plan["choices"] if choice != target])
                    state["help_choices"] = [choice for choice in plan["choices"] if choice in {target, other}]
                elif len(regions[target]["label"].strip()) <= 2:
                    raise ImageRecallChanged("Pomoc jest niedostępna.")
                state["help_used"] = True
            elif action == "next":
                if state["phase"] == "retry":
                    state["retry_stage"] = True
                elif state["phase"] != "feedback":
                    raise ImageRecallChanged("Najpierw odpowiedz na pytanie.")
                count = len(state["first"])
                pending = {key: due for key, due in state["retry_due"].items() if key not in state["retries"]}
                ready = next((key for key, due in pending.items() if due <= count or state["retry_stage"]), None)
                if ready or count < len(state["first_queue"]):
                    state.update(target=ready or state["first_queue"][count], retry=bool(ready),
                                 step=state["step"] + 1, phase="question")
                elif pending:
                    state.update(phase="retry", target=None)
                else:
                    status = state["phase"] = "finished"
                state.update(help_used=False, help_choices=[])
            elif action == "finish":
                status = state["phase"] = "finished"
            elif action != "takeover":
                raise ValueError("Invalid image recall action")
            db.execute("""UPDATE image_recall_session SET leading_device=?,revision=revision+1,status=?,
                          state_json=?,updated_at=? WHERE id=?""",
                       (device, status, encode(state), self.clock().isoformat(), ident))
            self.library._event(db, "study")
            return {"revision": row["revision"] + 1}

        return self.library._command(device, command, "image_recall/" + action, [ident, values], apply)

    def score(self, db, plan, target, correct):
        spec = plan["spec"]
        generation, version = plan["versions"][target]
        key = (spec["card_id"], spec["side"], plan["digest"], target, generation, spec["mode"], version)
        db.execute("""INSERT INTO image_recall_state VALUES (?,?,?,?,?,?,?,1,?,?,?,?,?)
            ON CONFLICT(card_id,side,image_digest,region_id,generation,mode,region_version) DO UPDATE SET
            attempts=attempts+1,hits=hits+excluded.hits,streak=CASE WHEN excluded.hits=1 THEN streak+1 ELSE 0 END,
            needs_work=excluded.needs_work,last_result=excluded.last_result,last_at=excluded.last_at""",
                   (*key, int(correct), int(correct), int(not correct), int(correct), self.clock().isoformat()))

    def clean(self):
        instant = self.clock()
        with database(self.library.path, write=True) as db:
            db.execute("""DELETE FROM image_recall_session WHERE
                          (status<>'active' AND updated_at<?) OR (status='active' AND updated_at<?)""",
                       ((instant - timedelta(days=7)).isoformat(), (instant - timedelta(days=30)).isoformat()))
            db.execute("""DELETE FROM image_recall_state AS result WHERE last_at<? AND EXISTS (
                          SELECT 1 FROM image_region_generation g WHERE g.card_id=result.card_id AND g.side=result.side
                          AND g.region_id=result.region_id AND g.mode=result.mode AND g.generation<>result.generation)""",
                       ((instant - timedelta(days=30)).isoformat(),))


def validate_archive(tables):
    cards = {row["id"] for row in tables["card"]}

    def identifier(value):
        if not isinstance(value, str) or str(UUID(value)) != value:
            raise ValueError("Invalid image recall identifier.")

    def fingerprint(value):
        if not isinstance(value, str) or not re.fullmatch(r"[a-f0-9]{64}", value):
            raise ValueError("Invalid image recall fingerprint.")

    for table in ("image_region_generation", "image_recall_state", "image_recall_session"):
        for row in tables[table]:
            if row["card_id"] not in cards or row["side"] not in {"front", "back"}:
                raise ValueError("Invalid image recall card.")
            if table != "image_recall_session":
                identifier(row["region_id"])
                if row["mode"] not in MODES or type(row["generation"]) is not int or row["generation"] < 1:
                    raise ValueError("Invalid image recall generation.")
                if table == "image_recall_state":
                    fingerprint(row["image_digest"])
                    fingerprint(row["region_version"])
                elif row["current_hash"] is not None:
                    fingerprint(row["current_hash"])
                continue
            identifier(row["id"])
            plan, state = json.loads(row["plan_json"]), json.loads(row["state_json"])
            spec = plan["spec"]
            if (row["leading_device"] is not None or spec["card_id"] != row["card_id"] or spec["side"] != row["side"]
                    or spec["mode"] not in MODES or spec["frame"] not in {"crop", "full"}
                    or type(spec["diacritics"]) is not bool
                    or state["phase"] not in {"question", "feedback", "retry", "finished"}
                    or type(state["step"]) is not int or not 1 <= state["step"] <= 160
                    or any(type(state[key]) is not bool for key in ("retry", "retry_stage", "help_used"))):
                raise ValueError("Invalid image recall session.")
            fingerprint(plan["digest"])
            frame = plan["frame"]
            if (not isinstance(frame, list) or len(frame) != 4
                    or any(type(value) not in (int, float) or not 0 <= value <= 1 for value in frame)
                    or frame[0] >= frame[2] or frame[1] >= frame[3]
                    or type(plan["seed"]) is not int or not 0 <= plan["seed"] <= 0x7fffffff):
                raise ValueError("Invalid image recall frame.")
            versions = plan["versions"]
            if not isinstance(versions, dict) or len(versions) > 80:
                raise ValueError("Invalid image recall regions.")
            for key, (generation, version) in versions.items():
                identifier(key)
                if type(generation) is not int or generation < 1:
                    raise ValueError("Invalid image recall generation.")
                fingerprint(version)
            for key in ("targets", "choices"):
                if not isinstance(plan[key], list) or len(set(plan[key])) != len(plan[key]) or set(plan[key]) - versions.keys():
                    raise ValueError("Invalid image recall plan.")
            numbers = plan["numbers"]
            if (not isinstance(numbers, dict) or len(numbers) > 80 or versions.keys() - numbers.keys()
                    or any(type(value) is not int for value in numbers.values())
                    or set(numbers.values()) != set(range(1, len(numbers) + 1))):
                raise ValueError("Invalid image recall region numbers.")
            for key in numbers:
                identifier(key)
            if (not plan["targets"] or set(state["first_queue"]) != set(plan["targets"])
                    or len(state["first_queue"]) != len(plan["targets"])
                    or any(not isinstance(state[key], dict) for key in ("first", "retries", "retry_due"))
                    or any(set(state[key]) - set(plan["targets"]) for key in ("first", "retries", "retry_due"))
                    or any(type(due) is not int or not 3 <= due <= 82 for due in state["retry_due"].values())
                    or set(state["help_choices"]) - set(plan["choices"])
                    or (state["target"] is not None and state["target"] not in plan["targets"])
                    or (state["phase"] in {"question", "feedback"} and state["target"] is None)
                    or (state["phase"] == "feedback" and state["target"] not in state["retries" if state["retry"] else "first"])):
                raise ValueError("Invalid image recall attempts.")
            for attempt in (*state["first"].values(), *state["retries"].values()):
                if (set(attempt) != {"correct", "helped", "selected"}
                        or type(attempt["correct"]) is not bool or type(attempt["helped"]) is not bool
                        or (attempt["selected"] is not None and attempt["selected"] not in plan["choices"])):
                    raise ValueError("Invalid image recall answer.")
