"""Set reader fixtures and regressions for the staged Area V acceptance."""

from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from uuid import UUID, uuid4

from fastapi import HTTPException, Request
from pydantic import ValidationError

from server.app import SESSION, application
from server.catalog import Catalog
from server.database import database
from server.devices import DeviceStore
from server.editor import SetDraft
from server.flashcards import Flashcards
from server.learning import Learning
from server.learning_routes import Settings
from server.library import Conflict, Library, Missing
from server.network import LOCAL
from server.set_reader import (
    RowsQuery, SelectedRowsQuery, SelectionAvailabilityQuery, SelectionQuery, SetReader, SetViewChanged,
)


class AreaV(TestCase):
    def setUp(self):
        self.library = self.new_library()
        self.reader = SetReader(self.library)

    def new_library(self):
        return Library(Path(self.enterContext(TemporaryDirectory())))

    def command(self, revision, library=None):
        return {"operation_id": str(uuid4()), "installation_id": (library or self.library).installation_id,
                "base_revision": revision}

    def deck(self, pairs=(), library=None):
        library = library or self.library
        ident = Catalog(library).create("owner", self.command(0, library), "Set reader fixture", "", "pl")["id"]
        rows = [(str(uuid4()), ident, i, front, back) for i, (front, back) in enumerate(pairs, 1)]
        with database(library.path, write=True) as db:
            db.executemany("INSERT INTO card(id,material_id,position,front,back) VALUES (?,?,?,?,?)", rows)
        return ident, [row[0] for row in rows]

    def rows(self, ident, **query):
        return self.reader.rows(ident, True, RowsQuery(**query))

    def test_overview_and_paging(self):
        empty, _ = self.deck()
        self.assertIsNone(self.reader.overview(empty, False)["first_card_id"])
        self.assertEqual(self.rows(empty)["page_count"], 0)
        single, [only] = self.deck([("Term", "Answer")])
        overview = self.reader.overview(single, False)
        self.assertEqual((overview["card_count"], overview["first_card_id"]), (1, only))
        self.assertNotIn("cards", overview)
        self.assertNotIn("edit", overview["actions"])
        ident, ids = self.deck((f"Question {i}", f"Answer {i}") for i in range(5000))
        first = self.rows(ident)
        observed = []
        for page in range(1, 126):
            part = self.rows(ident, page=page, view_token=first["view_token"])
            self.assertEqual((part["page_count"], len(part["items"])), (125, 40))
            observed.extend(row["id"] for row in part["items"])
        self.assertEqual(observed, ids)
        self.assertEqual(self.rows(ident, anchor_id=ids[4986])["page"], 125)
        with database(self.library.path, write=True) as db:
            db.execute("DELETE FROM card WHERE material_id=? AND position>4960", (ident,))
            db.execute("UPDATE material SET revision=revision+1 WHERE id=?", (ident,))
        with self.assertRaises(SetViewChanged):
            self.rows(ident, page=125, view_token=first["view_token"])
        self.assertEqual(self.rows(ident, page=125)["page"], 124)

    def test_membership_and_validation(self):
        ident, [card] = self.deck([("Local term", "answer")])
        _, [other] = self.deck([("Other set", "answer")])
        foreign_library = self.new_library()
        foreign, [foreign_card] = self.deck([("Other account", "answer")], foreign_library)
        self.assertEqual(self.rows(ident, q="missing", anchor_id=card)["anchor_status"], "outside_filter")
        for unavailable in (other, foreign_card):
            self.assertEqual(self.rows(ident, anchor_id=unavailable)["anchor_status"], "unavailable")
            with self.assertRaises(Missing):
                self.reader.card(ident, unavailable, True)
        with self.assertRaises(Missing):
            self.reader.overview(foreign, True)
        with self.assertRaises(Missing):
            self.reader.card(foreign, foreign_card, True)
        with self.assertRaises(Missing):
            SetReader(foreign_library).card(ident, card, False)
        self.assertEqual(self.reader.card(ident, card, False)["revision"], self.rows(ident)["revision"])
        with database(self.library.path, write=True) as db:
            db.execute("UPDATE material SET trashed_at='2026-01-01' WHERE id=?", (ident,))
        self.assertIn("restore", self.reader.overview(ident, True)["actions"])
        with self.assertRaises(Missing):
            self.reader.overview(ident, False)
        with self.assertRaises(Missing):
            self.reader.card(ident, card, True)
        for invalid in ({"page": 0}, {"page": -1}, {"page": 1, "anchor_id": card}, {"q": "x"*101}):
            with self.subTest(invalid=invalid), self.assertRaises(ValidationError):
                RowsQuery(**invalid)

    def test_legacy_reader_and_editor_use_the_same_view_routes(self):
        ident, [card] = self.deck([("Term", "Answer")])
        store = DeviceStore(self.library.root / "access.sqlite3")
        app = application(store, LOCAL, self.library)
        routes = {route.path: route.endpoint for route in app.routes}
        overview = routes["/api/v1/catalog/set/{ident}/overview"]
        selected = routes["/api/v1/catalog/set/{ident}/selected-rows"]
        key = UUID(ident)
        query = SelectedRowsQuery(revision=1, ids=[card])

        def request(token=None):
            return Request({"type":"http","headers":[(b"cookie",f"{SESSION}={token}".encode())] if token else [],
                            "client":("127.0.0.1",50001)})

        with self.assertRaises(HTTPException) as no_grant:
            overview(request(), key)
        self.assertEqual(no_grant.exception.status_code, 401)
        for role in ("study", "edit"):
            pairing = store.request(role, "127.0.0.1")
            request_id = store.requests()[0][0]
            self.assertTrue(store.decide(request_id, role))
            status, token = store.claim(pairing[0])
            self.assertEqual(status, "approved")
            client = request(token)
            self.assertEqual("edit" in overview(client, key)["actions"], role == "edit")
            self.assertEqual(selected(client, key, query)["items"][0]["id"], card)
            if role == "study":
                reader = client
            else:
                editor = client
        with database(self.library.path, write=True) as db:
            db.execute("UPDATE material SET trashed_at='2026-01-01' WHERE id=?", (ident,))
        with self.assertRaises(HTTPException) as hidden:
            overview(reader, key)
        self.assertEqual(hidden.exception.status_code, 404)
        self.assertIn("restore", overview(editor, key)["actions"])
        with self.assertRaises(HTTPException) as unavailable:
            selected(editor, key, query)
        self.assertEqual(unavailable.exception.status_code, 404)

    def test_search_is_literal_and_snippets_preserve_unicode(self):
        ident, ids = self.deck([("😀 Ło\u0301dz\u0301", "Miasto"), ("Las", "Iglasty"),
                                ("%" + "_" + "(\\)", "z"*180 + " distant hit")])
        hit = self.rows(ident, q="  lodz  ")["items"][0]
        self.assertEqual(hit["id"], ids[0])
        self.assertEqual(hit["front"], [{"text": "😀 ", "hit": False}, {"text": "Ło\u0301dz\u0301", "hit": True}])
        self.assertEqual(self.rows(ident, q="lodz", match="literal")["matched"], 0)
        self.assertEqual(self.rows(ident, q="ŁÓDŹ", match="literal")["matched"], 1)
        self.assertEqual(self.rows(ident, q="las iglasty", side="both")["matched"], 1)
        self.assertEqual(self.rows(ident, q="las iglasty", side="front")["matched"], 0)
        self.assertEqual(self.rows(ident, q="las iglasty", side="back")["matched"], 0)
        self.assertEqual(self.rows(ident, q="%_(\\)")["items"][0]["id"], ids[2])
        snippet = self.rows(ident, q="hit", side="back")["items"][0]["back"]
        self.assertLessEqual(len("".join(part["text"] for part in snippet)), 160)
        self.assertIn({"text": "hit", "hit": True}, snippet)

    def test_only_published_source_origins_reach_reader(self):
        ident, [card] = self.deck([("Term", "Answer")])
        doc, _ = self.deck()
        source, fragment = str(uuid4()), str(uuid4())
        digest, stamp = "a"*64, "2026-12-21T10:00:00+00:00"
        with database(self.library.path, write=True) as db:
            db.execute("UPDATE material SET kind='document' WHERE id=?", (doc,))
            db.execute("INSERT INTO media VALUES (?,1,?)", (digest, stamp))
            db.execute("INSERT INTO source(id,material_id,digest) VALUES (?,?,?)", (source, doc, digest))
            db.execute("INSERT INTO document_import(source_id,filename,kind,status,updated_at) VALUES (?,'note.txt','text','review',?)",
                       (source, stamp))
            db.execute("INSERT INTO source_fragment VALUES (?,?,1,'{}','Private source text')", (fragment, source))
            db.execute("INSERT INTO document_piece VALUES (?,?,0,0,'Private source text')", (fragment, source))
            db.execute("INSERT INTO card_source VALUES (?,?)", (card, fragment))
        self.assertEqual(self.reader.card(ident, card, False)["card"]["origins"], [])
        self.assertEqual(self.reader.card(ident, card, True)["card"]["origins"][0]["document"], doc)
        with database(self.library.path, write=True) as db:
            db.execute("UPDATE document_import SET status='published' WHERE source_id=?", (source,))
        origin = self.reader.card(ident, card, False)["card"]["origins"][0]
        self.assertEqual(origin["fragment"], fragment)
        self.assertNotIn("text", origin)

    def test_selection_token_and_reverse_range(self):
        ident, ids = self.deck((f"Q{i}", "A") for i in range(540))
        first = self.rows(ident)
        token = first["view_token"]
        part = self.reader.selection(ident, True, SelectionQuery(view_token=token))
        self.assertEqual((part["ids"], part["next_offset"]), (ids[:500], 500))
        tail = self.reader.selection(ident, True, SelectionQuery(view_token=token, offset=500))
        self.assertEqual((tail["ids"], tail["next_offset"]), (ids[500:], None))
        ranged = self.reader.selection(ident, True, SelectionQuery(view_token=token, from_id=ids[83], to_id=ids[37]))
        self.assertEqual(ranged["ids"], ids[37:84])
        with self.assertRaises(SetViewChanged):
            self.reader.selection(ident, True, SelectionQuery(view_token=token, q="Q1"))

    def test_selected_rows_keep_order_and_hide_unavailable(self):
        ident, ids = self.deck([("First", "A"), ("Second", "B"), ("Third", "C")])
        _, [outsider] = self.deck([("Private other term", "D")])
        with database(self.library.path, write=True) as db:
            db.execute("UPDATE card SET available=0 WHERE id=?", (ids[1],))
        order = [ids[2], outsider, ids[1], ids[0]]
        selected = self.reader.selected_rows(ident, False, SelectedRowsQuery(revision=1, ids=order))
        self.assertEqual([(r["id"], r["result_position"]) for r in selected["items"]], [(ids[2], 1), (ids[0], 4)])
        self.assertEqual(selected["unavailable"], [outsider, ids[1]])
        self.assertEqual(self.reader.selection_availability(ident, False, SelectionAvailabilityQuery(revision=1, ids=order)),
                         {"revision": 1, "unavailable": [outsider, ids[1]]})
        with self.assertRaises(SetViewChanged):
            self.reader.selection_availability(ident, False, SelectionAvailabilityQuery(revision=2, ids=order))
        with self.assertRaises(ValidationError):
            SelectedRowsQuery(revision=1, ids=[ids[0]]*41)

    def test_due_filters_use_local_day_and_current_knowledge(self):
        instant = datetime(2026, 12, 21, 21, tzinfo=timezone.utc)
        self.reader = SetReader(self.library, clock=lambda: instant)
        ident, ids = self.deck([("F", "A"), ("E", "B"), ("D", "C"), ("C", "D"), ("B", "E")])
        with database(self.library.path, write=True) as db:
            db.execute("INSERT OR REPLACE INTO flashcard_settings VALUES ('owner','Europe/Warsaw',20)")
            for card, revision, due in zip(ids, [1, 1, 1, 2], (
                "2026-12-20T21:00:00+00:00", "2026-12-21T22:30:00+00:00",
                "2026-12-21T23:00:00+00:00", "2026-12-21T09:00:00+00:00",
            )):
                db.execute("INSERT INTO flashcard_schedule VALUES (?,?,'{}',?,?,'fsrs')",
                           (card, revision, due, instant.isoformat()))
            db.execute("INSERT INTO card_star VALUES (?)", (ids[1],))
        for direction in ("front", "back"):
            due = self.rows(ident, filters={"due": True}, direction=direction)
            self.assertEqual([(r["id"], r["due_state"]) for r in due["items"]], [(ids[0], "ready"), (ids[1], "later")])
            self.assertEqual(due["facets"]["starred"], 1)
        self.assertEqual([r["id"] for r in self.rows(ident, sort="name")["items"]], ids[::-1])

    def test_written_evidence_and_errors_use_direction_revision_and_reset(self):
        ident, [card] = self.deck([("Pojęcie", "Definicja")])
        learning = Learning(self.library)

        def answer(direction, text):
            options = Settings(mode="learn", seed=1, minutes=5, filters={"set_id": ident},
                               options={"goal": "quick", "familiarity": "good", "types": ["written"],
                                        "direction": direction})
            state = learning.view(learning.new("owner", self.command(0), options.model_dump(mode="json"))["id"])
            learning.change(state["id"], "owner", self.command(state["revision"]),
                            {"action": "answer", "question_id": state["question"]["id"], "answer": text})
            learning.change(state["id"], "owner", self.command(state["revision"] + 1), {"action": "finish"})

        answer("front", "Pojęcie")
        answer("back", "Błąd")
        self.assertEqual(self.rows(ident, direction="front", filters={"without_written": True})["matched"], 0)
        back = self.rows(ident, direction="back", filters={"without_written": True, "errors": True}, sort="errors")
        self.assertEqual(back["matched"], 1)
        self.assertEqual(back["items"][0]["error_count"], 1)
        self.assertIn("errors", back["items"][0]["reasons"])
        self.assertEqual(self.rows(ident, direction="front", filters={"without_written": True, "errors": True})["matched"], 0)
        with database(self.library.path, write=True) as db:
            seq = db.execute("SELECT max(rowid) FROM attempt").fetchone()[0]
            db.execute("INSERT INTO progress_reset(card_id,path_attempt) VALUES (?,?)", (card, seq))
            self.library._event(db, "progress", ident)
        self.assertEqual(self.rows(ident, direction="front", filters={"without_written": True})["matched"], 1)
        self.assertEqual(self.rows(ident, direction="back", filters={"errors": True})["matched"], 0)

    def test_selected_player_conflict_leaves_previous_session_active(self):
        ident, ids = self.deck([("First", "A"), ("Second", "B")])
        player = Flashcards(self.library)
        default = {"mode": "browse", "set_id": ident, "origin": None, "replace": None, "seed": 1}
        active = player.start("owner", self.command(0), default)["id"]
        preview = player.selection_preview(ids)
        chosen = default | {"mode": "review", "set_id": None, "selected": ids, "replace": active,
                            "preview_required": True, "selection_token": preview["selection_token"]}
        with database(self.library.path, write=True) as db:
            db.execute("UPDATE card SET revision=revision+1 WHERE id=?", (ids[0],))
        with self.assertRaises(Conflict):
            player.start("owner", self.command(0), chosen)
        for invalid in ([], ids + [ids[0]], [str(uuid4())]):
            with self.assertRaises(Conflict):
                player.start("owner", self.command(0), chosen | {"selected": invalid})
        with database(self.library.path, write=True) as db:
            db.execute("DELETE FROM card WHERE id=?", (ids[1],))
        with self.assertRaises(Conflict):
            player.start("owner", self.command(0), chosen)
        self.assertEqual(player.home()["active"]["id"], active)
        with database(self.library.path) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM flashcard_player").fetchone()[0], 1)

    def test_stars_confirm_only_actual_changes_and_replay_unchanged(self):
        ident, ids = self.deck((f"Question {index}", "Answer") for index in range(142))
        catalog = Catalog(self.library)
        with database(self.library.path, write=True) as db:
            db.executemany("INSERT INTO card_star VALUES (?)", ((key,) for key in ids[:12]))
        initial = self.reader.star_states(ident, True, SelectionAvailabilityQuery(revision=1, ids=ids[:100]))
        self.assertEqual(sum(initial["states"].values()), 12)
        changed = ids[12:]
        first = catalog.stars("owner", self.command(1), ident, changed[:100], True, [False]*100)
        command = self.command(1)
        second = catalog.stars("owner", command, ident, changed[100:], True, [False]*30)
        self.assertEqual(catalog.stars("owner", command, ident, changed[100:], True, [False]*30), second)
        self.assertEqual(first["changed"]+second["changed"], changed)
        with self.assertRaises(Conflict):
            catalog.stars("owner", command, ident, changed[100:], True, [True]*30)
        with self.assertRaises(Conflict):
            catalog.stars("owner", self.command(1), ident, ids[:1], False, [False])
        for packet in (first["changed"], second["changed"]):
            catalog.stars("owner", self.command(1), ident, packet, False, [True]*len(packet))
        with database(self.library.path) as db:
            self.assertEqual({row[0] for row in db.execute("SELECT card_id FROM card_star")}, set(ids[:12]))

    def test_ordered_study_and_deleted_anchor_choose_neighbor(self):
        ident, ids = self.deck((f"Term {index}", "Answer") for index in range(80))
        catalog = Catalog(self.library)
        requested = [ids[58], ids[41], ids[78]]
        session = catalog.study("owner", self.command(1), [ident], None, requested, True)
        self.assertEqual([card["id"] for card in catalog.session(session["id"])["cards"]], requested)
        with database(self.library.path, write=True) as db:
            db.execute("DELETE FROM card WHERE id=?", (ids[45],))
            db.execute("UPDATE material SET revision=2 WHERE id=?", (ident,))
        rows = self.rows(ident, anchor_id=ids[45], anchor_number=46)
        self.assertEqual((rows["page"], rows["nearest_id"]), (2, ids[46]))
        with self.assertRaises(Conflict):
            catalog.study("owner", self.command(1), [ident], None, requested, True)

    def test_drafts_do_not_count_toward_available_pages(self):
        ident, ids = self.deck((f"Term {i}", "Answer") for i in range(5000))
        with database(self.library.path, write=True) as db:
            db.execute("UPDATE card SET available=0 WHERE material_id=? AND position>4988", (ident,))
        page = self.rows(ident, page=125)
        self.assertEqual((page["matched"], page["page_count"], len(page["items"])), (4988, 125, 28))
        self.assertEqual(page["items"][-1]["id"], ids[4987])
        with self.assertRaises(ValidationError):
            SetDraft(title="Too many", rows=[{"front":"Term","back":"Answer"}]*5001)
