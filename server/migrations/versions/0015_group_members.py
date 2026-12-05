"""Stable group participants and per-activity history."""

from alembic import op


revision = "0015_group_members"
down_revision = "0014_offline"


def upgrade():
    op.execute("""CREATE TABLE group_member (
        id TEXT PRIMARY KEY, group_id TEXT NOT NULL REFERENCES study_group(id) ON DELETE CASCADE,
        device TEXT NOT NULL, UNIQUE(group_id, device))""")
    op.execute("ALTER TABLE live_member ADD COLUMN device TEXT")
    op.execute("ALTER TABLE live_member ADD COLUMN group_member TEXT REFERENCES group_member(id) ON DELETE SET NULL")
