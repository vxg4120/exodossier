"""scripts/migrate.py, which the image runs before it serves: every file once, all of a file or
none of it, one runner at a time, and patience with a database that is starting or busy.

Each database test works in a scratch schema of its own with migration files of its own.
"""

import re
import threading
import time
import uuid

import psycopg
import pytest
from psycopg.conninfo import make_conninfo

from common.db import _database_url, get_autocommit_conn
from scripts import migrate


@pytest.fixture
def scratch(monkeypatch, tmp_path):
    """An empty schema that every connection of the test works in, and an empty migrations
    directory; ``scratch(name, sql)`` adds a file. A quick retry, so a wait costs a test little."""
    schema = f"migrate_test_{uuid.uuid4().hex[:12]}"
    with get_autocommit_conn() as conn:
        conn.execute(f'CREATE SCHEMA "{schema}"')
    monkeypatch.setenv("DATABASE_URL",
                       make_conninfo(_database_url(), options=f"-c search_path={schema}"))
    monkeypatch.setattr(migrate, "MIGRATIONS_DIR", tmp_path)
    monkeypatch.setattr(migrate, "RETRY_S", 0.05)

    def add(name: str, sql: str):
        (tmp_path / name).write_text(sql)

    yield add
    monkeypatch.undo()
    with get_autocommit_conn() as conn:
        conn.execute(f'DROP SCHEMA "{schema}" CASCADE')


def _applied() -> list[str]:
    with get_autocommit_conn() as conn:
        return [r[0] for r in conn.execute("SELECT filename FROM schema_migrations ORDER BY 1")]


def _exists(table: str) -> bool:
    with get_autocommit_conn() as conn:
        return conn.execute("SELECT to_regclass(%s)", (table,)).fetchone()[0] is not None


@pytest.mark.db
def test_every_file_is_applied_once_in_order(scratch, capsys):
    scratch("0002_b.sql", "ALTER TABLE t ADD COLUMN b INT;")
    scratch("0001_a.sql", "CREATE TABLE t (a INT);")
    migrate.migrate()
    assert _applied() == ["0001_a.sql", "0002_b.sql"]
    scratch("0003_c.sql", "ALTER TABLE t ADD COLUMN c INT;")
    capsys.readouterr()
    migrate.migrate(wait_s=5)
    assert capsys.readouterr().out.splitlines() == [
        "skip  0001_a.sql (already applied)", "skip  0002_b.sql (already applied)",
        "apply 0003_c.sql"]


@pytest.mark.db
def test_a_file_that_fails_leaves_nothing_behind_and_is_tried_again(scratch):
    scratch("0001_a.sql", "CREATE TABLE t (a INT);")
    scratch("0002_b.sql", "CREATE TABLE half (a INT); ALTER TABLE missing ADD COLUMN b INT;")
    with pytest.raises(psycopg.errors.UndefinedTable):
        migrate.migrate()
    assert _applied() == ["0001_a.sql"]
    assert not _exists("half")
    scratch("0002_b.sql", "CREATE TABLE half (a INT);")
    migrate.migrate()
    assert _applied() == ["0001_a.sql", "0002_b.sql"] and _exists("half")


@pytest.mark.db
def test_it_waits_for_a_table_in_use_and_lets_readers_past_meanwhile(scratch, monkeypatch, capsys):
    """The nightly rebuild holds its tables for minutes. Each attempt gives up its place in the
    lock queue, so a page that reads the table is not stuck behind the migration."""
    monkeypatch.setattr(migrate, "LOCK_TIMEOUT", "100ms")
    scratch("0001_a.sql", "CREATE TABLE t (a INT);")
    migrate.migrate()
    scratch("0002_b.sql", "ALTER TABLE t ADD COLUMN b INT;")

    busy = get_autocommit_conn()
    holder = busy.transaction()
    holder.__enter__()
    busy.execute("SELECT * FROM t")  # a long read: ACCESS SHARE until it ends
    failed = []

    def run():
        try:
            migrate.migrate(wait_s=20)
        except Exception as exc:  # reported by the assertion below
            failed.append(exc)

    runner = threading.Thread(target=run)
    runner.start()
    said, deadline = "", time.monotonic() + 15
    try:
        with get_autocommit_conn() as reader:
            reader.execute("SET statement_timeout = '5s'")
            # a page goes on reading while the migration has tried, given way and tried again
            while said.count("wait  0002_b.sql: a table it changes is in use") < 3:
                assert time.monotonic() < deadline, f"the migration did not wait: {said!r}"
                reader.execute("SELECT * FROM t")
                said += capsys.readouterr().out
    finally:
        holder.__exit__(None, None, None)
        busy.close()
        runner.join(30)
    assert not failed and not runner.is_alive()
    assert _applied() == ["0001_a.sql", "0002_b.sql"]


