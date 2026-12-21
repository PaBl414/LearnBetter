"""Time bounded set reads against a disposable 5000-card fixture."""

import argparse
from io import BytesIO
import json
from pathlib import Path
from statistics import median, quantiles
from subprocess import CalledProcessError, check_output
import sys
from tempfile import TemporaryDirectory
from time import perf_counter
from types import ModuleType
from uuid import uuid4
from PIL import Image

from server.catalog import Catalog
from server.database import database, now
from server.library import Library, encode
from server.private_audio import RATE, wave_bytes
from server.set_reader import RowsQuery, SetReader


def fixture(library, count=5000, drafts=0):
    command = {"operation_id": str(uuid4()), "installation_id": library.installation_id, "base_revision": 0}
    ident = Catalog(library).create("owner", command, f"Set reader benchmark {drafts}", "", "pl")["id"]
    keys = [str(uuid4()) for _ in range(count)]
    image = BytesIO()
    Image.new("RGB", (24,16), "#3377aa").save(image, format="PNG")
    image.seek(0)
    picture = library.attach_media(image, ident, "editor-image")
    recording = library.attach_media(BytesIO(wave_bytes(b"\0\0"*RATE)), ident, "editor-audio")

    def options(index):
        media = {}
        if index % 25 == 0:
            media["image"] = picture
        if index % 40 == 0:
            media["audio"] = {"digest": recording, "start": 0, "end": None}
        return encode({"media": {"front": media}}) if media else "{}"

    with database(library.path, write=True) as db:
        db.executemany("""INSERT INTO card(id,material_id,position,front,back,front_language,back_language,options_json,available)
            VALUES (?,?,?,?,?,?,?,?,?)""",
            ((key, ident, i, "Łódź $x^2$" if i % 100 == 0 else f"Pojęcie {i}",
              f"Definition {i}" + (" — " + "Long example "*30 if i % 17 == 0 else ""), "pl", "en",
              options(i), int(i < count-drafts)) for i, key in enumerate(keys)))
        db.executemany("INSERT INTO card_media VALUES (?,?,'front')",
                       ((key,digest) for i,key in enumerate(keys) for every,digest in ((25,picture),(40,recording))
                        if i % every == 0))
        if count >= 4987:
            doc, source, fragment = str(uuid4()), str(uuid4()), str(uuid4())
            stamp = now()
            db.execute("INSERT INTO material(id,kind,title,created_at,updated_at) VALUES (?,'document','Fixture source',?,?)",
                       (doc,stamp,stamp))
            db.execute("INSERT INTO source(id,material_id,digest) VALUES (?,?,?)", (source,doc,picture))
            db.execute("INSERT INTO document_import(source_id,filename,kind,status,updated_at) VALUES (?,'source.png','image','published',?)",
                       (source,stamp))
            db.execute("INSERT INTO source_fragment VALUES (?,?,1,'{}','Fixture citation')", (fragment,source))
            db.execute("INSERT INTO document_piece VALUES (?,?,0,0,'Fixture citation')", (fragment,source))
            db.execute("INSERT INTO card_source VALUES (?,?)", (keys[4986],fragment))
    return ident, keys


def timed(callback):
    start = perf_counter()
    value = callback()
    return value, (perf_counter()-start)*1000


def measure(reader, ident, keys, query_type):
    first, cold = timed(lambda: (reader.overview(ident, True), reader.rows(ident, True, query_type()),
                                reader.card(ident, keys[0], True)))
    anchored, jump = timed(lambda: reader.rows(ident, True, query_type(anchor_id=keys[4986])))
    _, reconnect = timed(lambda: reader.rows(ident, True, query_type(anchor_id=keys[4986])))
    _, search = timed(lambda: reader.rows(ident, True, query_type(q="lodz")))
    warm = [timed(lambda: reader.rows(ident, True, query_type(page=i)))[1] for i in range(2, 22)]
    assert first[1]["matched"] == 5000 and anchored["page"] == 125
    return {"layer": "server snapshot", "cards": 5000, "initial_ms": round(cold, 2),
            "return_ms": round(reconnect, 2), "search_ms": round(search, 2), "anchor_4987_ms": round(jump, 2),
            "warm_median_ms": round(median(warm), 2), "warm_p95_ms": round(quantiles(warm, n=20, method="inclusive")[-1], 2),
            "initial_json_bytes": len(encode(first).encode("utf-8"))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline")
    args = parser.parse_args()
    with TemporaryDirectory() as directory:
        library = Library(Path(directory))
        ident, keys = fixture(library)
        reader = SetReader(library)
        readings = measure(reader, ident, keys, RowsQuery)
        draft_set, _ = fixture(library, drafts=12)
        last_page = reader.rows(draft_set, True, RowsQuery(page=125))
        assert last_page["matched"] == 4988 and len(last_page["items"]) == 28
        if args.baseline:
            try:
                source = check_output(["git", "show", f"{args.baseline}:server/set_reader.py"])
            except (FileNotFoundError, CalledProcessError):
                readings["baseline"] = {"status": "unavailable"}
            else:
                baseline = ModuleType("baseline_set_reader")
                sys.modules[baseline.__name__] = baseline
                exec(compile(source, "baseline_set_reader.py", "exec"), baseline.__dict__)
                readings["baseline"] = measure(baseline.SetReader(library), ident, keys, baseline.RowsQuery)
        print("V_METRICS " + json.dumps(readings, ensure_ascii=False))


if __name__ == "__main__":
    main()
