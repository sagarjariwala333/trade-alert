"""Raw-SQL helper for tests only. The app itself never writes SQL (it uses the models); a test sometimes needs to look at a table,
break a row on purpose, or build an old-style table. Written with '?' marks like before; works on SQLite and PostgreSQL."""
import re

from sqlalchemy import text
from sqlalchemy.orm import Session

from app import db as appdb
from app.models import Base

_OR = re.compile(r"^\s*INSERT\s+OR\s+(REPLACE|IGNORE)\s+INTO\s+(\w+)\s*(?:\(([^)]*)\))?\s*VALUES", re.I)


def _portable(sql):
    """SQLite's INSERT OR REPLACE / INSERT OR IGNORE written the way both SQLite and PostgreSQL understand."""
    m = _OR.match(sql)
    if not m:
        return sql
    how, table, cols = m.group(1).upper(), m.group(2), m.group(3)
    t = Base.metadata.tables[table]
    names = [c.strip() for c in cols.split(",")] if cols else [c.name for c in t.columns]
    head = "INSERT INTO " + table + ("(" + ", ".join(names) + ")") + " VALUES" + sql[m.end():]
    if how == "IGNORE":
        return head.rstrip().rstrip(";") + " ON CONFLICT DO NOTHING"
    keys = [c.name for c in t.primary_key.columns]
    sets = ", ".join(f"{n}=excluded.{n}" for n in names if n not in keys)
    tail = f" ON CONFLICT ({', '.join(keys)}) DO UPDATE SET {sets}" if sets else " ON CONFLICT DO NOTHING"
    return head.rstrip().rstrip(";") + tail


class _Result:
    def __init__(self, res):
        self._res = res
        self.rowcount = res.rowcount

    def fetchone(self):
        row = self._res.fetchone()
        return tuple(row) if row is not None else None

    def fetchall(self):
        return [tuple(r) for r in self._res.fetchall()]

    def __iter__(self):
        return iter(self.fetchall())


class _Rows:
    def __init__(self, rows):
        self._rows = list(rows)
        self.rowcount = len(self._rows)

    def fetchone(self):
        return self._rows.pop(0) if self._rows else None

    def fetchall(self):
        rows, self._rows = self._rows, []
        return rows

    def __iter__(self):
        return iter(self.fetchall())


class Conn:
    """Looks like the old connection: execute(sql, params) -> something with fetchone / fetchall / rowcount."""

    def __init__(self, session, auto=False):
        self._s = session
        self._auto = auto          # a loose connection (connect()) ends its transaction after every statement, so it never holds a lock

    def execute(self, sql, params=()):
        names = {}

        def mark(_m):
            n = f"p{len(names)}"
            names[n] = params[len(names)]
            return ":" + n
        q = re.sub(r"\?", mark, _portable(sql))
        if len(names) != len(params):
            raise ValueError("the number of ? marks and values differ")
        res = self._s.execute(text(q), names)
        if res.returns_rows:
            out = _Result(res)
            if self._auto:
                rows = out.fetchall()
                out = _Rows(rows)
        else:
            out = type("Done", (), {"rowcount": res.rowcount, "fetchone": lambda self: None, "fetchall": lambda self: []})()
        if self._auto:
            self._s.commit()
        return out

    def commit(self):
        self._s.commit()

    def close(self):
        self._s.commit()
        self._s.close()


def run(fn):
    """fn(conn) -> result, committed at the end (like users._run was)."""
    with appdb.session() as s:
        return fn(Conn(s))


def connect():
    """A connection to the app's database (the tables are made first): execute / commit / close."""
    appdb.init()
    return Conn(Session(appdb.engine(), expire_on_commit=False), auto=True)
