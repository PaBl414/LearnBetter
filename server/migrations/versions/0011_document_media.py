"""OCR requests and recoverable microphone uploads."""

from alembic import op

revision = "0011_document_media"
down_revision = "0010_documents"


def upgrade():
    op.execute("ALTER TABLE document_import ADD COLUMN language TEXT NOT NULL DEFAULT 'auto'")
    op.execute("ALTER TABLE document_import ADD COLUMN scan_json TEXT")
    op.execute("""CREATE TABLE recording_upload (
        id TEXT PRIMARY KEY, actor TEXT NOT NULL, extension TEXT NOT NULL, language TEXT NOT NULL,
        document_id TEXT, updated_at TEXT NOT NULL)""")
    op.execute("""CREATE TABLE recording_chunk (
        recording_id TEXT NOT NULL REFERENCES recording_upload(id) ON DELETE CASCADE,
        sequence INTEGER NOT NULL, content BLOB NOT NULL, PRIMARY KEY(recording_id,sequence))""")
