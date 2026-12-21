"""Permission-filtered source fragments and hybrid ranking."""

from collections import Counter
from functools import lru_cache
from hashlib import sha256
import re
import unicodedata
import json

from server.ai_runtime import ASSETS, AIError, ensure_running, status
from server.database import database
from server.library import Missing, PUBLIC_MATERIAL

TOKEN = re.compile(r"\w+|[^\w\s]", re.UNICODE)
MAX_SCOPE = 600


def words(value):
    return [word for word in re.findall(r"\w+", value.casefold()) if len(word) > 2]


def chunks(value):
    tokens = list(TOKEN.finditer(value))
    for start in range(0, len(tokens), 250):
        end = min(start + 300, len(tokens))
        yield value[tokens[start].start():tokens[end - 1].end()][:2100]
        if end == len(tokens):
            break


def source_link(material, kind, fragment):
    if kind == "document":
        return f"/documents/{material}#{fragment}"
    return f"/material/{material}#card-{fragment}"


def verify_citations(db, records, editor):
    """Resolve access before returning persisted titles or excerpts."""
    ids=list({record.get("material") for record in records if record.get("material")})
    materials={row["id"]:dict(row) for row in db.execute("SELECT m.id,m.title,m.kind,m.revision FROM material m WHERE m.trashed_at IS NULL AND m.id IN (SELECT value FROM json_each(?))"+ ("" if editor else " AND "+PUBLIC_MATERIAL), (json.dumps(ids),))}
    fragments={record.get("fragment") for record in records if record.get("fragment")}
    texts={ (row[0],row[1]):row[2] for row in db.execute("""SELECT s.material_id,f.id,f.text FROM source_fragment f JOIN source s ON s.id=f.source_id AND s.revision=f.source_revision JOIN document_piece p ON p.fragment_id=f.id WHERE f.id IN (SELECT value FROM json_each(?)) UNION ALL SELECT material_id,id,front||char(10)||back FROM card WHERE available=1 AND id IN (SELECT value FROM json_each(?))""",(json.dumps(list(fragments)),json.dumps(list(fragments))))}
    result=[]
    for record in records:
        material=materials.get(record.get("material"))
        if not material:
            result.append({"id":record.get("id"),"status":"unavailable"});continue
        current=texts.get((record.get("material"),record.get("fragment")))
        excerpt=record.get("excerpt")
        state="unverified" if not record.get("fragment") or record.get("version") is None or not excerpt else "confirmed" if current is not None and excerpt in current else "changed"
        result.append(record | {"status":state,"title":material["title"]})
    return result


def sources(library, ids, editor, whole=False):
    where = ["m.trashed_at IS NULL", "m.kind IN ('set','document')"]
    values = []
    if not editor:
        where.append(PUBLIC_MATERIAL)
    if whole:
        where.append("m.archived_at IS NULL")
    if not whole:
        if not ids:
            return []
        where.append("m.id IN (" + ",".join("?" for _ in ids) + ")")
        values.extend(ids)
    result = []
    with database(library.path, snapshot=True) as db:
        materials = db.execute("SELECT m.id,m.title,m.kind,m.revision FROM material m WHERE " + " AND ".join(where)
                               + " ORDER BY m.updated_at DESC,m.id", values).fetchall()
        if not whole and len(materials) != len(set(ids)):
            raise Missing("Brak dostępu do jednego ze źródeł.")
        for material in materials:
            ident, title, kind = (material[key] for key in ("id", "title", "kind"))
            if kind == "document":
                rows = db.execute("""SELECT f.id,f.text,p.unit AS page,d.kind AS format FROM source s
                                   JOIN document_piece p ON p.source_id=s.id JOIN document_import d ON d.source_id=s.id
                                   JOIN source_fragment f ON f.id=p.fragment_id WHERE s.material_id=?
                                   ORDER BY p.unit,p.part""", (ident,))
            else:
                rows = db.execute("""SELECT id, front || char(10) || back AS text,NULL AS page,NULL AS format FROM card
                                   WHERE material_id=? AND available=1 ORDER BY position,id""", (ident,))
            for row in rows:
                excerpts = list(chunks(row["text"]))
                if not excerpts and row["format"] in {"pdf", "image"}:
                    excerpts = ["Obraz strony bez odczytanego tekstu."]
                for index, excerpt in enumerate(excerpts):
                    result.append({"id": row["id"] + f".{index}", "material": ident, "title": title, "kind": kind,
                                   "fragment": row["id"], "version": material["revision"], "excerpt": excerpt,
                                   "url": source_link(ident, kind, row["id"]), "page": row["page"],
                                   "image": f"/api/v1/documents/{ident}/pages/{row['page']}"
                                   if row["format"] in {"pdf", "image"} else None})
                    if len(result) >= MAX_SCOPE:
                        return result
    return result


