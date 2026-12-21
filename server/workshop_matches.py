"""Read-only duplicate analysis within the current owner's library."""
from collections import defaultdict
from difflib import SequenceMatcher
import json
import unicodedata
from server.editor import completed
from server.workshop_parse import fingerprint

def normalized(value):
    return unicodedata.normalize("NFC", value.strip())

def fields(row):
    # Formula and code spelling is significant; do not strip operators or marks.
    options=row.get("options",{})
    def side(key):
        value=row[key]
        rule=options.get("assessment",{}).get(key,{}) or {}
        return value if rule.get("formula") or "```" in value or "$" in value else normalized(value)
    return [side("front"),side("back"),row.get("front_language"),row.get("back_language")]

def relation(a,b,similar=False):
    x,y=fields(a),fields(b)
    if x==y:return "exact"
    if x[0]==y[0]:return "same_prompt"
    if x[:2]==y[:2][::-1]:return "reversed"
    if similar and len(x[0])<=160 and len(y[0])<=160 and x[0] and y[0]:
        if (x[0].casefold()==y[0].casefold() or
            min(len(x[0]),len(y[0]))>=5 and abs(len(x[0])-len(y[0]))<=5 and
            SequenceMatcher(None,x[0],y[0],autojunk=False).ratio()>=.85):return "similar"
    return None

def analyze(db,payload):
    target=payload["target"].get("set_id")
    items=[i for i in payload["items"] if i["decision"]!="skip" and completed(i)]
    by_front=defaultdict(list)
    by_pair=defaultdict(list)
    target_by_length=defaultdict(list)
    by_case=defaultdict(list)
    for row in db.execute("""SELECT c.id,c.material_id,c.front,c.back,c.front_language,c.back_language,c.options_json,
        c.revision,m.title FROM card c JOIN material m ON m.id=c.material_id
        WHERE c.available=1 AND m.kind='set' AND m.trashed_at IS NULL AND m.archived_at IS NULL
        ORDER BY c.material_id,c.position,c.id"""):
        item=dict(row)
        item["options"]=json.loads(item.pop("options_json"))
        front,back,*_=fields(item)
        by_front[front].append(item)
        if item["material_id"]==target:
            by_pair[(front,back)].append(item)
            by_case[front.casefold()].append(item)
            if len(front)<=160:
                target_by_length[len(front)].append(item)
    result={}
    priority={"exact":0,"same_prompt":1,"reversed":2,"similar":3}
    for idx,item in enumerate(items):
        matches=[]
        front,back,*_=fields(item)
        # Later proposals own the internal decision; earlier ones remain independent.
        for other in items[:idx]:
            kind=relation(item,other,True)
            if kind:
                matches.append({"scope":"draft","kind":kind,"id":other["draft_item_id"],"revision":None,
                                "row":{k:other[k] for k in ("front","back","front_language","back_language","options")}})
        candidates={}
        for other in [*by_front[front],*by_pair[(back,front)],*by_case[front.casefold()]]:
            candidates[other["id"]]=other
        # Similarity is a suggestion, not a fuzzy equality. Bound the expensive comparisons.
        if 5<=len(front)<=160:
            inspected=0
            letters=set(front)
            for length in range(max(5,len(front)-5),min(160,len(front)+5)+1):
                for other in target_by_length[length]:
                    if other["id"] in candidates:continue
                    other_front=fields(other)[0]
                    if not letters & set(other_front):continue
                    if inspected>=500:break
                    inspected+=1
                    if relation(item,other,True):candidates[other["id"]]=other
                if inspected>=500:break
        for other in candidates.values():
            scope="target" if other["material_id"]==target else "other"
            kind=relation(item,other,scope=="target")
            if kind and (scope!="other" or kind in {"exact","same_prompt"}):
                matches.append({"scope":scope,"kind":kind,"id":other["id"],"revision":other["revision"],
                                "set_id":other["material_id"],"title":other["title"],
                                "row":{k:other[k] for k in ("front","back","front_language","back_language","options")}})
        matches.sort(key=lambda m:(m["scope"]=="other",priority[m["kind"]]))
        binding=fingerprint([payload["target"],fields(item),item["options"],
                             [(m["id"],m["revision"],m["kind"],fingerprint(m["row"])) for m in matches if m["scope"]!="other"]])
        for match in matches:match["fingerprint"]=binding
        result[item["draft_item_id"]]=matches
    return result

