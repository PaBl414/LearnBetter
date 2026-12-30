"""Frozen lesson queues on top of existing learning snapshots and attempts."""
from collections import defaultdict, Counter
from math import ceil
from datetime import datetime
import json
from server.lesson_planner import POLICY, digest, current_card, form, cost_for, LessonChanged
from server.questions import build, candidate
from server.library import Conflict
from server.database import now


def make_snapshot(items,cards,present,spec,day,preview,*,parent=None):
    bank=defaultdict(lambda:defaultdict(dict))
    seed=int(digest([spec,day])[:8],16) % 2147483648
    lookup={c['id']:c for c in cards}
    targets=defaultdict(set)
    for item in items:
        ident,_,side=item['key']; targets[side,item['kind']].add(ident)
        retry_kind=form(candidate(lookup[ident],side),'repair',present,False)
        if retry_kind and not parent: targets[side,retry_kind].add(ident)
        item['retry_kind']=retry_kind
        item['retry_cost']=item.get('retry_cost',cost_for(retry_kind or item['kind'],{})[0])
    for (side,kind),ids in sorted(targets.items()):
        for question in build(cards,kind,side,'pl','strict',True,len(ids),seed,present,targets=ids):
            bank[question['refs'][0][0]][side][kind]=question
    for item in items:
        ident,_,side=item['key']
        if item['kind'] not in bank[ident][side]: raise LessonChanged('Lesson question changed.')
    lesson={'v':1,'kind':'check' if parent else 'lesson','scope':spec['scope'],'minutes':spec['minutes'],
            'policy_version':POLICY['version'],'day':day,'items':items,'cursor':0,'pending_retries':{},
            'retries_used':[],'reviewed':[],'skipped':[],'deferred_keys':[],'round_entries':[],
            'reserve_seconds':preview['reserve_seconds'],'remaining_reserve':preview['reserve_seconds'],'parent_session_id':parent}
    return {'bank':bank,'materials':{i['key'][0]:i['material'] for i in items},'filters':{'set_id':spec['scope']['set_id']} if spec['scope'].get('set_id') else {},
            'options':{'goal':'quick','familiarity':'good','direction':'both','types':sorted({kind for _,kind in targets}), 'deadline':None,'retry_later':False},
            'seed':seed,'round':0,'slots':[],'deferred':[],'phase':'round','helped':False,'last_attempt':None,'lesson':lesson,
            'budget':{'limit_ms':spec['minutes']*60000,'elapsed_ms':0,'question_ms':0,'estimate':len(items)}}


def by_id(lesson): return {item['id']:item for item in lesson['items']}

def advance(snapshot,db):
    lesson=snapshot['lesson']; items=by_id(lesson)
    slots=[]; entries=[]
    def append(item,retry):
        ident,_,side=item['key']; kind=item['retry_kind'] if retry else item['kind']
        slots.append((ident,side,kind)); entries.append({'id':item['id'],'retry':retry})
    def valid(item):
        if not current_card(db,item['key']):
            if item['id'] not in lesson['skipped']:lesson['skipped'].append(item['id'])
            return False
        return item['id'] not in lesson['deferred_keys']
    # Retry only after three *distinct, actually graded* other cards. One per round,
    # before the next base group. Never consume a primary position for a retry.
    if lesson['kind']=='lesson' and len(lesson['retries_used']) < ceil(len(items)/3):
        for ident,record in list(lesson['pending_retries'].items()):
            item=items[ident]; card=item['key'][0]
            later=set(lesson['reviewed'][record['after']:])-{card}
            if not valid(item): lesson['pending_retries'].pop(ident);continue
            if len(later)<3 or item['retry_cost']>lesson['remaining_reserve']: continue
            if item['retry_kind'] not in snapshot['bank'][card][item['key'][2]]: continue
            next_base=lesson['items'][lesson['cursor']:lesson['cursor']+3]
            if any(other['key'][0]==card for other in next_base):continue
            if lesson.get('last_was_retry') and lesson['cursor']<len(items):continue
            append(item,True);lesson['retries_used'].append(ident);lesson['pending_retries'].pop(ident)
            lesson['remaining_reserve']-=item['retry_cost'];break
    while len(slots)<POLICY['round_size'] and lesson['cursor']<len(lesson['items']):
        item=lesson['items'][lesson['cursor']];lesson['cursor']+=1
        if valid(item):append(item,False)
    lesson['round_entries']=entries
    snapshot.update(slots=slots,helped=False,last_attempt=None,phase='question' if slots else 'complete')
    if slots:snapshot['round']+=1
    return slots

def entry(snapshot,pos):
    lesson=snapshot['lesson']; ref=lesson['round_entries'][pos]
    return by_id(lesson)[ref['id']],ref['retry']

def is_valid(db,snapshot,pos):
    item,_=entry(snapshot,pos)
    return current_card(db,item['key'])

def mark_skipped(snapshot,pos):
    lesson=snapshot['lesson'];item,_=entry(snapshot,pos)
    if item['id'] not in lesson['skipped']:lesson['skipped'].append(item['id'])
    lesson['pending_retries'].pop(item['id'],None)

def after_feedback(db,snapshot,pos,action):
    lesson=snapshot['lesson'];item,retry=entry(snapshot,pos); ident=item['id']
    row=db.execute('SELECT payload_json FROM attempt WHERE id=?',(snapshot['last_attempt'],)).fetchone()
    record=json.loads(row[0]); grade=record.get('correction',record['automatic'])
    lesson['reviewed'].append(item['key'][0]);lesson['last_was_retry']=retry
    if action=='defer':
        lesson['deferred_keys'].append(ident);lesson['pending_retries'].pop(ident,None)
    elif not retry and lesson['kind']=='lesson' and (not grade['correct'] or record['helped']):
        lesson['pending_retries'][ident]={'after':len(lesson['reviewed']),'attempt':snapshot['last_attempt']}
    else:lesson['pending_retries'].pop(ident,None)


