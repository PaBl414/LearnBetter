"""Measure one shared projection for twenty overlapping goals and 5,000 cards."""

from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import perf_counter

import psutil

from server.database import database
from server.library import Library
from server.study_capacity import StudyCapacity


def main():
    instant = datetime(2026, 12, 4, 12, tzinfo=timezone.utc)
    with TemporaryDirectory() as root:
        library = Library(Path(root))
        with database(library.path, write=True) as db:
            db.execute("""INSERT INTO material(id,kind,title,description,created_at,updated_at)
                          VALUES ('capacity-fixture','set','Fixture','',?,?)""", (instant.isoformat(), instant.isoformat()))
            db.executemany("INSERT INTO card(id,material_id,position,front,back) VALUES (?,?,?,?,?)",
                           ((f"card-{index:04}", "capacity-fixture", index, f"Question {index}", f"Answer {index}")
                            for index in range(5000)))
            db.executemany("INSERT INTO study_goal VALUES (?,?,?,?,?,?,?,?,?,1,?)",
                           ((f"goal-{index:02}", f"Goal {index}", "{}", "back", f"2027-01-{index + 1:02}",
                             "[0,1,2,3,4,5,6]", "[]", 10, 0, instant.isoformat()) for index in range(20)))
            db.execute("INSERT INTO study_capacity VALUES (1,1,'[10,10,10,10,10,10,10]',0,'fixture',1,?)",
                       (instant.isoformat(),))
        capacity = StudyCapacity(library, clock=lambda: instant)
        measurements, done = {}, Event()
        process = psutil.Process()
        memory = [process.memory_info().rss, 0]

        def watch():
            while not done.is_set():
                memory[1] = max(memory[1], process.memory_info().rss)
                done.wait(0.02)

        sampler = Thread(target=watch)
        sampler.start()
        try:
            for label in ("cold", "warm"):
                queries = Counter()
                with database(library.path, snapshot=True) as db:
                    db.set_trace_callback(lambda statement: queries.update(["queries"]))
                    started = perf_counter()
                    plan = capacity.project_capacity(db, instant)
                    measurements[label + "_seconds"] = round(perf_counter() - started, 3)
                    measurements[label + "_queries"] = queries["queries"]
        finally:
            done.set()
            sampler.join()
        measurements.update(peak_rss_bytes=memory[1], baseline_rss_bytes=memory[0],
                            cards=5000, goals=20, blocks=len(plan["blocks"]))
        print("X_METRICS " + json.dumps(measurements, sort_keys=True))


if __name__ == "__main__":
    main()
