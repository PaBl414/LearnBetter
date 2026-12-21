"""Compare offline rules with the server, including reviews across civil days."""

from datetime import datetime, timedelta, timezone
from itertools import product
import json
from pathlib import Path
import shutil
import subprocess
import unittest

from server.games import adjust_orbit_pace
from server.grading import evaluate
from server.review_scheduler import SCHEDULER, schedule


ROOT = Path(__file__).resolve().parents[1]
CARD = "e0f7d67c-7ae4-41d1-8423-29f29462a543"
START = datetime(2026, 12, 5, tzinfo=timezone.utc)


class Stage18Rules(unittest.TestCase):
    def test_relearning_after_multiple_days(self):
        memory = schedule(CARD, None, 4, START)
        memory = schedule(CARD, memory, 1, START + timedelta(days=10))
        self.assertEqual(memory["state"], 3)
        memory = schedule(CARD, memory, 3, START + timedelta(days=13))
        self.assertEqual(memory["state"], 2)

    @unittest.skipUnless(shutil.which("node"), "Node is needed for the TypeScript comparison")
    def test_local_matches_server(self):
        schedules = []
        for series in product(range(1, 5), repeat=4):
            last = None
            for rating, elapsed in zip(series, (0, 90, 610, 864000)):
                instant = START + timedelta(seconds=elapsed)
                expected = schedule(CARD, last, rating, instant)
                schedules.append([last, rating, int(instant.timestamp()), expected])
                last = expected
        grades = []
        for kind, key, answers in (
            ("number", {"value": "1", "unit": "m", "tolerance": "0.1", "relative": False},
             ["1.1 m", "1,1 m", "0.9 m", "−1 m", "1 m ", "1.2 m"]),
            ("number", {"value": "9007199254740993", "unit": "", "tolerance": "0", "relative": False},
             ["9007199254740992", "9007199254740993"]),
            ("formula", "SiO2", ["SiO2", "SiO₂", " SiO2 "]),
            ("written", {"answers": [["żółć", "pies"]]}, ["ŻÓŁĆ!", "zolc", "pies"]),
            ("choice", ["1"], [["1"], ["1", "1"], ["2"], []]),
        ):
            question = {"type": kind, "key": key, "mode": "strict", "diacritics": True,
                        "maximum": 1, "language": "pl"}
            for answer in answers:
                judged = evaluate(question, answer)
                grades.append([question, answer, judged["correct"], judged["pending"]])
        pace_vectors = []
        for series in ([True] * 15, [False] * 12, [True, False, True, True, True, False, False]):
            pace = {"seconds": 12, "correct": 0, "wrong": 0}
            for passed in series:
                expected = adjust_orbit_pace(pace, passed)
                pace_vectors.append((pace, passed, expected))
                pace = expected
        run = subprocess.run(["node", "--experimental-strip-types", "--input-type=module", "-e", """
            import assert from "node:assert/strict";
            import { readFileSync } from "node:fs";
            import { grade, review } from "./web/src/offlineRules.ts";
            import { adjustOrbitPace } from "./web/src/orbitPace.ts";
            import { gemMatches, gemSwap } from "./web/src/gemRules.ts";
            const board = Array.from({length:64}, (_, i) => (Math.floor(i / 8) + i % 8) % 5);
            board.splice(0, 3, 0, 0, 1);
            board.splice(8, 3, 1, 2, 0);
            assert.equal(gemMatches(board).size, 0);
            assert.deepEqual([...gemMatches(gemSwap(board, 2, 10))], [0, 1, 2]);
            const {config, schedules, grades, pace_vectors}=JSON.parse(readFileSync(0,"utf8"));
            for (const [pace, passed, expected] of pace_vectors) assert.deepEqual(adjustOrbitPace(pace, passed), expected);
            for (const [last,rating,second,expected] of schedules) {
                const local=review(config,last,rating,second);
                assert.equal(local.state,expected.state);
                assert.equal(local.step,expected.step);
                assert.equal(Date.parse(local.due),Date.parse(expected.due));
                assert.ok(Math.abs(local.stability-expected.stability)<1e-8,JSON.stringify({last,rating,local,expected}));
                assert.ok(Math.abs(local.difficulty-expected.difficulty)<1e-8,JSON.stringify({last,rating,local,expected}));
            }
            for (const [question,answer,correct,pending] of grades) {
                assert.deepEqual(grade(question,answer),{correct,pending}, JSON.stringify({question,answer}));
            }
        """], cwd=ROOT, input=json.dumps({"config": SCHEDULER.to_dict(), "schedules": schedules, "grades": grades, "pace_vectors": pace_vectors}),
                             capture_output=True, text=True, timeout=30)
        self.assertEqual(run.returncode, 0, run.stderr)
