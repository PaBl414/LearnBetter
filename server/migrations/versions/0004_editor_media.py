"""Store incomplete editor rows independently of the study catalog."""

from alembic import op

revision = "0004_editor_media"
down_revision = "0003_catalog"


def upgrade():
    op.execute("ALTER TABLE card ADD COLUMN available INTEGER NOT NULL DEFAULT 1 CHECK (available IN (0,1))")
    op.execute("""CREATE TABLE editor_draft (
        material_id TEXT PRIMARY KEY REFERENCES material(id) ON DELETE CASCADE,
        rows_json TEXT NOT NULL)""")
