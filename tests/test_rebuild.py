"""The nightly rebuild (scripts/build_graph.py) and the pages that read the graph meanwhile leave
each other alone: neither waits for the other, and a page is written from one graph.

The rebuild has to commit for that to be seen, so each test works in a migrated schema of its own,
which is dropped afterwards.
"""

import threading
import time
import uuid
from contextlib import contextmanager

import pytest
from psycopg.conninfo import make_conninfo

from api.deps import get_db
from common.db import _database_url, get_autocommit_conn, get_conn
from identity.build import _DERIVED_TABLES
from scripts import build_graph, migrate
from tests.archive_rows import land

TABLES = _DERIVED_TABLES.split(", ")


@pytest.fixture
def own_schema(monkeypatch):
    schema = f"rebuild_test_{uuid.uuid4().hex[:12]}"
    with get_autocommit_conn() as conn:
        conn.execute(f'CREATE SCHEMA "{schema}"')
    monkeypatch.setenv("DATABASE_URL",
                       make_conninfo(_database_url(), options=f"-c search_path={schema}"))
    migrate.migrate()
    yield schema
    monkeypatch.undo()
    with get_autocommit_conn() as conn:
        conn.execute(f'DROP SCHEMA "{schema}" CASCADE')


def _pull(*hosts: str) -> None:
    """Tonight's planet tables, with one planet around each of ``hosts``. Roman has imaged the
    first of them, so that star_roman has a row as well."""
    rows = [{"pl_name": f"{host} b", "hostname": host, "ra": "290.0", "dec": f"{44 + i}",
             "discoverymethod": "Transit", "pl_orbper": f"{3 + i}.5", "pl_rade": "2.2"}
            for i, host in enumerate(hosts)]
    with get_conn() as conn:
        land(conn, "ps", *({**r, "soltype": "Published Confirmed"} for r in rows))
        run = land(conn, "pscomppars", *rows)
        conn.execute("TRUNCATE roman_pointing CASCADE")
        pointing = conn.execute(
            "INSERT INTO roman_pointing (pointing_key, ra_deg, dec_deg) VALUES ('p', 290, 44) "
            "RETURNING pointing_id").fetchone()[0]
        conn.execute("INSERT INTO roman_footprint VALUES (%s, 1, %s)",
                     (pointing, [289.9, 43.9, 290.1, 43.9, 290.1, 44.1, 289.9, 44.1]))
        conn.execute("INSERT INTO roman_exposure VALUES ('r1', 'v', 1, 'P', 'COM', 'F146', now(), "
                     "50, true, 'PUBLIC', now(), %s, %s)", (pointing, run))


def _names(conn) -> list[str]:
    rows = conn.execute("SELECT canonical_name FROM candidate ORDER BY canonical_name").fetchall()
    return [r["canonical_name"] if isinstance(r, dict) else r[0] for r in rows]


def _counts(conn) -> dict[str, int]:
    return {t: conn.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in TABLES}


@pytest.mark.db
def test_pages_read_the_previous_graph_while_the_next_is_built(own_schema):
    _pull("Kepler-9001")
    build_graph.main()
    with get_conn() as conn:
        before = _counts(conn)
    assert all(before.values()), before  # there is something to read in every table

    _pull("Kepler-9001", "Kepler-9002")
    with get_conn() as builder:
        build_graph.run_pipeline(builder)  # built, not committed
        with get_conn() as reader:
            reader.execute("SET lock_timeout = '500ms'")
            assert _counts(reader) == before
            assert _names(reader) == ["Kepler-9001 b"]
    with get_conn() as reader:
        assert _names(reader) == ["Kepler-9001 b", "Kepler-9002 b"]


@pytest.mark.db
def test_a_page_being_read_does_not_hold_up_the_rebuild_and_stays_with_one_graph(own_schema):
    _pull("Kepler-9001")
    build_graph.main()
    _pull("Kepler-9002")
    with contextmanager(get_db)() as page:
        for table in TABLES:  # the page has read every table and is still at it
            page.execute(f"SELECT 1 FROM {table} LIMIT 1")
        with get_conn() as builder:
            builder.execute("SET lock_timeout = '1s'")
            build_graph.run_pipeline(builder)
        # committed: the next statement of the same page still belongs to the graph it began with
        assert _names(page) == ["Kepler-9001 b"]
    with contextmanager(get_db)() as page:
        assert _names(page) == ["Kepler-9002 b"]


