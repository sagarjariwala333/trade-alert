"""baseline: every table as it is in app/models.py on the day the database moved to SQLAlchemy

Revision ID: 0001
Revises:
A new database gets every table. A database that already has them (the app creates missing tables when it starts) keeps its tables:
run `alembic stamp 0001` once to say "this database is at the baseline". Every later change to app/models.py needs its own revision
(`alembic revision --autogenerate -m "what changed"`).
"""
from alembic import op

from app.models import Base

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    Base.metadata.create_all(op.get_bind(), checkfirst=True)


def downgrade():
    Base.metadata.drop_all(op.get_bind())
