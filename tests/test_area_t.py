from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
import unittest
from server.library import Library, Conflict, Missing
from server.catalog import Catalog
from server.editor import Editor, SetDraft
from server.database import database
from server.lesson_planner import LessonPlanner, LessonChanged, build_queue, cost_for, POLICY
from server.lesson_session import start_check
from server.learning import Learning
from server.lesson_routes import Preview

class AreaT(unittest.TestCase):
    def setUp(self):
        self.library=Library(Path(self.enterContext(TemporaryDirectory())))
        self.actor='laptop'; self.engine=Learning(self.library); self.planner=LessonPlanner(self.library)
        self.set=Catalog(self.library).create(self.actor,self.command(0),'Lesson','','pl')['id']
        self.cards=[str(uuid4()) for _ in range(8)]
        self.rows=[{'id':i,'front':f'Term {n}','back':f'Definition {n}'} for n,i in enumerate(self.cards)]
        Editor(self.library).save(self.set,self.actor,self.command(1),SetDraft(title='Lesson',rows=self.rows).model_dump(mode='json'))
    def command(self,rev=0):return {'operation_id':str(uuid4()),'installation_id':self.library.installation_id,'base_revision':rev}
    def spec(self,**scope):return {'scope':{'kind':'set','set_id':self.set,'direction':'front'}|scope,'minutes':5}
    def start(self,spec=None):
        spec=spec or self.spec();preview=self.planner.preview(spec);cmd=self.command();reply=self.planner.start(self.actor,cmd,spec,preview['plan_token']);
        self.assertEqual(reply,self.planner.start(self.actor,cmd,spec,preview['plan_token']))
        return self.engine.view(reply['id'])
    def action(self,state,action,**values):return self.engine.change(state['id'],self.actor,self.command(state['revision']),{'action':action,**values})
    def answer(self,state,correct=True):
        with database(self.library.path) as db:
            row,snap=self.engine.load(db,state['id']);q=self.engine.question(snap,snap['slots'][row['position']])
        value=(q['key'] if q['type']=='choice' else q['model']) if correct else ('999' if q['type']=='choice' else 'wrong')
        if q['type']=='choice' and not correct:value=[i['id'] for i in q['choices'] if i['id'] not in q['key']][:1]
        return self.action(state,'answer',question_id=state['question']['id'],answer=value,active_ms=2000)
    def finish(self,state):
        for _ in range(80):
            if state['phase']=='complete':return state
            if state['phase']=='question':state=self.answer(state)
            else:state=self.action(state,'next')
        self.fail('Lesson did not end')
    def test_preview_repeat_and_stale(self):
        spec=self.spec();p=self.planner.preview(spec);self.assertEqual(p,self.planner.preview(spec));self.assertEqual(p['planned_questions'],8)
        self.assertNotIn('bank',p);self.assertNotIn('questions',p)
        with database(self.library.path) as db:self.assertEqual(db.execute('SELECT count(*) FROM session').fetchone()[0],0)
        with database(self.library.path,write=True) as db:db.execute('UPDATE material SET revision=revision+1 WHERE id=?',(self.set,))
        with self.assertRaises(LessonChanged):self.planner.start(self.actor,self.command(),spec,p['plan_token'])
    def test_scope_and_order(self):
        spec=self.spec(kind='cards',card_ids=self.cards[:2],direction='both');p=self.planner.preview(spec)
        self.assertEqual(p['unique_cards'],2);self.assertEqual(p['planned_questions'],2)
        self.assertEqual(p,self.planner.preview(self.spec(kind='cards',card_ids=list(reversed(self.cards[:2])),direction='both')))
        with self.assertRaises(Missing):self.planner.preview(self.spec(kind='cards',card_ids=[str(uuid4())]))
        with self.assertRaises(ValueError):Preview.model_validate(self.spec(kind='cards',card_ids=[self.cards[0]]*2))
    def test_queue_and_cost(self):
        self.assertEqual(cost_for('written',{'written':[8,10,12,14,120]})[0],16)
        self.assertEqual(cost_for('written',{'written':[8,10,12,14]})[0],28)
        items=[{'key':[str(uuid4()),1,'front'],'cost':8,'reason':reason,'lead':'a','deadline':'2027-01-01','last':''} for reason in POLICY['shares'] for _ in range(20)]
        q,counts,_=build_queue(items,160);self.assertEqual(counts,{'repair':7,'due':5,'missing':4,'strengthen':3,'check':1});self.assertEqual(q,build_queue(list(reversed(items)),160)[0])
    def test_retries_resume_and_check(self):
        state=self.start();bad=self.answer(state,False)
        self.assertEqual(self.engine.view(state['id']),bad)
        with self.assertRaises(Conflict):self.answer(state)
        result=self.finish(self.action(bad,'next'));out=result['lesson']['result'];self.assertEqual(out['practiced'],8);self.assertEqual(out['counts'].get('repaired'),1)
        check=start_check(self.library,self.actor,self.command(),result['id']);self.assertEqual(check,start_check(self.library,self.actor,self.command(),result['id']))
        checking=self.engine.view(check['id']);self.assertLessEqual(checking['lesson']['planned'],5)
        with self.assertRaises(Conflict):self.action(checking,'help',question_id=checking['question']['id'])
        self.finish(checking);self.assertEqual(self.engine.view(result['id'])['lesson']['result'],out)
    def test_stale_question_and_time(self):
        state=self.start();
        with database(self.library.path,write=True) as db:
            row,snapshot=self.engine.load(db,state['id']);card=snapshot['slots'][0][0];db.execute('UPDATE card SET knowledge_revision=knowledge_revision+1 WHERE id=?',(card,))
        moved=self.action(state,'answer',question_id=state['question']['id'],answer='wrong');self.assertNotEqual(moved['question']['id'],state['question']['id'])
        with database(self.library.path) as db:self.assertEqual(db.execute('SELECT count(*) FROM attempt').fetchone()[0],0)
        feedback=self.action(moved,'answer',question_id=moved['question']['id'],answer='wrong',active_ms=300000)
        boundary=self.action(feedback,'next');self.assertEqual(boundary['phase'],'round');extended=self.action(boundary,'extend');self.assertEqual(extended['budget']['limit_ms'],600000)
        finished=self.action(extended,'finish');self.assertEqual(finished['phase'],'complete')
        self.assertGreater(self.planner.preview({'scope':{'kind':'remaining','session_id':finished['id']},'minutes':5})['planned_questions'],0)

    def test_goal_overlap_snooze_and_api_validation(self):
        from server.goals import Goals
        from server.lesson_routes import Start
        from server.review_scheduler import utc_now
        from datetime import timedelta
        engine=Goals(self.library);today=utc_now().date();goal={"title":"Goal","filters":{"set_id":self.set},"direction":"front","deadline":(today+timedelta(days=7)).isoformat(),"minutes":10,"weekdays":list(range(7)),"days_off":[],"reminder":False}
        a=engine.save(self.actor,self.command(),None,goal)["id"]
        b=engine.save(self.actor,self.command(),None,goal|{"title":"Both","direction":"both"})["id"]
        spec={"scope":{"kind":"goals","goal_ids":[a,b]},"minutes":20}
        with database(self.library.path,snapshot=True) as db:
            preview,items,*_=self.planner.plan(db,spec)
        shared=[i for i in items if i["key"][2]=="front"]
        self.assertTrue(shared);self.assertTrue(all(set(i["sources"])=={a,b} for i in shared));self.assertEqual(len({tuple(i["key"]) for i in items}),len(items))
        with database(self.library.path,write=True) as db:
            db.execute("INSERT INTO study_snooze VALUES (?,?,?,?)",(self.cards[0],"front",1,(utc_now()+timedelta(days=1)).isoformat()))
        p=self.planner.preview(spec);self.assertEqual(p["skipped"]["deferred"],1)
        req=Start.model_validate(spec|self.command()|{"plan_token":p["plan_token"]})
        self.assertEqual(req.specification(),spec)
