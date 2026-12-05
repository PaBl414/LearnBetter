"""Catalog lifecycle and shared star flags."""

from alembic import op

revision = "0003_catalog"
down_revision = "0002_interface"


def upgrade():
    op.execute("ALTER TABLE material ADD COLUMN archived_at TEXT")
    op.execute("ALTER TABLE material ADD COLUMN default_language TEXT")
    op.execute("ALTER TABLE material ADD COLUMN pinned INTEGER NOT NULL DEFAULT 0 CHECK (pinned IN (0, 1))")
    op.execute("""CREATE TABLE card_star (
        card_id TEXT PRIMARY KEY REFERENCES card(id) ON DELETE CASCADE)""")
    op.execute("CREATE INDEX IF NOT EXISTS folder_material_by_material ON folder_material(material_id)")
    op.execute("CREATE INDEX IF NOT EXISTS material_tag_by_tag ON material_tag(tag_id)")