@pytest.mark.db
def test_it_gives_up_when_the_time_is_spent(scratch, monkeypatch):
    monkeypatch.setattr(migrate, "LOCK_TIMEOUT", "50ms")
    scratch("0001_a.sql", "CREATE TABLE t (a INT);")
    migrate.migrate()
    scratch("0002_b.sql", "ALTER TABLE t ADD COLUMN b INT;")
    with get_autocommit_conn() as busy, busy.transaction():
        busy.execute("SELECT * FROM t")
        with pytest.raises(psycopg.errors.LockNotAvailable):
            migrate.migrate(wait_s=0.3)
    assert _applied() == ["0001_a.sql"]


@pytest.mark.db
def test_a_second_runner_waits_and_finds_nothing_left_to_do(scratch):
    """Two containers started at once: neither fails, and no file runs twice (the second
    CREATE TABLE would raise)."""
    scratch("0001_a.sql", "CREATE TABLE t (a INT); SELECT pg_sleep(0.3);")
    failed = []

    def run():
        try:
            migrate.migrate(wait_s=20)
        except Exception as exc:  # reported by the assertion below
            failed.append(exc)

    runners = [threading.Thread(target=run) for _ in range(3)]
    for r in runners:
        r.start()
    for r in runners:
        r.join(30)
    assert failed == []
    assert _applied() == ["0001_a.sql"]


def _refusing(monkeypatch, times: int) -> list[int]:
    """A server that refuses the first ``times`` connections, then says it is up."""
    calls = []

    class Up(RuntimeError):
        """Raised instead of returning a connection: the test ends where the work would begin."""

    def connect():
        calls.append(1)
        if len(calls) <= times:
            raise psycopg.OperationalError("connection refused")
        raise Up

    monkeypatch.setattr(migrate, "get_autocommit_conn", connect)
    monkeypatch.setattr(migrate, "RETRY_S", 0.01)
    return calls


def test_it_waits_for_a_database_that_is_still_starting(monkeypatch, capsys):
    calls = _refusing(monkeypatch, 3)
    with pytest.raises(RuntimeError):
        migrate.migrate(wait_s=10)
    assert len(calls) == 4
    assert capsys.readouterr().out.count("the database is not accepting connections yet") == 3


def test_without_a_wait_a_refused_connection_fails_at_once(monkeypatch):
    calls = _refusing(monkeypatch, 3)
    with pytest.raises(psycopg.OperationalError):
        migrate.migrate()
    assert len(calls) == 1


def test_the_image_migrates_before_it_serves_and_serves_whatever_happens():
    dockerfile = (migrate.MIGRATIONS_DIR.parent.parent / "Dockerfile").read_text()
    command = re.search(r"^CMD (.*)$", dockerfile, re.M).group(1)
    assert re.search(r"scripts/migrate\.py --wait \d+ \|\| echo .*; exec uvicorn", command)


def test_every_migration_can_run_inside_one_transaction():
    """The runner wraps each file in a transaction; these would be refused in one."""
    for path in sorted(migrate.MIGRATIONS_DIR.glob("*.sql")):
        sql = re.sub(r"--[^\n]*", "", path.read_text())
        assert not re.search(r"\b(CONCURRENTLY|VACUUM|COMMIT|ROLLBACK|BEGIN\s*;)", sql, re.I), (
            path.name)
