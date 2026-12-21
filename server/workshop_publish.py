"""Plan and publish from one consistent transaction without writing during preview."""
from copy import deepcopy
from uuid import uuid4
from pydantic import ValidationError
from server.catalog import Catalog
from server.database import now
from server.editor import CardRow, Editor, SetDraft, completed
from server.library import Conflict, Missing, encode
from server.quota import totals, byte_expression
from server.workshop_matches import analyze
from server.workshop_origins import verified, matching_link, attach
from server.workshop_parse import fingerprint

def proposed(item, ident=None):
    return {"id":ident or item["draft_item_id"], **{k:deepcopy(item[k]) for k in ("front","back","front_language","back_language","options")}}

def resolve_row(old, item, resolution):
    result = deepcopy(old)
    fields = resolution["fields"]
    for field in fields:
        if field in ("front","back","front_language","back_language"):
            result[field] = item[field]
        elif field != "assessment":
            result["options"][field] = deepcopy(item["options"][field])
    changed = any(result[k]!=old[k] for k in ("front","back"))
    old_options=old["options"]
    if changed and (old_options.get("aliases") or old_options.get("assessment") or old_options.get("distractors")):
        if not resolution["rules"]:
            raise ValueError("review_rules")
        if resolution["rules"]=="replace":
            for k in ("aliases","assessment","distractors"):
                result["options"][k]=deepcopy(item["options"][k])
    if "assessment" in fields:
        if not resolution["rules"]:
            raise ValueError("review_rules")
        result["options"]["assessment"]=deepcopy(item["options"]["assessment"])
    if not completed(result):
        raise ValueError("incomplete")
    CardRow.model_validate(result)
    return result

def target_state(db, target):
    if target["kind"]=="new":
        return {"title":target["title"],"description":"","language":None,"revision":0,"rows":[]}
    ident=target["set_id"]
    row=db.execute("SELECT archived_at FROM material WHERE id=? AND kind='set' AND trashed_at IS NULL",(ident,)).fetchone()
    if not row or row[0] is not None:
        raise Missing("Target unavailable")
    return Editor.load(db,ident)

def bytes_of(value):
    return len(encode(value).encode("utf-8"))

