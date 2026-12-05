"""Personal records kept by game, configuration and set revision."""

from alembic import op


revision = "0009_games"
down_revision = "0008_progress"


def upgrade():
    op.execute("""CREATE TABLE game_result (
        id TEXT PRIMARY KEY REFERENCES session(id) ON DELETE CASCADE,
        board_key TEXT NOT NULL, metric INTEGER NOT NULL,
        points INTEGER NOT NULL, elapsed_ms INTEGER NOT NULL,
        mistakes INTEGER NOT NULL, created_at TEXT NOT NULL)""")
    op.execute("CREATE INDEX game_result_board ON game_result(board_key,metric,created_at,id)")
