"""Bounded read-only views of a material, independent of the study snapshot."""

import json
import unicodedata
from collections import OrderedDict
from datetime import datetime, time, timedelta, timezone
from hashlib import sha256
from threading import Lock
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, field_validator, model_validator

from server.assessment import Model
from server.catalog import Catalog, as_dicts
from server.database import database, fold
from server.library import Missing, Conflict, PUBLIC_MATERIAL, encode
from server.progress import ProgressReport
from server.review_scheduler import utc_now
from server.study_coach import mistakes, sequenced_attempt_evidence

PAGE_SIZE = 40
SNIPPET_SIZE = 160
SELECTION_SIZE = 500
STATE_FILTERS = ("new", "errors", "without_written")
EXTRA_FILTERS = ("starred", "due", "has_image", "has_audio")
FILTERS = STATE_FILTERS + EXTRA_FILTERS
FILTER_BITS = {key: 1 << index for index, key in enumerate(FILTERS)}
STATE_MASK = (1 << len(STATE_FILTERS)) - 1
ROW_COLUMNS = """c.id,c.position,c.revision,c.knowledge_revision,
    EXISTS(SELECT 1 FROM card_star WHERE card_id=c.id) starred,
    json_extract(c.options_json,'$.media.front.image') IS NOT NULL OR
        json_extract(c.options_json,'$.media.back.image') IS NOT NULL has_image,
    json_extract(c.options_json,'$.media.front.audio.digest') IS NOT NULL OR
        json_extract(c.options_json,'$.media.back.audio.digest') IS NOT NULL has_audio"""


class SetViewChanged(Conflict):
    pass


class ViewFilters(Model):
    new: bool = False
    errors: bool = False
    without_written: bool = False
    starred: bool = False
    due: bool = False
    has_image: bool = False
    has_audio: bool = False


class ViewCriteria(Model):
    revision: Annotated[int, Field(ge=1)] | None = None
    view_token: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")] | None = None
    q: Annotated[str, Field(max_length=100)] = ""
    side: Literal["both", "front", "back"] = "both"
    match: Literal["loose", "literal"] = "loose"
    filters: ViewFilters = Field(default_factory=ViewFilters)
    sort: Literal["original", "name", "errors"] = "original"
    direction: Literal["front", "back"] = "front"

    @field_validator("q", mode="before")
    @classmethod
    def normalize_query(cls, value):
        if isinstance(value, str) and len(value) <= 8192:
            return " ".join(unicodedata.normalize("NFC", value).split())
        return value


class RowsQuery(ViewCriteria):
    page: Annotated[int, Field(ge=1, strict=True)] | None = None
    anchor_id: UUID | None = None
    anchor_number: Annotated[int, Field(ge=1, le=5000, strict=True)] | None = None

    @model_validator(mode="after")
    def one_target(self):
        if self.page is not None and self.anchor_id is not None:
            raise ValueError("Choose either page or anchor_id")
        if self.anchor_number is not None and self.anchor_id is None:
            raise ValueError("An anchor number requires an anchor ID")
        return self


class SelectionQuery(ViewCriteria):
    from_id: UUID | None = None
    to_id: UUID | None = None
    offset: Annotated[int, Field(ge=0, strict=True)] = 0

    @model_validator(mode="after")
    def complete_range(self):
        if (self.from_id is None) != (self.to_id is None) or self.view_token is None:
            raise ValueError("Selection requires a view token and either both endpoints or neither")
        return self


class SelectedRowsQuery(Model):
    revision: Annotated[int, Field(ge=1)]
    ids: Annotated[list[UUID], Field(max_length=PAGE_SIZE)]


class SelectionAvailabilityQuery(Model):
    revision: Annotated[int, Field(ge=1)]
    ids: Annotated[list[UUID], Field(min_length=1, max_length=100)]


def matches_filters(mask, required, alternatives):
    return mask & required == required and (not alternatives or bool(mask & alternatives))


def normalized(value, literal):
    return unicodedata.normalize("NFC", value.casefold()) if literal else fold(value)


def searchable(value, literal, *, offsets=False):
    """Map each folded code point back to its original base and combining marks."""
    if not offsets:
        return normalized(value, literal)
    parts, positions = [], []
    start = 0
    while start < len(value):
        end = start + 1
        while end < len(value) and unicodedata.category(value[end]).startswith("M"):
            end += 1
        part = normalized(value[start:end], literal)
        parts.append(part)
        positions.extend([(start, end)] * len(part))
        start = end
    return "".join(parts), positions


