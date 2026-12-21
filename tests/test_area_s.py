from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from server.catalog import Catalog
from server.database import database
from server.editor import Editor, SetDraft
from server.learning import Learning
from server.learning_routes import Settings
from server.library import Library, Conflict
from server.progress import ProgressReport
from server.study_coach import attempt_evidence, graded_evidence, mistakes, readiness

class AreaS(unittest.TestCase):
    def setUp(self):
        self.library=Library(Path(self.enterContext(TemporaryDirectory())))
        self.actor="device"
        self.deck=Catalog(self.library).create(self.actor,self.command(0),"Area S","","pl")["id"]
        self.card=str(uuid4())
        Editor(self.library).save(self.deck,self.actor,self.command(1),SetDraft(title="Area S",rows=[
            {"id":self.card,"front":"Pojęcie","back":"Definicja"}]).model_dump(mode="json"))
        self.learning=Learning(self.library)
    def command(self, revision):
        return {"operation_id":str(uuid4()),"installation_id":self.library.installation_id,"base_revision":revision}
    def start(self):
        options=Settings(mode="learn",seed=1,filters={"set_id":self.deck},
                         options={"goal":"quick","familiarity":"good","types":["written"],"direction":"front"})
        return self.learning.view(self.learning.new(self.actor,self.command(0),options.model_dump(mode="json"))["id"])
    def act(self,state,action,**values):
        return self.learning.change(state["id"],self.actor,self.command(state["revision"]),{"action":action,**values})
    def test_replayed_answer_and_natural_completion(self):
        state=self.start()
        operation={"action":"answer","question_id":state["question"]["id"],"answer":"Pojęcie"}
        command=self.command(state["revision"])
        feedback=self.learning.change(state["id"],self.actor,command,operation)
        self.assertEqual(self.learning.change(state["id"],self.actor,command,operation),feedback)
        with self.assertRaises(Conflict):
            self.learning.change(state["id"],"other",self.command(state["revision"]),operation)
        boundary=self.act(feedback,"next")
        result=self.act(boundary,"next")
        self.assertEqual((result["phase"],result["status"]),("complete","closed"))
        self.assertEqual(self.learning.view(state["id"]),result)
        with database(self.library.path) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM attempt").fetchone()[0],1)
            self.assertEqual(db.execute("SELECT status FROM session WHERE id=?",(state["id"],)).fetchone()[0],"closed")
    def test_prepared_projection_and_evidence(self):
        state=self.start()
        self.act(state,"answer",question_id=state["question"]["id"],answer="Błąd")
        instant=datetime.now(timezone.utc)
        with database(self.library.path,snapshot=True) as db:
            report=ProgressReport(self.library,clock=lambda:instant)
            ready=report.prepare_attempts(db,instant)
            self.assertEqual(report.compute(db,{"set_id":self.deck},"front"),
                             report.compute(db,{"set_id":self.deck},"front",prepared=ready,instant=instant))
            items=list(attempt_evidence(db))
            self.assertEqual(list(graded_evidence(db)),list(graded_evidence(db,prepared=items)))
            with patch("server.study_coach.attempt_evidence",wraps=attempt_evidence) as call:
                self.assertEqual(mistakes(db,instant,listing="errors",status="open")["total"],1)
                call.assert_called_once()
            cards=report.exercises.cards(db,{"set_id":self.deck})
            self.assertEqual(readiness(db,instant,cards,"front")[0]["errors"],1)
    def test_old_complete_snapshot_visible_without_get_mutation(self):
        from server.library import encode
        state=self.start()
        with database(self.library.path,write=True) as db:
            row,snapshot=self.learning.load(db,state["id"])
            snapshot.update(phase="complete",slots=[],last_attempt=None)
            db.execute("UPDATE session SET snapshot_json=? WHERE id=?",(encode(snapshot),state["id"]))
        self.assertEqual(self.learning.view(state["id"])["status"],"closed")
        with database(self.library.path) as db:
            self.assertEqual(db.execute("SELECT status FROM session WHERE id=?",(state["id"],)).fetchone()[0],"active")

    def test_report_distinguishes_environment_and_failure(self):
        from contextlib import redirect_stdout
        from io import StringIO
        from subprocess import CompletedProcess
        from tests.area_report import execute
        cases = [("python-fast",0,"Ran 2 tests\nOK","passed"),
                 ("browser-chromium",2,"No executable","environment-blocked"),
                 ("browser-firefox",1,"choose_window: Browsing context has been discarded","environment-blocked"),
                 ("python-fast",0,"Ran 2 tests\nOK (skipped=2)","platform-skipped"),
                 ("python-fast",1,"failed","failed")]
        for name,code,output,expected in cases:
            with self.subTest(name=name,code=code), patch("tests.area_report.subprocess.run",return_value=CompletedProcess([],code,output)),redirect_stdout(StringIO()):
                self.assertEqual(execute(name,["test"])["status"],expected)
