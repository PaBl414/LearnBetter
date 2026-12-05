"""Library, study and system records."""

from alembic import op


revision = "0001_core"
down_revision = None


def upgrade():
    statements = (
        """CREATE TABLE installation (
            slot INTEGER PRIMARY KEY CHECK (slot = 1), id TEXT NOT NULL UNIQUE,
            demo_id TEXT REFERENCES material(id) ON DELETE SET NULL)""",
        """CREATE TABLE material (
            id TEXT PRIMARY KEY, kind TEXT NOT NULL, title TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 1,
            trashed_at TEXT)""",
        """CREATE TABLE folder (
            id TEXT PRIMARY KEY, parent_id TEXT REFERENCES folder(id) ON DELETE SET NULL,
            name TEXT NOT NULL, kind TEXT NOT NULL DEFAULT 'folder')""",
        """CREATE TABLE tag (id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE)""",
        """CREATE TABLE folder_material (
            folder_id TEXT NOT NULL REFERENCES folder(id) ON DELETE CASCADE,
            material_id TEXT NOT NULL REFERENCES material(id) ON DELETE CASCADE,
            PRIMARY KEY (folder_id, material_id))""",
        """CREATE TABLE material_tag (
            material_id TEXT NOT NULL REFERENCES material(id) ON DELETE CASCADE,
            tag_id TEXT NOT NULL REFERENCES tag(id) ON DELETE CASCADE,
            PRIMARY KEY (material_id, tag_id))""",
        """CREATE TABLE card (
            id TEXT PRIMARY KEY, material_id TEXT NOT NULL REFERENCES material(id) ON DELETE CASCADE,
            position INTEGER NOT NULL CHECK (position >= 0), revision INTEGER NOT NULL DEFAULT 1,
            knowledge_revision INTEGER NOT NULL DEFAULT 1,
            front TEXT NOT NULL, back TEXT NOT NULL, front_language TEXT, back_language TEXT,
            options_json TEXT NOT NULL DEFAULT '{}', UNIQUE (material_id, position))""",
        """CREATE TABLE media (
            digest TEXT PRIMARY KEY CHECK (length(digest) = 64 AND digest NOT GLOB '*[^0-9a-f]*'),
            byte_count INTEGER NOT NULL CHECK (byte_count >= 0), created_at TEXT NOT NULL)""",
        """CREATE TABLE material_media (
            material_id TEXT NOT NULL REFERENCES material(id) ON DELETE CASCADE,
            digest TEXT NOT NULL REFERENCES media(digest), purpose TEXT NOT NULL,
            PRIMARY KEY (material_id, digest, purpose))""",
        """CREATE TABLE card_media (
            card_id TEXT NOT NULL REFERENCES card(id) ON DELETE CASCADE,
            digest TEXT NOT NULL REFERENCES media(digest), side TEXT NOT NULL CHECK (side IN ('front', 'back')),
            PRIMARY KEY (card_id, digest, side))""",
        """CREATE TABLE source (
            id TEXT PRIMARY KEY, material_id TEXT NOT NULL REFERENCES material(id) ON DELETE CASCADE,
            digest TEXT NOT NULL REFERENCES media(digest), revision INTEGER NOT NULL DEFAULT 1)""",
        """CREATE TABLE source_fragment (
            id TEXT PRIMARY KEY, source_id TEXT NOT NULL REFERENCES source(id) ON DELETE CASCADE,
            source_revision INTEGER NOT NULL, location_json TEXT NOT NULL, text TEXT NOT NULL)""",
        """CREATE TABLE room (
            id TEXT PRIMARY KEY, title TEXT NOT NULL, state_json TEXT NOT NULL, expires_at TEXT)""",
        """CREATE TABLE room_member (
            room_id TEXT NOT NULL REFERENCES room(id) ON DELETE CASCADE, id TEXT NOT NULL,
            display_name TEXT NOT NULL, PRIMARY KEY (room_id, id))""",
        """CREATE TABLE session (
            id TEXT PRIMARY KEY, material_id TEXT REFERENCES material(id) ON DELETE SET NULL,
            subject_id TEXT NOT NULL, room_id TEXT REFERENCES room(id) ON DELETE SET NULL,
            mode TEXT NOT NULL, status TEXT NOT NULL, snapshot_json TEXT NOT NULL,
            position INTEGER NOT NULL DEFAULT 0, revision INTEGER NOT NULL DEFAULT 1,
            leading_device TEXT, lease_revision INTEGER NOT NULL DEFAULT 1, started_at TEXT NOT NULL)""",
        """CREATE TABLE attempt (
            id TEXT PRIMARY KEY, session_id TEXT NOT NULL REFERENCES session(id) ON DELETE CASCADE,
            card_id TEXT REFERENCES card(id) ON DELETE SET NULL, knowledge_revision INTEGER,
            payload_json TEXT NOT NULL, correct INTEGER NOT NULL CHECK (correct IN (0, 1)),
            rule_version TEXT NOT NULL, created_at TEXT NOT NULL)""",
        """CREATE TABLE study_progress (
            subject_id TEXT NOT NULL, card_id TEXT NOT NULL REFERENCES card(id) ON DELETE CASCADE,
            direction TEXT NOT NULL, knowledge_revision INTEGER NOT NULL,
            correct_count INTEGER NOT NULL DEFAULT 0, attempt_count INTEGER NOT NULL DEFAULT 0,
            schedule_json TEXT NOT NULL DEFAULT '{}',
            PRIMARY KEY (subject_id, card_id, direction, knowledge_revision))""",
        """CREATE TABLE job (
            id TEXT PRIMARY KEY, kind TEXT NOT NULL, status TEXT NOT NULL,
            payload_json TEXT NOT NULL, created_at TEXT NOT NULL)""",
        """CREATE TABLE operation (
            id TEXT PRIMARY KEY, actor TEXT NOT NULL, fingerprint TEXT NOT NULL,
            response_json TEXT NOT NULL, created_at TEXT NOT NULL)""",
        """CREATE TABLE change_event (
            seq INTEGER PRIMARY KEY AUTOINCREMENT, topic TEXT NOT NULL, entity_id TEXT,
            created_at TEXT NOT NULL)""",
        """CREATE TABLE backup_record (
            id TEXT PRIMARY KEY, reason TEXT NOT NULL, created_at TEXT NOT NULL)""",
        """CREATE VIRTUAL TABLE material_fts USING fts5(title, description, content='material', content_rowid='rowid',
            tokenize='unicode61 remove_diacritics 2')""",
        """CREATE TRIGGER material_fts_insert AFTER INSERT ON material BEGIN
            INSERT INTO material_fts(rowid, title, description) VALUES(new.rowid, new.title, new.description); END""",
        """CREATE TRIGGER material_fts_delete AFTER DELETE ON material BEGIN
            INSERT INTO material_fts(material_fts, rowid, title, description)
            VALUES('delete', old.rowid, old.title, old.description); END""",
        """CREATE TRIGGER material_fts_update AFTER UPDATE OF title, description ON material BEGIN
            INSERT INTO material_fts(material_fts, rowid, title, description)
            VALUES('delete', old.rowid, old.title, old.description);
            INSERT INTO material_fts(rowid, title, description) VALUES(new.rowid, new.title, new.description); END""",
        "CREATE INDEX attempt_session ON attempt(session_id)",
        "CREATE INDEX library_recent ON material(trashed_at, updated_at DESC)",
    )
    for statement in statements:
        op.execute(statement)