def matches_token(text, token, nested):
    """A fragment inside another query token cannot stand for a second hit."""
    if not nested:
        return token in text
    start = text.find(token)
    while start >= 0:
        if not any(start >= shift and text.startswith(longer, start - shift) for longer, shift in nested):
            return True
        start = text.find(token, start + 1)
    return False


def token_offsets(needle, tokens):
    offsets = []
    for token in tokens:
        if len(token) <= len(needle):
            continue
        start = token.find(needle)
        while start >= 0:
            offsets.append((token, start))
            start = token.find(needle, start + 1)
    return offsets


def snippet(value, needles=(), literal=False):
    ranges = []
    if needles:
        folded, positions = searchable(value, literal, offsets=True)
        for needle in needles:
            if not needle:
                continue
            start = folded.find(needle)
            while start != -1:
                ranges.append((positions[start][0], positions[start + len(needle) - 1][1]))
                start = folded.find(needle, start + len(needle))
    merged = []
    for start, end in sorted(ranges):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    first = merged[0][0] if merged else 0
    begin = max(0, first - 40)
    # Reserve room for ellipses, even if a very long grapheme crosses the window.
    finish = min(len(value), begin + SNIPPET_SIZE - bool(begin))
    if finish < len(value):
        finish -= 1
    segments = []

    def append(text, hit=False):
        if not text:
            return
        if segments and segments[-1]["hit"] == hit:
            segments[-1]["text"] += text
        else:
            segments.append({"text": text, "hit": hit})

    if begin:
        append("…")
    cursor = begin
    for start, end in merged:
        if end <= begin:
            continue
        if start >= finish:
            break
        start, end = max(begin, start), min(finish, end)
        append(value[cursor:start])
        append(value[start:end], True)
        cursor = end
    append(value[cursor:finish])
    if finish < len(value):
        append("…")
    return segments


