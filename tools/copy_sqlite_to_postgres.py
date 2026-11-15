"""Copy a whole SQLite database file into an (empty) PostgreSQL database.

    python tools/copy_sqlite_to_postgres.py data/pattern_bot.db "postgresql://user:pass@host/dbname"

* The PostgreSQL database must have no rows yet in any table (the tables are created if they are missing).
* The copy is one transaction: if anything fails, nothing is written.
* At the end it counts the rows of every table on both sides and stops with an error if one table differs.
* Tables with a running number (id) get their counter set past the highest id, so the next new row does not clash.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import create_engine, func, insert, select, text

BATCH = 2000


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) != 2:
        print(__doc__)
        return 2
    src_path, dst_url = argv
    if dst_url.startswith("postgres://"):
        dst_url = "postgresql://" + dst_url[len("postgres://"):]
    if dst_url.startswith("postgresql://"):
        dst_url = "postgresql+psycopg://" + dst_url[len("postgresql://"):]
    from app.models import Base
    src = create_engine("sqlite:///" + src_path)
    dst = create_engine(dst_url)
    Base.metadata.create_all(dst)
    tables = Base.metadata.sorted_tables            # parents before children
    with dst.begin() as out, src.connect() as inp:
        for t in tables:
            if out.execute(select(func.count()).select_from(t)).scalar():
                print(f"STOP: {t.name} on the PostgreSQL side already has rows. Use an empty database.")
                return 1
        for t in tables:
            exists = inp.execute(text("SELECT 1 FROM sqlite_master WHERE type='table' AND name=:n"), {"n": t.name}).first()
            if not exists:
                print(f"{t.name}: not in the SQLite file (skipped)")
                continue
            have = {r[1] for r in inp.execute(text(f"PRAGMA table_info({t.name})"))}
            cols = [c for c in t.columns if c.name in have]
            n = 0
            result = inp.execute(select(*cols))
            while True:
                rows = result.fetchmany(BATCH)
                if not rows:
                    break
                out.execute(insert(t), [dict(r._mapping) for r in rows])
                n += len(rows)
            print(f"{t.name}: {n} rows copied")
        for t in tables:                              # running numbers
            pk = list(t.primary_key.columns)
            if len(pk) == 1 and pk[0].autoincrement is not False and pk[0].type.python_type is int and pk[0].name == "id" and t.name not in ("news", "econ_events"):
                out.execute(text(f"SELECT setval(pg_get_serial_sequence('{t.name}', 'id'), COALESCE((SELECT MAX(id) FROM {t.name}), 1), (SELECT COUNT(*) FROM {t.name}) > 0)"))
        bad = []
        for t in tables:
            a = out.execute(select(func.count()).select_from(t)).scalar()
            try:
                b = inp.execute(text(f"SELECT COUNT(*) FROM {t.name}")).scalar()
            except Exception:
                b = 0
            if a != b:
                bad.append((t.name, b, a))
        if bad:
            for name, b, a in bad:
                print(f"MISMATCH {name}: SQLite {b} rows, PostgreSQL {a} rows")
            raise SystemExit("the counts differ: nothing was written")
    print("done: every table has the same number of rows on both sides")
    return 0


if __name__ == "__main__":
    sys.exit(main())
