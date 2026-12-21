"""Private drafts for preparing flashcards."""
from alembic import op

revision = "0018_card_workshop"
down_revision = "0017_study_coaching"


def upgrade():
    op.execute("""CREATE TABLE card_workshop (
        id TEXT PRIMARY KEY, revision INTEGER NOT NULL CHECK(revision>=1),
        title TEXT NOT NULL, payload_json TEXT NOT NULL,
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL)""")
    op.execute("CREATE INDEX card_workshop_updated ON card_workshop(updated_at DESC,id)")