def plan_publication(db, workshop, quota_limit=None):
    payload=workshop["payload"]
    target=payload["target"]
    blockers,warnings,actions=[],[],[]
    def block(code,item=None):
        blockers.append({"code":code,"draft_item_id":item})
    try:
        state=target_state(db,target)
    except Missing:
        block("target_missing")
        state={"title":"","description":"","language":None,"revision":0,"rows":[]}
    if target["kind"]=="existing" and state["revision"]!=target["revision"]:
        block("target_changed")
    rows=deepcopy(state["rows"])
    original={r["id"]:r for r in state["rows"]}
    by_id={r["id"]:i for i,r in enumerate(rows)}
    matches=analyze(db,payload)
    modified=set()
    counts={"add":0,"update":0,"attach_only":0,"skip":0,"attached":0}
    delta=-db.execute(f'SELECT {byte_expression(db, "card_workshop")} FROM card_workshop WHERE id=?',(workshop["id"],)).fetchone()[0]
    for item in payload["items"]:
        ident=item["draft_item_id"]
        action={"draft_item_id":ident,"action":"skip","card_id":None,"quotes":[]}
        if item["decision"]=="skip":
            counts["skip"]+=1
            actions.append(action)
            continue
        if item["decision"]=="pending":
            block("pending",ident)
            continue
        if not completed(item):
            block("incomplete",ident)
            continue
        blocking=[m for m in matches.get(ident,[]) if m["scope"]!="other"]
        resolution=item["resolution"]
        if blocking:
            match=next((m for m in blocking if resolution and m["id"]==resolution["match_id"] and
                m["revision"]==resolution["match_revision"] and m["fingerprint"]==resolution["fingerprint"]),None)
            if not match:
                block("duplicate_review",ident)
                continue
            choice=resolution["action"]
            if choice=="skip":
                counts["skip"]+=1
                actions.append(action)
                continue
            if choice in {"update","attach_only"}:
                if match["scope"]!="target" or match["id"] not in original or not completed(original[match["id"]]):
                    block("invalid_resolution",ident)
                    continue
                if match["id"] in modified:
                    block("multiple_updates",ident)
                    continue
                if choice=="attach_only" and match["kind"]!="exact":
                    block("invalid_resolution",ident)
                    continue
                action["card_id"]=match["id"]
                if choice=="update":
                    try:
                        row=resolve_row(original[match["id"]],item,resolution)
                    except (ValueError,ValidationError):
                        block("review_fields",ident)
                        continue
                    if row==original[match["id"]]:
                        choice="attach_only"
                    else:
                        action["row"]=row
                modified.add(match["id"])
        else:
            if resolution:
                block("duplicate_changed",ident)
                continue
            choice="add"
        if choice not in {"add","update","attach_only"}:
            block("invalid_resolution",ident)
            continue
        seen=set()
        try:
            for ref in item["references"]:
                quote=verified(db,ref,True)
                key=encode([quote["source_id"],quote["location"]["origin"],quote["reference"]["start"],quote["reference"]["end"],quote["text"]])
                if key in seen or action["card_id"] and matching_link(db,action["card_id"],quote):
                    continue
                seen.add(key)
                action["quotes"].append(quote)
        except (Conflict,Missing):
            block("source_changed",ident)
            continue
        if choice=="attach_only" and not action["quotes"]:
            block("no_new_quote",ident)
            continue
        action["action"]=choice
        if choice=="add":
            row=proposed(item)
            # Preview uses a stable proposal ID, the real ID is allocated at publish.
            if row["id"] in by_id:
                block("identifier_collision",ident)
                continue
            by_id[row["id"]]=len(rows)
            rows.append(row)
            action["row"]=row
            delta+=bytes_of(row)+100
        elif choice=="update":
            row=action["row"]
            rows[by_id[action["card_id"]]]=row
            delta+=bytes_of(row)-bytes_of(original[action["card_id"]])
        for quote in action["quotes"]:
            delta+=len(quote["text"].encode())+bytes_of(quote["location"])+100
        if len(item["back"])>800:
            warnings.append({"code":"long_answer","draft_item_id":ident})
        counts[choice]+=1
        counts["attached"]+=len(action["quotes"])
        actions.append(action)
    draft={k:state[k] for k in ("title","description","language")} | {"rows":rows}
    if len(rows)>5000:
        block("set_full")
    else:
        try:
            SetDraft.model_validate(draft)
        except ValidationError:
            block("invalid_set")
    if not any(counts[x] for x in ("add","update","attach_only")):
        block("empty_publication")
    if counts["add"] or counts["update"]:
        old_draft=db.execute("SELECT rows_json FROM editor_draft WHERE material_id=?",(target.get("set_id"),)).fetchone()
        delta+=bytes_of([r["id"] if completed(r) else r for r in rows])-(len(old_draft[0].encode()) if old_draft else 0)
    if target["kind"]=="new":
        delta+=len(state["title"].encode())+150
    if payload["sources"] or counts["skip"]:
        warnings.append({"code":"discard_unused","draft_item_id":None})
    used=None
    if db.execute("SELECT 1 FROM sqlite_schema WHERE name='quota_usage'").fetchone():
        used=sum(totals(db).values())
        if quota_limit is not None and delta>0 and used+delta>quota_limit:
            warnings.append({"code":"quota_estimate","draft_item_id":None})
    token=fingerprint(["workshop-v1",workshop["id"],workshop["revision"],payload,state["revision"],actions,blockers])
    return {"can_publish":not blockers,"actions":actions,"counts":counts,"blockers":blockers,"warnings":warnings,
            "estimated_delta_bytes":delta,"used_bytes":used,"quota_limit":quota_limit,
            "target_revision":state["revision"],"target_title":state["title"],"preview_token":token,
            "draft":draft,"matches":matches,"target":target}

def public_plan(plan):
    return {k:v for k,v in plan.items() if k not in {"draft","matches","target","actions"}} | {
        "actions":[{k:v for k,v in a.items() if k not in {"quotes","row"}} | {"attached":len(a["quotes"])} for a in plan["actions"]]}

def publish(db, library, workshop, token):
    plan=plan_publication(db,workshop)
    if not plan["can_publish"] or plan["preview_token"]!=token:
        raise Conflict("Workshop changed")
    target=plan["target"]
    ident=Catalog._create(db,target["title"],"") if target["kind"]=="new" else target["set_id"]
    base=1 if target["kind"]=="new" else plan["target_revision"]
    action_map={a["draft_item_id"]:a for a in plan["actions"] if a["action"]=="add"}
    added,updated=[],[]
    for row in plan["draft"]["rows"]:
        if row["id"] in action_map:
            action=action_map[row["id"]]
            row["id"]=str(uuid4())
            action["card_id"]=row["id"]
            added.append(row["id"])
    for action in plan["actions"]:
        if action["action"]=="update":
            updated.append(action["card_id"])
    if added or updated:
        SetDraft.model_validate(plan["draft"])
        revision=Editor(library)._save(db,ident,base,plan["draft"],preserve_unchanged=True)["revision"]
    else:
        db.execute("UPDATE material SET revision=revision+1,updated_at=? WHERE id=?",(now(),ident))
        library._event(db,"library",ident)
        revision=base+1
    attached=0
    for action in plan["actions"]:
        for quote in action["quotes"]:
            _,created=attach(db,action["card_id"],quote)
            attached+=int(created)
    db.execute("DELETE FROM card_workshop WHERE id=?",(workshop["id"],))
    library._event(db,"workshop",workshop["id"])
    return {"set_id":ident,"revision":revision,"added_ids":added,"updated_ids":updated,
            "attached_count":attached,"skipped_count":plan["counts"]["skip"]}

