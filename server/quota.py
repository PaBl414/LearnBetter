"""Transactional counters for the logical size of a private library."""

CONTENT = ("material", "folder", "tag", "card", "editor_draft", "source", "source_fragment",
           "document_piece", "studio_item", "studio_job", "recording_chunk", "offline_pack", "offline_event",
           "live_room", "live_member", "live_answer", "card_workshop", "contrast_note")
REFERENCES = {"material_media": "digest", "card_media": "digest", "source": "digest", "live_media": "digest",
              "studio_item": "media_digest"}


def references_sql():
    return " UNION ALL ".join(f'SELECT {column} AS digest FROM "{table}" WHERE {column} IS NOT NULL'
                              for table, column in REFERENCES.items())


def byte_expression(db, table, prefix=""):
    return "+".join(f'coalesce(length(CAST({prefix}"{row[1]}" AS BLOB)),0)'
                    for row in db.execute(f'PRAGMA table_info("{table}")'))


def measure(db):
    result = {table: db.execute(f'SELECT coalesce(sum({byte_expression(db, table)}),0) FROM "{table}"').fetchone()[0]
              for table in CONTENT}
    result["media"] = db.execute("SELECT coalesce(sum(byte_count),0) FROM media WHERE digest IN (" +
                                 references_sql() + ")").fetchone()[0]
    return result


def totals(db):
    return dict(db.execute("SELECT category,bytes FROM quota_usage"))


def install(db, *, rebuild=False):
    if db.execute("SELECT 1 FROM sqlite_schema WHERE name='quota_usage'").fetchone():
        tracked = set(totals(db))
        for table in set(CONTENT) - tracked:
            track_content(db, table)
        if not db.execute("SELECT 1 FROM sqlite_schema WHERE name='quota_link_studio_item_INSERT'").fetchone():
            track_reference(db, "studio_item", "media_digest")
            rebuild = True
        if rebuild:
            db.execute("DELETE FROM quota_ref")
            db.executemany("UPDATE quota_usage SET bytes=? WHERE category=?",
                           [(value if name != "media" else 0, name) for name, value in measure(db).items()])
            recount_references(db)
        return
    db.execute("CREATE TABLE quota_usage(category TEXT PRIMARY KEY,bytes INTEGER NOT NULL)")
    db.execute("CREATE TABLE quota_ref(digest TEXT PRIMARY KEY, refs INTEGER NOT NULL, bytes INTEGER NOT NULL)")
    db.execute("INSERT INTO quota_usage VALUES ('media',0)")
    for operation, timing, delta in (
        ("insert", "INSERT", "NEW.bytes"), ("delete", "DELETE", "-OLD.bytes"), ("update", "UPDATE", "NEW.bytes-OLD.bytes"),
    ):
        db.execute(f"""CREATE TRIGGER quota_ref_{operation} AFTER {timing} ON quota_ref BEGIN
            UPDATE quota_usage SET bytes=bytes+({delta}) WHERE category='media'; END""")
    recount_references(db)
    for table in CONTENT:
        track_content(db, table)
    for table, column in REFERENCES.items():
        track_reference(db, table, column)
    for event, predicate, expression in (
        ("INSERT", "NEW.digest", "NEW.byte_count"), ("UPDATE OF byte_count", "NEW.digest", "NEW.byte_count"),
        ("DELETE", "OLD.digest", "0"),
    ):
        db.execute(f"""CREATE TRIGGER quota_blob_{event.split()[0]} AFTER {event} ON media BEGIN
            UPDATE quota_ref SET bytes={expression} WHERE digest={predicate}; END""")


def track_content(db, table):
    baseline = db.execute(f'SELECT coalesce(sum({byte_expression(db, table)}),0) FROM "{table}"').fetchone()[0]
    db.execute("INSERT INTO quota_usage VALUES (?,?)", (table, baseline))
    old, new = byte_expression(db, table, "OLD."), byte_expression(db, table, "NEW.")
    for event, delta in (("insert", new), ("delete", f"-({old})"), ("update", f"({new})-({old})")):
        db.execute(f"""CREATE TRIGGER quota_content_{table}_{event} AFTER {event} ON "{table}" BEGIN
            UPDATE quota_usage SET bytes=bytes+({delta}) WHERE category='{table}'; END""")


def track_reference(db, table, column):
    take = f"""UPDATE quota_ref SET refs=refs-1 WHERE digest=OLD.{column};
               DELETE FROM quota_ref WHERE digest=OLD.{column} AND refs=0;"""
    add = f"""INSERT INTO quota_ref SELECT NEW.{column},1,coalesce(
                  (SELECT byte_count FROM media WHERE digest=NEW.{column}),0) WHERE NEW.{column} IS NOT NULL
               ON CONFLICT(digest) DO UPDATE SET refs=refs+1;"""
    for event, condition, statements in (
        ("INSERT", "", add), ("DELETE", "", take),
        (f"UPDATE OF {column}", f"WHEN NEW.{column} IS NOT OLD.{column}", take + add),
    ):
        db.execute(f"""CREATE TRIGGER quota_link_{table}_{event.split()[0]} AFTER {event} ON "{table}" {condition}
            BEGIN {statements} END""")


def recount_references(db):
    refs = references_sql()
    db.execute(f"""INSERT INTO quota_ref
        SELECT r.digest,count(*),coalesce(m.byte_count,0) FROM ({refs}) r
        LEFT JOIN media m ON m.digest=r.digest GROUP BY r.digest""")
