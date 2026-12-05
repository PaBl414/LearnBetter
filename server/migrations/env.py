"""Run Alembic against the connection supplied by LernBetter."""

from alembic import context


connection = context.config.attributes["connection"]
context.configure(connection=connection, transactional_ddl=True, render_as_batch=True)
with context.begin_transaction():
    context.run_migrations()
