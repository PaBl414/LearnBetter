"""Private image recall results, region generations and resumable sessions."""

from alembic import op


revision = "0021_image_recall"
down_revision = "0020_study_capacity"


def upgrade():
    op.execute("""CREATE TABLE image_region_generation (
        card_id TEXT NOT NULL REFERENCES card(id) ON DELETE CASCADE,
        side TEXT NOT NULL CHECK(side IN ('front','back')), region_id TEXT NOT NULL,
        mode TEXT NOT NULL CHECK(mode IN ('name','locate','description')),
        generation INTEGER NOT NULL CHECK(generation>0), current_hash TEXT,
        PRIMARY KEY(card_id,side,region_id,mode))""")
    op.execute("""CREATE TABLE image_recall_state (
        card_id TEXT NOT NULL REFERENCES card(id) ON DELETE CASCADE,
        side TEXT NOT NULL CHECK(side IN ('front','back')), image_digest TEXT NOT NULL, region_id TEXT NOT NULL,
        generation INTEGER NOT NULL CHECK(generation>0),
        mode TEXT NOT NULL CHECK(mode IN ('name','locate','description')), region_version TEXT NOT NULL,
        attempts INTEGER NOT NULL CHECK(attempts>0), hits INTEGER NOT NULL CHECK(hits BETWEEN 0 AND attempts),
        streak INTEGER NOT NULL CHECK(streak BETWEEN 0 AND hits), needs_work INTEGER NOT NULL CHECK(needs_work IN (0,1)),
        last_result INTEGER NOT NULL CHECK(last_result IN (0,1)), last_at TEXT NOT NULL,
        PRIMARY KEY(card_id,side,image_digest,region_id,generation,mode,region_version))""")
    op.execute("""CREATE TABLE image_recall_session (
        id TEXT PRIMARY KEY, card_id TEXT NOT NULL REFERENCES card(id) ON DELETE CASCADE,
        side TEXT NOT NULL CHECK(side IN ('front','back')), leading_device TEXT,
        revision INTEGER NOT NULL CHECK(revision>0), status TEXT NOT NULL CHECK(status IN ('active','finished','stale')),
        plan_json TEXT NOT NULL, state_json TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)""")
    op.execute("""CREATE UNIQUE INDEX image_recall_open ON image_recall_session(card_id,side) WHERE status='active'""")
    op.execute("CREATE INDEX image_recall_age ON image_recall_session(status,updated_at)")


def downgrade():
    for table in ("image_recall_session", "image_recall_state", "image_region_generation"):
        op.execute(f'DROP TABLE "{table}"')
