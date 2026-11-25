"""Alembic environment. URL precedence: config option (set programmatically) > settings."""

from __future__ import annotations

from alembic import context
from sqlalchemy import create_engine

from xtactician.config import get_settings
from xtactician.stores.cold import sqlalchemy_url
from xtactician.stores.schema import metadata

config = context.config
url = config.get_main_option("sqlalchemy.url") or sqlalchemy_url(get_settings().postgres_dsn)


def run_migrations_offline() -> None:
    context.configure(url=url, target_metadata=metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(url)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
