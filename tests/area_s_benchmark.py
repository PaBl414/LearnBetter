"""Synthetic, reproducible server projections against the saved source baseline.

Run from repository root with --compare build/qa/baseline-s. No user database
is opened. Browser input latency is intentionally reported separately.
"""
import argparse
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
import platform
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter
from uuid import NAMESPACE_URL, uuid5

PROFILES = {"small": (20, 50, 1, 1), "medium": (1500, 5000, 10, 5), "large": (5000, 50000, 1, 20)}
INSTANT = datetime(2026, 12, 17, 12, tzinfo=timezone.utc)

def identifier(name):
    return str(uuid5(NAMESPACE_URL, "lernbetter-area-s:" + name))

def fixture(root, name):
    from server.library import Library, encode
    from server.database import database
    n, attempts, sets, goals = PROFILES[name]
    library = Library(root)
    with database(library.path, write=True) as db:
        decks = [identifier("deck-"+str(i)) for i in range(sets)]
        db.executemany("INSERT INTO material(id,kind,title,description,created_at,updated_at) VALUES (?,'set',?,'',?,?)",
                       [(deck,"Synthetic "+str(i),INSTANT.isoformat(),INSTANT.isoformat()) for i,deck in enumerate(decks)])
        cards = [identifier("card-" + str(i)) for i in range(n)]
        db.executemany("INSERT INTO card(id,material_id,position,front,back) VALUES (?,?,?,?,?)",
            [(card, decks[i % sets], i // sets, "Pojęcie Łódź " + str(i), "Odpowiedź " + str(i)) for i, card in enumerate(cards)])
        for i in range(goals):
            db.execute("INSERT INTO study_goal VALUES (?,?,?,?,?,?,?,?,?,1,?)",
                (identifier("goal-" + str(i)), "Goal " + str(i), encode({"set_id":decks[i % sets]}),
                 ("front","back","both")[i % 3], (INSTANT.date()+timedelta(days=7+i)).isoformat(),
                 encode(list(range(7))), "[]", 10, 0, INSTANT.isoformat()))
        # Bounded banks keep the fixture comparable to real sessions.
        batches = []
        for offset in range(0, attempts, 100):
            ident = identifier("session-" + str(offset))
            indexes = [(offset+j) % n for j in range(min(100,attempts-offset))]
            questions = [{"id":str(j),"refs":[[cards[k],1,("front","back")[(offset+j)//n%2]]],
                          "type":"written","model":"Odpowiedź "+str(k)} for j,k in enumerate(indexes)]
            db.execute("""INSERT INTO session(id,subject_id,mode,status,snapshot_json,started_at)
                VALUES (?,'owner','questions','closed',?,?)""",
                (ident, encode({"questions":questions,"settings":{"graded":False}}), INSTANT.isoformat()))
            for j,k in enumerate(indexes):
                ok = (offset+j)%5 != 0
                grade={"correct":ok,"pending":False,"rule":"strict","points":int(ok),"maximum":1}
                record={"index":j,"automatic":grade,"answer":"Odpowiedź "+str(k) if ok else "Błąd","active_ms":10000}
                batches.append((identifier("attempt-"+str(offset+j)),ident,cards[k],1,encode(record),int(ok),"1",
                    (INSTANT+timedelta(seconds=offset+j)).isoformat()))
        db.executemany("INSERT INTO attempt VALUES (?,?,?,?,?,?,?,?)",batches)
    return library

def run_profile(name, repeats):
    from server.database import database
    from server.goals import Goals
    from server.progress import ProgressReport
    from server.study_coach import mistakes, agenda
    from server.library import encode
    with TemporaryDirectory(prefix="lernbetter-s-bench-") as directory:
        library = fixture(Path(directory),name)
        goals = Goals(library, ProgressReport(library,clock=lambda:INSTANT))
        def goal_view(): return goals.list()
        def daily():
            with database(library.path,snapshot=True) as db:
                return agenda(db,INSTANT,goals)
        def errors():
            with database(library.path,snapshot=True) as db:
                return mistakes(db,INSTANT,listing="errors")
        result={}
        for label, fn in (("goals",goal_view),("today",daily),("mistakes",errors)):
            times=[]; hashes=[]
            for _ in range(repeats):
                start=perf_counter();value=fn();times.append(round((perf_counter()-start)*1000,3))
                value.pop("refresh_after_ms",None)
                hashes.append(sha256(encode(value).encode()).hexdigest())
            result[label]={"samples_ms":times,"median_ms":median(times),"result_digest":hashes[0],
                           "stable":len(set(hashes))==1}
        return result

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile",choices=(*PROFILES,"all"),default="all")
    parser.add_argument("--repeats",type=int,default=5)
    parser.add_argument("--compare",type=Path)
    parser.add_argument("--output",type=Path,default=Path("build/qa/benchmark-s.json"))
    parser.add_argument("--worker",action="store_true")
    args=parser.parse_args()
    if args.repeats<1:parser.error("repeats must be positive")
    names=list(PROFILES) if args.profile=="all" else [args.profile]
    if args.worker:
        sys.path.insert(0,str(Path.cwd()))
        print(json.dumps({name:run_profile(name,args.repeats) for name in names}));return
    current=Path.cwd()
    script=Path(__file__).resolve()
    def measure(root):
        return json.loads(subprocess.check_output([sys.executable,str(script),"--worker","--profile",args.profile,
                                                   "--repeats",str(args.repeats)],cwd=root,text=True))
    report={"system":platform.system(),"python":platform.python_version(),"profiles":{name:PROFILES[name] for name in names},
            "current":measure(current),"browser_input_latency":"pending"}
    if args.compare:
        report["baseline"]=measure(args.compare.resolve())
        report["comparison"]={name:{key:{"same_result":value["result_digest"]==report["baseline"][name][key]["result_digest"],
            "ratio":round(value["median_ms"]/max(.001,report["baseline"][name][key]["median_ms"]),3)}
            for key,value in metrics.items()} for name,metrics in report["current"].items()}
    output=args.output.resolve();output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(json.dumps(report,indent=2),encoding="utf-8")
    print(json.dumps(report,indent=2))
if __name__=="__main__":main()
