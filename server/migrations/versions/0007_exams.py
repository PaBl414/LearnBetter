"""Persist confirmed test answers and the server deadline independently of the sheet."""

from alembic import op


revision = "0007_exams"
down_revision = "0006_flashcards"


def upgrade():
    op.execute("""CREATE TABLE exam_run (
        session_id TEXT PRIMARY KEY REFERENCES session(id) ON DELETE CASCADE,
        deadline_ms INTEGER,
        answers_json TEXT NOT NULL DEFAULT '{}',
        late_json TEXT NOT NULL DEFAULT '{}',
        marked_json TEXT NOT NULL DEFAULT '{}',
        closed_by TEXT CHECK(closed_by IN ('submit','timeout'))
    )""")
    op.execute("""CREATE INDEX exam_deadline ON exam_run(deadline_ms)
                  WHERE closed_by IS NULL AND deadline_ms IS NOT NULL""")
