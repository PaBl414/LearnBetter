"""Isolated guest sessions, shared sets and assignments."""

from alembic import op

revision = "0013_rooms"
down_revision = "0012_studio"


def upgrade():
    op.execute("""CREATE TABLE study_group (
        id TEXT PRIMARY KEY, host TEXT NOT NULL, name TEXT NOT NULL, coauthor INTEGER NOT NULL DEFAULT 0)""")
    op.execute("""CREATE TABLE group_folder (
        id TEXT PRIMARY KEY, group_id TEXT NOT NULL REFERENCES study_group(id) ON DELETE CASCADE,
        name TEXT NOT NULL, UNIQUE(group_id,name))""")
    op.execute("""CREATE TABLE group_set (
        group_id TEXT REFERENCES study_group(id) ON DELETE CASCADE, set_id TEXT REFERENCES material(id) ON DELETE CASCADE,
        folder_id TEXT REFERENCES group_folder(id) ON DELETE SET NULL, PRIMARY KEY(group_id,set_id))""")
    op.execute("""CREATE TABLE group_view (
        code TEXT PRIMARY KEY, group_id TEXT NOT NULL REFERENCES study_group(id) ON DELETE CASCADE,
        expires INTEGER NOT NULL)""")
    op.execute("""CREATE TABLE live_room (
        code TEXT PRIMARY KEY, host TEXT NOT NULL, title TEXT NOT NULL, mode TEXT NOT NULL, status TEXT NOT NULL,
        locked INTEGER NOT NULL DEFAULT 0, group_id TEXT REFERENCES study_group(id) ON DELETE SET NULL,
        starts INTEGER NOT NULL, ends INTEGER NOT NULL, snapshot TEXT NOT NULL)""")
    op.execute("""CREATE TABLE live_member (
        id TEXT PRIMARY KEY, code TEXT NOT NULL REFERENCES live_room(code) ON DELETE CASCADE, name TEXT NOT NULL,
        token TEXT NOT NULL, status TEXT NOT NULL, team TEXT, seen INTEGER NOT NULL, state TEXT NOT NULL,
        transfer TEXT, replacement TEXT)""")
    op.execute("CREATE UNIQUE INDEX live_member_token ON live_member(code,token)")
    op.execute("""CREATE TABLE live_answer (
        member TEXT NOT NULL REFERENCES live_member(id) ON DELETE CASCADE, operation TEXT NOT NULL,
        turn INTEGER NOT NULL, question TEXT NOT NULL, answer TEXT NOT NULL, correct INTEGER NOT NULL, at INTEGER NOT NULL,
        PRIMARY KEY(member,operation))""")
    op.execute("""CREATE TABLE live_media (
        code TEXT NOT NULL REFERENCES live_room(code) ON DELETE CASCADE,
        digest TEXT NOT NULL REFERENCES media(digest), PRIMARY KEY(code,digest))""")
