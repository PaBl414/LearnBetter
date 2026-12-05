"""Durable document jobs, source fragments and the cards created from them."""

from alembic import op


revision = "0010_documents"
down_revision = "0009_games"


def upgrade():
    op.execute("""CREATE TABLE document_import (
        source_id TEXT PRIMARY KEY REFERENCES source(id) ON DELETE CASCADE,
        filename TEXT NOT NULL, kind TEXT NOT NULL, status TEXT NOT NULL,
        next_unit INTEGER NOT NULL DEFAULT 0, total_units INTEGER,
        chars INTEGER NOT NULL DEFAULT 0, revision INTEGER NOT NULL DEFAULT 1,
        worker TEXT, error TEXT, updated_at TEXT NOT NULL)""")
    op.execute("CREATE INDEX document_import_queue ON document_import(status,updated_at,source_id)")
    op.execute("""CREATE TABLE document_piece (
        fragment_id TEXT PRIMARY KEY REFERENCES source_fragment(id) ON DELETE CASCADE,
        source_id TEXT NOT NULL REFERENCES source(id) ON DELETE CASCADE,
        unit INTEGER NOT NULL, part INTEGER NOT NULL, original_text TEXT NOT NULL,
        UNIQUE(source_id,unit,part))""")
    op.execute("""CREATE TABLE card_source (
        card_id TEXT NOT NULL REFERENCES card(id) ON DELETE CASCADE,
        fragment_id TEXT NOT NULL REFERENCES source_fragment(id) ON DELETE CASCADE,
        PRIMARY KEY(card_id,fragment_id))""")
