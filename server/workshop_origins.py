"""Document quote verification, citation status and relinking."""
from hashlib import sha256
import json
from uuid import uuid4
from server.documents import Documents
from server.database import now
from server.library import Conflict, Missing, encode

def digest(text):
    return sha256(text.encode("utf-8")).hexdigest()

def verified(db, selection, require_digest=False):
    doc = Documents.require(db, selection["document_id"])
    if doc["status"] not in {"review","published"} or doc["revision"] != selection["document_revision"] or doc["source_revision"] != selection["source_revision"]:
        raise Conflict("Document changed")
    piece = Documents.piece(db, doc, selection["fragment_id"])
    a,b = selection["start"],selection["end"]
    text = piece["text"]
    if not 0 <= a < b <= len(text):
        raise Conflict("Invalid source range")
    while a < b and text[a].isspace():
        a += 1
    while b > a and text[b-1].isspace():
        b -= 1
    quote = text[a:b]
    if not quote or len(quote)>4000:
        raise Conflict("Invalid quote")
    ref = {k:selection[k] for k in ("document_id","fragment_id","document_revision","source_revision")}
    ref.update(start=a,end=b,digest=digest(quote))
    if require_digest and ref != selection:
        raise Conflict("Quote changed")
    location = {"origin":piece["id"],"unit":piece["unit"],"start_offset":a,"end_offset":b,
                "document_revision":doc["revision"]}
    return {"reference":ref,"text":quote,"location":location,"source_id":doc["source_id"],
            "meta":{k:piece[k] for k in ("unit","part","start","end","confidence","flags","start_ms","end_ms") if k in piece}}

def matching_link(db, card, quote):
    for row in db.execute("""SELECT f.id,f.text,f.location_json FROM card_source cs
            JOIN source_fragment f ON f.id=cs.fragment_id WHERE cs.card_id=? AND f.source_id=?""",(card,quote["source_id"])):
        loc=json.loads(row["location_json"])
        if row["text"]==quote["text"] and all(loc.get(k)==quote["location"][k] for k in ("origin","start_offset","end_offset")):
            return row["id"]
    return None

def attach(db, card, quote):
    existing = matching_link(db,card,quote)
    if existing:
        return existing,False
    ident=str(uuid4())
    db.execute("INSERT INTO source_fragment VALUES (?,?,?,?,?)",
               (ident,quote["source_id"],quote["reference"]["source_revision"],encode(quote["location"]),quote["text"]))
    db.execute("INSERT INTO card_source VALUES (?,?)",(card,ident))
    return ident,True

def status(row):
    loc=json.loads(row["location_json"])
    a,b=loc.get("start_offset"),loc.get("end_offset")
    if row["trashed_at"] is not None or row["status"] not in {"review","published"}:
        return {"status":"unavailable"}
    if row["current_text"] is None:
        return {"status":"missing","quote":row["text"]}
    if a is None or b is None:
        return {"status":"whole","quote":row["text"]}
    text,quote=row["current_text"],row["text"]
    if 0<=a<b<=len(text) and text[a:b]==quote:
        return {"status":"exact","quote":quote,"start":a,"end":b}
    hits=[]
    if quote:
        pos=text.find(quote)
        while pos>=0 and len(hits)<2:
            hits.append(pos)
            pos=text.find(quote,pos+1)
    if len(hits)==1:
        return {"status":"moved","quote":quote,"start":hits[0],"end":hits[0]+len(quote)}
    return {"status":"ambiguous" if hits else "changed","quote":quote}

def list_origins(db, document=None, set_id=None, page=1):
    rows=db.execute("""SELECT c.id card_id,c.material_id set_id,c.front,mset.revision set_revision,
        f.id citation_id,f.text,f.location_json,s.material_id document_id,s.revision source_revision,
        d.revision document_revision,d.status,m.trashed_at,
        p.fragment_id,cur.text current_text FROM card_source cs
        JOIN card c ON c.id=cs.card_id JOIN material mset ON mset.id=c.material_id
        JOIN source_fragment f ON f.id=cs.fragment_id JOIN source s ON s.id=f.source_id
        JOIN material m ON m.id=s.material_id JOIN document_import d ON d.source_id=s.id
        LEFT JOIN document_piece p ON p.source_id=s.id AND p.fragment_id=coalesce(json_extract(f.location_json,'$.origin'),f.id)
        LEFT JOIN source_fragment cur ON cur.id=p.fragment_id
        WHERE c.available=1 AND mset.trashed_at IS NULL AND (? IS NULL OR s.material_id=?)
          AND (? IS NULL OR c.material_id=?)
        ORDER BY c.id,f.id LIMIT 26 OFFSET ?""",(document,document,set_id,set_id,(page-1)*25)).fetchall()
    return {"items":[{k:r[k] for k in ("card_id","set_id","front","set_revision","citation_id","document_id","source_revision",
                "document_revision","fragment_id")} | status(r) for r in rows[:25]],"more":len(rows)>25}

def relink(db, library, command, card, old, selection):
    row=db.execute("""SELECT c.material_id,m.revision,m.trashed_at,f.source_id
        FROM card c JOIN material m ON m.id=c.material_id JOIN card_source cs ON cs.card_id=c.id
        JOIN source_fragment f ON f.id=cs.fragment_id WHERE c.id=? AND cs.fragment_id=? AND c.available=1""",(card,old)).fetchone()
    if not row or row["trashed_at"] is not None:
        raise Missing("Citation unavailable")
    if row["revision"]!=command["base_revision"]:
        raise Conflict("Set changed")
    quote=verified(db,selection)
    if quote["source_id"]!=row["source_id"]:
        raise Conflict("Different source")
    new,_=attach(db,card,quote)
    if new!=old:
        db.execute("DELETE FROM card_source WHERE card_id=? AND fragment_id=?",(card,old))
        db.execute("""DELETE FROM source_fragment WHERE id=? AND json_extract(location_json,'$.origin') IS NOT NULL
            AND NOT EXISTS(SELECT 1 FROM card_source WHERE fragment_id=?)
            AND NOT EXISTS(SELECT 1 FROM document_piece WHERE fragment_id=?)""",(old,old,old))
        db.execute("UPDATE material SET revision=revision+1,updated_at=? WHERE id=?",(now(),row["material_id"]))
        library._event(db,"library",row["material_id"])
    return {"citation_id":new,"revision":row["revision"]+int(new!=old)}

