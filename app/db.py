"""The one door to the database (SQLAlchemy 2.0).

* Default: a SQLite file at config.DB_PATH. Set DATABASE_URL (for example Railway's Postgres) and the same code runs on PostgreSQL.
* run(fn) gives fn a Session, commits when fn finishes, rolls back when it raises.
* upsert / insert_ignore replace SQLite's "INSERT OR REPLACE" / "INSERT OR IGNORE" in a way both databases understand.
* init() creates missing tables and adds missing columns to older databases (so nobody has to run a migration by hand).
"""
import logging
import os
import threading
from contextlib import contextmanager

from sqlalchemy import create_engine, event, inspect, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.dialects.postgresql import insert as _pg_insert
from sqlalchemy.dialects.sqlite import insert as _sqlite_insert
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from . import config
from .models import Base

_log = logging.getLogger(__name__)
_engines = {}
_ready = set()
_guard = threading.RLock()


def url():
    """The database address: DATABASE_URL if set, otherwise the SQLite file."""
    raw = (config.DATABASE_URL or "").strip()
    if not raw:
        return "sqlite:///" + config.DB_PATH
    if raw.startswith("postgres://"):                      # the old spelling some hosts still give
        raw = "postgresql://" + raw[len("postgres://"):]
    if raw.startswith("postgresql://"):                    # use the psycopg 3 driver
        raw = "postgresql+psycopg://" + raw[len("postgresql://"):]
    return raw


def describe():
    """Where the data lives, safe to print (the password is hidden)."""
    return make_url(url()).render_as_string(hide_password=True)


def is_sqlite(u=None):
    return (u or url()).startswith("sqlite")


def engine():
    u = url()
    with _guard:
        eng = _engines.get(u)
        if eng is None:
            if is_sqlite(u):
                os.makedirs(config.DATA_DIR, exist_ok=True)
                eng = create_engine(u, connect_args={"timeout": 30, "check_same_thread": False}, poolclass=NullPool)

                @event.listens_for(eng, "connect")
                def _on_connect(dbapi_con, _rec):
                    cur = dbapi_con.cursor()
                    cur.execute("PRAGMA journal_mode=WAL")
                    cur.execute("PRAGMA foreign_keys=ON")
                    cur.close()
            else:
                eng = create_engine(u, pool_pre_ping=True, pool_size=5, max_overflow=10)
            _engines[u] = eng
        return eng


def dispose_all():
    """Close every pooled connection (used by tests and by the copy tool)."""
    with _guard:
        for eng in _engines.values():
            eng.dispose()
        _engines.clear()
        _ready.clear()


def _ddl_default(col):
    d = col.server_default
    if d is None:
        return ""
    arg = d.arg
    arg = arg.text if hasattr(arg, "text") else str(arg)
    return " DEFAULT '" + arg.replace("'", "''") + "'"


def _add_missing_columns(eng):
    """Older databases get the columns that were added later (every such column has a default)."""
    insp = inspect(eng)
    have_tables = set(insp.get_table_names())
    with eng.begin() as con:
        for table in Base.metadata.sorted_tables:
            if table.name not in have_tables:
                continue
            have = {c["name"] for c in insp.get_columns(table.name)}
            for col in table.columns:
                if col.name in have:
                    continue
                if not col.nullable and col.server_default is None:
                    _log.warning("database: column %s.%s is missing and cannot be added (no default)", table.name, col.name)
                    continue
                typ = col.type.compile(dialect=eng.dialect)
                null = "" if col.nullable else " NOT NULL"
                name = eng.dialect.identifier_preparer.quote(col.name)
                con.execute(text(f"ALTER TABLE {table.name} ADD COLUMN {name} {typ}{null}{_ddl_default(col)}"))


def init():
    """Make sure every table and column exists. Safe to call again and again."""
    u = url()
    if u in _ready and not (is_sqlite(u) and not os.path.exists(config.DB_PATH)):
        return
    with _guard:
        eng = engine()
        Base.metadata.create_all(eng)
        _add_missing_columns(eng)
        _ready.add(u)


@contextmanager
def session():
    init()
    s = Session(engine(), expire_on_commit=False)
    try:
        yield s
        s.commit()
    except BaseException:
        s.rollback()
        raise
    finally:
        s.close()


def run(fn):
    """fn(session) -> result. Commits at the end, rolls back on an error."""
    with session() as s:
        return fn(s)


# ---------------------------------------------------------------- inserts that mean "replace" and "ignore"
def _insert(s, model):
    name = s.get_bind().dialect.name
    return (_pg_insert if name == "postgresql" else _sqlite_insert)(model)


def _pk_names(model):
    return [c.name for c in model.__table__.primary_key.columns]


def upsert(s, model, values, keys=None):
    """Insert the row, or update it when a row with the same key is already there (INSERT OR REPLACE).
    keys = the columns that decide 'same row' (default: the primary key)."""
    keys = list(keys or _pk_names(model))
    stmt = _insert(s, model).values(**values)
    changed = {k: stmt.excluded[k] for k in values if k not in keys}
    if changed:
        stmt = stmt.on_conflict_do_update(index_elements=keys, set_=changed)
    else:
        stmt = stmt.on_conflict_do_nothing(index_elements=keys)
    return s.execute(stmt)


def insert_ignore(s, model, values, keys=None, any_conflict=False):
    """Insert the row; do nothing when it is already there (INSERT OR IGNORE). Returns the number of rows added (0 or 1).
    any_conflict=True: skip the row when ANY unique rule is hit (needed when a table has more than one, like ad_confirmed)."""
    stmt = _insert(s, model).values(**values)
    stmt = stmt.on_conflict_do_nothing() if any_conflict else stmt.on_conflict_do_nothing(index_elements=list(keys or _pk_names(model)))
    # RETURNING tells us whether a row was really added (PostgreSQL gives no usable rowcount for this kind of insert)
    first_key = next(iter(model.__table__.primary_key.columns))
    return len(s.execute(stmt.returning(first_key)).all())


def upsert_many(s, model, rows, keys=None):
    """Many rows at once, each replacing a row with the same key."""
    keys = list(keys or _pk_names(model))
    rows = list({tuple(r[k] for k in keys): r for r in rows}.values())     # the same key twice: the last one wins (as REPLACE did)
    if not rows:
        return 0
    stmt = _insert(s, model)
    cols = list(rows[0].keys())
    changed = {k: stmt.excluded[k] for k in cols if k not in keys}
    if changed:
        stmt = stmt.on_conflict_do_update(index_elements=keys, set_=changed)
    else:
        stmt = stmt.on_conflict_do_nothing(index_elements=keys)
    s.execute(stmt, rows)
    return len(rows)


def scalar(s, stmt):
    return s.execute(stmt).scalar()


def count(s, model, *where):
    from sqlalchemy import func
    return s.execute(select(func.count()).select_from(model).where(*where)).scalar() or 0