@lru_cache(maxsize=1)
def embedding_files():
    import onnxruntime as ort
    import sentencepiece as spm

    files = ASSETS / "models"
    tokenizer = spm.SentencePieceProcessor(model_file=str(files / "e5.spm"))
    options = ort.SessionOptions()
    options.intra_op_num_threads = 3
    options.inter_op_num_threads = 1
    model = ort.InferenceSession(str(files / "e5.onnx"), sess_options=options, providers=["CPUExecutionProvider"])
    return tokenizer, model


def embed(values):
    import numpy as np

    tokenizer, model = embedding_files()
    # XLM-R uses 0/1/2 for BOS/PAD/EOS and shifts SentencePiece IDs by one.
    encoded = [[0, *(piece + 1 for piece in tokenizer.encode(value)[:382]), 2] for value in values]
    length = max(map(len, encoded))
    tokens = np.ones((len(values), length), dtype=np.int64)
    masks = np.zeros_like(tokens)
    for index, row in enumerate(encoded):
        tokens[index, :len(row)] = row
        masks[index, :len(row)] = 1
    inputs = {"input_ids": tokens, "attention_mask": masks}
    if any(entry.name == "token_type_ids" for entry in model.get_inputs()):
        inputs["token_type_ids"] = np.zeros_like(tokens)
    vectors = model.run(None, inputs)[0]
    if vectors.ndim == 3:
        vectors = (vectors * masks[:, :, None]).sum(1) / masks.sum(1, keepdims=True)
    return vectors / np.maximum(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-12)


class Retrieval:
    def __init__(self):
        self.vectors = {}

    def rank(self, query, records, active, limit=4):
        if not records:
            return []
        if not status()["semantic"]:
            raise AIError("Brakuje lokalnego pakietu multilingual-e5-small.")
        try:
            query_vector = embed(["query: " + query[:2400]])[0]
            keys = [sha256(row["excerpt"].encode()).digest() for row in records]
            for start in range(0, len(records), 8):
                ensure_running(active)
                pending = [(key, row["excerpt"]) for key, row in zip(keys[start:start + 8], records[start:start + 8])
                           if key not in self.vectors]
                if pending:
                    self.vectors.update(zip((key for key, _ in pending), embed(["passage: " + text for _, text in pending])))
            vectors = [self.vectors[key] for key in keys]
            if len(self.vectors) > 1800:
                self.vectors = {key: self.vectors[key] for key in keys}
        except AIError:
            raise
        except Exception as error:
            raise AIError("Nie można odczytać lokalnego indeksu znaczeniowego.") from error
        terms = set(words(query))
        counts = [Counter(words(row["title"] + " " + row["excerpt"])) for row in records]
        lexical = [sum(min(3, count[word]) for word in terms) for count in counts]
        semantic = [float(vector @ query_vector) for vector in vectors]
        lr = sorted(range(len(records)), key=lambda index: -lexical[index])
        sr = sorted(range(len(records)), key=lambda index: -semantic[index])
        scores = {index: 1 / (12 + position) for position, index in enumerate(sr)}
        for position, index in enumerate(lr):
            if lexical[index]:
                scores[index] += 1 / (12 + position)
        return [records[index] for index in sorted(scores, key=lambda index: -scores[index])[:limit]]


def compact(value):
    return " ".join(unicodedata.normalize("NFC", value).casefold().split())
