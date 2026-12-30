"""Deterministic, account-local lesson planning. No writes in preview."""
from collections import Counter, defaultdict
from datetime import datetime
from hashlib import sha256
from math import ceil, floor
from statistics import median
import json
from server.database import database
from server.goals import Goals
from server.exercises import Exercises
from server.progress import ProgressReport
from server.study_coach import attempt_evidence, mistakes
from server.review_scheduler import utc_now
from server.library import Conflict, Missing, encode
from server.questions import candidate, plain, build
from server.grading import text

POLICY = {"version": 1, "shares": {"repair": 35, "due": 25, "missing": 20, "strengthen": 15, "check": 5},
          "default": {"choice": 10, "written": 24, "cloze": 28, "number": 35, "formula": 35},
          "overhead": 4, "max_questions": 60, "round_size": 7, "reserve_fraction": 20}
SIDES = ("front", "back")

class LessonChanged(Conflict):
    pass

def digest(value):
    return sha256(encode(value).encode()).hexdigest()

def key_of(item):
    return tuple(item["key"])

def classify_candidate(seen, written, repair, due):
    return "repair" if repair else "due" if due else "missing" if not seen else "strengthen" if not written else "check"

def cost_for(kind, samples):
    values = samples.get(kind, ())
    own = len(values) >= 5
    value = median(values[:50]) if own else POLICY["default"].get(kind, 25)
    return min(90, max(8, ceil(value + POLICY["overhead"]))), "own" if own else "default"

def timing_samples(db):
    from server.study_coach import lesson_estimates
    return lesson_estimates(db)

def build_queue(candidates, budget, policy=POLICY):
    shares = policy["shares"]
    rank = {reason: i for i, reason in enumerate(shares)}
    pool = sorted(candidates, key=lambda x: (x["deadline"], x["last"], *key_of(x)))
    selected, counts, goals = [], Counter(), Counter()
    while pool and len(selected) < policy["max_questions"]:
        recent = {item["key"][0] for item in selected[-3:]}
        eligible = [item for item in pool if item["cost"] <= budget and item["key"][0] not in recent]
        if not eligible:
            break
        if len(selected) >= 2 and selected[-1]["lead"] == selected[-2]["lead"]:
            alternatives = [item for item in eligible if item["lead"] != selected[-1]["lead"]]
            if alternatives: eligible = alternatives
        n = len(selected) + 1
        item = min(eligible, key=lambda x: (-(n*shares[x["reason"]]-100*counts[x["reason"]]), rank[x["reason"]],
                   goals[x["lead"]], x["deadline"], x["lead"], x["last"], *key_of(x)))
        selected.append(item); pool.remove(item); counts[item["reason"]] += 1; goals[item["lead"]] += 1; budget -= item["cost"]
    return selected, dict(counts), len(pool)

def current_card(db, key):
    return db.execute("""SELECT 1 FROM card c JOIN material m ON m.id=c.material_id WHERE c.id=? AND c.knowledge_revision=?
        AND c.available=1 AND m.kind='set' AND m.trashed_at IS NULL AND m.archived_at IS NULL""", key[:2]).fetchone() is not None

def form(item, reason, available, answers):
    author = item["author"]
    for field, kind in (("cloze", "cloze"), ("numeric", "number"), ("formula", "formula")):
        if author.get(field): return kind
    for media in (item["prompt_media"], item["answer_media"]):
        if media.get("regions"):
            return "diagram" if media.get("image") in available else None
    if item["prompt_media"].get("image") and item["prompt_media"]["image"] not in available: return None
    if not item["answer"] and not author.get("required"): return None
    if reason == "missing" and not author.get("required") and answers: return "choice"
    return "image" if item["prompt_media"].get("image") in available and not plain(item["prompt"]) else "written"

def canonical_scope(scope):
    return {k: sorted(v) if k in ("goal_ids", "card_ids") else v for k,v in scope.items() if v is not None}

def candidate_evidence(db, cards, instant, *, include_offline=False):
    evidence = list(attempt_evidence(db))
    activity = {}; written = set(); errors = set(); independent_at = {}
    reset_at={row[0]:row[1] for row in db.execute("SELECT card_id,path_at FROM progress_reset WHERE path_at IS NOT NULL")}
    for value, _, is_text, independent, flags in evidence:
        ident, rev, side, source, at, correct, _, _ = value
        key = (ident, rev, side)
        if ident in cards and cards[ident]["knowledge_revision"] == rev and side in SIDES and at>reset_at.get(ident,""):
            activity[key] = max(at, activity.get(key, ""))
            if correct and (independent or include_offline and source == "offline" and not flags["helped"]):
                independent_at[key]=max(at,independent_at.get(key,""))
                if is_text:written.add(key)
    for item in mistakes(db,instant,full=True,status="open",prepared=evidence):
        if item["current"] and item["latest"]["at"]>reset_at.get(item["id"],""): errors.add((item["id"],item["version"],item["direction"]))
    return activity, written, errors, independent_at


