"""Repeat a 20-participant local room test while importing and backing up."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from uuid import uuid4

import psutil

from server.backup import make_backup
from server.documents import Documents
from server.library import Library
from server.rooms import Rooms


def run(seconds):
    with TemporaryDirectory(prefix="lernbetter-room-run-") as work:
        root = Path(work)
        library = Library(root / "data")
        rooms = Rooms(library)
        documents = Documents(library)
        process = psutil.Process()

        def command():
            return {"operation_id": str(uuid4()), "base_revision": 0, "installation_id": library.installation_id}

        deck = library.seed_demo("host", command())["id"]
        start = monotonic()
        cycle, total = 0, 0
        samples = []

        def background(number):
            doc = BytesIO(f"Próba odbiorowa dokumentu numer {number}. Własny materiał do nauki.".encode())
            uploaded = documents.upload("host", command(), f"Dokument-{number}.txt", doc)["id"]
            documents.work_once()
            make_backup(library, root / f"snapshot-{number}.zip", reason="acceptance")
            return uploaded

        while True:
            code = rooms.create("host", command(), {"set_id": deck, "title": f"Próba {cycle}",
                                                   "mode": "flashcards", "teams": ["A", "B"]})["code"]
            guests = [rooms.join(code, f"Osoba {index}", device=f"device-{index}") for index in range(20)]
            for member in rooms.view(code, actor="host")["members"]:
                rooms.host_action("host", command(), code, {"type": "accept", "member": member["id"]})
            rooms.host_action("host", command(), code, {"type": "start"})

            def study(token):
                for turn in range(6):
                    rooms.view(code, token=token)
                    result = rooms.play(code, token, str(uuid4()), {"type": "answer", "turn": turn, "answer": True})
                    if not result["accepted"]:
                        raise RuntimeError("The study room lost a confirmed answer.")
                rows = rooms.report(code, token=token)
                if len(rows) != 6 or not rooms.view(code, token=token)["personal"]["finished"]:
                    raise RuntimeError("Incomplete guest history.")
                return len(rows)

            with ThreadPoolExecutor(max_workers=21) as pool:
                task = pool.submit(background, cycle)
                total += sum(pool.map(study, guests))
                task.result()
            archive = root / f"snapshot-{cycle}.zip"
            archive.unlink()
            cycle += 1
            samples.append(round(process.memory_info().rss / 1024**2, 1))
            remaining = seconds - (monotonic() - start)
            if remaining <= 0:
                break
            sleep(min(remaining, 20))
        return {"elapsed_s": round(monotonic() - start, 1), "participants": 20, "cycles": cycle,
                "recorded_answers": total, "rss_mib": samples}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=int, default=28800)
    args = parser.parse_args()
    if args.seconds <= 0:
        parser.error("--seconds must be positive")
    print(json.dumps(run(args.seconds), ensure_ascii=False))
