"""Alembic environment: uses the same database address and the same models as the app."""
from alembic import context
from sqlalchemy import create_engine

from app import db
from app.models import Base

target_metadata = Base.metadata


def run_migrations_offline():
    context.configure(url=db.url(), target_metadata=target_metadata, literal_binds=True, render_as_batch=db.is_sqlite())
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online():
    with db.engine().connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata, render_as_batch=db.is_sqlite(),
                          compare_type=True)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
