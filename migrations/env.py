from alembic import context

from core.database import database
from models.bouldering_db import metadata

with database().connect() as connection:
    context.configure(
        connection=connection, target_metadata=metadata, render_as_batch=True
    )
    with context.begin_transaction():
        context.run_migrations()
