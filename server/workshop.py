"""Private, revisioned workshop service."""
import json
from uuid import uuid4
from server.database import database, now
from server.library import Conflict, Missing, encode
from server.editor import completed
from server.workshop_models import WorkshopPayloadV1
from server.workshop_matches import analyze
from server.workshop_publish import plan_publication, public_plan, publish, proposed
from server.workshop_parse import fingerprint
from server import questions, grading

class Workshop:
    def __init__(self, library):
        self.library=library

    @staticmethod
    def load(db, ident, revision=None):
        row=db.execute("SELECT * FROM card_workshop WHERE id=?",(ident,)).fetchone()
        if not row:
            raise Missing("Workshop unavailable")
        if revision is not None and revision!=row["revision"]:
            raise Conflict("Workshop changed")
        result=dict(row)
        result["payload"]=json.loads(result.pop("payload_json"))
        return result

    def list(self,page=1):
        with database(self.library.path,snapshot=True) as db:
            rows=db.execute("""SELECT id,title,revision,created_at,updated_at,json_array_length(payload_json,'$.items') item_count
                FROM card_workshop ORDER BY updated_at DESC,id LIMIT 21 OFFSET ?""",((page-1)*20,)).fetchall()
            return {"items":[dict(r) for r in rows[:20]],"more":len(rows)>20}

    def detail(self,ident):
        with database(self.library.path,snapshot=True) as db:
            return self.load(db,ident)

    def save(self,actor,command,title,payload,ident=None):
        payload=WorkshopPayloadV1.model_validate(payload).model_dump(mode="json")
        def apply(db):
            timestamp=now()
            key=ident or str(uuid4())
            if ident:
                prior=self.load(db,ident,command["base_revision"])
                revision=prior["revision"]+1
                db.execute("UPDATE card_workshop SET title=?,payload_json=?,revision=?,updated_at=? WHERE id=?",
                           (title,encode(payload),revision,timestamp,key))
            else:
                if command["base_revision"]!=0:
                    raise Conflict("Invalid initial revision")
                revision=1
                db.execute("INSERT INTO card_workshop VALUES (?,?,?,?,?,?)",(key,revision,title,encode(payload),timestamp,timestamp))
            self.library._event(db,"workshop",key)
            return {"id":key,"revision":revision,"updated_at":timestamp}
        return self.library._command(actor,command,"workshop/save",[ident,title,payload],apply)

    def discard(self,actor,command,ident):
        def apply(db):
            self.load(db,ident,command["base_revision"])
            db.execute("DELETE FROM card_workshop WHERE id=?",(ident,))
            self.library._event(db,"workshop",ident)
            return {"id":ident,"revision":command["base_revision"],"updated_at":now()}
        return self.library._command(actor,command,"workshop/discard",ident,apply)

    def matches(self,ident,revision):
        with database(self.library.path,snapshot=True) as db:
            workshop=self.load(db,ident,revision)
            matches=analyze(db,workshop["payload"])
            return {key:{"count":len(value),"matches":value[:20]} for key,value in matches.items()}

    def preview(self,ident,revision,quota_limit=None):
        with database(self.library.path,snapshot=True) as db:
            return public_plan(plan_publication(db,self.load(db,ident,revision),quota_limit))

    def publish(self,actor,command,ident,token):
        return self.library._command(actor,command,"workshop/publish",[ident,token],
            lambda db:publish(db,self.library,self.load(db,ident,command["base_revision"]),token))

    def rehearse(self,ident,revision,item_id,kind,direction,token=None,answer=None):
        with database(self.library.path,snapshot=True) as db:
            workshop=self.load(db,ident,revision)
            payload=workshop["payload"]
            item=next((i for i in payload["items"] if i["draft_item_id"]==item_id),None)
            if not item or not completed(item):
                raise Missing("Incomplete item")
            plan=plan_publication(db,workshop)
            if any(b["code"] in {"target_changed","target_missing"} for b in plan["blockers"]):
                raise Conflict("Target changed")
            row_id=item_id
            action=next((a for a in plan["actions"] if a["draft_item_id"]==item_id),None)
            if action and action["card_id"]:
                row_id=action["card_id"]
            rows=[r for r in plan["draft"]["rows"] if completed(r)]
            if not any(r["id"]==row_id for r in rows):
                rows.append(proposed(item))
                row_id=item_id
            binding=fingerprint([plan["preview_token"],item_id,kind,direction])
            cards=[r | {"material_id":payload["target"].get("set_id",ident),"knowledge_revision":1,
                        "language":plan["draft"]["language"]} for r in rows]
            available={r[0] for r in db.execute("SELECT digest FROM media")}
            built=questions.build(cards,kind,direction,None,"strict",True,1,int(binding[:16],16),available,targets={row_id})
            if not built:
                return {"unavailable":True}
            question=built[0]
            if token is None:
                public=questions.public(question)
                public.pop("hint",None)
                return {"question":public,"token":binding}
            if token!=binding:
                raise Conflict("Question changed")
            return {"grade":grading.evaluate(question,answer),"model":question["model"],
                    "explanation":question["explanation"],"hint":question["hint"]}

