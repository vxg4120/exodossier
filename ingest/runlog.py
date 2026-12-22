"""The politeness/ledger core. Every network pull in ingest/ goes through here.

Ported from the satellite platform's ingest/runlog.py. `begin_unless_fresh` is the choke point:
it checks the `ingest_run` ledger for a recent successful pull of the same source+endpoint and
skips (logging `skipped_fresh`) if one exists within `min_interval`. A one-request pull goes
through `polite_get`, which performs the HTTP GET and tags the ingest_run row it created with the
response so the caller can finish the run once it knows how many rows it landed. A pull that
takes several requests (ingest/roman.py) opens its run itself and finishes it at the end.

Callers are responsible for calling `finish_run(..., status="ok")` once they've parsed and landed
the payload — `polite_get` only owns the fetch, the skip check, and the error path.
"""

import datetime as dt

import requests

# User-Agent identifying the project (SPEC politeness rule: identify yourself on every pull).
USER_AGENT = "ExoDossier/0.1 (exoplanet identity-graph research project; polite; contact in repo)"
TIMEOUT_S = 180

# The interval for a feed that refreshes once a day. The nightly runs at 07:10 and 19:10 UTC and
# fresh_within counts from the last pull's finished_at, so with a 24-hour interval a pull was
# skipped or taken depending on whether that night's oei steps ran a few minutes longer or
# shorter: the exo feeds refreshed every 24 or 36 hours until 2026-10-12. Anything between one
# slot (12 hours) and a day works; 20 hours leaves room for a late or slow run on either side.
# Ported from the satellite platform's runlog.DAILY (2026-10-11).
DAILY = dt.timedelta(hours=20)


def start_run(conn, source: str, endpoint: str) -> int:
    """Open a new ingest_run row and return its id. Caller must eventually finish_run() it."""
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO ingest_run (source, endpoint, started_at) "
            "VALUES (%s, %s, now()) RETURNING ingest_run_id",
            (source, endpoint),
        )
        run_id = cur.fetchone()[0]
    conn.commit()
    return run_id


def finish_run(
    conn,
    run_id: int,
    rows: int,
    bytes_dl: int,
    status: str,
    notes: str | None = None,
) -> None:
    """Close out an ingest_run row with its final outcome."""
    with conn.cursor() as cur:
        cur.execute(
            "UPDATE ingest_run SET finished_at = now(), rows_ingested = %s, "
            "bytes_downloaded = %s, status = %s, notes = %s WHERE ingest_run_id = %s",
            (rows, bytes_dl, status, notes, run_id),
        )
    conn.commit()


def fresh_within(conn, source: str, endpoint: str, interval: dt.timedelta) -> bool:
    """True if an `ok` run for this source+endpoint finished within `interval` of now."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT 1 FROM ingest_run WHERE source = %s AND endpoint = %s AND status = 'ok' "
            "AND finished_at >= now() - %s LIMIT 1",
            (source, endpoint, interval),
        )
        return cur.fetchone() is not None


def begin_unless_fresh(conn, source: str, endpoint: str, min_interval: dt.timedelta) -> int | None:
    """Open a ledger row for a pull that is due and return its id; when an `ok` run is recent
    enough, log a `skipped_fresh` row instead and return None (the caller then makes no
    request)."""
    fresh = fresh_within(conn, source, endpoint, min_interval)
    run_id = start_run(conn, source, endpoint)
    if fresh:
        finish_run(conn, run_id, rows=0, bytes_dl=0, status="skipped_fresh")
        return None
    return run_id


def polite_get(
    conn,
    source: str,
    endpoint: str,
    url: str,
    min_interval: dt.timedelta,
    **requests_kwargs,
):
    """GET `url`, but only if the source+endpoint pull isn't fresh.

    Returns the `requests.Response` on success, tagged with `.exo_run_id` (the ingest_run row this
    pull opened — the caller finishes it with the real row count) and `.exo_bytes` (bytes
    downloaded). Returns None if a fresh `ok` run already exists (a `skipped_fresh` row is logged
    for visibility, but no HTTP call is made). Raises and logs an `error` row on HTTP failure.
    """
    run_id = begin_unless_fresh(conn, source, endpoint, min_interval)
    if run_id is None:
        return None

    headers = dict(requests_kwargs.pop("headers", None) or {})
    headers.setdefault("User-Agent", USER_AGENT)
    try:
        response = requests.get(url, timeout=TIMEOUT_S, headers=headers, **requests_kwargs)
        response.raise_for_status()
    except requests.RequestException as exc:
        finish_run(conn, run_id, rows=0, bytes_dl=0, status="error", notes=str(exc)[:2000])
        raise

    response.exo_run_id = run_id
    response.exo_bytes = len(response.content)
    return response
