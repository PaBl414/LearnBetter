"""Interface preferences and notification state."""

from alembic import op


revision = "0002_interface"
down_revision = "0001_core"


def upgrade():
    op.execute("""CREATE TABLE preference (
        scope TEXT PRIMARY KEY, revision INTEGER NOT NULL CHECK (revision >= 0), values_json TEXT NOT NULL)""")
    op.execute("""CREATE TABLE notification (
        id TEXT PRIMARY KEY, kind TEXT NOT NULL, created_at TEXT NOT NULL)""")
    op.execute("""CREATE TABLE notification_read (
        device_id TEXT NOT NULL, notification_id TEXT NOT NULL REFERENCES notification(id) ON DELETE CASCADE,
        read_at TEXT NOT NULL, PRIMARY KEY (device_id, notification_id))""")
