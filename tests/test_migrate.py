"""scripts/migrate.py, which the image runs before it serves: every file once, all of a file or
none of it, one runner at a time, and patience with a database that is starting or busy.

Each database test works in a scratch schema of its own with migration files of its own.
"""

import json
import os
import re
import socket
import subprocess
import threading
import time
import uuid

import psycopg
import pytest
from psycopg.conninfo import make_conninfo

from common import db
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
def test_the_planner_knows_a_new_column_at_once(scratch):
    """Statistics came with the next rebuild only, and from a deploy until then the planner took
    "qualifier IS NULL" to keep one claim of 700,000: a list of 768 rows took 11 seconds."""
    scratch("0001_a.sql", "CREATE TABLE t (a INT); INSERT INTO t SELECT generate_series(1, 500);")
    migrate.migrate()
    scratch("0002_b.sql", "ALTER TABLE t ADD COLUMN b TEXT;")
    migrate.migrate()
    with get_autocommit_conn() as conn:
        assert conn.execute(
            "SELECT attname, null_frac FROM pg_stats "
            "WHERE schemaname = current_schema() AND tablename = 't' ORDER BY 1"
        ).fetchall() == [("a", 0), ("b", 1)]


@pytest.mark.db
def test_a_table_in_use_does_not_hold_up_a_migration_that_leaves_it_alone(
        scratch, monkeypatch, capsys):
    monkeypatch.setattr(migrate, "LOCK_TIMEOUT", "100ms")
    scratch("0001_a.sql", "CREATE TABLE t (a INT);")
    migrate.migrate()
    scratch("0002_b.sql", "CREATE TABLE u (a INT);")
    capsys.readouterr()
    with get_autocommit_conn() as busy, busy.transaction():
        busy.execute("LOCK TABLE t")  # the nightly rebuild empties its tables under this lock
        migrate.migrate(wait_s=5)
    assert capsys.readouterr().out.splitlines() == [
        "skip  0001_a.sql (already applied)", "apply 0002_b.sql"]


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


def test_a_server_that_accepts_and_says_nothing_does_not_hold_it_for_ever(monkeypatch):
    with socket.create_server(("127.0.0.1", 0)) as silent:
        monkeypatch.setenv("DATABASE_URL",
                           f"postgresql://oei@127.0.0.1:{silent.getsockname()[1]}/exo")
        monkeypatch.setattr(db, "CONNECT_TIMEOUT_S", 1)
        started = time.monotonic()
        with pytest.raises(psycopg.OperationalError):
            migrate.migrate(wait_s=0.5)
        assert time.monotonic() - started < 20


MIGRATE = "python scripts/migrate.py --wait 60"
SERVE = "uvicorn api.main:app --host 0.0.0.0 --port 8700 --timeout-graceful-shutdown 3"


@pytest.fixture
def start(tmp_path):
    """``start(1, 0)`` runs the image's own CMD with stand-ins for its programs: the first
    migration exits with 1, the next with 0. The server stops once no exit code is left. Returns
    the commands in the order they ran, and what the container's log would hold."""
    def program(name, does):
        (tmp_path / name).write_text(f'#!/bin/sh\necho "{name} $*" >> ran\n{does}\n')
        (tmp_path / name).chmod(0o755)

    program("python", 'read -r code < exits; tail -n +2 exits > rest; mv rest exits; exit "$code"')
    program("sleep", "/bin/sleep 0.2")
    program("uvicorn", "for _ in $(seq 100); do [ -s exits ] || break; /bin/sleep 0.1; done\n"
                       "/bin/sleep 0.5; exit 3")

    def run(*exits):
        (tmp_path / "exits").write_text("".join(f"{code}\n" for code in exits))
        dockerfile = (migrate.MIGRATIONS_DIR.parent.parent / "Dockerfile").read_text()
        command = json.loads(re.search(r"^CMD (.*)$", dockerfile, re.M).group(1))
        ended = subprocess.run(command, cwd=tmp_path, capture_output=True, text=True, timeout=60,
                               env={**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}"})
        assert ended.returncode == 3, "the container ends when the server does, with its code"
        return (tmp_path / "ran").read_text().splitlines(), ended.stderr

    return run


def test_the_image_migrates_and_then_serves(start):
    assert start(0) == ([MIGRATE, SERVE], "")


def test_the_image_serves_an_unmigrated_database_says_so_and_goes_on_trying(start):
    ran, log = start(1, 1, 0)
    assert ran[0] == MIGRATE and ran.count(SERVE) == 1
    # twice more, five minutes apart, and not again once it has worked
    assert [r for r in ran[1:] if r != SERVE] == ["sleep 300", MIGRATE] * 2
    assert log.startswith("!! the database was not migrated")


def test_every_migration_can_run_inside_one_transaction():
    """The runner wraps each file in a transaction; these would be refused in one."""
    for path in sorted(migrate.MIGRATIONS_DIR.glob("*.sql")):
        sql = re.sub(r"--[^\n]*", "", path.read_text())
        assert not re.search(r"\b(CONCURRENTLY|VACUUM|COMMIT|ROLLBACK|BEGIN\s*;)", sql, re.I), (
            path.name)


def test_a_new_column_of_the_graph_comes_with_its_statistics():
    """Until a table is analyzed the planner takes a new column for 99.5% filled, and the lists of
    disagreements, which read 700,000 claims, become too slow to answer until the next rebuild."""
    graph = {"star", "candidate", "entity_identifier", "source_assertion"}
    widened = {}
    for path in sorted(migrate.MIGRATIONS_DIR.glob("*.sql")):
        sql = re.sub(r"--[^\n]*", "", path.read_text())
        if "0008" > path.name:
            continue  # applied everywhere long before anybody looked at this
        got = {t for t, does in re.findall(r"ALTER TABLE (?:ONLY )?(\w+)([^;]*);", sql)
               if "ADD COLUMN" in does} & graph
        analyzed = {t for tables in re.findall(r"\bANALYZE ([^;]+);", sql)
                    for t in re.findall(r"\w+", tables)}
        assert got <= analyzed, f"{path.name}: ANALYZE {', '.join(sorted(got - analyzed))}"
        widened[path.name[:4]] = got
    assert widened["0008"] and widened["0012"], "the search for ALTER TABLE finds nothing"
