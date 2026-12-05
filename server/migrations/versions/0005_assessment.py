"""Preserve original scoring decisions and append manual corrections."""

from alembic import op

revision = "0005_assessment"
down_revision = "0004_editor_media"


def upgrade():
    op.execute("""CREATE TABLE assessment_correction (
        id TEXT PRIMARY KEY, attempt_id TEXT NOT NULL REFERENCES attempt(id) ON DELETE CASCADE,
        actor TEXT NOT NULL, before_json TEXT NOT NULL, after_json TEXT NOT NULL, created_at TEXT NOT NULL)""")
    op.execute("CREATE INDEX assessment_correction_attempt ON assessment_correction(attempt_id)")
