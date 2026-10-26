"""Alembic env: migrations always run as the owner role (FA_DB_OWNER_URL)."""

import os

from alembic import context
from sqlalchemy import create_engine, pool

url = os.environ["FA_DB_OWNER_URL"]


def run_migrations_online() -> None:
    engine = create_engine(url, poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=None)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


run_migrations_online()
