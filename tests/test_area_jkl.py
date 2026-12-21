"""Regression tests for private storage, diagnostics and reachability."""
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import hashlib
import json
import secrets
import time
import unittest
from uuid import uuid4

from desktop.frontend_build import frontend_status, source_digest
from server.accounts import Accounts, LOGIN_HISTORY_SECONDS
from server.account_transfer import export_library, preview_library
from server.connection_check import ConnectionCheck
from server.database import database
from server.library import Conflict
from server.quota import totals


class AccountSafety(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory()))
        self.store=Accounts(self.root,key=secrets.token_bytes(32))

    def account(self,name,ip):
        _,token=self.store.register(name,"local test password",ip,None,self.store.registration.browser_cookie(None),{})
        grant=self.store.device(token)
        return grant,self.store.library(grant["account_id"])

    def test_owner_history_and_release_preview(self):
        grant,a=self.account("owner","127.0.0.1")
        other,b=self.account("other","127.0.0.2")
        now=int(time.time())
        with database(self.store.path,write=True) as db:
            db.execute("INSERT INTO login_history VALUES (?,?,?)",(grant["account_id"],"127.0.0.3",now-LOGIN_HISTORY_SECONDS-1))
            db.execute("INSERT INTO login_history VALUES (?,?,?)",(other["account_id"],"127.0.0.1",now))
        history=self.store.login_history(grant["session_id"])
        self.assertEqual(sum(row["count"] for row in history),1)
        self.assertEqual(history[0]["ip"],"127.0.0.1")
        deck=a.seed_demo(grant["account_id"],{"operation_id":str(uuid4()),"base_revision":0,"installation_id":a.installation_id})["id"]
        digests=[a.attach_media(BytesIO(bytes([i])*i),deck,"editor-audio") for i in range(1,28)]
        first=self.store.attachments(a,"audio",0,True,1)
        self.assertEqual(first["total"],27)
        self.assertEqual(len(self.store.attachments(a,"audio",0,True,2)["items"]),2)
        digest=digests[0]
        preview=self.store.release_attachments(a,[digest,digest])
        self.assertEqual(preview["released"],1)
        with database(a.path,write=True) as db:
            card=db.execute("SELECT id FROM card LIMIT 1").fetchone()[0]
            db.execute("INSERT INTO card_media VALUES (?,?,'front')",(card,digest))
        with self.assertRaises(Conflict):self.store.release_attachments(a,[digest],preview["token"])
        self.assertTrue(a.media_path(digest).path.exists())
        with database(a.path,write=True) as db:
            db.execute("DELETE FROM card_media WHERE digest=?",(digest,))
        preview=self.store.release_attachments(a,[digest])
        self.store.release_attachments(a,[digest],preview["token"])
        self.assertFalse(a.media_path(digest).path.exists())

    def test_startup_check_is_disposable(self):
        from server.account_backup import export_accounts,check_account_startup
        from unittest.mock import patch
        grant,library=self.account("backup","127.0.0.1")
        deck=library.seed_demo(grant["account_id"],{"operation_id":str(uuid4()),"base_revision":0,"installation_id":library.installation_id})["id"]
        library.attach_media(BytesIO(b"sample"),deck,"editor-audio")
        backup=self.root/"backup.lbaccounts"
        export_accounts(self.store,backup,"test archive password")
        with patch("server.account_backup.installation_key_path",side_effect=AssertionError("must not register a key")):
            report=check_account_startup(backup,"test archive password")
        self.assertEqual(report["startup"],"ok")
        self.assertEqual(report["samples"],1)
        self.assertIsNotNone(self.store.session_list(grant["session_id"]))

    def test_import_preview_never_writes_attachments(self):
        source,a=self.account("source","127.0.0.1")
        target,b=self.account("target","127.0.0.2")
        deck=a.seed_demo(source["account_id"],{"operation_id":str(uuid4()),"base_revision":0,"installation_id":a.installation_id})["id"]
        digest=a.attach_media(BytesIO(b"archive media"),deck,"editor-audio")
        raw=export_library(a,"test archive password")
        with database(b.path) as db:before=totals(db)
        report=preview_library(b,raw,"test archive password",20_000_000,target["account_id"])
        self.assertTrue(report["fits"])
        self.assertGreater(report["cards"],0)
        self.assertFalse(b.media_path(digest).path.exists())
        with database(b.path) as db:self.assertEqual(totals(db),before)
        with self.assertRaises(ValueError):preview_library(b,raw,"bad password",20_000_000)


class RuntimeSafety(unittest.TestCase):
    def test_phone_confirmation_expires_and_is_one_shot(self):
        now=[0]
        check=ConnectionCheck(lambda:now[0])
        token=check.begin()
        self.assertEqual(check.status(token),"waiting")
        self.assertTrue(check.confirm(token))
        self.assertFalse(check.confirm(token))
        fresh=check.begin()
        self.assertEqual(check.status(token),"expired")
        now[0]=121
        self.assertFalse(check.confirm(fresh))

    def test_source_manifest_detects_changes_and_missing_files(self):
        with TemporaryDirectory() as temp:
            web=Path(temp)
            (web/"src").mkdir(); (web/"src/a.ts").write_text("a")
            (web/"dist").mkdir();index=web/"dist/index.html";index.write_text("html")
            manifest={"version":1,"sources":source_digest(web),"files":{"index.html":hashlib.sha256(index.read_bytes()).hexdigest()}}
            (web/"dist/build-manifest.json").write_text(json.dumps(manifest))
            self.assertEqual(frontend_status(web),"ok")
            (web/"README.md").write_text("docs")
            self.assertEqual(frontend_status(web),"ok")
            (web/"src/a.ts").write_text("b")
            self.assertEqual(frontend_status(web),"stale")
            index.unlink()
            self.assertEqual(frontend_status(web),"missing")
