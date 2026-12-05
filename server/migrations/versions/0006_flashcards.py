"""Persistent player, independent self-assessment and FSRS memory."""

from alembic import op

revision = "0006_flashcards"
down_revision = "0005_assessment"


def upgrade():
    op.execute("""CREATE TABLE flashcard_settings (
        owner TEXT PRIMARY KEY, timezone TEXT NOT NULL, daily_limit INTEGER NOT NULL CHECK(daily_limit >= 0))""")
    op.execute("""CREATE TABLE flashcard_player (
        id TEXT PRIMARY KEY, active INTEGER NOT NULL CHECK(active IN (0,1)), mode TEXT NOT NULL,
        scope TEXT NOT NULL, cards_json TEXT NOT NULL, state_json TEXT NOT NULL, undo_json TEXT,
        revision INTEGER NOT NULL, started_at TEXT NOT NULL)""")
    op.execute("CREATE UNIQUE INDEX one_active_flashcard_player ON flashcard_player(active) WHERE active=1")
    op.execute("""CREATE TABLE flashcard_schedule (
        card_id TEXT NOT NULL REFERENCES card(id) ON DELETE CASCADE, knowledge_revision INTEGER NOT NULL,
        state_json TEXT NOT NULL, due_at TEXT NOT NULL, introduced_at TEXT NOT NULL, algorithm TEXT NOT NULL,
        PRIMARY KEY(card_id,knowledge_revision))""")
    op.execute("CREATE INDEX flashcard_due ON flashcard_schedule(due_at)")
    op.execute("CREATE INDEX flashcard_introduced ON flashcard_schedule(introduced_at)")
    op.execute("""CREATE TABLE flashcard_self (
        card_id TEXT NOT NULL REFERENCES card(id) ON DELETE CASCADE, knowledge_revision INTEGER NOT NULL,
        outcome TEXT NOT NULL CHECK(outcome IN ('known', 'learning')),
        PRIMARY KEY(card_id,knowledge_revision))""")
    op.execute("""CREATE TABLE flashcard_rating (
        id TEXT PRIMARY KEY, player_id TEXT NOT NULL REFERENCES flashcard_player(id),
        card_id TEXT NOT NULL, knowledge_revision INTEGER NOT NULL, rating INTEGER NOT NULL CHECK(rating BETWEEN 1 AND 4),
        reviewed_at TEXT NOT NULL, algorithm TEXT NOT NULL, before_json TEXT, after_json TEXT NOT NULL,
        undone_at TEXT)""")
