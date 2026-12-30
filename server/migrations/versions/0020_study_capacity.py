"""Weekly study budget profile, date exceptions and exam-day rules."""

from alembic import op


revision = "0020_study_capacity"
down_revision = "0019_contrast"


def upgrade():
    op.execute("""CREATE TABLE study_capacity (
        slot INTEGER PRIMARY KEY CHECK(slot=1),
        enabled INTEGER NOT NULL CHECK(enabled IN (0,1)),
        minutes_json TEXT NOT NULL CHECK(json_valid(minutes_json) AND json_array_length(minutes_json)=7),
        combined_reminder INTEGER NOT NULL DEFAULT 0 CHECK(combined_reminder IN (0,1)),
        calendar_uid TEXT NOT NULL,
        revision INTEGER NOT NULL CHECK(revision>0),
        updated_at TEXT NOT NULL)""")
    op.execute("""CREATE TABLE study_capacity_day (
        day TEXT PRIMARY KEY NOT NULL,
        minutes INTEGER NOT NULL CHECK(minutes BETWEEN 0 AND 720),
        exact_cap_ms INTEGER CHECK(exact_cap_ms BETWEEN 0 AND 43200000
            AND (exact_cap_ms+59999)/60000=minutes))""")
    op.execute("""CREATE TABLE study_capacity_goal (
        goal_id TEXT PRIMARY KEY NOT NULL REFERENCES study_goal(id) ON DELETE CASCADE,
        last_day_allowed INTEGER NOT NULL CHECK(last_day_allowed IN (0,1)))""")
    op.execute("""CREATE TABLE study_capacity_reminder (
        local_day TEXT PRIMARY KEY NOT NULL,
        notice_id TEXT NOT NULL UNIQUE REFERENCES notification(id) ON DELETE CASCADE)""")


def downgrade():
    op.execute("DROP TABLE study_capacity_reminder")
    op.execute("DROP TABLE study_capacity_goal")
    op.execute("DROP TABLE study_capacity_day")
    op.execute("DROP TABLE study_capacity")
