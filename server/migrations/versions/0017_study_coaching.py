"""Per-library coaching preferences and scoped progress undo."""

from alembic import op

revision = "0017_study_coaching"
down_revision = "0016_catalog_search"


def upgrade():
    op.execute("CREATE TABLE study_setting (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    op.execute("""CREATE TABLE study_snooze (
        card_id TEXT NOT NULL REFERENCES card(id) ON DELETE CASCADE,
        direction TEXT NOT NULL, knowledge_revision INTEGER NOT NULL, until_at TEXT NOT NULL,
        PRIMARY KEY(card_id, direction, knowledge_revision))""")
    op.execute("""CREATE TABLE progress_undo (
        id TEXT PRIMARY KEY, kind TEXT NOT NULL, created_at TEXT NOT NULL, with_cards INTEGER NOT NULL,
        snapshot TEXT NOT NULL, guard TEXT NOT NULL, restored_at TEXT)""")