class SetReader:
    def __init__(self, library, clock=utc_now):
        self.library = library
        self.clock = clock
        self._projections = OrderedDict()
        self._projection_lock = Lock()

    @staticmethod
    def material(db, ident, editor, *, content=False):
        row = Catalog._material(db, ident, include_trash=not content)
        if not editor and (row["trashed_at"] is not None or not db.execute(
                f"SELECT 1 FROM material m WHERE m.id=? AND {PUBLIC_MATERIAL}", (ident,)).fetchone()):
            raise Missing("Brak dostępnego materiału.")
        return row

    def overview(self, ident, editor):
        with database(self.library.path, snapshot=True) as db:
            row = self.material(db, ident, editor)
            total = db.execute("SELECT count(*) FROM card WHERE material_id=? AND available=1", (ident,)).fetchone()[0]
            first = None if row["trashed_at"] else db.execute("""SELECT id FROM card WHERE material_id=?
                AND available=1 ORDER BY position,id LIMIT 1""", (ident,)).fetchone()
            fragments = 0 if row["kind"] == "document" or row["trashed_at"] else db.execute("""SELECT count(*)
                FROM source_fragment f JOIN source s ON s.id=f.source_id AND s.revision=f.source_revision
                WHERE s.material_id=?""", (ident,)).fetchone()[0]
            actions = (["restore", "delete"] if editor else []) if row["trashed_at"] else (
                ["browse", "export"] + (["study", "stars"] if total else []) +
                (["edit", "organize", "unpin" if row["pinned"] else "pin",
                  "unarchive" if row["archived_at"] else "archive", "trash"] if editor else []))
            return {key: row[key] for key in ("id", "kind", "title", "description", "default_language", "revision",
                                             "pinned", "archived_at", "trashed_at")} | {
                "folders": [r[0] for r in db.execute("SELECT folder_id FROM folder_material WHERE material_id=?", (ident,))],
                "tags": [r[0] for r in db.execute("SELECT tag_id FROM material_tag WHERE material_id=?", (ident,))],
                "card_count": total, "first_card_id": first[0] if first else None,
                "fragment_count": fragments, "actions": actions}

    def _progress(self, db, ident, revision, direction, rows, instant, zone, today):
        context = db.execute("""SELECT (SELECT id FROM offline_generation LIMIT 1),
            (SELECT coalesce(max(seq),0) FROM change_event)""").fetchone()
        cache_key = (ident, revision, direction, str(zone), today, *context)
        with self._projection_lock:
            cached = self._projections.get(cache_key)
            if cached and cached[0] <= instant < cached[1] and cached[2].keys() == {row["id"] for row in rows}:
                self._projections.move_to_end(cache_key)
            else:
                cached = None
        if cached:
            _, refresh_at, signals = cached
            for row in rows:
                row.update(signals[row["id"]])
            return self._refresh_delay(instant, refresh_at)

        preloaded = [{"material_id": ident, "id": row["id"], "knowledge_revision": row["knowledge_revision"]} for row in rows]
        report = ProgressReport(self.library).compute(db, {"set_id": ident}, direction, full=False,
                                                      instant=instant, preloaded=preloaded)
        projected = {item["id"]: item for item in report["cards"]}
        resets = {r["card_id"]: r for r in db.execute("""SELECT r.* FROM progress_reset r
            JOIN card c ON c.id=r.card_id WHERE c.material_id=?""", (ident,))}
        path_since = {key: datetime.fromisoformat(r["path_at"]) for key, r in resets.items() if r["path_at"]}
        versions = {row["id"]: row["knowledge_revision"] for row in rows}
        evidence, written = [], set()
        for seq, entry in sequenced_attempt_evidence(db):
            value, _, text, independent, _ = entry
            card, revision, side, _, _, correct, _, _ = value
            if versions.get(card) != revision or side != direction:
                continue
            reset = resets.get(card)
            if reset is not None and seq <= reset["path_attempt"]:
                continue
            evidence.append(entry)
            if correct and text and independent:
                written.add(card)
        open_errors = mistakes(db, instant, ident, listing="errors", status="open",
                               full=True, prepared=evidence, path_since=path_since, include_archived=True)
        errors = {item["id"] for item in open_errors if item["current"] and item["direction"] == direction}
        midnight = datetime.combine(today + timedelta(days=1), time.min, tzinfo=zone).astimezone(timezone.utc)
        due = {r["card_id"]: datetime.fromisoformat(r["due_at"]).astimezone(timezone.utc)
               for r in db.execute("""SELECT f.card_id,f.due_at FROM flashcard_schedule f JOIN card c
               ON c.id=f.card_id AND c.knowledge_revision=f.knowledge_revision WHERE c.material_id=? AND c.available=1""", (ident,))}
        refresh_at = midnight
        signals = {}
        for row in rows:
            key = row["id"]
            state = projected.get(key, {})
            deadline = due.get(key)
            due_state = None
            if deadline is not None and deadline < midnight:
                due_state = "ready" if deadline <= instant else "later"
                if due_state == "later":
                    refresh_at = min(refresh_at, deadline)
            signals[key] = {"new": state.get("state", "new") == "new", "errors": key in errors,
                            "error_count": state.get("errors", 0), "without_written": key not in written,
                            "due": due_state is not None, "due_state": due_state}
            row.update(signals[key])
        with self._projection_lock:
            self._projections[cache_key] = (instant, refresh_at, signals)
            self._projections.move_to_end(cache_key)
            if len(self._projections) > 16:
                self._projections.popitem(last=False)
        return self._refresh_delay(instant, refresh_at)

    @staticmethod
    def _refresh_delay(instant, refresh_at):
        return max(100, int((refresh_at - instant).total_seconds() * 1000) + 50)

    def _view(self, db, ident, editor, query):
        material = self.material(db, ident, editor, content=True)
        revision = material["revision"]
        if query.revision is not None and query.revision != revision:
            raise SetViewChanged()
        literal = query.match == "literal"
        needles = tuple(dict.fromkeys(normalized(token, literal) for token in query.q.split()))
        nested = {token: token_offsets(token, needles) for token in needles if token}
        # Only read full text for filtering or sorting; the default ordered scan is metadata-only.
        projection = ",c.front,c.back" if needles or query.sort == "name" else ""
        all_rows = as_dicts(db.execute(f"""SELECT {ROW_COLUMNS}{projection} FROM card c
            WHERE c.material_id=? AND c.available=1 ORDER BY c.position,c.id""", (ident,)))
        instant = self.clock()
        zone = ProgressReport.timezone(db)
        today = instant.astimezone(zone).date()
        refresh = self._progress(db, ident, revision, query.direction, all_rows, instant, zone, today) if all_rows else None
        active = sum(FILTER_BITS[key] for key, enabled in query.filters.model_dump().items() if enabled)
        required, alternatives = active & ~STATE_MASK, active & STATE_MASK
        sides = ("front", "back") if query.side == "both" else (query.side,)
        found = []
        for number, row in enumerate(all_rows, 1):
            row["number"] = number
            if needles:
                values = [searchable(row[side], literal) for side in sides]
                if not all(token and any(matches_token(text, token, nested[token]) for text in values) for token in needles):
                    continue
            mask = sum(bit for key, bit in FILTER_BITS.items() if row[key])
            found.append((row, mask))
        matched = [row for row, mask in found if matches_filters(mask, required, alternatives)]
        if query.sort == "name":
            matched.sort(key=lambda row: (fold(row["front"]), row["position"], row["id"]))
        elif query.sort == "errors":
            matched.sort(key=lambda row: (-row["error_count"], row["position"], row["id"]))
        criteria = query.model_dump(mode="json", include={"q", "side", "match", "filters", "sort", "direction"})
        token = sha256(encode([ident, revision, criteria, str(zone), today.isoformat(),
            [(r["id"], r["revision"], r["knowledge_revision"], r["starred"], r["new"], r["errors"],
              r["error_count"], r["without_written"], r["due_state"]) for r in matched]]).encode("utf-8")).hexdigest()
        if query.view_token is not None and token != query.view_token:
            raise SetViewChanged()
        return revision, token, all_rows, matched, needles, found, required, alternatives, refresh

    def rows(self, ident, editor, query):
        with database(self.library.path, snapshot=True) as db:
            revision, token, all_rows, matched, needles, found, required, alternatives, refresh = self._view(db, ident, editor, query)
            page_count = (len(matched) + PAGE_SIZE - 1) // PAGE_SIZE
            page, anchor_status = min(query.page or 1, max(1, page_count)), None
            nearest_id = None
            if query.anchor_id is not None:
                anchor = str(query.anchor_id)
                index = next((i for i, row in enumerate(matched) if row["id"] == anchor), None)
                if index is not None:
                    page, anchor_status = index // PAGE_SIZE + 1, "found"
                else:
                    anchor_status = "outside_filter" if any(r["id"] == anchor for r in all_rows) else "unavailable"
                    if anchor_status == "unavailable" and query.anchor_number is not None and matched:
                        index, neighbor = min(enumerate(matched), key=lambda entry: (
                            entry[1]["number"] < query.anchor_number, abs(entry[1]["number"] - query.anchor_number)))
                        nearest_id = neighbor["id"]
                        page = index // PAGE_SIZE + 1
            offset = (page - 1) * PAGE_SIZE
            window = matched[offset:offset + PAGE_SIZE]
            if window and "front" not in window[0]:
                values = {row["id"]: row for row in db.execute("""SELECT id,substr(front,1,161) front,substr(back,1,161) back
                    FROM card WHERE material_id=? AND id IN (SELECT value FROM json_each(?))""",
                    (ident, encode([r["id"] for r in window])))}
                for row in window:
                    row.update(dict(values[row["id"]]))
            items = [self._row(row, offset + index + 1, needles, query.side, query.match == "literal")
                     for index, row in enumerate(window)]
            facets = {key: sum(matches_filters(mask, required | (bit & ~STATE_MASK), alternatives | (bit & STATE_MASK))
                               for _, mask in found) for key, bit in FILTER_BITS.items()}
            return {"revision": revision, "view_token": token, "total": len(all_rows), "matched": len(matched),
                    "page": page, "page_count": page_count, "items": items, "anchor_status": anchor_status,
                    "facets": facets, "refresh_after_ms": refresh, "nearest_id": nearest_id}

    @staticmethod
    def _row(row, result_position, needles=(), side="both", literal=False):
        return {"id": row["id"], "number": row["number"], "result_position": result_position,
                "position": row["position"], "starred": bool(row["starred"]), "has_image": bool(row["has_image"]),
                "has_audio": bool(row["has_audio"]), "due_state": row.get("due_state"),
                "error_count": row.get("error_count", 0),
                "reasons": [key for key in FILTERS if row.get(key)],
                **{face: snippet(row[face], needles if side in ("both", face) else (), literal)
                   for face in ("front", "back")}}

    def selection(self, ident, editor, query):
        with database(self.library.path, snapshot=True) as db:
            _, token, _, matched, *_ = self._view(db, ident, editor, query)
            ids = [row["id"] for row in matched]
            if query.from_id is not None:
                try:
                    a, b = sorted((ids.index(str(query.from_id)), ids.index(str(query.to_id))))
                except ValueError:
                    raise SetViewChanged() from None
                ids = ids[a:b + 1]
            end = min(query.offset + SELECTION_SIZE, len(ids))
            return {"ids": ids[query.offset:end], "total": len(ids),
                    "next_offset": end if end < len(ids) else None, "view_token": token}

    def selected_rows(self, ident, editor, query):
        with database(self.library.path, snapshot=True) as db:
            revision, ids = self._selection_snapshot(db, ident, editor, query)
            rows = {r["id"]: r for r in as_dicts(db.execute(f"""WITH ranked AS (
                SELECT id,row_number() OVER (ORDER BY position,id) AS number FROM card
                WHERE material_id=? AND available=1)
                SELECT {ROW_COLUMNS},ranked.number,substr(c.front,1,161) front,substr(c.back,1,161) back
                FROM ranked JOIN card c ON c.id=ranked.id
                WHERE c.id IN (SELECT value FROM json_each(?))""", (ident, encode(ids))))}
            return {"revision": revision,
                    "items": [self._row(rows[key], index) for index, key in enumerate(ids, 1) if key in rows],
                    "unavailable": [key for key in ids if key not in rows]}

    def selection_availability(self, ident, editor, query):
        with database(self.library.path, snapshot=True) as db:
            revision, ids = self._selection_snapshot(db, ident, editor, query)
            available = {r[0] for r in db.execute("""SELECT id FROM card WHERE material_id=? AND available=1
                AND id IN (SELECT value FROM json_each(?))""", (ident, encode(ids)))}
            return {"revision": revision, "unavailable": [key for key in ids if key not in available]}

    def star_states(self, ident, editor, query):
        with database(self.library.path, snapshot=True) as db:
            revision, ids = self._selection_snapshot(db, ident, editor, query)
            return {"revision": revision, "states": Catalog.star_states(db, ident, ids)}

    def _selection_snapshot(self, db, ident, editor, query):
        material = self.material(db, ident, editor, content=True)
        if query.revision != material["revision"]:
            raise SetViewChanged()
        return material["revision"], list(dict.fromkeys(str(key) for key in query.ids))

    def card(self, ident, card_id, editor):
        with database(self.library.path, snapshot=True) as db:
            material = self.material(db, ident, editor, content=True)
            row = db.execute("""SELECT c.id,c.front,c.back,c.front_language,c.back_language,c.options_json,
                c.revision,c.knowledge_revision,EXISTS(SELECT 1 FROM card_star WHERE card_id=c.id) starred
                FROM card c WHERE c.material_id=? AND c.id=? AND c.available=1""", (ident, card_id)).fetchone()
            if row is None:
                raise Missing("Brak dostępnej fiszki.")
            card = dict(row)
            card["options"] = json.loads(card.pop("options_json"))
            card["origins"] = Catalog.origins(db, ident, editor, card_id).get(card_id, [])
            return {"revision": material["revision"], "card": card}

    def fragments(self, ident, editor, page, anchor):
        with database(self.library.path, snapshot=True) as db:
            material = self.material(db, ident, editor, content=True)
            if material["kind"] == "document":
                raise Missing("Brak dostępnego materiału.")
            ids = [r[0] for r in db.execute("""SELECT f.id FROM source_fragment f JOIN source s
                ON s.id=f.source_id AND s.revision=f.source_revision WHERE s.material_id=? ORDER BY f.id""", (ident,))]
            count = (len(ids) + PAGE_SIZE - 1) // PAGE_SIZE
            if anchor and anchor in ids:
                page = ids.index(anchor) // PAGE_SIZE + 1
            page = min(page, max(1, count))
            window = ids[(page - 1) * PAGE_SIZE:page * PAGE_SIZE]
            items = as_dicts(db.execute("""SELECT f.id,f.text FROM source_fragment f JOIN source s
                ON s.id=f.source_id AND s.revision=f.source_revision WHERE s.material_id=?
                AND f.id IN (SELECT value FROM json_each(?)) ORDER BY f.id""", (ident, encode(window))))
            return {"page": page, "page_count": count, "items": items}