def lesson_candidates(library, db, cards, refs, activity, written, errors, due_keys, snoozed, reserved, skipped):
    allowed_cards=[cards[i] for i in sorted({key[0] for key in refs})]
    present={m["image"] for c in allowed_cards for m in c["options"].get("media",{}).values() if m.get("image") and library.media_path(m["image"]).is_file()}
    alternatives=defaultdict(set); related=defaultdict(set)
    def norm(v): return text(plain(v),"strict",True)
    for c in allowed_cards:
        for side in SIDES:
            item=candidate(c,side); group=(side,item["language"]); author=item["author"]
            alternatives[group].add(norm(item["answer"]))
            related[group+(norm(item["prompt"]),)].update(norm(v) for v in [item["answer"],*item["aliases"],*author.get("required",[]),*(a for g in author.get("required_aliases",[]) for a in g)])
    samples=timing_samples(db); candidates=[]
    for key,sources in sorted(refs.items()):
        ident,rev,side=key
        if key in snoozed: skipped["deferred"]+=1; continue
        if ident in reserved: skipped["reserved"]+=1; continue
        card=cards[ident]; item=candidate(card,side); group=(side,item["language"])
        reason=classify_candidate(key in activity,key in written,key in errors,key in due_keys)
        valid=related[group+(norm(item["prompt"]),)]
        custom={norm(v) for v in card["options"].get("distractors",[])} if side=="back" else set()
        # Same normalization and exclusion as the shared generator.
        has_wrong = any(value and value not in valid for value in alternatives[group]) or any(
            value and value not in valid for value in custom)
        qkind=form(item,reason,present,has_wrong)
        if not qkind: skipped["unsupported"]+=1; continue
        cost,source=cost_for(qkind,samples); retry_kind=form(item,"repair",present,False); retry_cost=cost_for(retry_kind or qkind,samples)[0]; lead=min(sources,key=lambda i:(sources[i],i)) if sources else card["material_id"]
        candidates.append({"key":list(key),"id":digest(list(key))[:24],"material":card["material_id"],"card_revision":card["revision"],
            "reason":reason,"kind":qkind,"cost":cost,"retry_cost":retry_cost,"estimate_source":source,"sources":sorted(sources),"lead":lead,
            "deadline":sources.get(lead,"9999-12-31"),"last":activity.get(key,""),"independent":key in written})
    return candidates, allowed_cards, present


