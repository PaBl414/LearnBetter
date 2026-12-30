"""Private contrast pairs, scheduled checks and one ungraded draft answer."""

from alembic import op


revision = "0019_contrast"
down_revision = "0018_card_workshop"


def upgrade():
    op.execute("""CREATE TABLE contrast_pair (
        id TEXT PRIMARY KEY, material_id TEXT NOT NULL REFERENCES material(id) ON DELETE CASCADE,
        a_id TEXT NOT NULL REFERENCES card(id) ON DELETE CASCADE,
        b_id TEXT NOT NULL REFERENCES card(id) ON DELETE CASCADE,
        a_knowledge INTEGER NOT NULL CHECK(a_knowledge>0), b_knowledge INTEGER NOT NULL CHECK(b_knowledge>0),
        direction TEXT NOT NULL CHECK(direction IN ('front','back')),
        origin TEXT NOT NULL CHECK(origin IN ('manual','suggested')), revision INTEGER NOT NULL DEFAULT 1,
        created_at TEXT NOT NULL, snoozed_until TEXT, ignored_through TEXT,
        CHECK(a_id<b_id), UNIQUE(material_id,a_id,b_id,a_knowledge,b_knowledge,direction))""")
    op.execute("""CREATE TABLE contrast_note (
        pair_id TEXT PRIMARY KEY REFERENCES contrast_pair(id) ON DELETE CASCADE,
        body TEXT NOT NULL CHECK(length(body) BETWEEN 1 AND 400), updated_at TEXT NOT NULL)""")
    op.execute("""CREATE TABLE contrast_checkpoint (
        id TEXT PRIMARY KEY, pair_id TEXT NOT NULL REFERENCES contrast_pair(id) ON DELETE CASCADE,
        cycle INTEGER NOT NULL CHECK(cycle>0),
        status TEXT NOT NULL CHECK(status IN ('armed','active','completed','cancelled')),
        armed_at TEXT NOT NULL, eligible_at TEXT NOT NULL,
        session_id TEXT UNIQUE REFERENCES session(id) ON DELETE SET NULL,
        questions_hash TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 1,
        UNIQUE(pair_id,cycle))""")
    op.execute("""CREATE UNIQUE INDEX contrast_one_open ON contrast_checkpoint(pair_id)
        WHERE status IN ('armed','active')""")
    op.execute("CREATE INDEX contrast_due ON contrast_checkpoint(status,eligible_at)")
    op.execute("""CREATE TABLE contrast_pending (
        checkpoint_id TEXT PRIMARY KEY REFERENCES contrast_checkpoint(id) ON DELETE CASCADE,
        answer TEXT NOT NULL CHECK(length(answer)<=4000), answered_at TEXT NOT NULL)""")


def downgrade():
    for table in ("contrast_pending", "contrast_checkpoint", "contrast_note", "contrast_pair"):
        op.execute(f'DROP TABLE "{table}"')
