"""Request-scoped, read-only database dependencies.

Ported in shape from the satellite platform's ``api/deps.py``. Yields a psycopg connection from
the shared ``common.db.get_conn`` helper, configured for this API's needs: rows as dicts (routers
read columns by name) and the transaction marked READ ONLY so the read-only contract is enforced
by Postgres itself, not merely by convention. A Wave-2 light-curve run writes to other tables on
the same database concurrently; this connection can never touch them.

Every connection here gives up instead of waiting for ever. The site is one process with 40
threads, which also serve the scripts and styles: when requests hung on the nightly rebuild's lock,
40 of them stopped every page. A limit that is hit reaches the visitor as a 503 (api/main.py).

The Follow-up view (``api/routers/twoskies.py``) additionally reads a SECOND, foreign database:
the satellite identity graph ``oei`` (element sets + operator labels). ``get_oei_db`` opens that
connection strictly READ ONLY — ExoDossier never writes to ``oei`` and never migrates it.
"""

import functools
import os
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, ExitStack, contextmanager

import psycopg
from fastapi import Request
from psycopg.rows import dict_row

from common.db import get_conn

# The Follow-up (Two Skies) bridge reads the satellite platform's ``oei`` database — a DIFFERENT
# database from ExoDossier's own ``exo`` — for satellite element sets and operator labels.
# Overridable via env, defaulting to the same local TimescaleDB cluster (host port 5433).
OEI_DATABASE_URL_DEFAULT = "postgresql://oei:oei@localhost:5433/oei"


@contextmanager
def bounded_db(
    connect_timeout_s: int = 2, lock_timeout_ms: int = 500, statement_timeout_ms: int = 2000
) -> Iterator[psycopg.Connection]:
    """A read-only connection that gives up instead of waiting: on connecting (an unreachable
    host), on a lock (a migration that alters a table) and on a slow statement. The defaults are
    for work that has something to serve without the database (a page head).

    All it reads comes from one snapshot (REPEATABLE READ), so an answer built from several
    statements cannot mix the graph from before a rebuild with the one from after it."""
    conn = get_conn(connect_timeout=connect_timeout_s)
    try:
        conn.row_factory = dict_row
        # Applied to the transaction the first statement opens; belt-and-suspenders against writes.
        conn.read_only = True
        conn.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
        with conn.cursor() as cur:
            # SET LOCAL lasts for the transaction the first statement opened: this one's
            cur.execute(f"SET LOCAL lock_timeout = {int(lock_timeout_ms)}")
            cur.execute(f"SET LOCAL statement_timeout = {int(statement_timeout_ms)}")
            # Postgres compiled the lookup of a full page of planets for 1.2 s, to run it for
            # 0.03 s, and threw the result away with the connection, which lives for one request.
            cur.execute("SET LOCAL jit = off")
        yield conn
    finally:
        conn.close()


def get_db() -> Iterator[psycopg.Connection]:
    """The connection a request reads with. An uncached conflicts page takes 1.4 s on the server
    when it is quiet, so a statement gets ten times that before the visitor is told to retry."""
    with bounded_db(lock_timeout_ms=1000, statement_timeout_ms=15_000) as conn:
        yield conn


def refresh_db() -> AbstractContextManager[psycopg.Connection]:
    """For the cache refreshes (api/cache.py), which no visitor waits for: a full-graph scan may
    take minutes on a busy night, and the previous answer is served meanwhile."""
    return bounded_db(connect_timeout_s=5, lock_timeout_ms=5000, statement_timeout_ms=300_000)


OpenDb = Callable[[], psycopg.Connection]


def optional_db(request: Request) -> Iterator[OpenDb]:
    """A function that opens the request's ``get_db`` connection the first time it is called. For
    the routes that answer from memory (api/cache.py): asking for a connection up front turned
    those answers into errors whenever the database was down, which is what the memory is for.
    Overriding ``get_db`` on the app overrides this too."""
    provide = request.app.dependency_overrides.get(get_db, get_db)
    with ExitStack() as opened:
        yield functools.cache(lambda: opened.enter_context(contextmanager(provide)()))


def get_oei_db() -> Iterator[psycopg.Connection]:
    """Read-only connection to the satellite identity DB (``oei``) — the Follow-up bridge's second
    catalog. A distinct, foreign database from ExoDossier's own ``exo`` graph; this is its ONLY
    consumer here.

    READ ONLY is enforced at the transaction level, deliberately: the satellite platform may be
    ingesting fresh element sets into ``oei`` while this endpoint runs, so it must never write or
    migrate. Postgres MVCC lets these reads proceed against a consistent snapshot without blocking
    on that writer. The connection targets ``OEI_DATABASE_URL`` (falling back to the local default).

    It gives up on connecting and on a lock like the others, but a statement may take its time: the
    first scan for the congestion panel took 15 s on the server, and what it finds is then cached.
    """
    url = os.environ.get("OEI_DATABASE_URL", OEI_DATABASE_URL_DEFAULT)
    conn = psycopg.connect(url, connect_timeout=2)
    try:
        conn.row_factory = dict_row
        conn.read_only = True
        conn.execute("SET LOCAL lock_timeout = 1000")
        yield conn
    finally:
        conn.close()