class LessonPlanner:
    def __init__(self, library, clock=utc_now):
        self.library = library
        self.clock = clock
        self.exercises = Exercises(library)

    def plan(self, db, spec):
        instant = self.clock(); zone = ProgressReport.timezone(db); today = instant.astimezone(zone).date()
        scope = canonical_scope(spec["scope"]); kind = scope["kind"]
        spec = {"scope": scope, "minutes": spec["minutes"]}
        cards = {c["id"]: c for c in self.exercises.cards(db,{})}
        materials = {row["id"]: dict(row) for row in db.execute("SELECT id,title,revision FROM material WHERE kind='set' AND trashed_at IS NULL AND archived_at IS NULL")}
        activity, written, errors, independent_at = candidate_evidence(db, cards, instant)
        due = {row[0] for row in db.execute("""SELECT f.card_id FROM flashcard_schedule f JOIN card c ON c.id=f.card_id
            AND c.knowledge_revision=f.knowledge_revision WHERE f.due_at<=?""", (instant.isoformat(),))}
        reserved = {row[0] for row in db.execute("SELECT card FROM offline_reservation WHERE day=? AND used=0", (today.isoformat(),))}
        snoozed = {tuple(row) for row in db.execute("SELECT card_id,knowledge_revision,direction FROM study_snooze WHERE until_at>?",(instant.isoformat(),))}
        refs = defaultdict(dict); goal_data = []; skipped = Counter(); day_off = False; fallback = False
        def add(card, side, goal=None):
            if card["id"] not in cards: return
            key = (card["id"],card["knowledge_revision"],side)
            if goal: refs[key][goal["id"]] = goal["deadline"]
            else: refs[key]
        def directions(which): return SIDES if which == "both" else (which,)
        if kind in ("today", "goals"):
            goals = Goals(self.library, ProgressReport(self.library,clock=lambda:instant))
            goal_data = [Goals.require(db,i) for i in scope["goal_ids"]] if kind == "goals" else [Goals.serialize(r) for r in db.execute("SELECT * FROM study_goal WHERE deadline>=? ORDER BY deadline,id", (today.isoformat(),))]
            prepared=goals.report.prepare_attempts(db,instant) if kind=="today" and goal_data else None
            projections={}
            for goal in goal_data:
                off = today.weekday() not in goal["weekdays"] or today.isoformat() in goal["days_off"]
                day_off |= off
                if kind == "today":
                    if off:continue
                    projection=goals.project(db,goal,today,prepared=prepared,instant=instant,projections=projections,include_work=True)
                    slot=next((slot for slot in projection["days"] if slot["day"]==today.isoformat()),None)
                    if not slot:continue
                for card in self.exercises.cards(db,goal["filters"]):
                    for side in directions(goal["direction"]): add(card,side,goal)
            if kind == "today" and not goal_data:
                fallback=True
                for ident,rev,side in sorted(errors):
                    if ident in cards: add(cards[ident],side)
                for ident in sorted(due & cards.keys()):
                    card=cards[ident]; rev=card["knowledge_revision"]
                    side=min(SIDES,key=lambda s:((ident,rev,s) not in errors,activity.get((ident,rev,s),""), SIDES.index(s)))
                    add(card,side)
        elif kind in ("set", "cards"):
            if scope["set_id"] not in materials: raise Missing("Set is unavailable.")
            selected = [c for c in cards.values() if c["material_id"] == scope["set_id"]]
            if kind == "cards":
                wanted=set(scope["card_ids"]); selected=[c for c in selected if c["id"] in wanted]
                if {c["id"] for c in selected} != wanted: raise Missing("Card outside selected set.")
            for card in selected:
                for side in directions(scope["direction"]): add(card,side)
        elif kind == "remaining":
            from server.learning import Learning
            from server.lesson_session import result
            row,snapshot=Learning.load(db, scope["session_id"])
            if row["status"]!="closed" or not snapshot.get("lesson"): raise Conflict("Lesson is not completed.")
            for item in result(db,row,snapshot)["items"]:
                ident,rev,side=item["key"]
                if item["category"] in ("remaining","return") and ident in cards and cards[ident]["knowledge_revision"]==rev and independent_at.get((ident,rev,side),"") <= row["started_at"]: add(cards[ident],side)
        # A single FSRS due date belongs to a single direction.
        by_card=defaultdict(list)
        for key in refs:
            if key not in snoozed and key[0] not in reserved: by_card[key[0]].append(key)
        due_keys={min(keys,key=lambda k:(k not in errors,activity.get(k,""),SIDES.index(k[2]))) for ident,keys in by_card.items() if ident in due}
        candidates, allowed_cards, present = lesson_candidates(
            self.library, db, cards, refs, activity, written, errors, due_keys, snoozed, reserved, skipped)
        budget=floor(spec["minutes"]*60*(100-POLICY["reserve_fraction"])/100)
        selected,counts,unfit=build_queue(candidates,budget); skipped["unfit"]=unfit
        chosen_materials=sorted({i["material"] for i in selected}); sources={i:materials[i]["title"] for i in chosen_materials}
        types={i["estimate_source"] for i in selected}
        token=digest([spec,POLICY["version"],today.isoformat(),str(zone),sorted((g["id"],g["revision"]) for g in goal_data),
                      sorted((i,materials[i]["revision"]) for i in {c["material_id"] for c in allowed_cards}),candidates,selected,dict(skipped),sorted(present)])
        preview={"policy_version":POLICY["version"],"plan_token":token,"unique_cards":len({i["key"][0] for i in selected}),"planned_questions":len(selected),
                 "by_reason":counts,"skipped":dict(skipped),"estimated_seconds":sum(i["cost"] for i in selected),
                 "estimate_source":next(iter(types)) if len(types)==1 else "mixed" if types else "default",
                 "reserve_seconds":spec["minutes"]*60-budget,"materials":list(sources.values()),"day_off":day_off,"fallback":fallback,
                 "empty_reason":None if selected else "day_off" if day_off and not refs else "deferred" if refs and skipped["deferred"]+skipped["reserved"]==len(refs) else "empty"}
        return preview,selected,allowed_cards,present,spec,today.isoformat()

    def preview(self,spec):
        with database(self.library.path,snapshot=True) as db: return self.plan(db,spec)[0]

    def start(self,actor,command,spec,plan_token):
        from server.learning import Learning
        from server.lesson_session import make_snapshot
        spec={"scope":canonical_scope(spec["scope"]),"minutes":spec["minutes"]}
        def apply(db):
            preview,items,cards,present,specification,day=self.plan(db,spec)
            if preview["plan_token"] != plan_token or not items: raise LessonChanged("Lesson changed.")
            snapshot=make_snapshot(items,cards,present,specification,day,preview)
            return Learning(self.library).insert(db,actor,"learn",snapshot)
        return self.library._command(actor,command,"lesson/start",[spec,plan_token],apply)
