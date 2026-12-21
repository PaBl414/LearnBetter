"""Area U: bounded drafting, privacy boundaries, publication and citations."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4
from io import BytesIO

from server.library import Library, Conflict, Missing
from server.database import database
from server.editor import Editor
from server.catalog import Catalog
from server.documents import Documents
from server.workshop import Workshop
from server.workshop_parse import parse_notes, build_cloze
from server.workshop_models import WorkshopPayloadV1
from server.workshop_origins import verified, list_origins, relink
from server.quota import install, measure, totals
from server.account_transfer import export_library, read_library

def item(front,back,**extra):
    return {"draft_item_id":str(uuid4()),"front":front,"back":back,"decision":"include",**extra}

class Parsing(TestCase):
    def test_parser_offsets_and_cursor(self):
        text="# Cities\r\n1. Poland | Warsaw\r\nSpain - Madrid\r\n\r\nCapital of Czechia?\r\nPrague\r\n15:30\r\nA - B - C\r\nx - 3 = 7"
        rows=parse_notes(text)["items"]
        self.assertEqual([r["status"] for r in rows],["pair","pair","pair","unparsed","review","unparsed"])
        self.assertTrue(all(text[r["start"]:r["end"]]==r["excerpt"] for r in rows))
        long="\n".join(f"{i} | answer" for i in range(55))
        a=parse_notes(long)
        self.assertEqual(len(a["items"]),50)
        self.assertEqual(len(parse_notes(long,cursor=a["cursor"])["items"]),5)
        with self.assertRaises(ValueError):parse_notes(long+"x",cursor=a["cursor"])
        self.assertEqual(parse_notes('q|"a\nb"')["items"][0]["back"],"a\nb")
    def test_cloze_unicode(self):
        r=build_cloze("😀 Paris and Rome",[(12,16),(2,7)])
        self.assertEqual(r["options"]["assessment"]["back"]["cloze"]["answers"],[["Paris"],["Rome"]])
        with self.assertRaises(ValueError):build_cloze("abc",[(0,2),(1,3)])

class WorkshopTests(TestCase):
    def setUp(self):
        self.lib=Library(Path(self.enterContext(TemporaryDirectory())))
        self.service=Workshop(self.lib)
        self.actor="owner"
        with database(self.lib.path,write=True) as db:install(db)
    def cmd(self,rev=0):
        return {"installation_id":self.lib.installation_id,"operation_id":str(uuid4()),"base_revision":rev}
    def create(self,items,target=None):
        value={"v":1,"target":target or {"kind":"new","title":"Test"},"items":items}
        return self.service.save(self.actor,self.cmd(),"Test",value)["id"]
    def save(self,ident,payload,rev):
        return self.service.save(self.actor,self.cmd(rev),"Test",payload,ident)
    def counts(self):
        with database(self.lib.path) as db:
            return tuple(db.execute("SELECT count(*) FROM "+t).fetchone()[0] for t in ("material","card","card_workshop","attempt","session","operation","change_event"))
    def test_draft_replay_publish_transaction(self):
        ident=self.create([item("Q","A")])
        original=self.service.detail(ident)
        self.assertEqual(self.lib.materials(),[])
        before=self.counts()
        preview=self.service.preview(ident,1)
        self.assertTrue(preview["can_publish"],preview)
        self.assertEqual(preview,self.service.preview(ident,1))
        self.assertEqual(before,self.counts())
        command=self.cmd(1)
        with patch("server.workshop_publish.Editor._save",side_effect=RuntimeError("fail")):
            with self.assertRaises(RuntimeError):self.service.publish(self.actor,command,ident,preview["preview_token"])
        self.assertEqual(before,self.counts())
        self.assertEqual(original,self.service.detail(ident))
        result=self.service.publish(self.actor,command,ident,preview["preview_token"])
        self.assertEqual(result,self.service.publish(self.actor,command,ident,preview["preview_token"]))
        self.assertEqual(len(result["added_ids"]),1)
        with self.assertRaises(Missing):self.service.publish(self.actor,self.cmd(1),ident,preview["preview_token"])
        with database(self.lib.path) as db:self.assertEqual(measure(db),totals(db))
    def test_conflict_and_rehearsal_read_only(self):
        row=item("Question","Answer")
        ident=self.create([row])
        detail=self.service.detail(ident)
        payload=detail["payload"]
        payload["items"][0]["back"]="Changed"
        self.save(ident,payload,1)
        with self.assertRaises(Conflict):self.save(ident,payload,1)
        before=self.counts()
        q=self.service.rehearse(ident,2,row["draft_item_id"],"written","back")
        self.assertNotIn("key",q["question"])
        self.assertNotIn("model",q["question"])
        g=self.service.rehearse(ident,2,row["draft_item_id"],"written","back",q["token"],"Changed")
        self.assertTrue(g["grade"]["correct"])
        self.assertEqual(before,self.counts())
    def test_update_preserves_legacy_revisions(self):
        set_id=Catalog(self.lib).create(self.actor,self.cmd(),"Existing","",None)["id"]
        a,b=str(uuid4()),str(uuid4())
        with database(self.lib.path,write=True) as db:
            db.executemany("INSERT INTO card(id,material_id,position,front,back) VALUES (?,?,?,?,?)",
                           [(a,set_id,0,"Term","Old"),(b,set_id,1,"Other","Untouched")])
        ident=self.create([item("Term","New")],{"kind":"existing","set_id":set_id,"revision":1})
        draft=self.service.detail(ident)["payload"]
        key=draft["items"][0]["draft_item_id"]
        match=self.service.matches(ident,1)[key]["matches"][0]
        self.assertFalse(self.service.preview(ident,1)["can_publish"])
        draft["items"][0]["resolution"]={"action":"update","match_id":a,"match_revision":match["revision"],
                                          "fingerprint":match["fingerprint"],"fields":["back"]}
        self.save(ident,draft,1)
        result=self.service.publish(self.actor,self.cmd(2),ident,self.service.preview(ident,2)["preview_token"])
        self.assertEqual(result["updated_ids"],[a])
        with database(self.lib.path) as db:
            rows={r["id"]:dict(r) for r in db.execute("SELECT * FROM card")}
            self.assertEqual(rows[b]["options_json"],"{}")
            self.assertEqual(rows[b]["revision"],1)
            self.assertEqual(rows[a]["knowledge_revision"],2)
            self.assertEqual(rows[a]["back"],"New")
    def test_archive_contains_drafts(self):
        ident=self.create([item("Q","A")])
        data=export_library(self.lib,"password")
        tables,_=read_library(data,"password")
        self.assertEqual(tables["card_workshop"][0]["id"],ident)
    def test_quote_relink(self):
        doc=Documents(self.lib)
        ident=doc.upload(self.actor,self.cmd(),"note.txt",BytesIO("😀  Paris - France".encode()))["id"]
        for _ in range(10):
            if not doc.work_once():break
        d=doc.view(ident,True)
        part=d["parts"][0]["id"]
        with database(self.lib.path,snapshot=True) as db:
            selection={"document_id":ident,"fragment_id":part,"document_revision":d["revision"],"source_revision":d["source_revision"],"start":1,"end":8}
            quote=verified(db,selection)
        self.assertEqual(quote["text"],"Paris")
        draft=self.create([item("Capital","Paris",references=[quote["reference"]])])
        p=self.service.preview(draft,1)
        self.assertTrue(p["can_publish"],p)
        result=self.service.publish(self.actor,self.cmd(1),draft,p["preview_token"])
        with database(self.lib.path) as db:
            origin=list_origins(db,document=ident)["items"][0]
        self.assertEqual(origin["status"],"exact")
        doc.edit(self.actor,self.cmd(d["revision"]),ident,part,"New 😀  Paris - France",False)
        d=doc.view(ident,True)
        with database(self.lib.path,write=True) as db:
            origin=list_origins(db,document=ident)["items"][0]
            self.assertEqual(origin["status"],"moved")
            selection.update(document_revision=d["revision"],source_revision=d["source_revision"],start=origin["start"],end=origin["end"])
            relink(db,self.lib,self.cmd(result["revision"]),origin["card_id"],origin["citation_id"],selection)
        with database(self.lib.path) as db:
            self.assertEqual(list_origins(db,document=ident)["items"][0]["status"],"exact")
            self.assertEqual(db.execute("SELECT knowledge_revision FROM card WHERE id=?",(origin["card_id"],)).fetchone()[0],1)

    def test_limit_pending_and_internal_duplicate(self):
        rows=[item("same","answer"),item("same","answer")]
        ident=self.create(rows)
        report=self.service.preview(ident,1)
        self.assertIn("duplicate_review",[b["code"] for b in report["blockers"]])
        data=self.service.detail(ident)["payload"]
        data["items"][1]["decision"]="skip"
        self.save(ident,data,1)
        self.assertTrue(self.service.preview(ident,2)["can_publish"])
        data["items"][0]["decision"]="pending"
        self.save(ident,data,2)
        self.assertIn("pending",[b["code"] for b in self.service.preview(ident,3)["blockers"]])
        with self.assertRaises(ValueError):WorkshopPayloadV1.model_validate({"target":{"kind":"new","title":"T"},"items":[item("a","b") for _ in range(51)]})

    def test_endpoint_edit_gate(self):
        from fastapi import FastAPI, HTTPException
        from types import SimpleNamespace
        from server.workshop_routes import add_workshops
        from server.capabilities import feature_capabilities
        app=FastAPI()
        def device(request,edit=False):
            if edit and request.headers.get("deny"):
                raise HTTPException(403)
            return {"account_id":self.actor}
        add_workshops(app,self.lib,device)
        for route in app.routes:
            if route.path=="/api/v1/workshops" and "GET" in route.methods:
                with self.assertRaises(HTTPException):route.endpoint(SimpleNamespace(headers={"deny":1}),1)
                self.assertEqual(route.endpoint(SimpleNamespace(headers={}),1)["items"],[])
        self.assertTrue(feature_capabilities(True)["features"]["card_workshop"]["available"])
        self.assertFalse(feature_capabilities(False)["features"]["card_workshop"]["available"])

    def test_private_draft_isolation(self):
        from server.accounts import Accounts
        with TemporaryDirectory() as root:
            accounts=Accounts(Path(root),key=b"x"*32)
            libraries=[]
            for idx in (1,2):
                _,token=accounts.register("Workshop owner "+str(idx),"local password test 123",f"127.0.0.{idx}",None,accounts.registration.browser_cookie(None),{})
                actor=accounts.device(token)["account_id"]
                libraries.append((actor,accounts.library(actor)))
            actor,lib=libraries[0]
            cmd={"installation_id":lib.installation_id,"operation_id":str(uuid4()),"base_revision":0}
            owner=Workshop(lib)
            ident=owner.save(actor,cmd,"Private",{"target":{"kind":"new","title":"T"},"items":[item("private phrase","private answer")]})["id"]
            self.assertEqual(Workshop(libraries[1][1]).list()["items"],[])
            with self.assertRaises(Missing):Workshop(libraries[1][1]).detail(ident)
            self.assertNotIn(b"private phrase",lib.path.read_bytes())
            with database(lib.path) as db:self.assertEqual(measure(db),totals(db))

