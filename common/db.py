"""Minimal DB connection helpers. No ORM, no pooling.

Ported from the satellite platform's common/db.py — same shape, different default database
(`exo` instead of `oei`). The exo database is a separate database on the SAME TimescaleDB
container (host port 5433); Wave 1 never touches the oei database.
"""

import os

import psycopg

DEFAULT_DATABASE_URL = "postgresql://oei:oei@localhost:5433/exo"

# A server that accepts a connection and then says nothing (one that is starting, or stuck) held a
# migration for two minutes, whatever it had been told to wait.
CONNECT_TIMEOUT_S = 10


def _database_url() -> str:
    return os.environ.get("DATABASE_URL", DEFAULT_DATABASE_URL)


def get_conn(**kwargs) -> psycopg.Connection:
    """Return a psycopg connection to DATABASE_URL, autocommit off (the default). Keyword
    arguments (e.g. ``connect_timeout``) go to ``psycopg.connect``."""
    return psycopg.connect(_database_url(), **kwargs)


def get_autocommit_conn() -> psycopg.Connection:
    """Return a psycopg connection with autocommit on, for DDL/migrations."""
    return psycopg.connect(_database_url(), autocommit=True, connect_timeout=CONNECT_TIMEOUT_S)
