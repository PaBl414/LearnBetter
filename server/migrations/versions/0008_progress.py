"""Progress cutoffs, study intervals, goals and reminder delivery."""

from alembic import op


revision = "0008_progress"
down_revision = "0007_exams"


def upgrade():
    op.execute("""CREATE TABLE progress_reset (
        card_id TEXT PRIMARY KEY REFERENCES card(id) ON DELETE CASCADE,
        path_attempt INTEGER NOT NULL DEFAULT 0, history_attempt INTEGER NOT NULL DEFAULT 0,
        path_at TEXT)""")
    op.execute("ALTER TABLE flashcard_self ADD COLUMN changed_at TEXT")
    op.execute("""CREATE TABLE progress_activity (
        id INTEGER PRIMARY KEY, actor TEXT NOT NULL, stream TEXT NOT NULL, session_id TEXT NOT NULL,
        start_ms INTEGER NOT NULL, end_ms INTEGER NOT NULL CHECK(end_ms>=start_ms))""")
    op.execute("CREATE INDEX progress_activity_stream ON progress_activity(actor,stream,session_id,id DESC)")
    op.execute("CREATE INDEX progress_activity_date ON progress_activity(end_ms)")
    op.execute("""CREATE TABLE progress_config (
        owner TEXT PRIMARY KEY, reminder_time TEXT NOT NULL DEFAULT '10:00',
        quiet_start TEXT NOT NULL DEFAULT '22:00', quiet_end TEXT NOT NULL DEFAULT '07:00',
        history_since_ms INTEGER NOT NULL DEFAULT 0)""")
    op.execute("""CREATE TABLE study_goal (
        id TEXT PRIMARY KEY, title TEXT NOT NULL, filters_json TEXT NOT NULL,
        direction TEXT NOT NULL, deadline TEXT NOT NULL, weekdays_json TEXT NOT NULL, days_off_json TEXT NOT NULL,
        minutes INTEGER NOT NULL, reminder INTEGER NOT NULL CHECK(reminder IN (0,1)),
        revision INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL)""")
    op.execute("""CREATE TABLE study_reminder (
        goal_id TEXT NOT NULL REFERENCES study_goal(id) ON DELETE CASCADE,
        local_day TEXT NOT NULL, notice_id TEXT NOT NULL REFERENCES notification(id) ON DELETE CASCADE,
        PRIMARY KEY(goal_id,local_day))""")
