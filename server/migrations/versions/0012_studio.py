"""Private assistant jobs, editable derivatives and generated exam reports."""

from alembic import op

revision = "0012_studio"
down_revision = "0011_document_media"


def upgrade():
    op.execute("""CREATE TABLE studio_job (
        id TEXT PRIMARY KEY, actor TEXT NOT NULL, kind TEXT NOT NULL, state TEXT NOT NULL,
        input_json TEXT NOT NULL, output_json TEXT, error TEXT, created_at TEXT NOT NULL)""")
    op.execute("CREATE INDEX studio_job_queue ON studio_job(state,created_at)")
    op.execute("""CREATE TABLE studio_item (
        id TEXT PRIMARY KEY, actor TEXT NOT NULL, kind TEXT NOT NULL, title TEXT NOT NULL,
        body_json TEXT NOT NULL, sources_json TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 1,
        updated_at TEXT NOT NULL, media_digest TEXT REFERENCES media(digest))""")
    op.execute("""CREATE TABLE exam_issue (
        session_id TEXT NOT NULL REFERENCES session(id) ON DELETE CASCADE,
        question_id TEXT NOT NULL, reason TEXT NOT NULL, excluded INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY(session_id,question_id))""")
