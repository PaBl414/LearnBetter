"""Index normalized card and document text for catalog substring searches."""

from alembic import op


revision = "0016_catalog_search"
down_revision = "0015_group_members"


def upgrade():
    for table, fields, available in (
        ("card", ("front", "back"), "available=1"),
        ("source_fragment", ("text",), "1"),
    ):
        index = table + "_substring"
        columns = ", ".join(fields)
        input_fields = ", ".join(f"fold({field})" for field in fields)
        new_fields = ", ".join(f"fold(new.{field})" for field in fields)
        condition = "new.available=1" if table == "card" else "1"
        updates = columns + (", available" if table == "card" else "")
        op.execute(f"CREATE VIRTUAL TABLE {index} USING fts5({columns}, tokenize='trigram case_sensitive 1')")
        op.execute(f"INSERT INTO {index}(rowid,{columns}) SELECT rowid,{input_fields} FROM {table} WHERE {available}")
        op.execute(f"""CREATE TRIGGER {index}_insert AFTER INSERT ON {table} WHEN {condition} BEGIN
            INSERT INTO {index}(rowid,{columns}) VALUES(new.rowid,{new_fields}); END""")
        op.execute(f"""CREATE TRIGGER {index}_update AFTER UPDATE OF {updates} ON {table} BEGIN
            DELETE FROM {index} WHERE rowid=old.rowid;
            INSERT INTO {index}(rowid,{columns}) SELECT new.rowid,{new_fields} WHERE {condition}; END""")
        op.execute(f"""CREATE TRIGGER {index}_delete AFTER DELETE ON {table} BEGIN
            DELETE FROM {index} WHERE rowid=old.rowid; END""")