def result(db,row,snapshot):
    lesson=snapshot['lesson']; records=defaultdict(list)
    reset=set(snapshot.get('skipped_rounds',()))
    for attempt in db.execute('SELECT payload_json FROM attempt WHERE session_id=? ORDER BY rowid',(row['id'],)):
        data=json.loads(attempt[0]);ident=data.get('lesson_item')
        if ident and data['round'] not in reset:records[ident].append(data)
    output=[]; counts=Counter()
    existing={tuple(r) for r in db.execute("""SELECT c.id,c.knowledge_revision FROM card c JOIN material m ON m.id=c.material_id WHERE c.available=1 AND m.kind='set' AND m.trashed_at IS NULL AND m.archived_at IS NULL AND c.id IN (SELECT value FROM json_each(?))""", (json.dumps([i['key'][0] for i in lesson['items']]),))}
    for item in lesson['items']:
        attempts=records[item['id']]; category='remaining'; last=None
        if item['id'] in lesson['skipped'] or tuple(item['key'][:2]) not in existing:category='unavailable'
        elif attempts:
            last=attempts[-1]
            good=lambda a:a.get('correction',a['automatic'])['correct'] and not a['helped']
            category='first' if good(attempts[0]) else 'repaired' if any(good(a) for a in attempts[1:]) else 'return'
        counts[category]+=1
        output.append({'id':item['id'],'key':item['key'],'material':item['material'],'reason':item['reason'],'category':category,
                       'attempted':bool(attempts),'answer':last.get('answer') if last else None,
                       'grade':last.get('correction',last['automatic']) if last else None})
    return {'items':output,'counts':dict(counts),'practiced':sum(i['attempted'] for i in output),'planned':len(output)}


def public_lesson(db,row,snapshot):
    lesson=snapshot['lesson']; outcome=result(db,row,snapshot);phase=snapshot['phase']
    current=None
    if phase in ('question','feedback'):
        item,retry=entry(snapshot,row['position']);current={'reason':item['reason'],'retry':retry,'sources':len(item['sources'])}
    extendable=lesson['cursor']<len(lesson['items']) or (phase=='round' and row['position']<len(snapshot['slots'])) or any(len(set(lesson['reviewed'][r['after']:])-{by_id(lesson)[k]['key'][0]})>=3 for k,r in lesson['pending_retries'].items())
    return {'can_extend':extendable,'kind':lesson['kind'],'planned':len(lesson['items']),'practiced':outcome['practiced'],
            'current':current,'retries':len(lesson['retries_used']),'remaining':len([i for i in outcome['items'] if i['category'] in ('return','remaining')]),
            'result':outcome if phase=='complete' else None,'parent_session_id':lesson.get('parent_session_id')} | (
                {'scope_kind': 'capacity'} if lesson.get('scope', {}).get('kind') == 'capacity' else {})


def start_check(library,actor,command,ident):
    from server.learning import Learning
    from server.exercises import Exercises
    from server.lesson_planner import timing_samples
    from server.review_scheduler import utc_now
    from server.progress import ProgressReport
    engine=Learning(library)
    def apply(db):
        row,snapshot=engine.load(db,ident);lesson=snapshot.get('lesson')
        if not lesson or lesson['kind']!='lesson' or row['status']!='closed':raise Conflict('Finish the parent lesson first.')
        prior=db.execute("SELECT id FROM session WHERE subject_id='owner' AND json_extract(snapshot_json,'$.lesson.parent_session_id')=?",(ident,)).fetchone()
        if prior:return {'id':prior[0]}
        outcome=result(db,row,snapshot); items=by_id(lesson)
        cards=Exercises(library).cards(db,{}); lookup={c['id']:c for c in cards}
        eligible=[i for i in outcome['items'] if i['attempted'] and i['category']!='unavailable']
        eligible.sort(key=lambda i:(0 if i['category']=='repaired' else 1 if i['category']=='return' else 2 if i['reason']=='missing' else 3,i['id']))
        scope_cards=[lookup[i['key'][0]] for i in eligible if i['key'][0] in lookup];scope_cards=list({c['id']:c for c in scope_cards}.values())
        present={m['image'] for c in scope_cards for m in c['options'].get('media',{}).values() if m.get('image') and library.media_path(m['image']).is_file()}
        selected=[]; seen=set();samples=timing_samples(db)
        for i in eligible:
            card,_,side=i['key']
            if card in seen or card not in lookup:continue
            kind=form(candidate(lookup[card],side),'check',present,False)
            if not kind:continue
            item={**items[i['id']], 'kind':kind,'reason':'check','cost':cost_for(kind,samples)[0]}
            selected.append(item);seen.add(card)
            if len(selected)==5:break
        if not selected:raise Conflict('No current practiced cards.')
        spec={'scope':{'kind':'remaining','session_id':ident},'minutes':5}
        day=utc_now().astimezone(ProgressReport.timezone(db)).date().isoformat()
        saved=make_snapshot(selected,scope_cards,present,spec,day,{'reserve_seconds':0},parent=ident)
        return engine.insert(db,actor,'learn',saved)
    return library._command(actor,command,'lesson/check',ident,apply)
