"""Adapt reviewed question banks to frozen stage 11 exam sheets."""

import random

from server.grading import VERSION
from server.ai_sources import compact


def snapshot(item):
    bank = item["body"]
    sources = {source["id"]: source for source in item["sources"]}
    questions = []
    for index, row in enumerate(bank["questions"], 1):
        question = {"id": f"q{index}", "type": row["kind"], "prompt": row["prompt"], "model": row["answer"],
                    "direction": "front", "language": "pl", "mode": "meaning", "diacritics": True,
                    "explanation": row["explanation"], "criteria": row["criteria"], "refs": [[None, None, "front"]],
                    "maximum": sum(item["points"] for item in row["criteria"]),
                    "citations": [sources[ref] for ref in row["refs"]]}
        if row["kind"] == "choice":
            options = list(row["options"])
            random.Random(f"{item['id']}:{item['revision']}:{index}").shuffle(options)
            question["choices"] = [{"id": f"o{position}", "label": label} for position, label in enumerate(options)]
            question["key"] = [option["id"] for option in question["choices"]
                               if compact(option["label"]) == compact(row["answer"])]
        elif row["kind"] == "open":
            question["key"] = None
        else:
            question["key"] = {"answers": [[row["answer"]]]}
        questions.append(question)
    return {"settings": {"minutes": bank["minutes"], "filters": {"set_id": None}, "seed": 0},
            "questions": questions, "version": VERSION, "bank": item["id"]}
