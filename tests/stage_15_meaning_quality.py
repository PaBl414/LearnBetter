"""Reproduce the Polish acceptance gate for a candidate automatic evaluator."""

import json
from pathlib import Path
import unittest

from server.ai_runtime import status
from server.ai_sources import embed
from server.studio_content import critical

THRESHOLD = 0.94


def examples():
    path = Path(__file__).with_name("meaning-pl.tsv")
    return [line.split("\t") for line in path.read_text(encoding="utf-8").splitlines() if not line.startswith("#")]


def measure():
    accepted = {"correct": 0, "wrong": 0, "critical": 0}
    for sample, correct, wrong in examples():
        vectors = embed([f"query: {sample}", f"passage: {correct}", f"passage: {wrong}"])
        for label, candidate, match in (("correct", correct, vectors[0] @ vectors[1]),
                                        ("wrong", wrong, vectors[0] @ vectors[2])):
            protected = critical(candidate, sample)
            if not protected and match >= THRESHOLD:
                accepted[label] += 1
                accepted["critical"] += int(bool(protected))
    return accepted | {"threshold": THRESHOLD, "passed": accepted["correct"] >= 80 and accepted["wrong"] <= 2 and
                       accepted["critical"] == 0}


class MeaningFixtureTests(unittest.TestCase):
    def test_pl_fixture_is_balanced_and_has_critical_controls(self):
        rows = examples()
        self.assertEqual(len(rows), 100)
        self.assertEqual(len({sample for sample, _, _ in rows}), 100)
        self.assertGreater(sum(bool(critical(wrong, sample)) for sample, _, wrong in rows), 10)


if __name__ == "__main__":
    if not status()["semantic"]:
        raise SystemExit("Install multilingual-e5-small before running the quality measurement.")
    print(json.dumps(measure(), ensure_ascii=False))
