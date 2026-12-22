"""Tiny migration runner (ported from the satellite platform's scripts/migrate.py).

Applies db/migrations/*.sql in filename order and records each applied filename in
schema_migrations, so re-runs are no-ops. A file and its record are one transaction: a file that
fails leaves nothing behind and is tried again on the next run. One runner works at a time (an
advisory lock); a second waits, then finds nothing left to do.

The image runs ``python scripts/migrate.py --wait 60`` before it serves, so a new version never
meets an old schema: for up to that many seconds it tries again when the database is not up yet or
when a table it has to change is in use (the nightly rebuild, a long read), instead of queueing
every reader behind its own lock request for as long as that takes.
"""

import argparse
import pathlib
import sys
import time
from collections.abc import Callable

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

import psycopg

from common.db import get_autocommit_conn

MIGRATIONS_DIR = pathlib.Path(__file__).resolve().parent.parent / "db" / "migrations"

CREATE_SCHEMA_MIGRATIONS = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    filename    TEXT PRIMARY KEY,
    applied_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
"""

LOCK_KEY = 700_008  # any constant; only this script takes it
LOCK_TIMEOUT = "10s"
RETRY_S = 1.0


def _again(attempt: Callable, deadline: float, retry_on: type[Exception], waiting: str):
    """``attempt()``, repeated while it raises ``retry_on`` and ``deadline`` has not passed."""
    while True:
        try:
            return attempt()
        except retry_on:
            if time.monotonic() >= deadline:
                raise
            print(f"wait  {waiting}")
            time.sleep(RETRY_S)


def migrate(wait_s: float = 0.0) -> None:
    deadline = time.monotonic() + wait_s
    locked = psycopg.errors.LockNotAvailable
    conn = _again(get_autocommit_conn, deadline, psycopg.OperationalError,
                  "the database is not accepting connections yet")
    try:
        if wait_s:
            conn.execute("SELECT set_config('lock_timeout', %s, false)", (LOCK_TIMEOUT,))
        _again(lambda: conn.execute("SELECT pg_advisory_lock(%s)", (LOCK_KEY,)), deadline, locked,
               "another migration is running")
        conn.execute(CREATE_SCHEMA_MIGRATIONS)
        applied = {row[0] for row in conn.execute("SELECT filename FROM schema_migrations")}

        migration_files = sorted(MIGRATIONS_DIR.glob("*.sql"))
        if not migration_files:
            print("No migration files found.")
            return

        for path in migration_files:
            if path.name in applied:
                print(f"skip  {path.name} (already applied)")
                continue
            _again(lambda p=path: _apply(conn, p), deadline, locked,
                   f"{path.name}: a table it changes is in use")
            print(f"apply {path.name}")
        if any(path.name not in applied for path in migration_files):
            _analyze(conn)
    finally:
        conn.close()


def _apply(conn: psycopg.Connection, path: pathlib.Path) -> None:
    with conn.transaction():
        conn.execute(path.read_text())
        conn.execute("INSERT INTO schema_migrations (filename) VALUES (%s)", (path.name,))


def _analyze(conn: psycopg.Connection) -> None:
    """Tell the planner about the new columns. It has no statistics of them until the next rebuild
    analyzes the tables, and guesses: it took "qualifier IS NULL", which is true of nearly every
    claim, to keep a single row, and the file of host temperatures took 11 s instead of 0.4.

    A table in use is passed over, and a failure is no reason to call the schema unmigrated."""
    try:
        tables = [row[0] for row in conn.execute(
            "SELECT quote_ident(tablename) FROM pg_tables WHERE schemaname = current_schema()")]
        conn.execute(f"ANALYZE (SKIP_LOCKED) {', '.join(tables)}")
    except psycopg.Error as exc:
        print(f"note  the tables were not analyzed: {exc}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Apply db/migrations to DATABASE_URL.")
    parser.add_argument("--wait", type=float, default=0.0, metavar="SECONDS",
                        help="keep trying this long while the database is starting or busy")
    migrate(parser.parse_args().wait)


if __name__ == "__main__":
    main()