@pytest.mark.db
def test_a_second_rebuild_waits_for_the_first_instead_of_adding_to_it(own_schema):
    _pull("Kepler-9001")
    failed = []

    def rebuild():
        try:
            build_graph.main()
        except Exception as exc:  # reported by the assertion below
            failed.append(exc)

    second = threading.Thread(target=rebuild)
    with get_conn() as first, get_autocommit_conn() as watch:
        build_graph.run_pipeline(first)
        alone = _counts(first)
        second.start()
        deadline = time.monotonic() + 20
        while second.is_alive() and not watch.execute(
            "SELECT count(*) FROM pg_locks WHERE NOT granted AND relation = ANY(%s::regclass[])",
            (TABLES,),
        ).fetchone()[0]:
            assert time.monotonic() < deadline, "the second rebuild neither waited nor finished"
            time.sleep(0.02)
    second.join(30)
    assert not failed and not second.is_alive()
    with get_conn() as conn:
        assert _counts(conn) == alone


def _ids(conn) -> tuple:
    return conn.execute(
        "SELECT (SELECT array_agg(star_id ORDER BY star_id) FROM star), "
        "(SELECT array_agg(candidate_id ORDER BY candidate_id) FROM candidate), "
        "(SELECT (last_value, is_called)::text FROM star_star_id_seq), "
        "(SELECT (last_value, is_called)::text FROM candidate_candidate_id_seq)").fetchone()


@pytest.mark.db
def test_the_ids_count_from_one_again_unless_the_rebuild_fails(own_schema):
    _pull("Kepler-9001", "Kepler-9002")
    for _ in range(2):
        build_graph.main()
        with get_conn() as conn:
            assert _ids(conn) == ([1, 2], [1, 2], "(2,t)", "(2,t)")

    _pull("Kepler-9001", "Kepler-9002", "Kepler-9003")
    with get_conn() as conn:
        build_graph.run_pipeline(conn)
        assert _ids(conn)[1] == [1, 2, 3]
        conn.rollback()
        assert _ids(conn) == ([1, 2], [1, 2], "(2,t)", "(2,t)")


@pytest.mark.db
def test_the_space_of_the_previous_graph_is_freed_after_the_commit(own_schema):
    _pull("Kepler-9001")
    build_graph.main()
    build_graph.main()
    with get_conn() as conn:
        vacuumed = dict(conn.execute(
            "SELECT relname, vacuum_count FROM pg_stat_user_tables WHERE schemaname = %s "
            "AND relname = ANY(%s)", (own_schema, TABLES)).fetchall())
    assert vacuumed == dict.fromkeys(TABLES, 2)


@pytest.mark.db
def test_the_reset_covers_every_table_that_points_at_the_graph(db_conn):
    """A table with a foreign key into the graph and missing from the list would stop every
    rebuild (or, with ON DELETE CASCADE, be emptied without anybody having decided so)."""
    pointing = {r[0] for r in db_conn.execute(
        "SELECT DISTINCT conrelid::regclass::text FROM pg_constraint "
        "WHERE contype = 'f' AND confrelid = ANY(%s::regclass[])", (TABLES,)).fetchall()}
    assert "candidate" in pointing and pointing <= set(TABLES)


@pytest.mark.db
@pytest.mark.filterwarnings(r"ignore:Using `httpx`")
def test_a_page_gives_up_on_a_locked_table_and_says_when_to_ask_again(own_schema):
    from fastapi.testclient import TestClient

    from api.main import app

    with get_autocommit_conn() as migration, migration.transaction():
        migration.execute("LOCK TABLE candidate IN ACCESS EXCLUSIVE MODE")
        asked = time.monotonic()
        r = TestClient(app).get("/api/target/TOI-700%20d")
        assert time.monotonic() - asked < 5
    assert (r.status_code, r.headers["retry-after"]) == (503, "10")
