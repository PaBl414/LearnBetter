"""Versioned offline downloads, review reservations and idempotent events."""

from uuid import uuid4

from alembic import op

revision = "0014_offline"
down_revision = "0013_rooms"


def upgrade():
    op.execute("CREATE TABLE offline_generation (id TEXT PRIMARY KEY)")
    op.execute(f"INSERT INTO offline_generation VALUES ('{uuid4()}')")
    op.execute("""CREATE TABLE offline_pack (
        id TEXT PRIMARY KEY, actor TEXT NOT NULL, material TEXT NOT NULL, revision INTEGER NOT NULL,
        issued_at INTEGER NOT NULL, generation TEXT NOT NULL, snapshot TEXT NOT NULL)""")
    op.execute("""CREATE TABLE offline_reservation (
        card TEXT NOT NULL, day TEXT NOT NULL, pack TEXT NOT NULL REFERENCES offline_pack(id) ON DELETE CASCADE,
        used INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(card,day))""")
    op.execute("""CREATE TABLE offline_event (
        id TEXT PRIMARY KEY, pack TEXT NOT NULL REFERENCES offline_pack(id) ON DELETE CASCADE,
        sequence INTEGER NOT NULL, payload TEXT NOT NULL, outcome TEXT NOT NULL,
        alternative TEXT, UNIQUE(pack,sequence))""")
